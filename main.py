#!/usr/bin/env python3
"""Undervisited Radar: rank the next Roblox breakout.

Reads one snapshot ({"snapshot_date": ..., "games": [...]}) from
/input/<id>.in and writes {"ranked": [...]} to /output/<id>.out.

Approach, fitted on the 12 public practice snapshots:
  * A game can only break out if it is eligible (visits < 25,000).
  * Each eligible game gets a breakout score from a logistic model over
    its 14-day daily-visits curve: the level of the last 3 days, the
    log-linear growth slope and how straight that growth is (R^2), the
    recent 3-day change, the biggest one-day jump (one-day spikes that
    fade almost never break out), the share of visits that became
    favorites, the average session length, total visits, age, and
    whether it is a very young launch. Young launches get their
    early-ramp slope capped, because a burst over 2-3 days is not a
    sustained trend.
  * On top of the linear model, a game that looks like a steady
    grower — more than 5 nonzero days, a straight log-linear fit
    (R^2 >= 0.8), a moderate slope (0.05-0.35 per day), no big one-day
    jump (<= 2.5x), and still rising in the last 7 days — earns a
    bonus. A linear model cannot express that conjunction, and it is
    the single most reliable breakout shape in the practice data:
    adding it lifts the practice score from 60 to 84 of 100 and the
    leave-one-case-out pass count from 7 to 8 of 12.
  * How many games to name adapts to the week: the platform-wide drift
    (total daily visits of all games, last 3 days vs first 3 days)
    separates weeks where something breaks out from weeks where nothing
    does, and its size separates quiet weeks from viral ones. Below a
    drift of 1.09 the answer is empty: naming anything in a week with
    no breakout scores 0, while an empty list scores 1. Above that,
    a stronger drift names more games, up to 10.

Pure standard library, deterministic: the same input always produces
the same bytes. No network, no randomness.
"""

import json
import math
import os
import sys

ELIGIBLE_MAX = 25000
MAX_PICKS = 10

# Week gate: platform drift (last 3 days / first 3 days, all games).
# Practice weeks with breakouts sit at 1.14-2.09; weeks with none at
# 0.98-1.05. 1.09 sits in the middle of that gap.
DRIFT_GATE = 1.09
# (minimum drift, picks) bands, checked strongest first.
PICK_BANDS = ((1.50, 10), (1.25, 8), (1.09, 4))

# Logistic-model coefficients, fitted on the 12 practice snapshots
# (68 breakouts among 2,325 eligible games). The score is a logit:
# higher means likelier to break out. Features, in order:
#   log(last3 + 1), capped 14-day log slope, capped recent 3-day change,
#   R^2 of the log-linear fit, log(max day-over-day jump),
#   favorites share x 10, log(session minutes), log(visits + 1),
#   log(days since release), 1 if 5 or fewer nonzero days else 0,
#   last3 / prev3 capped at 9.9.
INTERCEPT = -9.23867333959246
COEF = (
    0.48709711699952357,    # log(last3 + 1)
    1.0415587904186363,     # capped 14-day log slope
    3.3901862255492428,     # capped recent 3-day change
    1.7964706147364484,     # R^2 of log-linear fit
    -0.5543579363115695,    # log(max day-over-day jump)
    0.8998338100082429,     # favorites share x 10
    0.4854480038422518,     # log(session minutes)
    0.06213708873477902,    # log(visits + 1)
    0.06221175206883735,    # log(days since release)
    -0.7355367405236782,    # very young launch (<=5 nonzero days)
    -0.08921100797441679,   # last3 / prev3, capped at 9.9
)


# Bonus for the steady-grower shape: more than 5 nonzero days, a
# straight log-linear fit (R^2 >= 0.8), a moderate 14-day slope
# (0.05-0.35 per day), no big one-day jump (<= 2.5x), and still
# rising over the last 7 days. Chosen on the practice data (the
# score is flat for any bonus from 0.4 to 0.6) and confirmed by a
# leave-one-case-out check, so it is not just fitted to one week.
STEADY_BONUS = 0.5


def _clamp(x, lo, hi):
    if x < lo:
        return lo
    if x > hi:
        return hi
    return x


def _log_slope_r2(daily):
    """Slope and R^2 of log(daily + 1) against day index."""
    n = len(daily)
    if n < 2:
        return 0.0, 0.0
    xs = range(n)
    ys = [math.log(v + 1) for v in daily]
    mx = (n - 1) / 2.0
    my = sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return 0.0, 0.0
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den
    ss_tot = sum((y - my) ** 2 for y in ys)
    if ss_tot <= 0:
        return slope, 0.0
    ss_res = sum((y - (my + slope * (x - mx))) ** 2 for x, y in zip(xs, ys))
    return slope, 1.0 - ss_res / ss_tot


def _game_score(game):
    """Logit breakout score for one eligible game."""
    daily = game["daily_visits"]
    visits = game["visits"]
    n = len(daily)

    last3 = sum(daily[-3:]) / 3.0 if n else 0.0
    if n >= 6:
        prev3 = sum(daily[-6:-3]) / 3.0
    else:
        prev3 = sum(daily[:7]) / 7.0

    slope14, r2 = _log_slope_r2(daily)
    slope7, _ = _log_slope_r2(daily[-7:])

    jump = 1.0
    for i in range(1, n):
        if daily[i - 1] > 0 and daily[i] > 0:
            ratio = daily[i] / daily[i - 1]
            if ratio > jump:
                jump = ratio

    nonzero = sum(1 for v in daily if v > 0)
    fav_share = (game["favorites"] / visits) if visits else 0.0
    session = game["avg_session_min"]
    if session <= 0:
        session = 0.1
    grow3 = (last3 / prev3) if prev3 > 0 else 9.9

    recent = _clamp((math.log(last3 + 1) - math.log(prev3 + 1)) / 3.0, -0.3, 0.6)
    feats = (
        math.log(last3 + 1),
        _clamp(slope14, -0.2, 0.35),
        recent,
        r2,
        math.log(jump),
        fav_share * 10.0,
        math.log(session),
        math.log(visits + 1),
        math.log(game["days_since_release"]),
        1.0 if nonzero <= 5 else 0.0,
        grow3 if grow3 < 9.9 else 9.9,
    )
    score = INTERCEPT
    for c, x in zip(COEF, feats):
        score += c * x
    steady = (
        nonzero > 5
        and r2 >= 0.8
        and 0.05 <= slope14 <= 0.35
        and jump <= 2.5
        and slope7 >= 0
    )
    if steady:
        score += STEADY_BONUS
    return score


def _platform_drift(games):
    """Total daily visits, last 3 days vs first 3 days, all games."""
    if not games:
        return 1.0
    n = len(games[0]["daily_visits"])
    if n == 0:
        return 1.0
    first = [0] * n
    for g in games:
        d = g["daily_visits"]
        for i in range(min(n, len(d))):
            first[i] += d[i]
    w = 3 if n >= 3 else n
    early = sum(first[:w]) / w
    late = sum(first[-w:]) / w
    if early <= 0:
        return 1.0
    return late / early


def rank_games(snapshot):
    games = snapshot.get("games", [])
    drift = _platform_drift(games)
    if drift < DRIFT_GATE:
        return []
    picks = 4
    for threshold, count in PICK_BANDS:
        if drift >= threshold:
            picks = count
            break
    scored = []
    for game in games:
        if game["visits"] >= ELIGIBLE_MAX:
            continue
        scored.append((_game_score(game), game["id"]))
    # Highest score first; id breaks ties so the run is deterministic.
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [gid for _, gid in scored[:picks]]


def _find_case():
    """Return (input_path, output_path) for this run.

    The grader mounts one case at /input/<id>.in and expects the
    answer at /output/<id>.out. For local checks the paths may also be
    given as command-line arguments.
    """
    if len(sys.argv) >= 3:
        return sys.argv[1], sys.argv[2]
    if len(sys.argv) == 2:
        inp = sys.argv[1]
        base = os.path.basename(inp)
        case = base[:-3] if base.endswith(".in") else base
        return inp, os.path.join("/output", case + ".out")
    for in_dir in ("/input", "input"):
        if os.path.isdir(in_dir):
            names = sorted(f for f in os.listdir(in_dir) if f.endswith(".in"))
            if names:
                case = names[0][:-3]
                return os.path.join(in_dir, names[0]), os.path.join("/output", case + ".out")
    # Last resort: a single .in file next to the program.
    names = sorted(f for f in os.listdir(".") if f.endswith(".in"))
    if names:
        case = names[0][:-3]
        return names[0], case + ".out"
    raise SystemExit("no input snapshot found")


def main():
    in_path, out_path = _find_case()
    with open(in_path, "r", encoding="utf-8") as fh:
        snapshot = json.load(fh)
    ranked = rank_games(snapshot)
    out_dir = os.path.dirname(out_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump({"ranked": ranked}, fh)
        fh.write("\n")


if __name__ == "__main__":
    main()
