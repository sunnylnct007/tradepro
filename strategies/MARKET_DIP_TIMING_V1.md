# MARKET_DIP_TIMING_V1 — with money to add to names we are comfortable with, does waiting for market weakness beat buying now?

19 Dec 2026. Follows DEEP_PULLBACK_V1 (the day mattered, the fallen name did
not). Owner: "yes go on and we dont need to run it for whole universe of
symbols but to names we are comfortable with". Gates written before the test
produced a number.

## Seen before writing this

- DEEP_PULLBACK_V1: deep falls beat the name's own average by +0.52 points
  over 20 sessions, more when SPY was below its 200-day.
- On the 15 names, the 20 sessions after SPY had fallen more than 8% in 20
  sessions returned +2.1% and +3.8% in the two halves, against about +1.2%
  on ordinary days.
- SELLOFF_PLAYBOOK_V1 (10 Nov 2026): buying sector sell-offs had no edge
  against the same stock on quiet days (+0.36 points at 20 sessions).

None of those counts the cost of waiting in cash for the weak day. This test does.

## The question as a decision

One unit of cash arrives on the first session of every month, 2007–2026, to
be put into an equal-weight basket of the comfortable names.

- **Buy now (baseline):** buy the basket at that day's close.
- **Wait for weakness (tested):** hold the cash until the first close on
  which **SPY is 5% or more below its 50-day average**, then buy the basket
  with everything waiting. Cash earns nothing while it waits.

For each monthly unit, the outcome is how much cheaper or dearer the basket
was when "wait" bought than when "buy now" bought, dividends included:
`buy-now price ÷ wait price − 1`. Positive means waiting bought more shares.
A unit still waiting at the end is valued at the last close.

## Names

**The 15 trend-lane names** (AAPL, XOM, PG, ACN, MSFT, JNJ, KO, WMT, COST,
JPM, CVX, HD, V, MA, MRK), golden bar store. They are today's choice, so their
returns are flattered; both arms buy the same basket, so that cancels in the
comparison. A rising basket makes waiting costlier, which works against the
tested rule, not for it.

## Gates — all must hold

| Gate | Test |
|---|---|
| M1 | At least 20 separate weak-market buy days |
| M2 | Mean outcome per monthly unit above 0, t at least 2.0 (one observation per buy day of the waiting arm) |
| M3 | Mean above 0 in both halves (units arriving before and from 1 Jan 2017) |
| M4 | No single buy day carries more than 40% of the summed gain |
| M5 | Waiting ends with more basket shares than buying now over the whole period |

## Reported, not graded

- Thresholds of 3% and 8% below the 50-day; SPY below its 200-day average.
- A patient version: wait at most 6 months, then buy anyway.
- How long units waited (median, longest) and the share never bought.
- A half-and-half version: half of each unit now, half on weakness.
- The cash yield that would have made waiting break even.
