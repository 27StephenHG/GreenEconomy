# Aturan Game Green Maple

Ringkasan ini diambil dari kode game (folder Assets/GreenMaple/Scripts).
Data bangunan dan skill TIDAK ditulis di sini, karena server membacanya langsung dari file asset game.
Kalau aturan di kode berubah, ubah juga bagian yang sesuai di file ini.

## Dunia game
- Green Maple adalah game city builder 2D bertema green economy.
- Pemain adalah Wali Kota. Tugasnya membangun kota yang ekonominya kuat tapi lingkungannya tetap sehat.
- Maple adalah asisten Wali Kota di dalam game.

## Waktu
- Simulasi berjalan per tick. 1 tick = 2 detik.
- Produksi sumber daya dan polusi dihitung setiap tick.
- Simulasi berhenti sementara saat panel Skill Tree atau Bank terbuka.

## Sumber daya
- Ada tiga sumber daya: Money, Material, dan Food. Nilainya tidak bisa di bawah 0.
- Sumber daya awal: 500 Money, 100 Material, 50 Food.
- Setiap bangunan menghasilkan atau memakai sumber daya per tick.

## Polusi
- Polusi kota bernilai 0–100%. Skor lingkungan = 100 - polusi.
- Setiap tick: polusi baru = polusi lama + total polusi semua bangunan - pemulihan alami.
- Pemulihan alami 0.5 per tick, bisa ditambah lewat skill.
- Bangunan dengan polusi negatif (misalnya Taman) mengurangi polusi.
- Ambang peringatan polusi 60%.
- Polusi 100% = game over langsung (Bad Ending).

## Bangkrut
- Kalau pendapatan Money per tick 0 atau minus, dan uang tidak cukup untuk membangun satu bangunan penghasil uang, kota masuk hitung mundur bangkrut.
- Kalau kondisi itu bertahan 3 tick, game over (Bad Ending).

## Membangun, upgrade, dan menghapus
- Pemain memilih bangunan dari menu bawah, lalu klik satu petak atau tahan dan tarik untuk membangun satu area.
- Bangunan terkunci sampai level kota mencapai level unlock-nya.
- Upgrade: biaya = biaya bangun x 1.5 x level sekarang. Produksi naik 50% per level, polusi naik 25% per level. Level maksimal 3.
- Menghapus bangunan mengembalikan 50% biaya bangunnya.

## Level dan EXP
- Membangun memberi 10 EXP, upgrade memberi 15 EXP.
- EXP untuk naik level = 30 + 20 x (level - 1).
- Setiap naik level, pemain mendapat 1 Skill Point.

## Rating kota dan ending
- Skor ekonomi (0–100) = pendapatan Money per tick dibagi 60. Dikurangi 25% kalau makanan habis dan produksinya minus, dan dikurangi 10% selama masih punya utang bank.
- Skor lingkungan (0–100) = 100 - polusi.
- Rating kota = rata-rata keduanya: A (>= 80), B (>= 65), C (>= 50), D (>= 35), E (di bawahnya).
- Evaluasi akhir terjadi saat kota mencapai Level 8.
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
- Skill produksi hanya menambah hasil positif. Skill polusi hanya mengurangi polusi bangunan, tidak melemahkan efek Taman.