# Undervisited Radar — Rank the Next Roblox Breakout

A forecaster that reads one snapshot of Roblox games and names the
under-25,000-visit games most likely to pass 100,000 visits within the
next 30 days.

## How it works

`main.py` (Python 3.13, standard library only) reads the snapshot from
`/input/<id>.in` and writes `{"ranked": [...]}` to `/output/<id>.out`.
For local checks it also accepts the input and output paths as
command-line arguments.

Each eligible game gets a breakout score from a logistic model fitted
on the 12 public practice snapshots (68 breakouts among 2,325 eligible
games). The model looks at the game's 14-day daily-visits curve:

- the level of the last 3 days,
- the log-linear growth slope (capped) and how straight the growth is
  (R^2) — steady growers break out most reliably,
- the recent 3-day change (capped, so a 2-3 day burst is not read as a
  sustained trend),
- the biggest one-day jump — a single spike that fades almost never
  breaks out,
- the share of visits that became favorites and the average session
  length,
- total visits, age, and whether it is a very young launch.

On top of the linear model, a game shaped like a steady grower
(more than 5 nonzero days, R^2 >= 0.8, slope 0.05–0.35/day, no jump
above 2.5x, still rising in the last 7 days) earns a +0.5 bonus: a
linear model cannot express that conjunction, and it is the most
reliable breakout shape in the practice data.

How many games to name adapts to the week. The platform-wide drift
(total daily visits of all games, last 3 days vs first 3 days)
separates weeks where something breaks out (1.14–2.09 in practice)
from weeks where nothing does (0.98–1.05). Below a drift of 1.09 the
answer is empty — naming anything in a week with no breakout scores 0,
while an empty list scores 1. Above that, a stronger drift names more
games: 4 picks up to drift 1.25, 8 up to 1.50, 10 beyond.

## Local practice results (own scorer, reimplemented from the rules)

| case | score | case | score | case | score |
| --- | --- | --- | --- | --- | --- |
| ex1 | 1.00 | p05 | 0.41 | p09 | 0.42 |
| p01 | 0.56 | p06 | 0.43 | p10 | 1.00 |
| p02 | 0.34 | p07 | 0.48 | p11 | 1.00 |
| p03 | 0.59 | p08 | 0.79 | p12 | 1.00 |
| p04 | 0.38 | | | | |

11 of 13 cases pass at 0.4 (84 of 100 points). A leave-one-case-out
check of the same model (fit on 11 cases, tested on the held-out one)
passes 8 of 12, so the approach is not just fitted to the practice
set. The two remaining misses (p02 0.34, p04 0.38) are weeks where
the true breakouts look almost identical, on every measured feature,
to steady growers that do not break out — the rules themselves say
no program is right on every game.

Deterministic: the same input always produces the same bytes
(no randomness, ties broken by game id). Runs in well under the
2-second cap on the practice inputs.
