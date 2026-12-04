# Momentum rotation — result v5: the point-in-time universe (4 Dec 2026)

Gates: MOMENTUM_ROTATION_GATES_V5_POINT_IN_TIME.md, committed at `3c20ef14`
before the run. Harness: `backtests/studies/rotation_pit_v1.py`. Log:
`backtests/rotation_pit_v1_result.json`.

## Verdict: FAIL

On the names that were actually in the S&P 500 at each decision, the decided
design loses to holding the same names equally and to SPY, by more than the
±2-point "close" band. Paid delisted data cannot reverse this; see the last section.

| Gate (U1, 2018 → 3 Dec 2026) | Result |
|---|---|
| P1 engine alone ≥ equal-weight hold of U1 | **FAIL**: 11.5% vs 13.8% (−2.3 pts) |
| P2 engine alone > SPY | **FAIL**: 11.5% vs 13.7% |
| P3 account drawdown inside 25% | PASS: −13.0% |
| Data check: survivor list, free data vs golden store | 0.5 pts apart (limit 5) |

## The one table that matters

Same engine, same years (2018 → now), same price source. Only the stock list
changes.

| Stock list | Engine alone | Equal-weight hold | Engine Sharpe | Engine worst drawdown |
|---|---|---|---|---|
| C0: today's harvest list (survivors) | **23.6%** | 21.2% | 1.11 | −26.5% |
| U1: 9 most liquid per sector among members AT THE TIME | **11.5%** | 13.8% | 0.64 | −23.1% |
| U2: every priced member at the time | 8.6% | 12.0% | — | −25.5% |
| SPY | 13.7% | | 0.77 | −33.7% |

**Survivorship shrinkage: −12.1 points a year,** more than half of the
survivor result. That crosses the gates' own threshold for "the v1 edge was mostly
survivorship".

## All runs (CAGR; drawdown is the strategy's)

| Run | 2018-now | 2008-2017 (biased) | 2008-now |
|---|---|---|---|
| U1 engine alone | 11.5% / −23.1% | 8.9% / −21.8% | 10.5% / −23.2% |
| U1 account (50%, alerts) | 5.7% / −13.0% | 4.7% / −11.9% | 5.4% / −12.6% |
| U1 equal-weight hold | 13.8% / −36.4% | 11.0% | 12.4% / −51.8% |
| U2 engine alone | 8.6% | 6.0% | 7.7% |
| C0 engine alone | 23.6% | 13.3% | 18.4% |
| SPY | 13.7% | 8.6% | 11.0% |

The engine's drawdown is about a third smaller than the hold's or SPY's
(−23% vs −36% / −34% from 2018). That is the only thing it still does: it
behaves as a risk reducer, at a lower Sharpe than SPY (0.64 vs 0.77), so it is
not a better risk-adjusted holding either.

## Data, and what it can and cannot change

* 608 names priced. Unpriced share of members, by year: 2008 40%, 2012 32%,
  2016 25%, 2018 20%, 2020 15%, 2022 10%, 2024 6%. These are slightly higher than the
  gates file's pre-run estimate, because the reuse filter below removes some
  series.
* 52 removed-name series were dropped as ticker reuse (the series starts more
  than 30 days after the name joined, or after the download start for older
  members). Some are genuine reuse (FB, S, H); a few may be real gaps.
* A first run judged reuse against the name's first day in the index even
  for members from before the 2006 download start. That wrongly dropped 107 series.
  Fixed before this result. The verdict did not change (−2.32 before and after).
* **Can paid delisted data reverse it?** The missing names are failures, which
  lower the hold, and takeovers, which usually raise it. To flip P1, the 2018-now
  hold would have to lose more than 2.3 points a year from names that are at most 20%
  of members, and fewer than 10% after 2021. It would also need the engine not to lose
  the same names. Not plausible enough to pay for; the owner's rule
  (paid data only when CLOSE) does not trigger.

## What this means for the live paper sleeve

The rotation's backtest edge was the stock list, not momentum. The paper sleeve
(since 16 Nov) is a forward record of a design that now has no backtest
support. Keeping or stopping it is the owner's decision; nothing here changes
it automatically.
