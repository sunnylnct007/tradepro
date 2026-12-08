# QUALITY_SHOCK_RECOVERY_V1 — buying strong large caps after a hard fall (pre-registered 8 Dec 2026)

Committed BEFORE any run. Shares only; no options are modelled.
Harness (to be written against this file): `backtests/studies/quality_shock_recovery_v1.py`.

## The question

After a fundamentally strong large cap falls hard on earnings or news, does
buying it beat (a) the same names bought on ordinary days, and (b) SPY?

## What is already known (context, not a gate)

This is the fourth test of this idea. The earlier three:

| Study | Trigger | Result |
|---|---|---|
| `earnings_recovery_v1` (Aug 2026) | earnings drop, held 120 sessions | recovered +17%, 65% positive, but 7.1 points BEHIND the same stock bought on a random day |
| `QUALITY_EARNINGS_GATES_V1` (29 Aug) | the same, quality names only | pre-registered; 4 annual EPS points a name limited it to 2023–26. No result file was committed |
| `NEWS_SHOCK_GATES_V1` (4 Oct) | one-day drop ≥ 8% above the 200-day | FAILED: +0.91% excess at 10 days (gate +1.50%), worst −78% |

All three ran on today's survivor list. What is new here: the point-in-time
universe, a volume condition, three entries including two that wait for the
fall to stop, holds up to 250 sessions, and a non-quality arm.

## Data

* **Universe and prices**: as `MOMENTUM_ROTATION_GATES_V5_POINT_IN_TIME.md`.
  S&P 500 members on each date (fja05680 list, same commit), yfinance daily
  bars. An event counts only if the name was a member on the shock day.
* **Known gap, carried with every number**: members with no free price
  history — 37% in 2008, 23% in 2016, 16% in 2019, 8% in 2022, 4% in 2024.
  Those are mostly names that were acquired or failed, and the names that
  never recovered are the likeliest to be missing. The gap flatters the
  strategy. The harness reports it per year.
* **A name whose prices stop while held** (delisted, acquired): the position
  is closed at the last price held and the event is listed.
* **Earnings dates**: TradePro's earnings store. An event with no earnings
  history for that name in that year is tagged UNKNOWN, not NEWS.
* **Fundamentals: no point-in-time source is held.** Free statements give
  about four annual periods a name, restated. So the quality test runs on a
  proxy and a short window (below), and is labelled as such.

## The shock

On session `t`, for a current member:

    close[t] / close[t−1] − 1 ≤ −8%   OR   close[t] / close[t−3] − 1 ≤ −12%
    AND volume[t] ≥ 2 × the mean volume of the 20 sessions before t

One event a name per 20 sessions: the first session that qualifies.
Pre-shock close = `close[t−1]` (one-day trigger) or `close[t−3]` (three-day).
Tag: EARNINGS if a report falls within ±1 session of `t`; NEWS otherwise;
UNKNOWN as above.

## The slow fall (arm D, added before any run, 8 Dec 2026)

The owner's own example is not a one-day shock: a strong company that has
drifted down and "will bounce back". So a second trigger is tested beside the
shock, with its own verdict:

    close[t] ≤ 0.80 × the highest close of the 252 sessions ending at t
    (first session at or below; one event a name per 120 sessions)

A deeper band, ≤ 0.70 ×, is reported. Pre-fall level = that 252-session high.
"Target exit" for arm D = the first close at or above 0.95 × that high.
Entries E1, E2 and E3 are defined from `t` exactly as for a shock.

## Quality (proxy)

From the latest ANNUAL statement whose fiscal year ended at least 90 days
before `t` (so it had been published): diluted EPS > 0, operating margin
≥ 15%, free cash flow > 0. All three = QUALITY. Any failed = NON-QUALITY.
No statement that old = UNRATED. This is annual, not trailing-twelve-month,
and restated, not as first reported. Expect coverage from about 2023 only.

## Entries and exits

| | |
|---|---|
| E1 | the open of `t+1` |
| E2 | the first close after `t` that is above the highest close of the 10 sessions before it (a new 10-day closing high), within 60 sessions of `t`; else no trade |
| E3 | the close of `t+20`, only if it is above the low of session `t` |
| Hold | 60, 120 and 250 sessions from entry |
| Target exit | the first close at or above the pre-shock close, else the hold limit |
| Stop | none; or the first close below (low of `t`) × 0.95 |

Costs: 10 basis points a side.

**Primary cell — the only one the gates are read on: E1, 120 sessions, no
target, no stop**, for the shock; and for arm D, **E2 (wait for a new 10-day
closing high), 250 sessions, no target, no stop** — a slow fall has no single
day to buy the morning after, and the claim is about waiting. Every other
cell is reported and none can be substituted after the run.

## Controls

* **Random dates**: for each event, the same name's mean return over the same
  number of sessions from every member-day in the verdict window that is not
  within 20 sessions after one of its own shocks. Excess = event − that mean.
* **SPY** over the same dates.
* **Non-quality shocks**, same trigger.

## Windows

* **Verdict: shocks from 2018-01-01**, as V5 (at most 18% of members unpriced).
* 2008–2017: reported, labelled biased, no verdict weight.
* Halves of the verdict window: split at its midpoint by date.

## Gates

Read on the primary cell, verdict window.

| # | Test | Pass |
|---|---|---|
| S0 | Events | ≥ 300 |
| S1 | Mean excess over the random-date control at 120 sessions | ≥ +3.0 points |
| S2 | t-statistic of the monthly means of that excess (events grouped by entry month) | ≥ 2.5 |
| S3 | Mean excess positive in each half | both |
| S4 | 10th percentile of event returns no worse than the 10th percentile of the control's | true |
| Q1 | QUALITY shocks beat NON-QUALITY shocks at 120 sessions | by ≥ 2.0 points |

* **The shock and arm D are separate verdicts.** Each is read on its own
  primary cell with the same six gates (for arm D, read "250 sessions" where
  the table says 120). One passing does not carry the other.
* **S0–S4 are run first on ALL events** (no quality filter). That is the test
  the data supports back to 2018.
* **S0–S4 and Q1 are then run on QUALITY shocks** over whatever window the
  proxy covers. S0 there is very likely to fail on count; if it does, the
  quality verdict is NOT TESTABLE ON FREE DATA and the decision is whether to
  buy point-in-time fundamentals, not a pass or a fail.

## Reported, no gate

By sector; by drop size (−8 to −12%, −12 to −20%, worse); by SPY above or
below its 200-day on `t`; EARNINGS vs NEWS vs UNKNOWN; the share that
regained the pre-shock close within 250 sessions and the distribution of
sessions taken; **the names that never regained it, listed**; unpriced share
per year; every entry × hold × exit cell.

For arm D, two further figures, because "it will bounce back" is a claim
about the bad cases as much as the average: the share of events still below
their entry price after 250 sessions, and the mean further fall from entry to
the lowest close while held.

## Prediction, recorded before the run

S1 fails on all shocks. The two earlier controlled tests put the excess at
−7.1 points (120 sessions) and +0.91% (10 sessions); a volume condition and a
point-in-time universe are not obvious reasons for that to reach +3. E2 is
where I could be wrong: waiting for a new 10-day high removes the names still
falling, which is the population the −78% worst case came from.

## What follows

* All of S0–S4 pass on all shocks → pre-register a paper sleeve; then decide
  on paid fundamentals for Q1.
* S1 or S2 fails → the idea is closed for shares. It is not re-run with
  different thresholds.
* A cell other than the primary looks good → it is a lead for a NEW
  pre-registration, tested on data after 8 Dec 2026, never adopted from here.

Nothing in this file changes after the run. Corrections go in a result file.
