# SPREAD_BACKTEST_V2 — strike × stop grid (pre-registered 4 Dec 2026)

Written BEFORE any V2 result was computed. V1 (`SPREAD_BACKTEST_GATES_V1.md`)
FAILED: the short strike below support earned 7.6% of width, and the stop (a
close below support, still above the strike) bought back trades that were never
in danger. V2 tests where the strike and the stop go, as one grid, decided in
advance.

## Unchanged from V1

Data, universe (income seed + momentum non-semis, today's lists, same bias),
the entry trigger, one spread per name, width (4.44% of price on the traded
grid), the monthly 30–45 DTE expiry, the credit model (Black–Scholes on HV × the
name's IV/HV ratios; primary = IV/HV adjusted, HV-only also reported), costs,
the 50% take-profit, the exit at 5 sessions left, expiry at intrinsic, the
random-day baseline (same geometry as shares of spot, the same stop rule, same
half), halves split at the calendar midpoint, and the FOMC/CPI split.

## The grid: 5 placements × 3 stops = 15 cells

Short-strike placement (traded strike grid, puts below spot only):

| code | placement |
|---|---|
| `d20` | the strike whose put delta (model σ, entry day) is closest to −0.20 |
| `d30` | the strike whose put delta is closest to −0.30 |
| `support` | the strike nearest the range bottom (above or below it) |
| `cr15` | the strike FARTHEST from spot whose spread credit (model, before costs) is ≥ 15% of width |
| `cr20` | the same, ≥ 20% of width |

If no strike below spot meets a credit placement, there is no trade (counted).
Long strike = short − width, as V1.

Stop:

| code | stop |
|---|---|
| `support` | a close below the entry-day range bottom (V1's stop) |
| `strike` | a close below the short strike |
| `none` | no stop; take-profit, time exit or expiry only (loss capped at width) |

## PASS, per cell (primary model)

All V1 criteria, unchanged:
1. n ≥ 30 in each half (else INCONCLUSIVE);
2. mean credit ≥ 1.5 × break-even (mean exit debit) in BOTH halves;
3. mean edge per trade > 0 in both halves;
4. the trigger beats its random-day baseline over the full history and in each half.

Added because 15 cells are tried, so one may pass by luck:
5. full-history edge t-statistic ≥ 2.0.

The report lists every cell, passing or not. A single passing cell is reported
as "passes in a 15-cell search", and its neighbours (same placement, other
stops; same stop, other placements) are shown next to it. If none passes, V2
FAILS.

## Limits

As V1: modelled prices, daily-close exits, earnings not excluded, survivor and
momentum bias in today's lists. Credit placements use the model's own credit,
so they choose strikes by the model's skew (the two-band IV/HV ratio), not a
traded chain.
