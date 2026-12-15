# RICH_IV_SPREADS_V1 — result (15 Dec 2026): FAIL

Owner work list, "test 13": sell a 30–45 day, 20–30 delta credit spread
only when 30-day implied volatility is at least 1.2 times 20-day realised
volatility and the IV rank is 50 or more. Gates and amendment 1 were
committed before any trade was computed (`RICH_IV_SPREADS_GATES_V1.md`).
Harness: `backtests/studies/rich_iv_spreads_v1.py`. Full figures:
`backtests/rich_iv_spreads_v1_result.json`.

## What was tested

- Prices: the free end-of-day option history (real bid, ask, IV and delta;
  Mondays, Wednesdays and Fridays, 2019–2026). IBKR serves no history for
  expired options.
- 48 names: SPY and 47 stocks. Not in the source, so not tested: QQQ, IWM,
  GLD, TLT, SMH, CRDO, SNOW.
- Put spread: short strike nearest −0.25 delta, long strike about 5% of the
  share price below, entry at mid less a quarter of the gap to bid/ask,
  held to expiry, fee 0.2% of width a side.
- 15,796 trades had a one-year IV rank; 1,895 of them met the filter.

## Graded: put spreads, 30–45 days

| | Trades | Credit ÷ cost | Mean P&L, % of width | t (monthly blocks) | Wins | Full losses |
|---|---|---|---|---|---|---|
| No filter | 15,796 | 1.07 | +0.77 | 0.48 | 81.2% | 9.2% |
| Filter on | 1,895 | 1.06 | +0.75 | 1.77 | 80.7% | 10.9% |
| Filter off | 13,901 | 1.07 | +0.77 | 0.23 | 81.2% | 9.0% |
| Filter on, first half | 386 | 1.39 | +4.05 | 3.32 | 85.0% | 5.7% |
| Filter on, second half | 1,509 | 1.01 | −0.09 | 0.03 | 79.6% | 12.3% |

| Gate | Test | Result | Pass |
|---|---|---|---|
| R1 | credit ÷ cost ≥ 1.5, all and each half | 1.06; 1.39; 1.01 | no |
| R2 | mean P&L > 0, t ≥ 2, > 0 in each half | +0.75, t 1.77; +4.05; −0.09 | no |
| R3 | beats the same name with no filter, t ≥ 2, both halves | +0.28 (t 0.13); +3.36 (t 0.83); −0.51 (t −0.21) | no |
| R4 | no name or year over 40% of profit; positive without the five best names | largest name 47%, largest year 60%; −0.66 without the five best | no |

The filter collects a larger credit (17.0% of width against 15.2%) and
pays out more at expiry (16.0% against 14.1%). The two cancel.

## Reported, not graded

- Each condition alone: ratio ≥ 1.2 only, +0.95% (t 0.71); rank ≥ 50 only,
  +2.41% (t 2.12, ratio 1.18). The rank carries what there is; adding the
  ratio condition removes it.
- Fill: at mid the filtered trade makes +3.58% of width; at bid/ask it
  loses 7.72%. The result sits inside the assumption about the fill.
- Earnings inside the trade (dates held from late 2020): 1,129 filtered
  trades, −1.34%. No earnings inside: 254 trades, +5.87%, t 2.03, ratio
  1.56. Four in five filtered trades with a known date had earnings inside.
- SPY below its 200-day average: 383 trades, +3.50%. Above: 1,512, +0.06%.
- By year: 2022 +2.9%, 2023 +8.7%, 2024 +1.5%, 2025 −5.2%, 2026 +0.6%.
- 29 of 48 names positive.
- Groups, filter on against no filter: the owner's 14 quoted names +0.37%
  against +2.00%; SPY +3.73% (9 trades) against +3.81% (292, ratio 1.63);
  the other stocks +0.85% against +0.28%.
- 21–50 day side run: 3,964 filtered trades, +0.48%, first half +5.31%,
  second half −1.52%.
- 10% wide: +0.61% filtered against +0.98% unfiltered.
- Call spreads (39 names): −8.47% of width filtered, −7.83% unfiltered,
  ratio 0.61. Selling calls on rising stocks loses with or without it.
- Account at 1.5% risk a trade, 30% open-risk cap, 6.3 years: filtered
  +1.3% a year with a worst fall of 24.8%; unfiltered −7.5% a year with a
  worst fall of 50.2%. The cause of the gap was not isolated.

## Reading

The filter does not pass and is not a rule. It worked in the first half
and not in the second, it does not beat the same names unfiltered, and
its profit rests on a few names and on 2022–23.

Two things in the reported cuts could be registered as their own tests,
each on its own gates: the IV rank with no earnings inside the trade, and
SPY alone, where put spreads have cleared 1.5 unfiltered on 292 trades
(t 0.89, so not yet evidence).

## Limits

A survivor list of names listed today. One free source, three entry days a
week, hold to expiry only. The halves are unequal because most names gain
a one-year rank late. 2026 holds 813 of the 1,895 filtered trades.
