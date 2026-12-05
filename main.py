"""Undervisited Radar — ronde 2.

Membaca satu snapshot game Roblox dan menulis daftar peringkat game
di bawah 25.000 kunjungan yang paling mungkin menembus 100.000 kunjungan
dalam 30 hari ke depan.

Cara jalan (sesuai RULES): baca /input/<id>.in, tulis /output/<id>.out.
Di sandbox proses lokal, mount point itu disampaikan lewat environment
(MAKEFUN_INPUT_DIR / MAKEFUN_OUTPUT_DIR) — program memakai env itu
bila ada, lalu /input dan /output, lalu stdin/stdout sebagai cadangan.

Logika, diringkas:
  1. Hanya game eligible (visits < 25000).
  2. Buang pola yang di data practice TIDAK PERNAH breakout: game berumur
     > 70 hari, akselerasi 3-hari terakhir ekstrem (r33 > 1.75), dan
     kemiringan 7-hari terakhir ekstrem (slope7 > 0.35). Ketiganya
     0-dari-ratusan di practice — itu pola spike yang selalu padam.
  3. Proyeksi 30 hari dari level 3-hari terakhir dengan laju
     pertumbuhan log harian yang di-cap (game muda cap lebih rendah,
     game umur 1-2 hari pakai laju asumsi karena belum ada slope).
  4. Skor gabungan: log proyeksi + fungsi band akselerasi (puncak di
     r33 1.3-1.6 dan slope7 0.15-0.28 — pertumbuhan sedang yang bertahan,
     bukan ledakan) + konsistensi naik harian + kualitas organik
     (favorites, durasi sesi) - penalti spike / fading / level berlebih.
     Revisi: konsistensi naik harian dipakai kuadrat (game yang naik
     hampir tiap hari jauh lebih dipercaya daripada yang naik-turun),
     dan durasi sesi di-cap di 22 menit (di atas itu tidak ada bukti
     sesi lebih panjang = lebih mungkin breakout).
  5. Jumlah pick adaptif: hanya kandidat di atas ambang, dibatasi
     menurut banyaknya kandidat (minggu sepi = sedikit, viral = 10).
  6. Gate minggu tanpa-breakout: keluarkan [] hanya bila skor teratas
     rendah DAN drift platform datar/turun. Satu pick di minggu sepi
     = 0, jadi gate ini konservatif; bila ragu, pick 1 yang paling yakin.

Python 3.13, stdlib saja, deterministik, tanpa network.
"""

import json
import math
import os
import sys

# --- parameter hasil tuning di 12 practice + contoh (skor mentah 10.30/13,
# 13/13 lolos di bar 0.4, 3/3 minggu tanpa-breakout dijawab []) ---
CAP_YOUNG = 0.12      # cap laju harian game umur <= 5 hari
CAP_OLD = 0.18        # cap laju harian game umur > 5 hari
G_YOUNG = 0.06        # laju asumsi game dgn <= 2 hari data
W_PROJ = 1.0
W_R33B = 0.8
W_S7 = 0.8
W_UP = 0.8          # dipakai kuadrat: up**2
W_FAV = 0.3
W_SESS = 0.4        # log(min(sess, 22)/10): sesi di-cap 22 menit
SESS_CAP = 22.0
L3_PEN = 1.0          # penalti level 3-hari > 1500
SPIKE_PEN = 1.0
FADE_PEN = 1.0
EXTREME_PEN = 0.5     # penalti r77 > 4
THETA = 1.2           # ambang skor untuk di-pick
THETA_HIGH = 2.2      # ambang gate [] (skor teratas harus di bawah ini)
PLAT_GATE = 1.08      # ambang drift platform untuk gate []
CAP_QUIET = 3
CAP_NORMAL = 4
CAP_VIRAL = 10


def band_r33(r):
    """Puncak di 1.3-1.6; nol di luar 0.9-1.75 (di luar itu 0 breakout)."""
    if r < 0.9 or r > 1.75:
        return 0.0
    if r < 1.3:
        return (r - 0.9) / 0.4
    if r <= 1.6:
        return 1.0
    return (1.75 - r) / 0.15


def band_slope7(s):
    """Puncak di 0.15-0.28; nol di luar 0.05-0.35."""
    if s < 0.05 or s > 0.35:
        return 0.0
    if s < 0.15:
        return (s - 0.05) / 0.10
    if s <= 0.28:
        return 1.0
    return (0.35 - s) / 0.07


def log_slope(days):
    """Kemiringan regresi linear log(d+1) terhadap indeks hari."""
    m = len(days)
    if m < 2:
        return 0.0
    xs = list(range(m))
    ys = [math.log(v + 1) for v in days]
    mx = sum(xs) / m
    my = sum(ys) / m
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    den = sum((x - mx) ** 2 for x in xs)
    return num / den if den else 0.0


def features(game):
    """Fitur per game dari 14 hari kunjungan (tertua dulu)."""
    daily = game["daily_visits"]
    n = len(daily)
    age = game["days_since_release"]
    # Hari sebelum rilis bernilai 0 — jangan biarkan merusak slope.
    start = max(0, n - age) if age < n else 0
    d = daily[start:]
    m = len(d)
    last3 = d[-3:]
    last7 = d[-7:]
    l3 = sum(last3) / len(last3) if last3 else 0.0
    l7 = sum(last7) / len(last7) if last7 else 0.0
    prev = d[:max(0, m - 7)]
    p7 = sum(prev) / len(prev) if prev else (d[0] if d else 0.0)
    r77 = l7 / max(p7, 1.0)
    r33 = l3 / max(l7, 1.0)
    slope = log_slope(d)
    slope7 = log_slope(d[-7:])
    up = (sum(1 for i in range(m - 1) if d[i + 1] > d[i]) / (m - 1)
          if m > 1 else 0.0)
    total = sum(d)
    spike = (max(d) / total) if total else 0.0
    fav = game["favorites"] / max(game["visits"], 1)
    peak = max(d) if d else 0
    peak_i = d.index(peak) if d else 0
    fading = 1.0 if (peak_i < m - 3 and l3 < 0.5 * peak) else 0.0
    return {
        "l3": l3, "r77": r77, "r33": r33, "slope": slope,
        "slope7": slope7, "up": up, "spike": spike, "fav": fav,
        "sess": game["avg_session_min"], "age": age,
        "visits": game["visits"], "m": m, "fading": fading,
    }


def score_game(f):
    """Skor kandidat. None = gugur struktural (tidak pernah breakout)."""
    if f["age"] > 70:
        return None
    if f["m"] >= 7 and f["r33"] > 1.75:
        return None
    if f["m"] >= 7 and f["slope7"] > 0.35:
        return None
    cap = CAP_YOUNG if f["age"] <= 5 else CAP_OLD
    g = min(max(f["slope"], 0.0), cap)
    if f["m"] <= 2:
        g = G_YOUNG
    if g > 0.003:
        proj = f["visits"] + f["l3"] * ((1 + g) ** 30 - 1) / g
    else:
        proj = f["visits"] + 30 * f["l3"]
    s = W_PROJ * math.log(max(proj, 1) / 100000.0)
    s += W_R33B * band_r33(f["r33"])
    s += W_S7 * (0.7 if f["m"] <= 2 else band_slope7(f["slope7"]))
    s += W_UP * f["up"] ** 2
    s += W_FAV * math.log(f["fav"] + 0.005)
    s += W_SESS * math.log(min(max(f["sess"], 0.5), SESS_CAP) / 10.0)
    if f["l3"] > 1500:
        s -= L3_PEN
    if f["m"] >= 7 and f["spike"] > 0.55:
        s -= SPIKE_PEN
    if f["fading"]:
        s -= FADE_PEN
    if f["r77"] > 4.0:
        s -= EXTREME_PEN
    return s


def platform_ratio(games):
    """Rasio kunjungan platform minggu kedua vs pertama (semua game)."""
    n = min(len(g["daily_visits"]) for g in games)
    half = n // 2
    first = sum(sum(g["daily_visits"][:half]) for g in games) / max(1, half)
    second = sum(sum(g["daily_visits"][half:]) for g in games) / max(1, n - half)
    return second / max(first, 1.0)


def rank(snapshot):
    games = snapshot["games"]
    elig = [g for g in games if g["visits"] < 25000]
    scored = []
    for g in elig:
        s = score_game(features(g))
        if s is not None:
            scored.append((s, g["id"]))
    scored.sort(reverse=True)
    if not scored:
        return []
    # Gate minggu tanpa-breakout: hanya [] bila tidak ada kandidat kuat
    # DAN platform datar/turun.
    top = scored[0][0]
    if top < THETA_HIGH and platform_ratio(games) <= PLAT_GATE:
        return []
    cand = [gid for s, gid in scored if s >= THETA]
    k = len(cand)
    if k <= 4:
        cap = CAP_QUIET
    elif k <= 7:
        cap = CAP_NORMAL
    else:
        cap = CAP_VIRAL
    return cand[:cap]


def mount_dir(env_name, default):
    """Direktori mount: dari environment sandbox, lalu path baku."""
    d = os.environ.get(env_name)
    return d if d else default


def main():
    in_dir = mount_dir("MAKEFUN_INPUT_DIR", "/input")
    out_dir = mount_dir("MAKEFUN_OUTPUT_DIR", "/output")
    in_path = None
    out_path = None
    if os.path.isdir(in_dir):
        ins = sorted(f for f in os.listdir(in_dir) if f.endswith(".in"))
        if ins:
            in_path = os.path.join(in_dir, ins[0])
            stem = ins[0][:-3]
            out_path = os.path.join(out_dir, stem + ".out")
    if in_path is not None:
        with open(in_path, "r", encoding="utf-8") as fh:
            snapshot = json.load(fh)
    elif len(sys.argv) > 1:
        with open(sys.argv[1], "r", encoding="utf-8") as fh:
            snapshot = json.load(fh)
    else:
        snapshot = json.load(sys.stdin)
    picks = rank(snapshot)
    text = json.dumps({"ranked": picks})
    if out_path is not None:
        os.makedirs(out_dir, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text + "\n")


if __name__ == "__main__":
    main()
