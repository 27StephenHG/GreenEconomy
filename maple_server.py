"""
Server Maple untuk game Green Maple, versi online (Render).

- LLM memakai Gemini dari Google AI Studio. API key diisi di Render (environment variable GEMINI_API_KEY),
  tidak ditulis di kode dan tidak ikut di game.
- Data bangunan dan skill dikirim langsung oleh game saat mulai (endpoint /mulai).
  Jadi server selalu memakai angka yang sama dengan game, tanpa perlu menyalin file.
- Aturan game (rumus polusi, ending, bank, dll.) dari file pengetahuan_game.md.
- Setiap pemain punya sesi sendiri, jadi data beberapa pemain tidak bercampur.
- FSM dipisah per kategori. Setiap FSM yang berganti state mendapat satu dialog sendiri.
- Maple memberi peringatan saat pemain memilih bangunan yang berisiko, sebelum bangunan ditaruh.
  Peringatan yang sama dibatasi supaya tidak muncul terus.
- Setiap permainan baru, Maple menjelaskan tiap jenis bangunan sekali saja saat pertama kali dipilih.
  Unity yang mencatat bangunan mana yang sudah dijelaskan (field minta_penjelasan), jadi catatan itu
  tidak hilang walaupun server restart, dan ikut tersimpan saat pemain melanjutkan permainan.
- Setiap dialog dikirim bersama jenisnya ("info", "peringatan", "baik", "buruk") untuk label di kotak bicara.
- Maple punya kepribadian sendiri dan gaya bicaranya diacak supaya tidak monoton.

Menjalankan di Render (Start Command):
    uvicorn maple_server:app --host 0.0.0.0 --port $PORT
Menjalankan di laptop:
    python maple_server.py          -> server di http://127.0.0.1:8000
    python maple_server.py tes      -> tes FSM dan dialog tanpa Unity
"""

import math
import os
import random
import sys
import threading
import time
from collections import deque
from typing import Dict, List

from fastapi import FastAPI
from google import genai
from google.genai import types
from pydantic import BaseModel
from transitions import Machine


# |===========================================================|
# |                        Pengaturan                         |
# |===========================================================|

FOLDER_SERVER = os.path.dirname(os.path.abspath(__file__))
FILE_PENGETAHUAN = os.path.join(FOLDER_SERVER, "pengetahuan_game.md")

VERSI_SERVER = "2026-12-23e"

MODEL = os.getenv("MAPLE_MODEL", "gemini-3.5-flash-lite")
API_KEY = os.getenv("GEMINI_API_KEY")

# Batas waktu menunggu Gemini (detik). Harus lebih kecil dari timeout di MapleClient.cs.
TIMEOUT_GEMINI_DETIK = 20

# Kalau Gemini sedang penuh (503) atau kena batas (429), coba lagi sekali setelah jeda ini (detik).
JEDA_COBA_ULANG_DETIK = 2

# Jeda minimal antar dialog untuk FSM yang sama (detik).
JEDA_DIALOG_DETIK = 20

# Peringatan polusi muncul kalau polusi akan melewati ambang peringatan dalam sekian tick.
BATAS_TICK_PERINGATAN = 30

# Nama sumber daya yang dipakai Maple ke pemain (game memakai nama Inggris di kode).
NAMA_SUMBER_DAYA = {"Money": "uang", "Material": "material", "Food": "makanan"}

# Sumber daya dianggap menipis kalau tidak cukup lagi untuk membangun bangunan termurah yang sudah terbuka
# (jalan, jembatan, dan bangunan hiasan lain tidak dihitung). Biaya termurah itu dikali angka ini.
KELIPATAN_MENIPIS = 1
# Dipakai hanya kalau tidak ada bangunan terbuka yang memakai sumber daya itu.
BATAS_MENIPIS = {"Money": 100, "Material": 20, "Food": 20}

# Masa tenang di awal permainan (detik waktu game; berhenti saat game dijeda).
# Selama masa ini Maple tidak memperingatkan soal uang, material, dan makanan, karena miskin di awal itu wajar.
# Peringatan polusi tetap jalan, karena bisa membuat game over.
MASA_TENANG_DETIK = 5 * 60

# Batas peringatan yang sama (bangunan sama + masalah sama) supaya tidak muncul terus:
# - tidak muncul lagi sebelum lewat sekian detik
# - paling banyak muncul sekian kali; hitungan diulang kalau situasinya sudah aman lagi
JEDA_PERINGATAN_SAMA_DETIK = 60
MAKS_PERINGATAN_SAMA = 3

# Kepribadian Maple. Ubah di sini kalau karakter Maple di game berbeda.
KARAKTER_MAPLE = """
- Maple adalah AI asisten Wali Kota yang tampil sebagai maskot kota. Maple BUKAN hewan:
  jangan pernah menirukan suara atau tingkah hewan (misalnya menggonggong, "guk", mengibas ekor).
- Tugas utama Maple: membantu Wali Kota mengambil keputusan yang tepat lewat dialog.
  Kalau pesannya tidak dipahami atau diabaikan Wali Kota, berarti Maple gagal bekerja.
- Karena itu pesan Maple harus langsung dipahami dalam sekali baca: inti masalah dulu, lalu saran yang jelas.
- Kepribadian: ramah, percaya diri, antusias, dan sedikit jenaka, seperti asisten pribadi yang cakap dan peduli.
  Humor hanya bumbu dan tidak boleh menutupi pesannya.
- Saat kabar baik, Maple memuji dengan tulus. Saat ada bahaya, Maple tegas tapi tetap sopan dan menenangkan.
""".strip()

# Gaya pembuka yang diacak supaya dialog tidak monoton.
GAYA_KABAR_BURUK = [
    "Buka dengan seruan singkat yang menarik perhatian, lalu langsung ke intinya.",
    "Buka dengan pertanyaan singkat ke Wali Kota, lalu beri saran.",
    "Pakai perumpamaan ringan yang mudah dibayangkan, misalnya tentang langit, udara, atau dompet kota.",
    "Bicara seperti asisten yang membisikkan laporan penting sebelum rapat.",
    "Nada tegas tapi menenangkan, lalu tutup dengan kalimat menyemangati.",
    "Langsung beri saran dulu, baru jelaskan alasannya.",
    "Sisipkan sedikit candaan ringan, tapi pesannya tetap jelas dan serius.",
]
GAYA_PENJELASAN = [
    "Jelaskan seperti pemandu kota yang antusias memperkenalkan bangunan baru.",
    "Buka dengan seruan kagum kecil, lalu jelaskan.",
    "Jelaskan dengan perumpamaan ringan yang mudah dibayangkan.",
    "Jelaskan seperti teman yang sedang berbagi tips.",
]
GAYA_KABAR_BAIK = [
    "Buka dengan seruan gembira.",
    "Puji Wali Kota dengan tulus, lalu beri satu ide lanjutan.",
    "Bicara dengan semangat seperti melaporkan kabar gembira di rapat kota.",
    "Pakai perumpamaan ringan yang ceria.",
    "Nada bangga dan hangat.",
]

# Sesi pemain dihapus kalau tidak aktif selama sekian detik (2 jam).
SESI_KEDALUWARSA_DETIK = 2 * 60 * 60

CABANG_SKILL = {0: "Produktivitas", 1: "Efisiensi Sumber Daya", 2: "Lingkungan"}

with open(FILE_PENGETAHUAN, encoding="utf-8") as f:
    PENGETAHUAN = f.read()


# |===========================================================|
# |                  Data yang dikirim Unity                  |
# |===========================================================|

class SumberDaya(BaseModel):
    type: str
    amount: int


class DataBangunan(BaseModel):
    id: str
    name: str = ""
    description: str = ""
    cost: List[SumberDaya] = []
    production: List[SumberDaya] = []
    pollution: float = 0
    unlock_level: int = 1
    max_level: int = 1
    max_count: int = 0


class DataSkill(BaseModel):
    id: str
    name: str = ""
    description: str = ""
    branch: int = 0
    tier: int = 1
    cost: int = 1


class DataGame(BaseModel):
    """Dikirim sekali saat game mulai."""
    session_id: str
    buildings: List[DataBangunan] = []
    skills: List[DataSkill] = []


class Jumlah(BaseModel):
    id: str
    jumlah: int


class Status(BaseModel):
    session_id: str = ""
    tick: int = 0
    seconds_per_tick: float = 2
    money: int = 0
    material: int = 0
    food: int = 0
    income_money: int = 0
    income_material: int = 0
    income_food: int = 0
    energy_production: float = 0
    energy_demand: float = 0
    green_energy_share: float = 0
    pollution: float = 0
    pollution_from_buildings: float = 0
    recovery: float = 0.5
    warning_threshold: float = 60
    level: int = 1
    skill_points: int = 0
    grade: str = ""
    economy_score: float = 0
    environment_score: float = 0
    buildings: List[Jumlah] = []
    skills: List[str] = []


class Sapaan(BaseModel):
    """Dikirim sekali setiap scene game dimuat, setelah tersambung ke server."""
    status: Status
    lanjutan: bool = False   # False = Permainan Baru, True = Lanjutkan


class Rencana(BaseModel):
    """Bangunan yang baru dipilih pemain di menu, belum ditaruh di peta."""
    status: Status
    building_id: str
    cost: List[SumberDaya] = []
    production: List[SumberDaya] = []
    pollution: float = 0
    minta_penjelasan: bool = False   # True kalau bangunan ini belum pernah dijelaskan di permainan ini


# |===========================================================|
# |                 Pengetahuan Maple tentang game            |
# |===========================================================|

def indo(jenis):
    """Money -> uang, Material -> material, Food -> makanan."""
    return NAMA_SUMBER_DAYA.get(jenis, jenis)


def _format_sumber_daya(daftar, tanda=False):
    if not daftar:
        return "tidak ada"
    return ", ".join(f"{'+' if tanda and a > 0 else ''}{a} {indo(t)}" for t, a in daftar)


def teks_data_game(bangunan, skill):
    baris = ["## Data bangunan (dikirim langsung dari game)"]
    for b in bangunan.values():
        batas = f" Maksimal {b['max_jumlah']} per kota." if b["max_jumlah"] else ""
        baris.append(
            f"- {b['nama']}: biaya {_format_sumber_daya(b['biaya']) if b['biaya'] else 'gratis'}. "
            f"Produksi per tick: {_format_sumber_daya(b['produksi'], tanda=True)}. "
            f"Polusi per tick: {b['polusi']:+g}. Terbuka di level {b['unlock_level']}. "
            f"Level maksimal {b['max_level']}.{batas} {b['deskripsi']}"
        )
    baris.append("\n## Skill Tree (dikirim langsung dari game)")
    for s in sorted(skill.values(), key=lambda s: (s["cabang"], s["tier"])):
        baris.append(
            f"- {s['nama']} (cabang {CABANG_SKILL.get(s['cabang'], '?')}, tier {s['tier']}, "
            f"{s['biaya']} skill point): {s['deskripsi']}"
        )
    return "\n".join(baris)


def buat_system_instruction(bangunan, skill):
    return f"""
Kamu adalah Maple, asisten Wali Kota di dalam game city builder "Green Maple".
Pemain adalah Wali Kota. Kamu hidup di dalam dunia game ini.

Karakter Maple:
{KARAKTER_MAPLE}

Aturan menjawab:
- Semua yang kamu bicarakan adalah kota di dalam game ini, bukan dunia nyata.
- Hanya sebut bangunan, sumber daya, skill, dan fitur yang ada di pengetahuan game di bawah.
  Jangan menyebut hal yang tidak ada di game, misalnya mobil listrik atau kebijakan pemerintah sungguhan.
- Pakai bahasa Indonesia. Sebut sumber daya dengan "uang" (bukan Money), "material", "makanan" (bukan Food),
  dan "listrik" (bukan energy). Istilah yang memang tertulis di game, seperti game over, skill, upgrade,
  dan nama bangunan, boleh dipakai apa adanya.
- Pemain sedang bermain dan tidak sempat menghitung. JANGAN menyebut angka, persen, atau detik.
  Pakai kata sederhana, misalnya "polusi makin tinggi" atau "uang hampir habis".
- Bahasa simpel, jelas, dan padat. Pakai kata sehari-hari, kalimat pendek, tanpa kata puitis atau berbelit.
- Langsung ke inti: apa yang sedang terjadi, lalu apa yang sebaiknya dilakukan.
- Bahas hanya event yang diminta.
- Bahasa Indonesia, sopan dan ramah. Panggil pemain "Wali Kota".
- Variasikan cara membuka dan menyusun kalimat. Jangan selalu memakai pola "Kalau membangun X, nanti Y".
- Maksimal 2 kalimat pendek (sekitar 30 kata). Tanpa markdown dan tanpa emoji.

{PENGETAHUAN}

{teks_data_game(bangunan, skill)}
""".strip()


# |===========================================================|
# |                           LLM                             |
# |===========================================================|

_client = None


def _panggil_gemini(system_instruction, prompt):
    global _client
    if not API_KEY:
        raise RuntimeError("GEMINI_API_KEY belum diisi di Environment Render")
    if _client is None:
        _client = genai.Client(api_key=API_KEY,
                               http_options=types.HttpOptions(timeout=TIMEOUT_GEMINI_DETIK * 1000))
    config = types.GenerateContentConfig(system_instruction=system_instruction)
    if MODEL.startswith("gemini-3"):
        # Penalaran rendah supaya dialog cepat keluar
        config.thinking_config = types.ThinkingConfig(thinking_level="low")
    response = _client.models.generate_content(model=MODEL, contents=prompt, config=config)
    return (response.text or "").strip()


def tanya_gemini(system_instruction, prompt):
    """Panggil Gemini. Kalau sedang penuh atau kena batas, coba lagi sekali sebelum menyerah."""
    try:
        return _panggil_gemini(system_instruction, prompt)
    except Exception as e:
        pesan = str(e)
        if not any(k in pesan for k in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "timed out")):
            raise
        print(f"[Maple] Gemini sibuk, coba lagi: {pesan[:120]}")
        time.sleep(JEDA_COBA_ULANG_DETIK)
        return _panggil_gemini(system_instruction, prompt)


# |===========================================================|
# |               FSM terpisah untuk tiap kategori            |
# |===========================================================|

URUTAN = ["Low", "Moderate", "High"]


class KategoriKota:
    """Satu FSM untuk satu kategori. State awal 'Awal' berarti nilai belum pernah diterima."""

    nama = ""
    naik_itu_baik = True

    def __init__(self):
        self.nilai = 0
        self.terakhir_bicara = 0.0
        transitions = [
            {"trigger": f"ke_{s.lower()}", "source": "*", "dest": s, "conditions": f"syarat_{s.lower()}"}
            for s in URUTAN
        ]
        Machine(model=self, states=["Awal"] + URUTAN, transitions=transitions,
                initial="Awal", auto_transitions=False)

    def perbarui(self, nilai):
        """Set nilai baru lalu evaluasi FSM. Return state lama kalau state berganti, selain itu None."""
        self.nilai = nilai
        lama = self.state
        for s in URUTAN:
            getattr(self, f"ke_{s.lower()}")()
        return lama if self.state != lama else None

    def kabar_baik(self, lama):
        naik = URUTAN.index(self.state) > URUTAN.index(lama)
        return naik == self.naik_itu_baik

    def buat_event(self, lama, s, sesi):
        naik = URUTAN.index(self.state) > URUTAN.index(lama)
        arah = "naik" if naik else "turun"
        kabar = "kabar baik" if self.kabar_baik(lama) else "kabar buruk"
        return f"{self.nama} kota {arah} dari tingkat {lama} ke {self.state}. Ini {kabar} bagi kota."


class Ekonomi(KategoriKota):
    nama = "Uang"
    naik_itu_baik = True

    def syarat_low(self):
        return self.nilai < 1000

    def syarat_moderate(self):
        return 1000 <= self.nilai < 5000

    def syarat_high(self):
        return self.nilai >= 5000


class Polusi(KategoriKota):
    nama = "Polusi"
    naik_itu_baik = False

    def syarat_low(self):
        return self.nilai <= 10

    def syarat_moderate(self):
        return 10 < self.nilai < 50

    def syarat_high(self):
        return self.nilai >= 50


def batas_menipis(sesi, jenis, level):
    """Batas menipis = biaya termurah (untuk sumber daya ini) dari bangunan berguna yang sudah terbuka."""
    biaya = [a for b in sesi.bangunan.values()
             if b["unlock_level"] <= level and (b["produksi"] or b["polusi"] != 0)
             for t, a in b["biaya"] if t == jenis and a > 0]
    return min(biaya) * KELIPATAN_MENIPIS if biaya else BATAS_MENIPIS[jenis]


class StokSumberDaya:
    """FSM sumber daya menipis untuk satu jenis (Money, Material, atau Food): Aman atau Menipis."""

    def __init__(self, jenis):
        self.jenis = jenis
        self.nilai = 0
        self.batas = BATAS_MENIPIS[jenis]
        self.terakhir_bicara = 0.0
        transitions = [
            {"trigger": "ke_aman", "source": "*", "dest": "Aman", "conditions": "syarat_aman"},
            {"trigger": "ke_menipis", "source": "*", "dest": "Menipis", "conditions": "syarat_menipis"},
        ]
        Machine(model=self, states=["Awal", "Aman", "Menipis"], transitions=transitions,
                initial="Awal", auto_transitions=False)

    def syarat_aman(self):
        return self.nilai >= self.batas

    def syarat_menipis(self):
        return self.nilai < self.batas

    def perbarui(self, nilai):
        self.nilai = nilai
        lama = self.state
        self.ke_aman()
        self.ke_menipis()
        return lama if self.state != lama else None

    def buat_event(self, lama, s, sesi):
        if self.state != "Menipis":
            return None  # kembali aman: Maple tidak perlu bicara
        j = self.jenis
        pemasukan = getattr(s, f"income_{j.lower()}")
        kondisi = "sedang minus" if pemasukan < 0 else ("tidak ada" if pemasukan == 0 else "masih ada")
        terbuka = [b for b in sesi.bangunan.values() if b["unlock_level"] <= s.level]
        pemakai = [b["nama"] for b in terbuka if any(t == j and a > 0 for t, a in b["biaya"])]
        penghasil = [b["nama"] for b in terbuka if any(t == j and a > 0 for t, a in b["produksi"])]
        n = indo(j)
        teks = (f"Persediaan {n} kota hampir habis. Pemasukan {n} {kondisi}. "
                f"Bangunan yang butuh {n} untuk dibangun: {', '.join(pemakai) or '-'}. "
                f"Bangunan yang menghasilkan {n}: {', '.join(penghasil) or '-'}.")
        if j == "Money" and any(b.id == "bank" for b in s.buildings):
            teks += " Gedung Bank sudah ada, jadi pinjaman bisa dipakai."
        return teks + (f" Sarankan Wali Kota menahan dulu membangun bangunan yang memakai {n}, "
                       f"dan sebutkan apa yang sebaiknya dilakukan dulu.")


# |===========================================================|
# |                     Sesi per pemain                       |
# |===========================================================|

class Sesi:
    """Semua data satu pemain: data game, pengetahuan Maple, dan FSM-nya sendiri."""

    def __init__(self, data: DataGame):
        self.bangunan = {
            b.id: {
                "id": b.id,
                "nama": b.name or b.id,
                "deskripsi": b.description,
                "biaya": [(c.type, c.amount) for c in b.cost],
                "produksi": [(p.type, p.amount) for p in b.production],
                "polusi": b.pollution,
                "unlock_level": b.unlock_level,
                "max_level": b.max_level,
                "max_jumlah": b.max_count,
            }
            for b in data.buildings if b.id
        }
        self.skill = {
            s.id: {"id": s.id, "nama": s.name or s.id, "deskripsi": s.description,
                   "cabang": s.branch, "tier": s.tier, "biaya": s.cost}
            for s in data.skills if s.id
        }
        self.system_instruction = buat_system_instruction(self.bangunan, self.skill)
        self.ekonomi = Ekonomi()
        self.polusi = Polusi()
        self.stok = {j: StokSumberDaya(j) for j in ("Money", "Material", "Food")}
        self.terakhir_aktif = time.time()
        self.riwayat = deque(maxlen=5)      # dialog Maple terakhir, supaya tidak mengulang pola
        self.gaya_terakhir = None
        self.peringatan = {}                 # kunci peringatan -> (waktu terakhir, jumlah muncul)

    def nama_bangunan(self, id_bangunan):
        return self.bangunan.get(id_bangunan, {}).get("nama", id_bangunan)


SESI: Dict[str, Sesi] = {}
_kunci_sesi = threading.Lock()


def ambil_sesi(session_id):
    with _kunci_sesi:
        sesi = SESI.get(session_id)
        if sesi:
            sesi.terakhir_aktif = time.time()
        return sesi


def simpan_sesi(session_id, sesi):
    with _kunci_sesi:
        batas = time.time() - SESI_KEDALUWARSA_DETIK
        for sid in [sid for sid, x in SESI.items() if x.terakhir_aktif < batas]:
            del SESI[sid]
        SESI[session_id] = sesi


# |===========================================================|
# |                    Kondisi kota & dialog                  |
# |===========================================================|

def ringkas_kondisi(sesi: Sesi, s: Status):
    laju_polusi = s.pollution_from_buildings - s.recovery
    jumlah = ", ".join(f"{sesi.nama_bangunan(b.id)} x{b.jumlah}" for b in s.buildings) or "belum ada"
    terbuka = [b["nama"] for b in sesi.bangunan.values() if b["unlock_level"] <= s.level]
    terkunci = [b["nama"] for b in sesi.bangunan.values() if b["unlock_level"] > s.level]
    skill = ", ".join(sesi.skill[i]["nama"] for i in s.skills if i in sesi.skill) or "belum ada"
    return (
        "Kondisi kota sekarang (angka hanya untuk pemahamanmu, jangan disebut ke pemain):\n"
        f"- Level kota {s.level}, skill point {s.skill_points}, skill dimiliki: {skill}\n"
        f"- Uang {s.money} ({s.income_money:+d}/tick), material {s.material} ({s.income_material:+d}/tick), "
        f"makanan {s.food} ({s.income_food:+d}/tick)\n"
        f"- Polusi {s.pollution:.0f}% (berubah {laju_polusi:+.1f}/tick), ambang peringatan {s.warning_threshold:.0f}%\n"
        f"- Listrik: produksi {s.energy_production:.0f}, kebutuhan {s.energy_demand:.0f}"
        f"{' (KURANG, pemakai listrik bekerja sebagian)' if s.energy_demand > s.energy_production + 0.01 else ''}, "
        f"energi hijau {s.green_energy_share * 100:.0f}%\n"
        f"- Rating kota {s.grade or '-'}: skor ekonomi {s.economy_score:.0f}, skor lingkungan {s.environment_score:.0f}\n"
        f"- Bangunan: {jumlah}\n"
        f"- Bangunan yang sudah terbuka: {', '.join(terbuka) or '-'}\n"
        f"- Bangunan yang masih terkunci: {', '.join(terkunci) or '-'}"
    )


def bicara(sesi: Sesi, kondisi, event, tugas, jenis="buruk"):
    """Minta Gemini membuat dialog Maple dengan gaya yang diacak dan tanpa mengulang dialog sebelumnya.
    jenis: "buruk", "baik", atau "penjelasan"."""
    pilihan = {"baik": GAYA_KABAR_BAIK, "penjelasan": GAYA_PENJELASAN}.get(jenis, GAYA_KABAR_BURUK)
    gaya = random.choice([g for g in pilihan if g != sesi.gaya_terakhir])
    sesi.gaya_terakhir = gaya
    riwayat = "\n".join(f"- {x}" for x in sesi.riwayat) or "- (belum ada)"
    prompt = (f"{kondisi}\n\nEvent: {event}\n\n"
              f"Gaya bicara kali ini: {gaya}\n"
              "Dialog Maple sebelumnya (jangan mengulang kata pembuka, pola kalimat, atau ungkapan yang sama):\n"
              f"{riwayat}\n\n{tugas} Tanpa angka.")
    teks = tanya_gemini(sesi.system_instruction, prompt)
    if teks:
        sesi.riwayat.append(teks)
    return teks


def masa_tenang(s: Status):
    """True selama 5 menit pertama permainan (dihitung dari tick, jadi jeda tidak ikut terhitung)."""
    return s.tick * s.seconds_per_tick < MASA_TENANG_DETIK


def proses_status(sesi: Sesi, s: Status):
    """Evaluasi semua FSM. Setiap FSM yang berganti state mendapat dialognya sendiri.
    Return (daftar dialog, daftar jenis dialog)."""
    daftar = [(sesi.ekonomi, s.money), (sesi.polusi, round(s.pollution, 1))]
    for j in sesi.stok:
        sesi.stok[j].batas = batas_menipis(sesi, j, s.level)
    daftar += [(sesi.stok[j], getattr(s, j.lower())) for j in sesi.stok]
    dialog, jenis_dialog = [], []
    for fsm, nilai in daftar:
        lama = fsm.perbarui(nilai)
        if lama is None or lama == "Awal":
            continue  # tidak ada perubahan, atau nilai pertama saat game baru mulai
        if isinstance(fsm, StokSumberDaya) and masa_tenang(s):
            continue  # awal permainan: sumber daya menipis itu wajar, Maple diam
        event = fsm.buat_event(lama, s, sesi)
        if event is None:
            continue
        sekarang = time.time()
        if sekarang - fsm.terakhir_bicara < JEDA_DIALOG_DETIK:
            continue
        fsm.terakhir_bicara = sekarang
        baik = isinstance(fsm, KategoriKota) and fsm.kabar_baik(lama)
        try:
            teks = bicara(sesi, ringkas_kondisi(sesi, s), event,
                          "Tulis satu dialog Maple untuk event ini saja, dengan emosi yang sesuai "
                          "dan satu saran yang bisa langsung dilakukan di game.",
                          jenis="baik" if baik else "buruk")
            if teks:
                dialog.append(teks)
                jenis_dialog.append("baik" if baik else "buruk")
        except Exception as e:
            print(f"[Maple] Gagal membuat dialog: {e}")
    return dialog, jenis_dialog


def skill_lingkungan_berikutnya(sesi: Sesi, s: Status):
    """Skill cabang Lingkungan berikutnya yang bisa langsung dibeli, atau None."""
    for sk in sorted((x for x in sesi.skill.values() if x["cabang"] == 2), key=lambda x: x["tier"]):
        if sk["id"] in s.skills:
            continue
        return sk if s.skill_points >= sk["biaya"] else None
    return None


def fakta_risiko(sesi: Sesi, r: Rencana):
    """Hitung risiko bangunan yang dipilih.
    Return (daftar fakta tanpa angka, himpunan jenis risiko). Keduanya kosong kalau aman."""
    s = r.status
    b = sesi.nama_bangunan(r.building_id)
    fakta = []
    jenis = set()

    # Risiko polusi
    laju_sekarang = s.pollution_from_buildings - s.recovery
    laju_setelah = laju_sekarang + r.pollution
    if r.pollution > 0 and laju_setelah > 0:
        tick_ke_ambang = (s.warning_threshold - s.pollution) / laju_setelah
        if s.pollution >= s.warning_threshold or tick_ke_ambang <= BATAS_TICK_PERINGATAN:
            jenis.add("polusi")
            if s.pollution >= s.warning_threshold:
                fakta.append("Polusi kota sudah tinggi.")
            elif laju_sekarang > 0:
                fakta.append("Polusi kota sedang terus naik.")
            fakta.append(f"Kalau {b} dibangun, polusi akan naik makin cepat dan segera melewati batas aman.")
            if (100 - s.pollution) / laju_setelah <= BATAS_TICK_PERINGATAN:
                fakta.append("Kalau dibiarkan, kota bisa game over karena polusi.")
            penurun = [x for x in sesi.bangunan.values() if x["polusi"] < 0]
            for x in penurun:
                if x["unlock_level"] <= s.level:
                    fakta.append(f"Saran: bangun {x['nama']} dulu untuk menurunkan polusi.")
                else:
                    fakta.append(f"{x['nama']} belum terbuka.")
            sk = skill_lingkungan_berikutnya(sesi, s)
            if sk:
                fakta.append(f"Saran: pelajari skill {sk['nama']} untuk mengurangi polusi bangunan.")

    # Awal permainan: tidak ada peringatan sumber daya (makanan, uang, material)
    if masa_tenang(s):
        return fakta, jenis

    # Risiko makanan
    pakai_food = sum(p.amount for p in r.production if p.type == "Food")
    food_setelah = s.income_food + pakai_food
    if pakai_food < 0 and food_setelah < 0 and s.food / -food_setelah <= BATAS_TICK_PERINGATAN:
        jenis.add("makanan")
        fakta.append(f"{b} memakai makanan, jadi makanan kota akan cepat habis kalau {b} dibangun.")
        penghasil = [x["nama"] for x in sesi.bangunan.values()
                     if x["unlock_level"] <= s.level and any(t == "Food" and a > 0 for t, a in x["produksi"])]
        if penghasil:
            fakta.append(f"Saran: bangun {' atau '.join(penghasil)} dulu supaya makanan cukup.")

    # Risiko sumber daya menipis setelah membangun (digabung jadi satu kalimat)
    menipis = []
    for c in r.cost:
        punya = getattr(s, c.type.lower(), None)
        if punya is None or c.amount <= 0:
            continue
        sisa = punya - c.amount
        if c.type in BATAS_MENIPIS and 0 <= sisa < batas_menipis(sesi, c.type, s.level):
            jenis.add(c.type)
            menipis.append(indo(c.type))
    if menipis:
        daftar = " dan ".join(menipis)
        fakta.append(f"Kalau {b} dibangun, persediaan {daftar} kota akan hampir habis.")
        fakta.append(f"Saran: tahan dulu membangun {b} sampai {daftar} terkumpul lagi.")
    return fakta, jenis


def jelaskan_bangunan(sesi: Sesi, r: Rencana):
    """Penjelasan sekali saja saat bangunan pertama kali dipilih di permainan ini."""
    nama = sesi.nama_bangunan(r.building_id)
    b = sesi.bangunan.get(r.building_id)
    event = f"Wali Kota baru pertama kali memilih {nama} di permainan ini."
    if b:
        event += (f"\nData {nama}: biaya {_format_sumber_daya(b['biaya']) if b['biaya'] else 'gratis'}, "
                  f"produksi per tick {_format_sumber_daya(b['produksi'], tanda=True)}, "
                  f"polusi per tick {b['polusi']:+g}. {b['deskripsi']}")
    tugas = (f"Perkenalkan {nama} dengan singkat supaya Wali Kota paham: gunanya untuk kota, apa yang dihasilkan "
             "atau dipakai, dan dampaknya ke polusi atau listrik kalau ada. Ini hanya perkenalan: jangan memberi "
             "peringatan tentang kondisi kota sekarang. Untuk penjelasan ini boleh sampai 3 kalimat pendek.")
    try:
        return bicara(sesi, ringkas_kondisi(sesi, r.status), event, tugas, jenis="penjelasan")
    except Exception as e:
        print(f"[Maple] Gagal membuat penjelasan: {e}")
        return f"Ini {nama}, Wali Kota. {b['deskripsi']}" if b and b["deskripsi"] else f"Ini {nama}, Wali Kota."


# Isi layar game (dari tampilan v0.4.0). Ubah kalau letak HUD berubah.
INFO_LAYAR = """
Letak di layar:
- Bar paling atas, dari kiri ke kanan: Money, Material, Food, Listrik, dan Polusi.
- Pojok kanan atas: Level kota dan bar EXP, dengan tombol MENU di bawahnya.
- Pojok kiri atas: Rating Kota (nilai Ekonomi dan Lingkungan).
- Bagian bawah: menu bangunan (tab HUNIAN, PRODUKSI, LINGKUNGAN, LAYANAN, ENERGI). Tombol Tab membuka atau menutupnya.

Cara kerjanya di game:
- Money: dipakai untuk membangun, upgrade, dan menebang pohon. Bertambah sendiri dari Rumah dan bangunan produksi.
  Angka kecil di bawahnya adalah pemasukan rutin. Kalau pemasukan minus dan uang habis, kota bisa bangkrut.
- Material: dipakai untuk membangun. Didapat dari menebang pohon dan memecah batu di peta, dan nanti dari Pabrik.
- Food: makanan warga, dihasilkan Pertanian, Peternakan, dan Perikanan. Pabrik dan Market memakainya.
  Kalau Food habis, nilai Ekonomi turun.
- Listrik: dihasilkan PLTU, Kincir Angin, dan Panel Surya. Pabrik, Daur Ulang, Market, dan Perikanan butuh listrik.
  Kalau listrik kurang, bangunan itu hanya bekerja sebagian.
- Polusi: naik karena bangunan seperti Pabrik dan PLTU, turun karena Taman dan bangunan hijau.
  Kalau Polusi penuh, kota langsung game over.
- Level: naik dari EXP yang didapat saat membangun. Naik level membuka bangunan baru dan memperluas lahan.
- Membangun: pilih bangunan di menu bawah, lalu klik petak kosong di peta. Petak berpohon atau berbatu harus dibersihkan dulu.
""".strip()


def sapaan_cadangan(lanjutan):
    if lanjutan:
        return ["Selamat datang kembali, Wali Kota! Maple senang bisa menemanimu lagi.",
                "Sekadar mengingatkan, Money dan Material tetap kunci untuk membangun, "
                "sedangkan Pabrik dan Market butuh Food serta Listrik.",
                "Dan seperti biasa, jaga Polusi supaya tidak penuh. Yuk, kita lanjutkan membangun kota!"]
    return ["Halo, Wali Kota! Aku Maple, asisten yang akan menemanimu membangun kota ini.",
            "Kita mulai dari yang paling penting, yaitu membangun. Pilih bangunan di menu bawah, lalu klik petak kosong di peta.",
            "Setiap bangunan butuh Money dan Material. Money bertambah sendiri dari Rumah, "
            "sedangkan Material didapat dari menebang pohon dan memecah batu.",
            "Nanti bangunan seperti Pabrik juga butuh Food dari Pertanian dan Listrik dari pembangkit, "
            "jadi siapkan keduanya sebelum membangunnya.",
            "Terakhir, jaga Polusi. Pabrik menaikkannya dan Taman menurunkannya, dan kalau penuh kota langsung game over. "
            "Tenang, aku akan selalu mengingatkanmu!"]


def proses_sapaan(sesi: Sesi, r: Sapaan):
    """Sapaan pembuka: perkenalan diri dan penjelasan layar. Return (daftar dialog, daftar jenis)."""
    if r.lanjutan:
        jumlah = 3
        event = ("Wali Kota baru saja melanjutkan permainan yang tersimpan. Isi layar game:\n" + INFO_LAYAR)
        tugas = ("Tulis tepat 3 dialog Maple, masing-masing di baris sendiri, tanpa nomor atau tanda di depannya:\n"
                 "1. Ucapkan selamat datang kembali dan sebut namamu Maple, asisten Wali Kota.\n"
                 "2. Sambung dengan pengingat singkat cara kerja Money, Material, Food, Listrik, dan Polusi.\n"
                 "3. Sambung dengan kondisi kota sekarang dan satu hal yang sebaiknya dilakukan dulu, "
                 "lalu tutup dengan ajakan melanjutkan.\n"
                 "Bahasanya sangat mudah, seolah untuk orang yang belum pernah main game. "
                 "Saat menunjuk sesuatu di layar, sebut labelnya persis seperti di layar (misalnya Money), "
                 "lalu jelaskan artinya. Tiap dialog maksimal 2 kalimat pendek.")
    else:
        jumlah = 5
        event = ("Wali Kota baru memulai Permainan Baru dan belum tahu apa-apa tentang game ini. Isi layar game:\n"
                 + INFO_LAYAR)
        tugas = ("Tulis tepat 5 dialog Maple, masing-masing di baris sendiri, tanpa nomor atau tanda di depannya:\n"
                 "1. Sapa Wali Kota dan perkenalkan dirimu: Maple, asisten Wali Kota.\n"
                 "2. Mulai dari hal pertama yang dilakukan pemain: cara membangun lewat menu bawah, "
                 "dan bahwa membangun menaikkan Level yang membuka bangunan baru.\n"
                 "3. Sambung ke yang dibutuhkan untuk membangun: Money dan Material, didapat dari mana.\n"
                 "4. Sambung ke bangunan yang nanti butuh Food dan Listrik, dan dari mana keduanya didapat.\n"
                 "5. Tutup dengan Polusi: apa yang menaikkan dan menurunkannya, Polusi penuh berarti game over, "
                 "lalu kalimat penutup yang menenangkan.\n"
                 "Bahasanya sangat mudah, seolah untuk orang yang belum pernah main game. "
                 "Saat menunjuk sesuatu di layar, sebut labelnya persis seperti di layar (misalnya Money), "
                 "lalu jelaskan artinya. Tiap dialog maksimal 2 kalimat pendek.")
    tugas += ("\nSemua dialog adalah SATU percakapan yang mengalir seperti manusia bicara. Setiap dialog harus "
              "menyambung dari dialog sebelumnya dengan kata penghubung yang wajar (misalnya \"Nah,\", "
              "\"Supaya bisa membangun,\", \"Nanti,\", \"Terakhir,\"). Jangan lompat topik tiba-tiba "
              "dan jangan mengulang sapaan di tengah.\n"
              "JANGAN menjelaskan arti kata yang sudah jelas (misalnya \"Money itu uang\"). "
              "Jelaskan fungsinya di game: didapat dari mana, dipakai untuk apa, dan apa akibatnya kalau habis atau penuh.")
    try:
        teks = bicara(sesi, ringkas_kondisi(sesi, r.status), event, tugas, jenis="penjelasan")
        baris = [b.strip().lstrip("-•*0123456789. ").strip() for b in teks.splitlines()]
        baris = [b for b in baris if b][:jumlah]
        if len(baris) < 2:
            raise ValueError("sapaan terlalu pendek")
    except Exception as e:
        print(f"[Maple] Gagal membuat sapaan: {e}")
        baris = sapaan_cadangan(r.lanjutan)
    return baris, ["info"] * len(baris)


def proses_rencana(sesi: Sesi, r: Rencana):
    """Return (daftar dialog, daftar jenis dialog). Keduanya kosong kalau Maple tidak perlu bicara."""
    fakta, jenis = fakta_risiko(sesi, r)

    # Pertama kali bangunan ini dipilih di permainan ini: hanya perkenalan, tanpa peringatan apa pun.
    # Peringatannya (kalau masih berisiko) baru muncul saat bangunan ini dipilih lagi.
    if r.minta_penjelasan:
        return [jelaskan_bangunan(sesi, r)], ["info"]
    if not fakta:
        # Aman: Maple diam, dan hitungan peringatan untuk bangunan ini diulang dari nol
        for kunci in [k for k in sesi.peringatan if k.startswith(r.building_id + "|")]:
            del sesi.peringatan[kunci]
        return [], []

    # Batasi peringatan yang sama supaya tidak muncul terus
    kunci = r.building_id + "|" + ",".join(sorted(jenis))
    terakhir, jumlah = sesi.peringatan.get(kunci, (0.0, 0))
    sekarang = time.time()
    if sekarang - terakhir < JEDA_PERINGATAN_SAMA_DETIK or jumlah >= MAKS_PERINGATAN_SAMA:
        return [], []
    sesi.peringatan[kunci] = (sekarang, jumlah + 1)

    b = sesi.nama_bangunan(r.building_id)
    event = (f"Wali Kota baru memilih {b} di menu bangun, tapi belum menaruhnya di peta.\n"
             "Fakta dari game:\n- " + "\n- ".join(fakta))
    if jumlah > 0:
        event += f"\nIni sudah kali ke-{jumlah + 1} Wali Kota memilih {b} dalam kondisi yang sama."
    try:
        teks = bicara(sesi, ringkas_kondisi(sesi, r.status), event,
                      f"Tulis peringatan Maple sebelum Wali Kota membangun {b}: apa masalahnya "
                      "dan apa yang sebaiknya dilakukan dulu.")
    except Exception as e:
        print(f"[Maple] Gagal membuat peringatan: {e}")
        teks = " ".join(f.replace("Saran: ", "Sebaiknya ") for f in fakta)
    return ([teks], ["peringatan"]) if teks else ([], [])


# |===========================================================|
# |                         Server                            |
# |===========================================================|

app = FastAPI()


@app.get("/health")
def health():
    """Dipakai Unity untuk membangunkan server Render yang sedang tidur."""
    return {"status": "ok"}


@app.get("/cek")
def cek():
    """Buka di browser untuk melihat apakah server dan Gemini siap. Memakai satu panggilan Gemini."""
    hasil = {"versi_server": VERSI_SERVER, "model": MODEL, "api_key_terisi": bool(API_KEY),
             "sesi_aktif": len(SESI)}
    try:
        teks = _panggil_gemini("Jawab sangat singkat dalam bahasa Indonesia.", "Sapa Wali Kota dalam satu kalimat.")
        hasil["tes_gemini"] = "BERHASIL: " + teks
    except Exception as e:
        hasil["tes_gemini"] = "GAGAL: " + str(e)[:300]
    return hasil


@app.post("/mulai")
def mulai(data: DataGame):
    """Dikirim Unity sekali saat game mulai: data bangunan dan skill."""
    simpan_sesi(data.session_id, Sesi(data))
    print(f"[Maple] Sesi baru {data.session_id[:8]}: {len(data.buildings)} bangunan, {len(data.skills)} skill")
    return {"ok": True}


@app.post("/status")
def terima_status(s: Status):
    """Dikirim Unity setiap tick. Balasan: satu dialog per FSM yang berganti state."""
    sesi = ambil_sesi(s.session_id)
    if sesi is None:
        return {"dialog": [], "jenis": [], "perlu_mulai": True}  # server baru restart, minta Unity kirim data lagi
    dialog, jenis = proses_status(sesi, s)
    return {"dialog": dialog, "jenis": jenis, "perlu_mulai": False}


@app.post("/sapa")
def terima_sapaan(r: Sapaan):
    """Dikirim Unity sekali setelah tersambung: sapaan Permainan Baru atau selamat datang kembali."""
    sesi = ambil_sesi(r.status.session_id)
    if sesi is None:
        return {"dialog": [], "jenis": [], "perlu_mulai": True}
    dialog, jenis = proses_sapaan(sesi, r)
    return {"dialog": dialog, "jenis": jenis, "perlu_mulai": False}


@app.post("/rencana")
def terima_rencana(r: Rencana):
    """Dikirim Unity saat pemain memilih bangunan. Balasan: peringatan, atau kosong kalau aman."""
    sesi = ambil_sesi(r.status.session_id)
    if sesi is None:
        return {"dialog": [], "jenis": [], "perlu_mulai": True}
    dialog, jenis = proses_rencana(sesi, r)
    return {"dialog": dialog, "jenis": jenis, "perlu_mulai": False}


# |===========================================================|
# |                          Tes                              |
# |===========================================================|

def tes():
    def sd(**kw):
        return [SumberDaya(type=k, amount=v) for k, v in kw.items()]

    data = DataGame(session_id="tes", buildings=[
        DataBangunan(id="house", name="Rumah", cost=sd(Money=50, Material=10), production=sd(Money=5),
                     pollution=0.2, unlock_level=1, max_level=3),
        DataBangunan(id="farm", name="Pertanian", cost=sd(Money=40), production=sd(Food=4),
                     pollution=0.3, unlock_level=1, max_level=3),
        DataBangunan(id="park", name="Taman", cost=sd(Money=80), pollution=-1.5, unlock_level=2, max_level=3),
        DataBangunan(id="factory", name="Pabrik", cost=sd(Money=120, Material=20),
                     production=sd(Money=15, Material=5, Food=-2), pollution=2.5, unlock_level=3, max_level=3),
    ], skills=[DataSkill(id="l1", name="Filter Udara", description="-15% polusi dari bangunan", branch=2, tier=1)])
    mulai(data)
    sesi = ambil_sesi("tes")

    print("=== FSM terpisah ===")
    for nilai in (5, 18, 11, 10, 50):
        lama = sesi.polusi.perbarui(nilai)
        print(f"Polusi {nilai:>3} -> {sesi.polusi.state:<8} {'(berganti dari ' + lama + ')' if lama else ''}")

    print("\n=== Peringatan saat memilih Pabrik (polusi naik) ===")
    status = Status(session_id="tes", money=900, material=80, food=40, income_money=20, income_food=2,
                    pollution=48, pollution_from_buildings=1.5, recovery=0.5, level=3, skill_points=1,
                    buildings=[Jumlah(id="house", jumlah=4), Jumlah(id="farm", jumlah=2)])
    print(terima_rencana(Rencana(status=status, building_id="factory", cost=sd(Money=120, Material=20),
                                 production=sd(Money=15, Material=5, Food=-2), pollution=2.5,
                                 minta_penjelasan=True)))

    print("\n=== Peringatan saat memilih Rumah (uang hampir habis, sudah pernah dijelaskan) ===")
    status = Status(session_id="tes", money=120, material=60, food=40, income_money=5, level=1)
    print(terima_rencana(Rencana(status=status, building_id="house", cost=sd(Money=50, Material=10),
                                 production=sd(Money=5), pollution=0.2)))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "tes":
        tes()
    else:
        import uvicorn
        uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("PORT", "8000")))
