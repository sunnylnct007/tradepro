# SPREAD_MOMENTUM_BREAKEVEN_V1 — does 6-month momentum lower what a put spread costs? (pre-registered 8 Dec 2026)

Committed BEFORE any run. No option prices are used or modelled.
Harness (to be written against this file): `backtests/studies/spread_momentum_breakeven_v1.py`.

## Why

The owner's reviewing agent sampled 40 large caps weekly over about four
years (7,605 setups) and reported:

| Group | Ended below the short strike | Break-even credit, share of width |
|---|---|---|
| All | 17.7% | 12.8% |
| Top quarter by 6-month momentum | 15.1% | 10.6% |
| Bottom quarter | 18.0% | 13.2% |
| Price > 50-day > 200-day | 18.8% | 13.6% |

A 17% lower break-even would matter: it is the difference between a market
credit that clears 1.5× and one that does not. But the sample is today's
large caps, weekly setups whose 21-day lives overlap three deep, one
four-year period, and no significance test. This file tests the same claim
on a point-in-time universe over a longer period, with the overlap handled.

The break-even needs no option price: it is the average amount the spread
pays out at expiry, as a share of its width. A credit above it makes money
on average; below it loses.

## Data

Universe and prices as `MOMENTUM_ROTATION_GATES_V5_POINT_IN_TIME.md`: U1,
the 9 most liquid S&P 500 members per sector on each date, yfinance daily
bars. The unpriced-member gap applies and is reported per year (it removes
failed names, which lowers every group's break-even; the comparison between
groups on the same dates is less affected than any level).

## The setup

Every Wednesday close `t` (the previous session if Wednesday is shut), for
every U1 name with 252 sessions of history:

* `sd` = the standard deviation of the last 60 daily log returns × √21: one
  21-session standard deviation of price, as a fraction.
* Short strike `K = close × (1 − 0.85 × sd)`; width `W = close × 0.5 × sd`.
* Payout at the close 21 sessions later: `min(max(K − close[t+21], 0), W) ÷ W`.
* Breach = `close[t+21] < K`.
* Momentum = `close[t−21] ÷ close[t−126] − 1`. Names are ranked on each date
  and cut into quarters across that date's U1.
* Uptrend = `close > EMA50 > EMA200` at `t`.

A group's break-even = the mean payout of its setups.

## Windows

* **Verdict: setups from 2018-01-01.** Halves split at the midpoint by date.
* 2008–2017: reported, labelled biased, no verdict weight.

## Gates

`D` = break-even of ALL setups on a date − break-even of that date's TOP
momentum quarter. Because lives overlap, `D` is averaged by calendar month of
entry and the test is on the monthly series.

| # | Test | Pass |
|---|---|---|
| B0 | Months in the verdict window | ≥ 90 |
| B1 | Top quarter's break-even is lower than ALL's | by ≥ 10% of ALL's break-even |
| B2 | t-statistic of the monthly means of `D` | ≥ 2.5 |
| B3 | Mean of `D` positive in each half | both |
| B4 | Top quarter's break-even is lower than the bottom quarter's | true |
| B5 | The top quarter's worst calendar year (mean payout) is no worse than ALL's worst year | true |

B1 asks for 10%, not the 17% reported, so that a real but smaller effect
still counts. B5 is there because momentum names fall hardest when momentum
turns; a filter that lowers the average and raises the worst year is not the
filter wanted for a short put.

## Reported, no gate

All four quarters; the uptrend filter against ALL (the reviewing agent found
it slightly worse); breach rates; by year; by SPY above or below its 200-day;
the 2008–2017 window; unpriced share per year.

## Prediction, recorded before the run

B1 and B4 pass, B2 is close, and B5 is the most likely to fail. Momentum is
one of the better-documented effects in shares, so a lower average payout is
plausible; 2022 and March 2020 are where I expect the top quarter to give it
back.

## What follows

* All gates pass → the momentum quarter becomes a RANKING input on the spread
  list (shown, with this evidence), and stays the gated arm of
  `SPREAD_REAL_CHAIN_GATES_V2.md`. It does not become a filter until that
  study scores on real quotes.
* B1 or B2 fails → the reported 17% was the sample. The spread list is
  unchanged and V2's arm M is read with that on record.
* Only B5 fails → shown as a ranking with the worst-year figure beside it.

Nothing in this file changes after the run. Corrections go in a result file.
