# Undervisited Radar — Ronde 2

[![make.fun](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/bangfadli121-arch/undervisited-radar-01-entry/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/bangfadli121-arch/undervisited-radar-01-entry/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

Program Python (stdlib saja) yang membaca satu snapshot game Roblox
dan menulis daftar peringkat game di bawah 25.000 kunjungan yang paling
mungkin menembus 100.000 kunjungan dalam 30 hari ke depan.

## Cara jalan

Sesuai RULES, entry membaca `/input/<id>.in` dan menulis
`/output/<id>.out`. Di bawah `grade-local --driver process`, mount
diteruskan lewat environment variables `MAKEFUN_INPUT_DIR` /
`MAKEFUN_OUTPUT_DIR`, jadi program membaca dari sana dulu. Tanpa
keduanya, program membaca file/direktori dari `argv[1]`, atau snapshot
JSON dari stdin dan menulis `{"ranked": [...]}` ke stdout.

## Logika (4 pilar)

1. **Eligible saja** — buang game dengan visits >= 25.000.
2. **Fitur dari 14 hari terakhir** — hanya hari sejak rilis (nol
   pra-rilis dibuang): level 3/7 hari terakhir (L3, L7), rasio
   minggu-ke-minggu (r77) dan akselerasi 3 hari (r33), slope regresi
   log(d+1), fraksi hari naik, pangsa spike, rasio favorit, durasi
   sesi, umur rilis.
3. **Gugur struktural** — pola yang di practice hampir tidak pernah
   breakout: umur > 70 hari, akselerasi ekstrem (r33 > 1,75),
   slope 7-hari ekstrem (slope7 > 0,35).
4. **Proyeksi 30 hari + skor** — proyeksi eksponensial dengan laju
   tumbuh di-cap (12%/hari untuk umur <= 5 hari, 18% selebihnya),
   digabung dengan band momentum (r33, slope7), konsistensi naik,
   favorit, dan sesi; penalti untuk level tinggi yang datar
   (L3 > 1500), spike tunggal (spike > 0,55), dan fading (puncak
   sebelum 3 hari terakhir dan L3 < 50% puncak).
5. **Gate minggu sepi + jumlah pick adaptif** — bila skor terbaik
   < 2,2 DAN rasio platform (paruh kedua / paruh pertama kunjungan
   harian semua game) <= 1,08, jawab `[]`: di minggu tanpa breakout
   hanya list kosong yang dapat poin. Jika tidak, pick kandidat
   skor >= 1,2, dibatasi 3 pick bila kandidat <= 4, 4 pick bila
   <= 7, dan 10 pick selebihnya.

Revisi ronde 2: penalti r77 > 4 dihapus — rasio minggu-ke-minggu yang
sangat tinggi itu normal di minggu viral (seluruh platform naik), dan
menghukumnya justru menurunkan game yang breakout di sana.

## Hasil practice (checker resmi kit, 13 case)

| Case | Skor |
| ---- | ---- |
| ex1 | 1,0000 |
| p01 (quiet) | 0,6131 |
| p02 (quiet) | 1,0000 |
| p03 (quiet) | 0,7654 |
| p04 (normal) | 0,5531 |
| p05 (normal) | 0,6367 |
| p06 (normal) | 0,6204 |
| p07 (viral) | 0,6321 |
| p08 (viral) | 0,8701 |
| p09 (viral) | 0,7760 |
| p10 (tanpa breakout) | 1,0000 — `[]` |
| p11 (tanpa breakout) | 1,0000 — `[]` |
| p12 (tanpa breakout) | 1,0000 — `[]` |

Total mentah 10,47/13; 13/13 lolos bar 0,4; `grade-local` 100/100.
Rata-rata minggu quiet 0,79, minggu viral 0,76. Waktu run ~45 ms
per case, deterministik (dua run byte-identik), tanpa network dan
tanpa random.
