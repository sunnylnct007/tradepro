# PULLBACK_FELL_ALONE_V1 — a pullback in an uptrend where the stock fell and the market did not

25 Dec 2026. Asked for by the owner's assistant for the holiday gap. The pass
mark below is committed before the script produces a number. No live rule, no
paper lane and no trade-list check changes whatever the result.

## Rule tested

- **Names:** S&P 500 members as the list stood on the signal day, including
  names later removed, from 1 Jan 2008. Bars: the `rotation_pit_v1` research
  cache, closes adjusted for splits and dividends.
- **Signal, on a close, all of:**
  1. close above its 200-day average;
  2. the 50-day average is higher than it was 10 sessions earlier;
  3. the 5-session return is a fall of at least one normal move: 20-day
     volatility (the standard deviation of the last 20 daily returns, the
     signal day included) times the square root of 5;
  4. the 5-session return is at least 5 points worse than SPY's;
  5. three down closes in a row, the signal day the third.
- **Buy** at the next close. **Sell** at the first later close above the 5-day
  average of closes (that day included), or at the fifth close after buying,
  whichever comes first.
- One position a name; signals while a position is open are ignored.
- **Cost:** 0.10% for the round trip.
- A name with no bar the session after the signal is not bought (counted). A
  name whose bars end inside the hold is valued at its last stored close
  (counted).

## Comparison

**Same day, all members, same hold:** for a trade held k sessions, the
equal-weight average k-session return of every member priced on the buy day,
from that same close. Pullbacks bunch in weak weeks when most names bounce;
this is what shows whether the fallen name was the better one to buy.

t-values use one observation a calendar month of the buy day.

## Pass mark — all must hold

| Gate | Test |
|---|---|
| P1 | At least 300 trades |
| P2 | Mean return a trade after cost above 0, t at least 2.0 |
| P3 | Mean excess over the same-day all-member average above 0, t at least 2.0 |
| P4 | P3's mean above 0 in both halves (before and from 1 Jan 2017) |
| P5 | No calendar year carries more than 40% of the summed P3 excess |

Under 300 trades the verdict is TOO FEW.

## Reported, not graded

- Each year; win rate; average hold; how each trade ended; worst trade; share
  down more than 10%.
- SPY above and at or below its 200-day average on the signal day.
- **What "fell alone" adds:** the same rule with condition 4 reversed (the
  fall is less than 5 points worse than SPY's: fell with the market), and
  with condition 4 dropped.
- The rule without condition 5, and with the volatility measured over the 20
  sessions before the 5-session window.
- Trades with a one-day move over 35% inside the hold (possible bad bars):
  the count, and the result without them.
- Share of member-days with no price in the cache, by year. The cache lacks
  many removed names in the early years, which flatters a buy-the-fall rule.
- **Against `quality_shock_context_v1`** (18 Dec: a 3% one-day dip above the
  200-day, stock-specific falls did 0.42 points worse than sector-wide ones,
  1.28 worse on members on the day): the same signals graded that study's
  way (bought at the signal close, held 10 sessions, against the name's own
  ordinary sessions), and split by whether the fall was 2 points or more
  worse than SPY on the signal day itself. Any difference in the answers is
  explained from those tables.
