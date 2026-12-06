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

Menjalankan di Render (Start Command):
    uvicorn maple_server:app --host 0.0.0.0 --port $PORT
Menjalankan di laptop:
    python maple_server.py          -> server di http://127.0.0.1:8000
    python maple_server.py tes      -> tes FSM dan dialog tanpa Unity
"""

import math
import os
import sys
import threading
import time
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

MODEL = os.getenv("MAPLE_MODEL", "gemini-3.5-flash-lite")
API_KEY = os.getenv("GEMINI_API_KEY")

# Batas waktu menunggu Gemini (detik). Harus lebih kecil dari timeout di MapleClient.cs.
TIMEOUT_GEMINI_DETIK = 25

# Jeda minimal antar dialog untuk FSM yang sama (detik).
JEDA_DIALOG_DETIK = 20

# Peringatan polusi muncul kalau polusi akan melewati ambang peringatan dalam sekian tick.
BATAS_TICK_PERINGATAN = 30

# Sumber daya dianggap menipis kalau jumlahnya di bawah angka ini.
BATAS_MENIPIS = {"Money": 100, "Material": 20, "Food": 20}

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


class Rencana(BaseModel):
    """Bangunan yang baru dipilih pemain di menu, belum ditaruh di peta."""
    status: Status
    building_id: str
    cost: List[SumberDaya] = []
    production: List[SumberDaya] = []
    pollution: float = 0


# |===========================================================|
# |                 Pengetahuan Maple tentang game            |
# |===========================================================|

def _format_sumber_daya(daftar, tanda=False):
    if not daftar:
        return "tidak ada"
    return ", ".join(f"{'+' if tanda and a > 0 else ''}{a} {t}" for t, a in daftar)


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

Aturan menjawab:
- Semua yang kamu bicarakan adalah kota di dalam game ini, bukan dunia nyata.
- Hanya sebut bangunan, sumber daya, skill, dan fitur yang ada di pengetahuan game di bawah.
  Jangan menyebut hal yang tidak ada di game, misalnya PLTU, mobil listrik, atau kebijakan pemerintah sungguhan.
- Pemain sedang bermain dan tidak sempat menghitung. JANGAN menyebut angka, persen, atau detik.
  Pakai kata sederhana, misalnya "polusi makin tinggi" atau "uang hampir habis".
- Langsung ke inti: apa yang sedang terjadi, lalu apa yang sebaiknya dilakukan.
- Bahas hanya event yang diminta.
- Bahasa Indonesia, sopan dan ramah. Panggil pemain "Wali Kota".
- Maksimal 2 kalimat pendek (sekitar 30 kata). Tanpa markdown dan tanpa emoji.

{PENGETAHUAN}

{teks_data_game(bangunan, skill)}
""".strip()


# |===========================================================|
# |                           LLM                             |
# |===========================================================|

_client = None


def tanya_gemini(system_instruction, prompt):
    global _client
    if _client is None:
        _client = genai.Client(api_key=API_KEY,
                               http_options=types.HttpOptions(timeout=TIMEOUT_GEMINI_DETIK * 1000))
    config = types.GenerateContentConfig(system_instruction=system_instruction)
    if MODEL.startswith("gemini-3"):
        # Penalaran rendah supaya dialog cepat keluar
        config.thinking_config = types.ThinkingConfig(thinking_level="low")
    response = _client.models.generate_content(model=MODEL, contents=prompt, config=config)
    return (response.text or "").strip()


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

    def buat_event(self, lama, s, sesi):
        naik = URUTAN.index(self.state) > URUTAN.index(lama)
        arah = "naik" if naik else "turun"
        kabar = "kabar baik" if naik == self.naik_itu_baik else "kabar buruk"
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


class StokSumberDaya:
    """FSM sumber daya menipis untuk satu jenis (Money, Material, atau Food): Aman atau Menipis."""

    def __init__(self, jenis):
        self.jenis = jenis
        self.nilai = 0
        self.terakhir_bicara = 0.0
        transitions = [
            {"trigger": "ke_aman", "source": "*", "dest": "Aman", "conditions": "syarat_aman"},
            {"trigger": "ke_menipis", "source": "*", "dest": "Menipis", "conditions": "syarat_menipis"},
        ]
        Machine(model=self, states=["Awal", "Aman", "Menipis"], transitions=transitions,
                initial="Awal", auto_transitions=False)

    def syarat_aman(self):
        return self.nilai >= BATAS_MENIPIS[self.jenis]

    def syarat_menipis(self):
        return self.nilai < BATAS_MENIPIS[self.jenis]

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
        teks = (f"{j} kota hampir habis. Pemasukan {j} {kondisi}. "
                f"Bangunan yang butuh {j} untuk dibangun: {', '.join(pemakai) or '-'}. "
                f"Bangunan yang menghasilkan {j}: {', '.join(penghasil) or '-'}.")
        if j == "Money" and any(b.id == "bank" for b in s.buildings):
            teks += " Gedung Bank sudah ada, jadi pinjaman bisa dipakai."
        return teks + (f" Sarankan Wali Kota menahan dulu membangun bangunan yang memakai {j}, "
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
        f"- Money {s.money} ({s.income_money:+d}/tick), Material {s.material} ({s.income_material:+d}/tick), "
        f"Food {s.food} ({s.income_food:+d}/tick)\n"
        f"- Polusi {s.pollution:.0f}% (berubah {laju_polusi:+.1f}/tick), ambang peringatan {s.warning_threshold:.0f}%\n"
        f"- Rating kota {s.grade or '-'}: skor ekonomi {s.economy_score:.0f}, skor lingkungan {s.environment_score:.0f}\n"
        f"- Bangunan: {jumlah}\n"
        f"- Bangunan yang sudah terbuka: {', '.join(terbuka) or '-'}\n"
        f"- Bangunan yang masih terkunci: {', '.join(terkunci) or '-'}"
    )


def proses_status(sesi: Sesi, s: Status):
    """Evaluasi semua FSM. Setiap FSM yang berganti state mendapat dialognya sendiri."""
    daftar = [(sesi.ekonomi, s.money), (sesi.polusi, round(s.pollution, 1))]
    daftar += [(sesi.stok[j], getattr(s, j.lower())) for j in sesi.stok]
    dialog = []
    for fsm, nilai in daftar:
        lama = fsm.perbarui(nilai)
        if lama is None or lama == "Awal":
            continue  # tidak ada perubahan, atau nilai pertama saat game baru mulai
        event = fsm.buat_event(lama, s, sesi)
        if event is None:
            continue
        sekarang = time.time()
        if sekarang - fsm.terakhir_bicara < JEDA_DIALOG_DETIK:
            continue
        fsm.terakhir_bicara = sekarang
        prompt = (f"{ringkas_kondisi(sesi, s)}\n\nEvent: {event}\n\n"
                  "Tulis satu dialog Maple untuk event ini saja, dengan emosi yang sesuai "
                  "dan satu saran yang bisa langsung dilakukan di game. Tanpa angka.")
        try:
            dialog.append(tanya_gemini(sesi.system_instruction, prompt))
        except Exception as e:
            print(f"[Maple] Gagal membuat dialog: {e}")
    return dialog


def skill_lingkungan_berikutnya(sesi: Sesi, s: Status):
    """Skill cabang Lingkungan berikutnya yang bisa langsung dibeli, atau None."""
    for sk in sorted((x for x in sesi.skill.values() if x["cabang"] == 2), key=lambda x: x["tier"]):
        if sk["id"] in s.skills:
            continue
        return sk if s.skill_points >= sk["biaya"] else None
    return None


def fakta_risiko(sesi: Sesi, r: Rencana):
    """Hitung risiko bangunan yang dipilih. Return daftar fakta tanpa angka, kosong kalau aman."""
    s = r.status
    b = sesi.nama_bangunan(r.building_id)
    fakta = []

    # Risiko polusi
    laju_sekarang = s.pollution_from_buildings - s.recovery
    laju_setelah = laju_sekarang + r.pollution
    if r.pollution > 0 and laju_setelah > 0:
        tick_ke_ambang = (s.warning_threshold - s.pollution) / laju_setelah
        if s.pollution >= s.warning_threshold or tick_ke_ambang <= BATAS_TICK_PERINGATAN:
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

    # Risiko makanan
    pakai_food = sum(p.amount for p in r.production if p.type == "Food")
    food_setelah = s.income_food + pakai_food
    if pakai_food < 0 and food_setelah < 0 and s.food / -food_setelah <= BATAS_TICK_PERINGATAN:
        fakta.append(f"{b} memakai makanan, jadi Food kota akan cepat habis kalau {b} dibangun.")
        penghasil = [x["nama"] for x in sesi.bangunan.values()
                     if x["unlock_level"] <= s.level and any(t == "Food" and a > 0 for t, a in x["produksi"])]
        if penghasil:
            fakta.append(f"Saran: bangun {' atau '.join(penghasil)} dulu supaya makanan cukup.")

    # Risiko sumber daya menipis setelah membangun
    for c in r.cost:
        punya = getattr(s, c.type.lower(), None)
        if punya is None or c.amount <= 0:
            continue
        sisa = punya - c.amount
        if 0 <= sisa < BATAS_MENIPIS.get(c.type, 0):
            fakta.append(f"Kalau {b} dibangun, {c.type} kota akan hampir habis.")
            fakta.append(f"Saran: tahan dulu membangun {b}, tunggu {c.type} terkumpul.")
    return fakta


def proses_rencana(sesi: Sesi, r: Rencana):
    fakta = fakta_risiko(sesi, r)
    if not fakta:
        return []  # aman, Maple tidak perlu bicara
    b = sesi.nama_bangunan(r.building_id)
    prompt = (f"{ringkas_kondisi(sesi, r.status)}\n\n"
              f"Event: Wali Kota baru memilih {b} di menu bangun, tapi belum menaruhnya di peta.\n"
              "Fakta dari game:\n- " + "\n- ".join(fakta) + "\n\n"
              f"Tulis peringatan Maple sebelum Wali Kota membangun {b}: apa masalahnya "
              "dan apa yang sebaiknya dilakukan dulu. Tanpa angka.")
    try:
        return [tanya_gemini(sesi.system_instruction, prompt)]
    except Exception as e:
        print(f"[Maple] Gagal membuat peringatan: {e}")
        return [" ".join(f.replace("Saran: ", "Sebaiknya ") for f in fakta)]


# |===========================================================|
# |                         Server                            |
# |===========================================================|

app = FastAPI()


@app.get("/health")
def health():
    """Dipakai Unity untuk membangunkan server Render yang sedang tidur."""
    return {"status": "ok"}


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
        return {"dialog": [], "perlu_mulai": True}  # server baru restart, minta Unity kirim data lagi
    return {"dialog": proses_status(sesi, s), "perlu_mulai": False}


@app.post("/rencana")
def terima_rencana(r: Rencana):
    """Dikirim Unity saat pemain memilih bangunan. Balasan: peringatan, atau kosong kalau aman."""
    sesi = ambil_sesi(r.status.session_id)
    if sesi is None:
        return {"dialog": [], "perlu_mulai": True}
    return {"dialog": proses_rencana(sesi, r), "perlu_mulai": False}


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
                                 production=sd(Money=15, Material=5, Food=-2), pollution=2.5)))

    print("\n=== Peringatan saat memilih Rumah (uang hampir habis) ===")
    status = Status(session_id="tes", money=120, material=60, food=40, income_money=5, level=1)
    print(terima_rencana(Rencana(status=status, building_id="house", cost=sd(Money=50, Material=10),
                                 production=sd(Money=5), pollution=0.2)))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "tes":
        tes()
    else:
        import uvicorn
        uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("PORT", "8000")))