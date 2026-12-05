# Undervisited Radar — Ronde 2

Program Python (stdlib saja) yang membaca satu snapshot game Roblox
dan menulis daftar peringkat game di bawah 25.000 kunjungan yang paling
mungkin menembus 100.000 kunjungan dalam 30 hari ke depan.

## Cara jalan

Sesuai RULES, entry membaca `/input/<id>.in` dan menulis
`/output/<id>.out`. Bila dijalankan lokal tanpa `/input`, program
membaca snapshot JSON dari stdin dan menulis `{"ranked": [...]}` ke
stdout.

## Logika

1. **Eligible saja** — buang game dengan visits >= 25.000.
2. **Gugur struktural** — pola yang di 12 practice TIDAK PERNAH
   breakout (0-dari-ratusan): umur > 70 hari, akselerasi 3-hari
   terakhir ekstrem (r33 > 1.75), kemiringan 7-hari terakhir ekstrem
   (slope7 > 0.35). Itu pola spike yang selalu padam.
3. **Proyeksi 30 hari** — dari level 3-hari terakhir dengan laju
   pertumbuhan log harian yang di-cap (game muda cap lebih rendah;
   game umur 1–2 hari pakai laju asumsi).
4. **Skor gabungan** — log proyeksi + fungsi band akselerasi (puncak
   di r33 1.3–1.6 dan slope7 0.15–0.28: pertumbuhan sedang yang
   bertahan, bukan ledakan) + konsistensi naik harian + kualitas
   organik (favorites, durasi sesi), dikurangi penalti spike/fading.
5. **Jumlah pick adaptif** — hanya kandidat di atas ambang skor,
   dibatasi menurut banyaknya kandidat: minggu sepi sedikit,
   minggu viral sampai 10.
6. **Gate minggu tanpa-breakout** — keluarkan `[]` hanya bila skor
   teratas rendah DAN drift platform datar/turun. Satu pick di
   minggu sepi = 0, jadi gate ini konservatif.

## Hasil lokal (12 practice + contoh, bar 0.4)

Skor mentah total **10.30 / 13**, **13/13 lolos**, 3/3 minggu
tanpa-breakout dijawab `[]`, minggu quiet rata-rata 0.77 dan viral
rata-rata 0.73. Ronde 1 ("Steady Signal") skor asli 84; versi ini
dibangun untuk mengalahkannya.

## File

- `main.py` — program (Python 3.13, stdlib saja, deterministik)
- `LICENSE` — MIT
