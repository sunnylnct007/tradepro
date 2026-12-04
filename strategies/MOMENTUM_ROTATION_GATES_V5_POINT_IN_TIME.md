# Momentum rotation — gates v5: the point-in-time universe (3 Dec 2026)

Committed BEFORE the run. Harness: `backtests/studies/rotation_pit_v1.py`.

## Why

Gates v1, test 4: "the core list has no delisted names, so repeat the main run
on a point-in-time universe before any live money." Result v1 failed G2 (the
engine lost to holding the same names equally); v1.1 was close to a draw
(engine alone 19.1% vs equal-weight 18.8%). Both universes are today's
survivors, and survivors are what an equal-weight hold rewards most. This
test separates momentum from survivorship.

## Data (owner, 3 Dec 2026: free data first, then decide)

* **Membership**: daily S&P 500 member lists, github.com/fja05680/sp500,
  `S&P 500 Historical Components & Changes (Updated).csv` at commit
  `a2430f2af0c79ddf0748e91de11bdeb1616ab5a7`. The last list (2026-08-18) is
  carried forward to today.
* **Prices**: yfinance daily bars (split-adjusted close; `Adj Close / Close`
  as the dividend factor), for EVERY name in every run, the control included,
  so the universe is the only thing that changes between runs.
* **Known gap**: 248 of the 396 names that left the index since 2008 have no
  free price history (acquired, bankrupt, taken private). Share of members
  unpriced: 2008 37%, 2012 30%, 2016 23%, 2019 16%, 2022 8%, 2024 4%. The
  harness reports this per year. Unpriced members cannot be picked or held.
* **Ticker reuse**: a removed name's series is used only if it starts on or
  before 30 days after the name's first day in the index; otherwise it is
  another company and counts as unpriced.
* **Sectors**: GICS from today's Wikipedia list for current members; Yahoo's
  sector (mapped to GICS names) for removed names. Today's sector, not the
  sector at the time — stated, not corrected.

## Universes

* **U1 — primary.** At each rebalance date: names in the index ON THAT DATE,
  priced, with a sector; the 9 most liquid per sector by 60-day median traded
  value known at that date. Today's rule, applied point in time.
* **U2.** Every priced member on that date.
* **C0 — control.** Today's harvest list (`load_universe()`), same yfinance
  data. Shows the survivor result on this data.

Membership filters ELIGIBILITY at a decision only. A holding that leaves the
index is kept until the next decision, as live would.

## Design under test

The decided design (`Params()` defaults: blend of 3/6/12-month returns, top
10, SPY 200-day filter, own 200-day, 4 per sector, 25% vol target, 20%
trailing stop, mid-month). "Engine alone" = 100% allocation, alerts off.
"Account" = defaults (50%, alerts on). Costs 10 bp a side.

Equal-weight hold: each day, the average return of the universe's priced
names that day (U1: the names in U1 at the latest decision).

## Windows

* **Verdict: 2018-01-01 → latest session.** At most 18% of members unpriced.
* 2008-2017: reported, labelled biased (20-37% unpriced). No verdict weight.

## Gates (U1, verdict window)

| # | Test | Pass |
|---|---|---|
| P1 | Engine alone beats the equal-weight hold of U1 (G2 retest) | CAGR engine ≥ CAGR hold |
| P2 | Engine alone beats SPY (G1 retest) | CAGR engine > CAGR SPY |
| P3 | The account's drawdown fits | account worst daily drawdown inside 25% |

* **CLOSE**: if P1's margin is inside ±2.0 points, the verdict is CLOSE, and
  the next step is paid delisted data (owner's rule), not a call either way.
* **Shrinkage, reported**: engine CAGR U1 vs C0. A fall of more than half
  means the v1 edge was mostly survivorship.
* **Data check, reported**: C0 here vs the golden-store run of the same
  universe. More than 5 points apart = data mismatch, no verdict.
* U2, Sharpe, drawdowns, yearly returns: reported for every run, no gate.

Nothing in this file changes after the run. Corrections go in a result file.
