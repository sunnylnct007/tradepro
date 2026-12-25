# PUT_SPREADS_BY_MARKET_V1 — result (25 Dec 2026)

Method: `PUT_SPREADS_BY_MARKET_GATES_V1.md` (registered 8169f843, before
the harness was written). Harness:
`backtests/studies/put_spreads_by_market_v1.py`. Full numbers:
`backtests/put_spreads_by_market_v1_result.json`.

The 350 put spreads kept when the price rule is judged on the bid/ask
credit (review list item 6), split four ways by what was known at the entry
day's close. Each split is read on its own; no two are combined.

## No verdict. The result is positive in all nine groups

Result is profit at the bid/ask as % of width a trade, after fees. The last
column is the original mark read on that group alone: at least 100 trades,
mean above zero, t at least 2, positive in both halves (split 11 Feb 2023).

| Group | Trades | Names | Win rate | Average | t | First half | Second half | Worst month | Meets the mark alone |
|---|---|---|---|---|---|---|---|---|---|
| All 350 | 350 | 18 | 90.0% | +8.52 | 4.61 | +10.17 (167) | +7.02 (183) | 2022-08: -34.88 (5) | yes |
| SPY above its 200-day | 180 | 17 | 87.8% | +7.91 | 5.78 | +12.15 (21) | +7.34 (159) | 2026-06: -21.76 (10) | yes |
| SPY at or below its 200-day | 170 | 15 | 92.4% | +9.17 | 1.92 | +9.88 (146) | +4.84 (24) | 2022-08: -34.88 (5) | no |
| VIX above its one-year median | 267 | 18 | 90.3% | +7.99 | 2.3 | +10.80 (139) | +4.95 (128) | 2022-08: -68.07 (1) | yes |
| VIX at or below its one-year median | 83 | 12 | 89.2% | +10.21 | 3.39 | +7.04 (28) | +11.83 (55) | 2022-08: -26.58 (4) | no |
| SPY up over 5 sessions | 123 | 15 | 87.0% | +7.20 | 3.38 | +9.12 (43) | +6.16 (80) | 2026-06: -38.35 (5) | yes |
| SPY flat or down over 5 sessions | 227 | 18 | 91.6% | +9.24 | 4.18 | +10.53 (124) | +7.68 (103) | 2022-08: -38.18 (3) | yes |
| Stock did not fall over 5 sessions | 144 | 17 | 86.8% | +7.27 | 3.82 | +8.24 (49) | +6.76 (95) | 2022-08: -34.75 (3) | yes |
| Stock fell with the market | 157 | 18 | 92.4% | +9.60 | 4.05 | +10.87 (106) | +6.97 (51) | 2022-08: -35.07 (2) | yes |
| Stock fell alone | 49 | 12 | 91.8% | +8.74 | 3.95 | +11.85 (12) | +7.74 (37) | 2026-06: -28.66 (7) | no |

## What it shows

- **No market condition turns the result negative.** The averages run from
  +7.20 to +10.21 and every group is positive in both halves.
- **The trades are not spread evenly.** 267 of 350 were entered with VIX
  above its one-year median, and 227 with SPY flat or down over 5 sessions.
  Judged on the bid/ask credit, the rule mostly lets a spread through when
  option prices are high.
- **SPY at or below its 200-day: +9.17 but t 1.92.** 146 of its 170 trades
  are in the first half (2022), and its worst month is August 2022 at
  −34.88. It is the one large group short of the mark.
- **Calm markets did no worse:** VIX at or below its median made +10.21
  (t 3.39) on 83 trades, under the 100 needed.
- **Fell alone: 49 trades**, +8.74. Too few to read apart from the rest. A
  stock that fell with the market (+9.60) and one that did not fall (+7.27)
  both meet the mark.
- Higher win rates go with the weaker tape (92.4% with SPY at or below its
  200-day, 91.6% with SPY down over 5 sessions), but so do the worst months.

## Limits

- Nine groups from trades already found, on quotes now used six times.
  Differences between groups of this size are within noise: no pair of
  groups is told apart here.
- 18 names, today's survivors, end-of-day quotes on Mondays, Wednesdays and
  Fridays, held to expiry.
- No rule changed. Review list item 9.
