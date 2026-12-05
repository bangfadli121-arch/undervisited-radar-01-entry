#!/usr/bin/env python3
"""Undervisited Radar v2 — rank Roblox games likely to break out.

Reads one snapshot JSON, writes a ranked list of at most 10 eligible
game ids (visits < 25000) expected to pass 100,000 visits within 30 days.

Method (four pillars):
  1. Eligibility filter (visits < 25000).
  2. Per-game features from the 14 daily counts, using only the days
     since release (pre-release zeros are discarded): recent level
     (L3, L7), momentum ratios (r77, r33), log-growth slopes, daily
     up-fraction, spike share, favorite rate, session length, age.
  3. A 30-day projection with a capped exponential growth rate, turned
     into a score together with banded momentum terms and spike /
     fading penalties.
  4. A quiet-week gate: when the best score is weak and the whole
     platform is flat or falling, answer with an empty list.
     The number of picks adapts to how many candidates clear the bar.

Standard library only, deterministic, no network, no randomness.
"""

import json
import math
import os
import sys

ELIGIBLE_VISITS = 25000
BREAKOUT_TARGET = 100000
MAX_PICKS = 10

# --- scoring constants (tuned on the 12 public practice snapshots) ---
PICK_THRESHOLD = 1.2
GATE_SCORE = 2.2
GATE_PLATFORM_RATIO = 1.08


def lin_slope(xs, ys):
    """Least-squares slope of ys against xs (both same length >= 2)."""
    n = len(xs)
    if n < 2:
        return 0.0
    mx = sum(xs) / n
    my = sum(ys) / n
    num = 0.0
    den = 0.0
    for x, y in zip(xs, ys):
        dx = x - mx
        num += dx * (y - my)
        den += dx * dx
    if den == 0.0:
        return 0.0
    return num / den


def band_r33(r):
    """Band score for the 3-day vs 7-day acceleration ratio."""
    if r < 0.9 or r > 1.75:
        return 0.0
    if r < 1.3:
        return (r - 0.9) / 0.4
    if r <= 1.6:
        return 1.0
    return (1.75 - r) / 0.15


def band_slope7(s):
    """Band score for the 7-day log-growth slope."""
    if s < 0.05 or s > 0.35:
        return 0.0
    if s < 0.15:
        return (s - 0.05) / 0.10
    if s <= 0.28:
        return 1.0
    return (0.35 - s) / 0.07


def game_score(game):
    """Return (score, usable) for one eligible game, or None to exclude."""
    visits = game.get("visits", 0)
    if visits >= ELIGIBLE_VISITS:
        return None
    age = game.get("days_since_release", 1)
    if age > 70:
        return None

    daily = game.get("daily_visits") or []
    # Keep only the days since release; drop pre-release zeros.
    m = min(len(daily), max(age, 1))
    d = [float(v) for v in daily[len(daily) - m:]] if m > 0 else []
    if not d:
        return None

    last3 = d[-3:]
    last7 = d[-7:]
    l3 = sum(last3) / len(last3)
    l7 = sum(last7) / len(last7)
    prev = d[:-7]
    p7 = sum(prev) / len(prev) if prev else l7

    r77 = l7 / max(p7, 1.0)
    r33 = l3 / max(l7, 1.0)

    logs = [math.log(v + 1.0) for v in d]
    slope = lin_slope(list(range(len(d))), logs)
    tail = logs[-7:]
    slope7 = lin_slope(list(range(len(tail))), tail)

    ups = 0
    for i in range(1, len(d)):
        if d[i] > d[i - 1]:
            ups += 1
    up = ups / (len(d) - 1) if len(d) > 1 else 0.0

    total = sum(d)
    spike = (max(d) / total) if total > 0 else 0.0
    peak = max(d)
    peak_pos = d.index(peak)

    fav = game.get("favorites", 0) / max(visits, 1)
    sess = game.get("avg_session_min", 0) or 0

    # Hard excludes: overheated recent growth is a burst, not a trend.
    if m >= 7 and r33 > 1.75:
        return None
    if m >= 7 and slope7 > 0.35:
        return None

    # 30-day projection with a capped growth rate.
    cap = 0.12 if age <= 5 else 0.18
    g = min(max(slope, 0.0), cap)
    if m <= 2:
        g = 0.06
    if g > 0.003:
        proj = visits + l3 * (((1.0 + g) ** 30 - 1.0) / g)
    else:
        proj = visits + 30.0 * l3

    slope7_w = 0.7 if m <= 2 else 0.8
    score = (
        1.0 * math.log(max(proj, 1.0) / BREAKOUT_TARGET)
        + 0.8 * band_r33(r33)
        + slope7_w * band_slope7(slope7)
        + 0.8 * up * up
        + 0.3 * math.log(fav + 0.005)
        + 0.4 * math.log(min(max(sess, 0.5), 22.0) / 10.0)
    )

    # Penalties.
    if l3 > 1500:
        score -= 1.0
    if m >= 7 and spike > 0.55:
        score -= 1.0
    # Fading: the peak was before the last 3 days and recent level
    # has fallen to under half the peak.
    if peak_pos < len(d) - 3 and l3 < 0.5 * peak:
        score -= 1.0
    # NOTE (revision, 6 Dec): no separate penalty for r77 > 4.
    # A very high week-over-week ratio is normal in viral weeks, where
    # the whole platform drifts up; penalising it demoted genuine
    # breakouts there (practice total 10.35 -> 10.47, gains in all
    # three viral weeks, no change elsewhere). The ratio is already
    # reflected in the projection and the band terms, so a further
    # penalty double-counts it.

    return score


def platform_ratio(games):
    """Second-half / first-half average of platform-wide daily visits."""
    n_days = 0
    totals = []
    for game in games:
        daily = game.get("daily_visits") or []
        if len(daily) > n_days:
            n_days = len(daily)
    if n_days < 2:
        return 1.0
    sums = [0.0] * n_days
    for game in games:
        daily = game.get("daily_visits") or []
        for i, v in enumerate(daily):
            sums[i] += v
    half = n_days // 2
    first = sum(sums[:half]) / max(half, 1)
    second = sum(sums[half:]) / max(n_days - half, 1)
    if first <= 0:
        return 1.0
    return second / first


def rank_snapshot(snapshot):
    games = snapshot.get("games", [])
    scored = []
    for game in games:
        s = game_score(game)
        if s is not None:
            scored.append((s, game["id"]))
    if not scored:
        return []
    scored.sort(key=lambda t: (-t[0], t[1]))
    best = scored[0][0]

    # Quiet-week gate: weak best candidate + flat/falling platform
    # means no breakout is likely; an empty list is the only answer
    # that scores on a no-breakout week.
    if best < GATE_SCORE and platform_ratio(games) <= GATE_PLATFORM_RATIO:
        return []

    cands = [gid for s, gid in scored if s >= PICK_THRESHOLD]
    k = len(cands)
    if k == 0:
        return []
    if k <= 4:
        cap = 3
    elif k <= 7:
        cap = 4
    else:
        cap = MAX_PICKS
    return cands[:cap]


def find_input():
    """Locate the input file: env dir, /input, argv, else stdin."""
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR")
    if in_dir:
        files = sorted(f for f in os.listdir(in_dir) if f.endswith(".in"))
        if files:
            return os.path.join(in_dir, files[0]), files[0]
    if os.path.isdir("/input"):
        files = sorted(f for f in os.listdir("/input") if f.endswith(".in"))
        if files:
            return os.path.join("/input", files[0]), files[0]
    if len(sys.argv) > 1:
        arg = sys.argv[1]
        if os.path.isdir(arg):
            files = sorted(f for f in os.listdir(arg) if f.endswith(".in"))
            if files:
                return os.path.join(arg, files[0]), files[0]
        return arg, os.path.basename(arg)
    return None, None


def main():
    in_path, in_name = find_input()
    if in_path is not None:
        with open(in_path, "r", encoding="utf-8") as fh:
            snapshot = json.load(fh)
    else:
        snapshot = json.load(sys.stdin)

    ranked = rank_snapshot(snapshot)
    out_text = json.dumps({"ranked": ranked})

    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR")
    if out_dir:
        stem = in_name[:-3] if in_name and in_name.endswith(".in") else "answer"
        out_path = os.path.join(out_dir, stem + ".out")
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(out_text + "\n")
    elif os.path.isdir("/output"):
        stem = in_name[:-3] if in_name and in_name.endswith(".in") else "answer"
        out_path = os.path.join("/output", stem + ".out")
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(out_text + "\n")
    else:
        sys.stdout.write(out_text + "\n")


if __name__ == "__main__":
    main()
