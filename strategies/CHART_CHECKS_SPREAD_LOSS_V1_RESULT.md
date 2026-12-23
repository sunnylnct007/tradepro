# CHART_CHECKS_SPREAD_LOSS_V1: result

Run 23 Dec 2026. Pass marks: `CHART_CHECKS_SPREAD_LOSS_GATES_V1.md`, registered at commit 757043dc before the run.
Code: `tradepro_strategies/chart_checks_study.py`. No orders.

**The TRADE_LIST_V2 checks do not change. They are frozen until the 29 Jan 2027 review. This result is on the
review list (`TRADE_LIST_REVIEW_29_JAN.md`).**

## What was run

136 names (the spread scan universe on 23 Dec 2026), daily bars from the golden store, test dates from
4 Jan 2007 to 27 Nov 2026: 117,255 test dates in 239 calendar months. 98 of the 136 names have bars from 2006.
The 2022 to 2026 window holds 32,389 test dates in 59 months.

Loss is the share of the spread's width lost at expiry. Puts lost 6.9% of width on average and calls 10.3%.

## Full period, 2007 to 2026 (this decides the pass marks)

| Check | Days passing | Loss when it passes | Loss when it fails | Difference | 95% range | First half, second half | Result |
|---|---|---|---|---|---|---|---|
| C1 rising swing lows | 64,785 | 6.69% | 7.25% | -0.55 | -1.22 to +0.09 | -0.77, -0.35 | does not reduce losses |
| C2 above the 50-day | 69,590 | 6.60% | 7.45% | -0.85 | -1.85 to +0.03 | -1.57, -0.13 | does not reduce losses |
| C3 5% or more below the 12-month high | 74,961 | 7.04% | 6.77% | +0.27 | -0.70 to +1.24 | +0.76, -0.31 | does not reduce losses |
| C4 all three together | 20,358 | 6.09% | 7.12% | -1.03 | -1.86 to -0.27 | -1.19, -0.92 | **reduces losses** |
| C5 call chart checks | 4,333 | 10.74% | 10.32% | +0.43 | -0.85 to +1.76 | -0.14, +0.95 | does not reduce losses |
| C6 volatility over 1.5 times its one-year median | 16,011 | 5.37% | 7.19% | -1.82 | -3.26 to -0.26 | -1.63, -2.04 | **reduces losses** |

The halves split at 11 Sep 2017.

## 2022 to 2026, against the assistant's test

| Check | TradePro difference | TradePro 95% range | Assistant | Agrees |
|---|---|---|---|---|
| C1 | -0.19 | -1.65 to +1.00 | +0.5 | yes |
| C2 | -0.03 | -1.68 to +1.44 | +0.3 | yes |
| C3 | +0.35 | -1.16 to +1.86 | +0.4 | yes |
| C4 | -0.08 | -1.21 to +0.98 | +1.2 | **no** |
| C5 | +1.76 | -1.00 to +4.32 | +1.6 | yes |
| C6 | -2.76 | -4.49 to -0.76 | -3.8 | yes |

Five of six agree. In this window no chart check reduces losses on TradePro's bars either, which is the
assistant's finding. C4 is the one disagreement: the assistant measured the three checks together as 1.2 points
worse, and TradePro measures no difference (-0.08).

## Where TradePro disagrees with the assistant

1. **Over 20 years the three put chart checks together pass both marks.** Spreads placed on days that passed
   all three lost 6.09% of width against 7.12% on other days: 1.0 point less, and less in both halves. The three
   passed together on 17% of days. No single check passes on its own. In 2022 to 2026 alone the difference is
   nil, so the assistant's six-year result and this 20-year result differ because of the earlier years.
2. **The volatility check holds over 20 years, not only on the assistant's data.** 1.8 points less loss, and
   less in both halves of the full period. Inside 2022 to 2026 it was nil in the first half (+0.07) and
   -5.14 in the second.

## What this does not show

- No option prices. This measures loss, not profit. Days that pass the chart checks are calm, rising days,
  when credits are usually lower, so 1.0 point less loss may be paid for in credit. Days of high volatility
  usually pay more credit, so C6 is the stronger lead, and it too needs a test on captured chains.
- Today's surviving names only. Names that fell out of the universe are not here.
- The call chart checks (C5) show nothing in either period.

## Average put loss by strike distance (no pass mark)

| Normal moves away | 0.5 | 0.75 | 1.0 | 1.25 | 1.5 |
|---|---|---|---|---|---|
| TradePro 2007 to 2026 | 15.0% | 10.3% | 6.9% | 4.6% | 3.1% |
| TradePro 2022 to 2026 | 17.0% | 11.3% | 7.3% | 4.5% | 2.8% |
| Assistant 2022 to 2026 | 18.2% | 12.4% | 8.3% | 5.4% | 3.4% |

TradePro's losses are about a point lower at each distance on 136 names than the assistant's on 47.

## Data fault found, and an added check that was not registered

The stored bars hold 91 one-day moves over 40% across the 136 names. Some are real, and some are adjustment
seams (a doubling or halving that reverses, or a spin-off that was not adjusted). Leaving out the 1,856 test
dates with such a move in the year before or the 17 sessions after changes nothing: C4 -1.00 (range -1.85 to
-0.23), C6 -1.89 (range -3.31 to -0.34), and the other four still do not pass. The seams themselves are a
separate fault in the bar store and are listed for repair.
