# Undervisited Radar — Roblox Breakout Forecaster

`main.py` (Python 3.13, stdlib only, deterministic, no network) reads one
snapshot from `/input/<id>.in` and writes `{"ranked": [...]}` to
`/output/<id>.out`.

How it picks the next breakout (a game under 25k visits that will pass
100k visits in the next 30 days):

1. **Archetype filter.** Only two archetypes break out at a useful rate:
   steady growers (older games whose daily visits rise smoothly) and
   rising new launches (released within 5 days, still climbing). Spikes,
   fading games and flat games essentially never break out, so they are
   never picked.
2. **Rank** the survivors by a blend of a logistic breakout probability
   (log growth slope, recent level, favorites share, session length,
   total visits, age — weights fitted on the 12 public practice
   snapshots) and an exponential projection of total visits after 30 days.
3. **Adaptive list length.** Steady-grower count tracks the week kind
   (~2 in a no-breakout week, ~10–15 quiet, ~23 normal, ~35–47 viral),
   so the list holds about one pick per four steady growers (max 10).
4. **Empty-list gate.** When steady growers are at most 2 and under 2%
   of eligible games, the week has no breakout: any pick scores 0 and
   an empty list scores 1, so the answer is empty.

Practice results (kit checker): all 12 practice snapshots pass (score
>= 0.4), total DCG 8.98/12; no-breakout weeks score 1.0 (empty list).
The worked example scores 1.0.
