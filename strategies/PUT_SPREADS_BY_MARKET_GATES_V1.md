# PUT_SPREADS_BY_MARKET_V1 — the 350 bid/ask-judged put spreads, split by the market on the entry day

25 Dec 2026. Asked for by the owner's assistant for the 29 January review.
Written before the script produces a number. No verdict and no rule change:
this is a description of trades already found, on quotes already used five
times.

## Trades

The 350 put spreads kept when the owner's price rule is judged on the bid/ask
credit (`price_rule_on_real_chains_v1`, `keep_nat`), unchanged. Result: profit
at the bid/ask as a share of width, after fees.

## The four splits, each known at the entry day's close

| Split | Groups |
|---|---|
| SPY against its 200-day average | above; at or below |
| VIX against its one-year median | above; at or below the median of the last 252 closes, the entry day included |
| SPY over 5 sessions | up; flat or down |
| The stock over 5 sessions | did not fall; fell with the market (fell, less than 5 points worse than SPY); fell alone (fell, 5 points or more worse than SPY) |

Each split is reported on its own. **No combination of two splits is
computed.**

## Reported for every group

Trades, names, win rate, mean result, monthly-block t, each half (split
11 Feb 2023), worst month.

## Reading it

No verdict. A group is called a lead only if it alone meets the original
mark: at least 100 trades, mean above zero, t at least 2, positive in both
halves. A group that fails the mark is not evidence that the rule fails
there unless its mean is below zero with t at or under −2. Nine groups are
read, so one clearing or failing by chance is expected to be common; the
names are today's survivors.
