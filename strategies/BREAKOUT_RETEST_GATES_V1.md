# BREAKOUT_RETEST_GATES_V1 — day classifier + breakout-retest, 5-minute bars

Written 16 Dec 2026, before any result was computed. Source: the owner's
intraday spec of 16 Dec. No signal, alert or screen is built unless it passes.

## Data

- Stored 5-minute regular-hours bars, 1 Dec 2025 – 16 Dec 2026, for the spec's
  45 names plus QQQ. Names with a short history are used for the sessions they
  hold. A session needs at least 75 bars for the name, its group leader and QQQ.
- A name whose daily and 5-minute prior closes differ by over 2% that day is
  skipped (split or bad bar).
- **Biases, stated now:** the list was chosen in Dec 2026, so it holds names
  that did well this year and flatters longs. Every result is therefore also
  shown less the average of all names over the same minutes ("excess").

## Day classifier, on every completed bar from 10:30 New York

Checks, each +1 / −1 / 0: (1) QQQ against its prior close; (2) QQQ's last three
closes all above / below session VWAP; (3) group leader's close above / below
its first 30-minute range; (4) group leader against its VWAP.
**Not testable:** news and intraday VIX (no history) and the macro mode.
So: 4 of 4 = trend, 3 of 4 (none opposed, or one) = lean, else range. Four or
more QQQ crosses of VWAP in the last 24 bars = range.

## Setup (long; the short is the exact mirror, graded separately)

1. The stock's move from its prior close is positive and at least 2× QQQ's.
2. Base: the 18 bars before the breakout, all after the first hour; high–low at
   most 1.5% of price; contains VWAP; mean volume at most 50% of the first hour's.
3. Breakout bar: closes above the base high and VWAP on at least 2× the mean
   volume of the 20 bars before it.
4. Entry from the next bar. **A (primary, as written): limit at the base high.
   B (secondary, as in the spec's worked example): limit at the breakout bar's
   close.** Filled only if a bar trades THROUGH the limit. Cancelled by a close
   beyond EMA 20, by a down bar on over 0.6× breakout volume, or at 15:15.
5. Stop: 0.1% below the lower of base high and EMA 20 at entry. Skipped if
   wider than the 14-day ATR.
6. T1: nearest of prior-day high, 60-session swing highs, 200-day average above
   entry; none above = 1.5R. Skipped if T1 is under 1.5R. Whole position out at T1.
7. Exit: stop touched, or a close beyond EMA 20 → next bar's open; else flat at
   the 15:55 bar's close. Stop before target inside one bar; no target on the fill bar.
8. At most 3 entries a name a day, no entry after 15:15.
9. Costs: 0.05% on every market exit, 0.01% commission a round trip.

## Marks (the owner's, unchanged)

On trend + lean days, for each of A-long, B-long, A-short, B-short:
mean above **+0.25R** in the full period and in each half (to 15 Jun, from
16 Jun); win rate at T1 at least **45%**; at least **60** trades; worst month no
worse than **−3R**; trend days beat range days by at least **0.2R**.
Added: mean **excess** return above zero, and t at least 2 clustered by day,
since four versions are tried. All must hold. Fewer than 60 trades = not proven.

## Second question: trim now, or wait for a rejection?

When a name up 2% or more first sees a trend-up verdict that day (10:30–15:00):
sell at the next bar's open, or at the open after the first close below EMA 20
(15:55 at the latest). Measure waiting minus selling now, in %. One observation
per name per day. **Waiting wins** only if the mean is above zero in both halves
with t at least 2 clustered by day. Lean and range days are shown beside it.

## Amendment, 16 Dec 2026 — after the first run, which FAILED on all four

The first run could not see the spec's own MU example, because that session's
5-minute volumes join two sources with units about ten times apart. A session
is now dropped when its bars come from more than one source, or when median
volume steps by over 6× between neighbouring half-hours (the first and last
half-hour aside). About 2% of sessions. No rule or mark changed.
