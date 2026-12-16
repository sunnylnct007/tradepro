# TECHNICAL_SCAN_V1 — result (16 Dec 2026): FAIL

33 common technical setups, bought or shorted for 2, 5 or 10 sessions, on
S&P 500 members as they stood on each date. Chosen on 2008–2017, graded once
on 2018–November 2026. Gates: `TECHNICAL_SCAN_GATES_V1.md`, committed before
the run. Harness: `backtests/studies/technical_scan_v1.py`. Every cell:
`backtests/technical_scan_v1_result.json`.

"Excess" is the trade's return less the average of all members over the same
days. 601 names; about 400 a day in 2018 and 480 in 2026, so some removed
companies are missing.

## Search, 2008–2017

297 cells. 39 had t of 2 or more, against about 14 expected by luck and 13
in the placebo. Two cells met every search rule, both the same setup, so one
candidate went forward: **short RSI(14) over 70 while SPY is below its
200-day average, 2 sessions** (973 trades, −0.45%, t −3.4).

## Grading, 2018 to November 2026

| Gate | Test | Result | Pass |
|---|---|---|---|
| T1 | excess after cost ≥ +0.30% | +0.02% on 1,376 trades | no |
| T2 | t ≥ 2.33 | 0.20 | no |
| T3 | positive in both halves | +0.31%; −0.05% | no |
| T4 | the short makes money on its own | −0.06% a trade | no |
| T5 | no year over 40% of the excess | 234% | no |

## What the scan does show

- **Small, real short-term reversal.** 18 of the search's 20 strongest cells
  kept their sign afterwards, and cell averages in the two periods correlate
  at 0.65. Stocks that have just run up lag; stocks that have just fallen
  bounce. Most effects are 0.05% to 0.30% a trade, near or below cost.
- **Breakouts do not pay at these horizons.** 20-day highs and closes above
  the upper Bollinger band lagged the average stock in both periods.
- **Crosses carry almost nothing.** The 50-day and 200-day crosses moved
  less than 0.2 points either way over 2 sessions.

## Near misses (not graded; chosen after seeing the result)

| Setup, 2018 on, after cost | Trades | Excess | t | Plain return | Weakness |
|---|---|---|---|---|---|
| Buy a stock 8 points behind SPY over 5 days, SPY below its 200-day, hold 10 | 2,895 | +1.18% | 3.0 | +3.55%, 66% won | search t only 1.1; 62% of it from one year; worst trade −64% |
| Short RSI(14) over 70, SPY below its 200-day, hold 10 | 1,358 | +0.90% | 2.8 | +0.05%, 48% won | beats the average stock but the short itself makes nothing |
| Buy 3 down days (−5%) above the 200-day, SPY above its own, hold 5 | 6,323 | +0.27% | 2.4 | +0.60%, 56% won | below the +0.30% bar |
| Short a stock 8 points ahead of SPY over 5 days, hold 2 | 12,501 | +0.18% | 2.7 | +0.10%, 50% won | 73% from one year; borrow cost not included |

The first is the only one large enough to matter. It is flattered by missing
removed companies, and its trades cluster in 31 months of falling markets.
It could be registered for a paper forward test on new data; the years above
have now been seen and cannot grade it.

## Limits

Large US companies, daily closes, fixed holds, no stops, no news or earnings
split. Intraday setups are not covered.
