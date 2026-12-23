# CHART_CHECKS_SPREAD_LOSS_V1: do the chart checks reduce spread losses? Pass marks

Registered 23 Dec 2026, before the run. Owed by TRADE_LIST_V2.md: "repeat it independently on TradePro's own
bars before the 29 Jan review, using the full universe and any earlier years, and register the result. If
TradePro's numbers disagree, report that instead of changing the checks."

Whatever this finds, the TRADE_LIST_V2 checks do not change before 29 Jan 2027. The result goes on the review list.

## Question

On TradePro's own daily bars, does a credit spread placed on a day that passes a chart check lose less, held to
expiry, than one placed on a day that fails it?

## Data

- Daily bars from the golden store, split-adjusted closes, for every name in the spread scan universe on
  23 Dec 2026 (136 names). These are today's surviving names; the result carries that limit.
- Every year the store holds. A test date needs 252 earlier sessions.
- A second window, Jan 2022 to Nov 2026, for a like-for-like comparison with the assistant's test.

## The trade on each test date

- One test date every 5 sessions per name. Only closes up to that date are used to decide pass or fail.
- 17 sessions to expiry, held to expiry. No early exit. No option prices.
- Short strike one normal move away: the 60-day daily volatility times the square root of 17. Width 5% of price.
- Loss = the share of the width lost at the expiry close (0 to 1). Puts below the price, calls above it.

## The checks (TRADE_LIST_V1's definitions)

Swing point: a close that is the highest or lowest of the 4 sessions before it and up to 4 after it (at least
2 after), over the last 75 closes.

| Id | Check | Side |
|---|---|---|
| C1 | Latest swing low above the one before | put |
| C2 | Close above the 50-day average | put |
| C3 | Close at least 5% below the highest close of the last 12 months | put |
| C4 | C1 and C2 and C3 together | put |
| C5 | Latest swing high below the one before, close below the 200-day, above the 20-day, and between 4% below and 3% above the 50-day | call |
| C6 | 30-day volatility over 1.5 times its own one-year median | put |

## The statistic

Average loss on days that pass minus average loss on days that fail, in points of width. The 95% range comes
from resampling calendar months with replacement (2,000 draws, fixed seed), because test dates in one month
share the same market.

## Pass marks, fixed now

A check **reduces losses** only if both hold over the full period:

- G1: the upper end of the 95% range of (passes minus fails) is below zero.
- G2: the difference is negative in each half of the period, split at the middle test date.

Otherwise it does not. A check with under 300 passing or 300 failing rows is "not enough data".

## Agreement with the assistant's test

On the Jan 2022 to Nov 2026 window, a row **agrees** when the assistant's difference (its passes minus its
fails) lies inside TradePro's 95% range for that check. Its figures: C1 +0.5, C2 +0.3, C3 +0.4, C4 +1.2,
C5 +1.6, C6 -3.8 points.

## Also reported, no pass mark

Average put-spread loss by strike distance: 0.5, 0.75, 1.0, 1.25 and 1.5 normal moves (assistant: 18.2%,
12.4%, 8.3%, 5.4%, 3.4%).

## Limits

Surviving names only. Expiry only. No option prices, so this measures losses, not profit. C6 was found on the
assistant's data, not this data, so this run is a first outside check of it.
