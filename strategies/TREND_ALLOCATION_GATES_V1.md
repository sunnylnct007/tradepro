# TREND_ALLOCATION_V1 — pre-registered gates (12 Dec 2026, before any result)

Owner spec v0.2 of 12 Dec 2026: a monthly trend-following core across
equities, bonds and gold. This file covers sections 1, 2, 3 and 6 of the
spec (the core test and the stress inputs). The account risk budget
(section 4) and the option positions (section 9) concern the owner's own
book and are not in this repository. Harness:
`backtests/studies/trend_allocation_v1.py`. Test only. A pass earns a
paper period and an independent code review, never live money.

Prior evidence in the spec (two first passes by another agent) is context
and carries no weight here.

## Data

- SPY, QQQ, TLT, GLD, with SHY as cash. Yahoo daily adjusted closes (total
  return), downloaded 12 Dec 2026; a research cache, labelled. SPY's monthly
  returns are compared with the golden bar store over the overlap and the
  largest gap is reported.
- Common start: GLD first traded on 18 Nov 2004, so with a 12-month
  lookback the first signal is at the end of November 2005. **Every
  four-asset variant runs from 1 Dec 2005**, so all lookbacks cover the same
  dates. The variants without GLD run from 1 Sep 2003 (TLT and SHY start
  July 2002).
- **The 2002 bear market cannot be tested**: TLT and SHY did not exist until
  it was almost over. The sample holds 2008, 2011, 2018, 2020 and 2022.

## Rules

- Signal at each month-end close: the asset's total-return close against
  the average of its last N month-end closes (the current one included).
- The new weights take effect at the close of the next session.
- Rebalanced to target every month. Costs: 5 basis points on each unit of
  weight traded. Every variant is reported with and without costs.

| Id | Rule |
|---|---|
| A | 25% each of SPY, QQQ, TLT, GLD, rebalanced monthly |
| **B10** | 25% in each asset while above its 10-month average, else that 25% in SHY (**primary**) |
| **C10** | as B, weights in proportion to 1 ÷ 12-month volatility of daily returns (**primary**) |
| B6, B8, B12, C6, C8, C12 | the same with other lookbacks (sensitivity, not selection) |
| BE, CE | signal: month-end close above the 200-day average of daily closes |
| BF, CF | B10 and C10 with three assets, no GLD (from Sep 2003) |

Benchmarks: SPY held; 60% SPY / 40% TLT rebalanced monthly. 14 variants and
2 benchmarks in all; every one is reported (G7).

## Gates, applied to B10 and to C10 separately

Sharpe is the mean daily return less SHY's, annualised. Halves split at the
midpoint date. SPY is measured over the same dates.

| # | Gate |
|---|---|
| G1 | Sharpe at least SPY's + 0.20, over the full period and in each half |
| G2 | Worst drawdown (daily closes) no more than half of SPY's |
| G3 | Yearly return no more than 3 points below SPY's |
| G4 | With Oct 2007–Mar 2009 removed, and separately with 2022 removed: yearly return above zero and Sharpe still above SPY's |
| G5 | G1 (full period), G2 and G3 also hold at the 6-, 8- and 12-month lookbacks |
| G6 | Costs change the yearly return by less than 0.3 points |

PASS for a rule needs G1–G6. The spec's G4 says "still positive"; it is
fixed here as the two conditions in the table.

Reported beside the gates and not graded: the same gates against the 60/40
benchmark; BF and CF, to show what gold contributes; the share of months
each asset was held; the current signals.

## Stress inputs (spec section 3), reported only

Each input alone, at month-end, 10-month average: HYG÷IEF below, IEF÷SHY
below, UUP above, SMH÷QQQ below. For each: the share of months it was on,
and SPY's mean return and worst return in the following month when on
against when off (from 2008, when HYG and UUP have a year of history). No
sizing rule is tested: the spec asks for the inputs alone first.

## Limits stated before the result

- Four or five crises. One more or one fewer changes the Sharpe gap.
- Gold's 2025–26 run flatters every rule that holds it; BF and CF show it.
- Bonds rose for most of the sample and fell hard in 2022. A rule that
  leans on bonds as the safe asset has one failure of that in the sample.
- No single stocks. Month-end signals only.

Nothing in this file changes after the run. Corrections go in a result file.
