# Post-earnings puts with a bought put below: FAIL

**26 Dec 2026. Pass mark registered first:** `POST_EARNINGS_PUT_SPREADS_GATES_V1.md`
(f059913e). Script `backtests/studies/post_earnings_put_spreads_v1.py`, numbers
in `backtests/post_earnings_put_spreads_v1_result.json`. One version, as asked.
The entry rule was not changed.

## Verdict

**FAIL.** Across all 288 trades the spread made +2.97% of the money at risk with
a t of 1.49; the mark was a t of at least 2. Both halves are positive. But the
positive average comes from the estimated trades. **On the 110 trades priced
from real quotes the spread lost 6.81% of the money at risk.**

A t value says how far an average stands from zero relative to its scatter;
about 2 is the usual bar for "not luck".

## What was tested

The same trades as the original: sell a put about 10% below the price after an
earnings fall of 8% or more, with SPY above its 200-day average. To each was
added a bought put about 10% below the sold strike, same expiry. The bought put
caps the loss at the distance between the two strikes. Sold at the bid, bought
at the ask, $1 a contract on each leg, held to expiry.

"Money at risk" is the distance between the strikes less the credit taken in:
the most the trade can lose. The single put is measured on the cash behind its
strike, which is a much larger sum, so the two percentages are not on the same
scale. The last table puts them on one scale.

**Trades:** 233 from history (the 229 of August cannot be reproduced exactly;
the same rule on today's store gives 233, 89.3% won, +1.33%) and the 55 graded
forward trades.

**Prices:** 110 trades from real quotes for both legs (85 history, 25 forward),
**178 estimated**. Most real quotes are recent: 62 of the 110 are from 2026 and
10 from before 2023.

## Results

| | Trades | Spread: won | Spread: average on money at risk | t | Worst | Single put: won | Single put: average on cash | Worst |
|---|---|---|---|---|---|---|---|---|
| **All** | 288 | 77.8% | **+2.97%** | 1.49 | −100% | 87.5% | +1.44% | −41.65% |
| First half (before 2023) | 43 | 83.7% | +5.80% | 1.31 | −100% | 93.0% | +2.02% | −7.27% |
| Second half | 245 | 76.7% | +2.47% | 1.12 | −100% | 86.5% | +1.34% | −41.65% |
| History trades | 233 | 82.0% | +4.39% | 1.96 | −100% | 88.0% | +1.76% | −25.98% |
| Forward trades | 55 | 60.0% | −3.05% | −0.72 | −100% | 85.5% | +0.07% | −41.65% |
| **Real quotes only** | 110 | 61.8% | **−6.81%** | −1.91 | −100% | 83.6% | +0.74% | −25.98% |
| Estimated only | 178 | 87.6% | +9.01% | 4.04 | −100% | 89.9% | +1.88% | −41.65% |

Averages are unweighted, as the pass mark is. Weighted by the rule's size the
spread is +1.80% over all trades and −7.85% on real quotes. The single put here
is priced on the same contract and from the same source as its spread, so its
figures differ a little from the published ones (229 trades at +1.29% weighted;
55 forward at +0.24% weighted).

Each year:

| Year | Trades | Spread on money at risk | Single put on cash |
|---|---|---|---|
| 2020 | 9 | +11.47% | +4.33% |
| 2021 | 26 | +7.53% | +1.66% |
| 2022 | 8 | −6.21% | +0.58% |
| 2023 | 37 | +10.76% | +2.86% |
| 2024 | 68 | +5.55% | +1.39% |
| 2025 | 37 | −4.03% | +1.08% |
| 2026 | 103 | −0.21% | +0.86% |

The spread lost in three of seven years. The single put did not lose in any.

## Why the estimates and the real quotes disagree

The estimate prices both puts at one volatility. Real markets charge more for
the far put (the insurance) and, after an earnings fall, pay less for the near
one than the stock's past swings suggest. Measured on the 110 real trades:

- the sold put fetched **0.83 times** its estimate at the median;
- the bought put cost **1.31 times** its estimate.

So an estimated spread takes in too much and pays out too little for the
insurance. The estimated trades show a credit of 14% of the distance between
the strikes at the median; the real ones 10%, and in 20 of the 110 the bid/ask
credit was zero or negative.

When the 178 estimated trades are re-priced with those two ratios, the whole
set comes to **−2.49%** of the money at risk (t −1.36, 74.3% won). This
sensitivity was registered beforehand. It agrees with the real-quote trades and
not with the headline.

## One trade each way

- **A winner, QCOM, 9 November 2026 (real quotes).** Stock $171.47. Sold the
  $150 put at $2.21, bought the $135 put at $0.86: credit $1.35, most that can
  be lost $13.67. The stock closed at $161.97, both puts expired worthless, and
  $1.33 was kept after commissions: **+9.73%** of the money at risk. The single
  put made +1.47% on its $150 of cash.
- **A loser, LRCX, 23 October 2026 (real quotes).** Stock $230.10. Sold the
  $210 put at $6.00, bought the $190 put at $2.46: credit $3.54, most that can
  be lost $16.48. The stock closed at $183.27, below both strikes: the whole
  $16.48 went, **−100%**. The single put lost 9.88% of its cash.

That is the pattern. A win keeps about a tenth of the money at risk, a full
loss takes all of it, so the spread needs roughly ten wins for each full loss.
It had 15 full losses in 288 trades and, on real quotes, 8 in 110.

## What the bought put does and does not do

On one scale, as a share of the sold strike:

| | Spread | Single put |
|---|---|---|
| All 288, average | +0.14% | +1.44% |
| Real quotes, average | −0.80% | +0.74% |
| Worst trade (MSTR, November 2026) | −7.07% | −41.65% |

The bought put does its job on the worst trade: a 41.65% loss becomes 7.07%.
But it costs most of the edge on every other trade. The single put's average
of +1.44% falls to +0.14%, and on real quotes it goes negative.

## Limits

- 178 of 288 trades are estimated, and the estimate is shown above to be
  biased in the spread's favour.
- Real quotes are end-of-day bid and ask, often wide for the far put. Selling
  at the bid and buying at the ask is the cautious reading; working an order
  between them would do better, by an amount this data cannot measure.
- Real quotes are concentrated in 2024 to 2026.
- The first half has 43 trades.

## Change from the registered method

For a forward trade without real quotes for both legs, both legs are estimated
on the contract already graded in the forward record (its strike and expiry),
not re-struck. This affects 30 forward trades and does not change the verdict.

## What this means

The defined-risk version does not pass, and the evidence from real quotes
points to a loss. The paper record for January holds both versions with real
bid and ask at the time of each signal, so by mid-February there will be a
season of real spread prices to set against this. No rule was changed.
