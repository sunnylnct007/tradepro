# MARKET_DIP_TIMING_V1 — result

**Verdict: FAIL, 1 of 5 gates.** Holding cash until SPY was 5% or more below its 50-day average, then buying
the comfortable names, bought dearer than buying each month as the cash arrived. The dips were real, but the
basket had usually risen further while the cash waited. Gates: `strategies/MARKET_DIP_TIMING_V1.md` (d2280511), written first.

Run 19 Dec 2026. 15 trend-lane names, equal weight, dividends included, golden bar store. 240 monthly units of
cash, January 2007 to December 2026. The basket returned 16.3% a year over the period. Cash earns nothing while it waits.

## Gates

| Gate | Test | Result | Pass |
|---|---|---|---|
| M1 | at least 20 separate weak-market buy days | 52 buy days | yes |
| M2 | mean outcome per unit above 0, t at least 2.0 | -5.25%, t -0.21 | no |
| M3 | mean above 0 in both halves | -4.54% / -5.97% | no |
| M4 | no single buy day above 40% of the summed gain | summed gain is not positive | no |
| M5 | waiting ends with more than buying now | -4.39% against buying now | no |

## What the numbers say

- **Waiting paid 5.25% more for the basket on average.** 34% of the monthly units bought cheaper by waiting; 66% bought dearer.
- **The wait was long.** Median 99 sessions (about five months), longest 490 (almost two years). Every unit was bought in the end.
- **The long waits did the damage.** Cash that arrived shortly before a dip gained 1% to 15%. Cash that had waited
  through a long rise lost far more: the 24 units bought on 8 Feb 2018 paid 13.8% more on average, the 21 units
  bought on 21 Jan 2022 paid 16.6% more, the 23 bought on 15 Oct 2014 paid 9.3% more.
- Both halves agree: -4.54% before 2017, -5.97% since (28% of units better by waiting since 2017).
- The t-value is small (-0.21) because most buy days hold one unit with a small gain and a few hold many units with a large loss. The loss per unit of cash is the figure that matters, and it is negative in every version below.

## Reported, not graded

| Version | Mean outcome per unit | Units better by waiting | Median wait (sessions) | Ends against buying now |
|---|---|---|---|---|
| SPY 5% below its 50-day (graded) | -5.25% | 34% | 99 | -4.39% |
| SPY 3% below its 50-day | -2.28% | 39% | 44.5 | -1.29% |
| SPY 8% below its 50-day | -9.47% | 30% | 211.5 | -7.99% |
| SPY below its 200-day | -4.00% | 29% | 64 | -2.84% |
| 5%, wait at most 6 months | -3.78% | 32% | 99 | -3.48% |
| Half now, half on 5% weakness | -2.63% | 34% | 99 | -2.20% |

- Deeper thresholds were worse, not better: the deeper the dip waited for, the longer the wait and the higher the price by then.
- At the 8% threshold one unit in 240 was never bought; the longest wait was 999 sessions.
- Units waited 0.52 years on average. Cash would have had to earn about 10% a year to make waiting break even.

## How this sits with DEEP_PULLBACK_V1

Both hold. A weak-market day is a better day than average to buy (+0.52 points over the next 20 sessions).
It is still not worth holding cash for: over the five months a unit waited on average, these names rose more than the dip gave back.

## Limits

- The 15 names are today's choice, so the basket's 16.3% a year is flattered. Both arms buy the same basket,
  but a basket that rose less would make waiting cheaper. On a weaker set of names the loss from waiting would be smaller.
- Cash earns nothing here. At a 4% cash rate the graded version would still be about 3 points behind per unit.
- One rule for weakness (SPY against its averages) was tested. A rule that reads the name itself, or volatility, was not.
- Monthly units from the same waiting spell share a buy day, so the 240 units are not independent; 52 buy days are the real sample.
