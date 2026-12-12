# TREND_ALLOCATION_V1 — result (12 Dec 2026)

Gates: `TREND_ALLOCATION_GATES_V1.md` (d31dd076). Harness:
`backtests/studies/trend_allocation_v1.py`. Full numbers:
`backtests/trend_allocation_v1_result.json`. Data to 11 Dec 2026; the last
decision is the November month-end.

## Verdict: FAIL for both primary rules (B10 and C10)

| Gate | B10 | C10 |
|---|---|---|
| G1 Sharpe ≥ SPY + 0.20, full and each half | **Fail**: full 0.71 vs 0.50; first half 0.63 vs 0.32; second half 0.79 vs 0.72 | **Fail**: 0.73; 0.65; 0.81 |
| G2 Drawdown ≤ half of SPY's | Pass: −14.6% vs −55.2% | Pass: −14.4% |
| G3 Return within 3 points of SPY | Pass: 7.86% vs 10.53% | Pass: 7.71% |
| G4 Holds with 2008, and with 2022, removed | **Fail**: without 2008 Sharpe 0.78 vs SPY 0.80 | **Fail**: 0.78 vs 0.80 |
| G5 Holds at 6, 8, 12 months | Pass | Pass |
| G6 Costs under 0.3 points a year | Pass: 0.19 | Pass: 0.19 |

The rule does what it is meant to: it cut the worst fall from −55% to −15%
and gave up 2.7 points of return a year. It fails because the Sharpe
advantage over SPY comes from 2008. In the second half (2016–2026) the
margin is 0.07, and with 2008 removed the rule is level with SPY.

## Every variant (after costs, 1 Dec 2005 – 11 Dec 2026 unless stated)

| Variant | Yearly | Sharpe | Worst fall | Sharpe by half | Cash share |
|---|---|---|---|---|---|
| SPY held | 10.53% | 0.50 | −55.2% | 0.32 / 0.72 | – |
| 60/40 SPY/TLT | 8.13% | 0.59 | −31.1% | 0.57 / 0.60 | – |
| **A: four assets held equally, no trend** | **10.31%** | **0.76** | −26.8% | 0.68 / 0.83 | 0% |
| B10 (primary) | 7.86% | 0.71 | −14.6% | 0.63 / 0.79 | 29% |
| C10 (primary) | 7.71% | 0.73 | −14.4% | 0.65 / 0.81 | 29% |
| B6 / C6 | 8.72% / 8.38% | 0.84 / 0.84 | −13.7% | 0.76 / 0.91 | 33% |
| B8 / C8 | 8.34% / 8.08% | 0.78 / 0.79 | −13.7% / −13.2% | 0.66 / 0.90 | 30% |
| B12 / C12 | 7.97% / 7.78% | 0.72 / 0.74 | −12.4% | 0.61 / 0.83 | 29% |
| BE / CE (200-day) | 8.47% / 8.21% | 0.78 / 0.80 | −14.6% / −14.4% | 0.75 / 0.82 | 29% |
| BF / CF (no gold, from Sep 2003) | 7.37% / 6.96% | 0.61 / 0.60 | −17.5% | 0.69 / 0.53 | 28% |

14 variants and 2 benchmarks were run; all are above.

## What the table says

- **Holding the four assets equally, with no trend rule, beat every trend
  variant on return, with a Sharpe (0.76) in the middle of them.** Most of the gain
  over SPY comes from owning bonds and gold beside equities, not from the
  trend signal. The trend signal's contribution is the smaller fall
  (−15% against −27%), bought with about 2.4 points of return a year.
- **Gold carries it.** Without gold the Sharpe is 0.61, and in the second
  half 0.53 against SPY's 0.67.
- Inverse-volatility weights, the 200-day average and shorter lookbacks all
  land within noise of each other; the 6-month version looks best and is
  not selected, as registered.

## Signals at the November month-end

SPY held (25%); QQQ, TLT and GLD below their 10-month averages; 75% cash.

## Stress inputs alone (reported, from March 2008, 224 months)

| Input | Months on | SPY next month, on / off | Worst next month, on / off |
|---|---|---|---|
| HYG÷IEF below its average | 31% | +0.50% / +1.26% | −16.5% / −8.8% |
| IEF÷SHY below | 45% | +0.86% / +1.15% | −16.5% / −12.5% |
| UUP above | 60% | +0.82% / +1.33% | −16.5% / −8.4% |
| SMH÷QQQ below | 44% | +0.94% / +1.09% | −16.5% / −12.5% |

All four are on at the November month-end. The credit input (HYG÷IEF)
separates the months most. None was graded, and four inputs over one
sample will show some separation by chance.

## What the sample cannot show

- Five crises. The verdict turns on one of them.
- The 2002 bear market: TLT and SHY did not exist until it was nearly over.
- Bonds as the safe asset failed once here (2022). A period where bonds and
  equities fall together for years is not in the sample.
- Data check: SPY's monthly returns differ from the golden store by at most
  0.32% in any of 238 months.

No paper-trading plan follows, because G1 and G4 failed.
