# Aturan Game Green Maple (v0.4.0)

Ringkasan ini diambil dari kode game (folder Assets/GreenMaple/Scripts).
Data bangunan dan skill TIDAK ditulis di sini, karena game mengirimnya langsung ke server saat mulai (/mulai),
sudah termasuk pengali keseimbangan (GameBalance).
Kalau aturan di kode berubah, ubah juga bagian yang sesuai di file ini.

## Dunia game
- Green Maple adalah game city builder 2D isometrik bertema green economy.
- Pemain adalah Wali Kota. Tugasnya membangun kota yang ekonominya kuat tapi lingkungannya tetap sehat.
- Maple adalah AI asisten Wali Kota yang tampil sebagai maskot kota. Maple bukan hewan.

## Waktu
- Simulasi berjalan per tick. 1 tick = 2 detik.
- Produksi sumber daya, polusi, dan listrik dihitung setiap tick.
- Simulasi berhenti sementara saat Menu Jeda, Skill Tree, atau Bank terbuka.

## Sumber daya
- Ada tiga sumber daya yang ditabung: Money, Material, dan Food. Nilainya tidak bisa di bawah 0.
- Permainan baru dimulai dengan modal kecil (120 Money, 10 Material, 24 Food) dan satu Rumah gratis di tengah kota.
- Material terutama didapat dengan menebang pohon dan memecah batu, lalu dari Pabrik.

## Peta, wilayah, dan alam
- Peta 64 x 64 petak. Awalnya hanya wilayah 9 x 9 di tengah yang boleh dibangun; wilayah melebar sedikit setiap naik level dan seluruh peta terbuka di Level 45.
- Peta penuh pohon dan batu acak. Petak berisi pohon atau batu tidak bisa dibangun sampai dibersihkan.
- Menebang pohon dan memecah batu memakai Money dan Food, dan memberi Material (batu memberi lebih banyak).
- Makin jauh dari pusat kota, makin mahal membersihkan pohon dan batu (di tepi peta sampai sekitar 11 kali lipat), tapi hasil Material dan EXP-nya juga sedikit lebih besar. Hutan dan batu besar juga makin lebat ke arah tepi.
- Ada laut di salah satu sisi peta (dengan pantai berpasir) dan sungai yang membelah daratan.
- Air tidak bisa dibangun. Lahan di seberang sungai baru bisa dipakai setelah dibangun Jembatan yang menyambung ke kota.
- Perikanan harus dibangun di tepi sungai atau laut.

## Polusi
- Polusi kota bernilai 0–100%. Skor lingkungan = 100 - polusi.
- Setiap tick: polusi baru = polusi lama + total polusi semua bangunan - pemulihan alami.
- Pemulihan alami bisa ditambah lewat skill.
- Bangunan dengan polusi negatif (Taman, Pohon Peneduh, Kebun Bunga, Hutan Kota) mengurangi polusi.
- Ambang peringatan polusi 60%. Polusi 100% = game over langsung (Bad Ending).

## Listrik (Energi)
- Listrik tidak ditabung. Setiap tick, produksi semua pembangkit dibandingkan dengan kebutuhan bangunan.
- Pembangkit: PLTU Batu Bara (listrik paling besar dan murah, polusi sangat tinggi), Kincir Angin (energi hijau kecil dan murah, terbuka awal), dan Panel Surya (energi hijau besar tapi mahal, terbuka di level tinggi). Semuanya tanpa polusi kecuali PLTU.
- Pemakai listrik: Pabrik, Daur Ulang, Market, dan Perikanan. Rumah dan Pertanian tidak butuh listrik.
- Kalau listrik kurang, bangunan pemakai listrik hanya bekerja sebagian sesuai persentase listrik yang tersedia.
- Upgrade pembangkit menambah listrik, upgrade pemakai menambah kebutuhan listrik.
- Di evaluasi akhir, energi hijau menambah nilai lingkungan, sedangkan kota yang bergantung pada batu bara dikurangi nilainya.

## Bangunan khusus
- Beberapa bangunan menempati lebih dari satu petak: Pertanian, Peternakan, Pabrik, PLTU, dan Hutan Kota 2x2 petak; Market, Daur Ulang, dan Gedung Bank 1x2 petak. Bangunan lain 1x1.
- Jalan adalah aksesoris murah yang otomatis menyambung dengan jalan di sebelahnya. Tidak menghasilkan apa-apa, hanya mempercantik kota. Pemain bisa menarik jalur jalan sekaligus.
- Jembatan tidak bisa di-upgrade. Pemain bisa menarik garis menyeberangi sungai untuk membangun jembatan sepanjang garis itu sekaligus.
- Market mengubah Food dan Material menjadi Money setiap tick, dan berhenti kalau bahannya tidak cukup.
- Jembatan hanya di atas sungai dan harus menempel ke lahan atau jembatan yang sudah tersambung ke kota.

## Bangkrut
- Kalau pendapatan Money per tick 0 atau minus, dan uang tidak cukup untuk membangun satu bangunan penghasil uang, kota masuk hitung mundur bangkrut.
- Kalau kondisi itu bertahan 3 tick, game over (Bad Ending).

## Membangun, upgrade, dan menghapus
- Pemain memilih bangunan dari menu bawah (tab HUNIAN, PRODUKSI, LINGKUNGAN, LAYANAN, ENERGI), lalu klik satu petak atau tahan dan tarik untuk membangun satu area. Kartu bangunan juga bisa ditarik langsung ke peta, dan menyorot kartu menampilkan efek serta biayanya.
- Pemain bisa memblok banyak bangunan (klik kiri + tarik) untuk upgrade, hapus, atau salin pola sekaligus.
- Bangunan terkunci sampai level kota mencapai level unlock-nya.
- Upgrade: biaya naik makin tajam setiap level. Produksi naik 50% per level, polusi naik 25% per level. Level maksimal biasanya 3.
- Harga bangun naik sedikit untuk setiap bangunan sejenis yang sudah dimiliki (sampai 3 kali lipat). Jalan dan Jembatan tidak.
- Setiap bangunan punya biaya perawatan Money per tick, mengikuti harga bangunan dan levelnya. Biaya perawatan ikut naik seiring level kota (inflasi), jadi di pertengahan sampai akhir permainan uang tidak lagi mudah. Jalan, Jembatan, dan Gedung Bank tidak punya biaya perawatan.
- Warga makan: setiap Rumah memakai Food setiap tick (makin tinggi levelnya makin banyak). Kalau Food habis, warga kelaparan dan pajak dari Rumah turun setengah.
- Menghapus bangunan mengembalikan 50% biaya bangunnya.

## Level dan EXP
- Level maksimal kota 50.
- Membangun dan upgrade memberi EXP; membersihkan pohon dan batu memberi sedikit EXP. Makin jauh dari pusat kota, EXP-nya makin besar (sampai sekitar 1,8 kali di tepi peta).
- EXP untuk naik level = 60 + 3,2 x (level - 1)^1,5. Contoh: Level 1 ke 2 butuh 60 EXP, Level 10 ke 11 butuh 146, Level 30 ke 31 butuh 560, Level 49 ke 50 butuh 1.124.
- Setiap naik level, pemain mendapat 1 Skill Point dan wilayah kota bertambah luas.

## Rating kota dan ending
- Skor ekonomi (0–100) dihitung dari pendapatan Money per tick. Dikurangi kalau makanan habis dan produksinya minus, dan selama masih punya utang bank.
- Skor lingkungan (0–100) = 100 - polusi, ditambah atau dikurangi sedikit oleh porsi energi hijau.
- Rating kota = rata-rata keduanya: A (>= 80), B (>= 65), C (>= 50), D (>= 35), E (di bawahnya).
- Evaluasi akhir terjadi saat kota mencapai Level 50.
  - The Green Legacy (Good): ekonomi >= 60 dan lingkungan >= 60.
  - The Cost of Progress (Bad): rata-rata < 40, atau keduanya < 40.
  - A City in Progress (Neutral): selain itu.

## Bank Kota
- Pinjaman baru bisa dipakai setelah Gedung Bank dibangun.
- Pilihan pinjaman 500, 1.000, atau 2.000 Money, dicicil otomatis selama 60 tick.
- Bunga 5% kalau skor lingkungan >= 60, selain itu 15%.
- Hanya boleh satu pinjaman aktif. Cicilan yang gagal dibayar kena denda 10%.

## Skill Tree
- Skill dibeli dengan Skill Point dan harus dipelajari berurutan per cabang (tier 1, lalu 2, lalu 3).
- Skill produksi hanya menambah hasil positif. Skill polusi hanya mengurangi polusi bangunan, tidak melemahkan efek bangunan hijau.
