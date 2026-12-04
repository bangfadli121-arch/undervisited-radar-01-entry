#!/usr/bin/env python3
"""Undervisited Radar: rank the Roblox games under 25k visits most likely to
pass 100k visits within the next 30 days.

Method (fitted on the 12 public practice snapshots):
  1. Archetype filter. Only two archetypes ever break out at a useful rate:
     steady growers (older games whose daily visits rise smoothly) and
     rising new launches (released within 5 days, daily visits still
     climbing). Spikes (one huge day that fades), fading games and flat
     games essentially never break out, so they are never picked.
  2. Rank the survivors by a blend of a logistic breakout probability
     (features: log growth slope, recent level, favorites share, session
     length, total visits, age) and an exponential projection of total
     visits after 30 days (recent level grown at a shrunk growth rate).
     The slope of a game released within 5 days is capped at 20%/day:
     a 3-4 day launch burst is not a sustainable trend.
  3. Adaptive list length. The number of steady growers in the snapshot
     tracks the week kind: ~2 in a week where nothing breaks out, ~10-15
     in a quiet week, ~23 in a normal week, ~35-47 in a viral week. The
     list holds about one pick per four steady growers (max 10), because
     extra picks past the true breakout count only dilute the score.
  4. Empty-list gate. When steady growers are ~1% or less of the eligible
     games the week is a no-breakout week, where any pick scores 0 and an
     empty list scores 1, so the answer is empty.

Deterministic: pure functions of the input, no randomness, no network.
Stdlib only. Reads the single snapshot in /input (or argv[1]) and writes
{"ranked": [...]} to /output/<id>.out (or argv[2]).
"""

import json
import math
import os
import statistics
import sys

# Logistic weights fitted on the 12 public practice snapshots (pool games
# only: 307 games, 48 breakouts). Features, in order:
#   r (log growth slope), log median level, log mean last-3 level,
#   favorites share x10, log session minutes, log visits, log age.
LOG_W = [-3.1272, 0.9689, 1.1184, 0.8822, 0.1912, 0.7454, 0.2467, 0.385]
LOG_MU = [0.1317, 5.3335, 5.4932, 0.543, 2.4751, 7.5351, 2.6947]
LOG_SD = [0.0621, 1.1051, 1.097, 0.285, 0.6164, 1.1473, 1.0606]

# Young games (released within 5 days) have only a few daily points, so a
# 3-4 day launch burst can measure as a 30-40%/day slope that never
# sustains: real breakouts grow ~5-15%/day. Cap the slope used for young
# games at 20%/day, in both the probability model and the projection.
# (Without the cap the model ranked a 4-day 37%/day burst first in one
# practice week and scored 0.39; with it, 0.61. The cap value is robust:
# 0.15-0.30 all pass every practice case.)
YOUNG_SLOPE_CAP = 0.20
YOUNG_AGE = 5

# Projection: recent level grown at half the measured log slope, decaying
# 1% a day, for 30 days. Fitted on the same practice snapshots.
PROJ_SHRINK = 0.5
PROJ_DECAY = 0.99
PROJ_G_MIN = -0.05
PROJ_G_MAX = 0.25

# Adaptive list: one pick per four steady growers; empty when steady
# growers are at most 2 AND under 2% of eligible games.
PICKS_PER_GROWER = 4
GATE_MAX_GROWERS = 2
GATE_MAX_SHARE = 0.02
MAX_PICKS = 10


def median(xs):
    return statistics.median(xs) if xs else 0


def theil_sen(xs, ys):
    """Median pairwise slope: robust to the day-to-day noise in visits."""
    slopes = []
    n = len(xs)
    for i in range(n):
        xi, yi = xs[i], ys[i]
        for j in range(i + 1, n):
            if xs[j] != xi:
                slopes.append((ys[j] - yi) / (xs[j] - xi))
    return median(slopes)


def game_features(game):
    """Features of one game record, using only days since its release."""
    daily = game.get("daily_visits") or []
    age = max(1, int(game.get("days_since_release") or 1))
    since_release = daily[-min(age, len(daily)):] if daily else []
    positive = [(i, math.log(v)) for i, v in enumerate(since_release) if v > 0]
    if len(positive) >= 3:
        recent = positive[-10:]
        slope = theil_sen([p[0] for p in recent], [p[1] for p in recent])
    else:
        slope = 0.0
    slope = max(-0.2, min(0.4, slope))
    if age <= YOUNG_AGE:
        # A few launch days cannot prove a 30-40%/day trend; cap it.
        slope = min(slope, YOUNG_SLOPE_CAP)
    last3 = since_release[-3:]
    level3 = sum(last3) / len(last3) if last3 else 0
    level_med = median(since_release[-5:])
    visits = int(game.get("visits") or 0)
    favorites = int(game.get("favorites") or 0)
    fav_share = favorites / visits if visits > 0 else 0.0
    session = float(game.get("avg_session_min") or 0.0)
    return {
        "id": game.get("id"),
        "visits": visits,
        "age": age,
        "slope": slope,
        "rate": math.exp(slope) - 1.0,
        "level3": level3,
        "level_med": level_med,
        "fav": fav_share,
        "sess": session,
        "daily": since_release,
    }


def archetype(f):
    """steady-grow / launch-rising / other. Spikes, fading and flat games
    break out at ~0%, so only the first two archetypes are ever picked."""
    daily = f["daily"]
    if f["age"] <= 5:
        nonzero = [v for v in daily if v > 0]
        if len(nonzero) >= 2 and nonzero[-1] > nonzero[0] * 1.2:
            return "launch-rising"
        if len(nonzero) >= 2 and nonzero[-1] < nonzero[0] * 0.8:
            return "launch-fading"
        return "launch-flat"
    if daily:
        top = max(daily)
        if top > 5 * max(median(daily), 1) and daily[-1] < top * 0.6:
            return "spike"
    if f["rate"] > 0.08:
        return "steady-grow"
    if f["rate"] < -0.05:
        return "fading"
    return "flat"


def projection(f):
    """Projected total visits 30 days out: current visits plus the recent
    level grown exponentially at the shrunk slope, decaying daily."""
    growth = max(PROJ_G_MIN, min(PROJ_G_MAX, PROJ_SHRINK * f["slope"]))
    # Sum over 30 days of level_med * (1 + g)^t, where g decays 1% a day.
    total = 0.0
    g = growth
    for t in range(1, 31):
        total += f["level_med"] * (1.0 + g) ** t
        g *= PROJ_DECAY
    return f["visits"] + total


def breakout_probability(f):
    """Logistic breakout probability from the fitted weights."""
    x = [
        f["slope"],
        math.log(max(f["level_med"], 1.0)),
        math.log(max(f["level3"], 1.0)),
        f["fav"] * 10.0,
        math.log(max(f["sess"], 0.5)),
        math.log(max(f["visits"], 1.0)),
        math.log(max(f["age"], 1.0)),
    ]
    z = LOG_W[0]
    for wi, xi, mu, sd in zip(LOG_W[1:], x, LOG_MU, LOG_SD):
        z += wi * (xi - mu) / sd
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    ez = math.exp(z)
    return ez / (1.0 + ez)


def rank_games(games):
    """Return the ranked list of game ids for one snapshot."""
    feats = []
    for game in games:
        if int(game.get("visits") or 0) >= 25000:
            continue
        feats.append(game_features(game))
    if not feats:
        return []
    growers = 0
    pool = []
    for f in feats:
        kind = archetype(f)
        if kind == "steady-grow":
            growers += 1
        if kind in ("steady-grow", "launch-rising"):
            pool.append(f)
    # No-breakout week: almost no steady growers at all.
    if growers <= GATE_MAX_GROWERS and growers / len(feats) < GATE_MAX_SHARE:
        return []
    scored = []
    for f in pool:
        p = breakout_probability(f)
        proj = projection(f)
        blended = p * math.log(max(proj, 2.0))
        scored.append((blended, f["id"]))
    scored.sort(key=lambda item: (-item[0], item[1]))
    count = max(1, min(MAX_PICKS, round(growers / PICKS_PER_GROWER)))
    count = min(count, len(scored))
    return [gid for _, gid in scored[:count]]


def find_input():
    if len(sys.argv) >= 2:
        return sys.argv[1], None
    input_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    try:
        names = sorted(os.listdir(input_dir))
    except OSError:
        names = []
    ins = [n for n in names if n.endswith(".in")]
    if not ins:
        ins = names
    if ins:
        return os.path.join(input_dir, ins[0]), None
    return None, None  # fall back to stdin


def find_output(input_path):
    if len(sys.argv) >= 3:
        return sys.argv[2]
    output_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    stem = "answer"
    if input_path:
        stem = os.path.splitext(os.path.basename(input_path))[0]
    try:
        os.makedirs(output_dir, exist_ok=True)
    except OSError:
        return None
    return os.path.join(output_dir, stem + ".out")


def main():
    input_path, _ = find_input()
    if input_path is not None:
        with open(input_path, "r", encoding="utf-8") as handle:
            snapshot = json.load(handle)
    else:
        snapshot = json.load(sys.stdin)
    games = snapshot.get("games") or []
    ranked = rank_games(games)
    text = json.dumps({"ranked": ranked}, separators=(",", ":")) + "\n"
    output_path = find_output(input_path)
    if output_path is not None:
        with open(output_path, "w", encoding="utf-8") as handle:
            handle.write(text)
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
