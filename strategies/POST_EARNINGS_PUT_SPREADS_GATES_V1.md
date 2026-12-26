# Post-earnings puts with a bought put below — pass mark registered first

**Registered 26 Dec 2026, before any spread was priced.** One version only. The
entry rule is not changed.

## The question

The post-earnings put wins often and has an open-ended loss: one forward trade
lost 41.66% of the cash behind it. Does buying a put about 10% below the sold
strike, same expiry, leave an edge once the bought put is paid for at the ask?

## The trades

**Backtest trades.** The rule of POST_EARNINGS_PUT_GATES_V1.md version 2, run by
`scripts/post_earnings_put_study.py` with the SPY 200-day check, for every
entry up to 28 August 2026. The 229 trades of 29 August were not saved as a
list and the bar store has been rebuilt since, so they cannot be reproduced
exactly. The same rule on today's store gives **233 trades, 89.3% won, +1.33%**
weighted by size (then: 229, 89.5%, +1.29%). Those 233 are used.

**Forward trades.** The 55 graded in POST_EARNINGS_PUTS_FORWARD_V1_RESULT.md,
Line A (the contract as published).

All trades = 288.

## The spread

- **Sold put:** as the original trade has it.
- **Bought put:** same expiry, the strike nearest 10% below the sold strike.
- **Result:** held to expiry. Profit = credit − commissions − the amount the
  expiry close is below the sold strike, capped at the distance between the
  strikes.
- **Money at risk** = distance between the strikes − net credit. Return is
  profit ÷ money at risk.
- **Commission:** $1 a contract on each leg.

## Prices

**Real quotes,** where the free DoltHub option history holds the chain for the
entry day:

- Backtest trade: the listed expiry nearest 43 calendar days out (the test's 30
  sessions), between 30 and 56 days; sold strike = the listed strike nearest
  10% below the entry close, and it must be 7% to 13% below.
- Forward trade: the sold put already graded (screen bid or DoltHub bid), and
  the bought put from DoltHub for the same day and expiry.
- The bought strike must be 7% to 13% below the sold strike.
- Sold at the bid, bought at the ask. Needs a sold bid above zero, a bought ask
  above zero, and each ask at or above its bid.

**Estimated,** when any of that is missing: both legs by the history test's
method (Black-Scholes at the volatility of the 60 sessions ending five sessions
before the fall), the sold put less 5%, the bought put plus 5%, on the test's
own contract (strike exactly 10% below; 30 sessions for a backtest trade).

A trade is real only when both legs are real. The count of each is reported.

**Known bias of the estimate.** One volatility for both strikes prices the far
put too cheaply; real markets charge more for it. Estimated spreads are
therefore flattered. Two things are shown to size this: the real-quote trades
on their own, and, if at least 10 trades are real, the estimated trades with
each leg multiplied by the median ratio of real price to estimate for that leg.
Neither replaces the headline.

## The original, next to it

For every trade the single put is shown on the same contract and the same
price source, as return on the cash behind the strike. The published figures
(229 trades; 55 forward) are quoted beside them.

## Reported

Trades, how many real and how many estimated, share won, average return on the
money at risk (unweighted, and weighted by size), t, median, worst trade, each
year, both halves, and backtest and forward separately.

## Pass mark

Across all 288 trades, unweighted:

1. average return on the money at risk above zero, with t of at least 2;
2. average positive in each half. The halves are the original study's: entries
   before 1 January 2023, and from that date.

If the mark is met only because of estimated trades (the real-quote trades on
their own are at or below zero), the result says so in its verdict.

A pass licenses the paper record only. It does not license funding.

## Seen before this was registered

The original put's results on both sets of trades, including which forward
trades lost; the counts above. No bought put has been priced and no spread
result computed.
