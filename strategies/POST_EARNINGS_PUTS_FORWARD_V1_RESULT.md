# Post-earnings puts: the forward record, graded

**25 Dec 2026. Method registered first:** `POST_EARNINGS_PUTS_FORWARD_GATES_V1.md`
(020c0a2e). Script `backtests/studies/post_earnings_puts_forward_v1.py`, numbers
in `backtests/post_earnings_puts_forward_v1_result.json`. The rule was not
changed and the feed stays parked.

## Reading, as registered: MIXED

The live signals won as often as the history test said they would and made
almost nothing. 55 graded trades, 85.5% won, average **+0.24%** on cash weighted
by size (+0.08% unweighted), against the history test's 89.5% and +1.29%. The
history test's own marks were: average above +0.75% (missed), at least 80% won
(met), fifth-worst percentile no worse than −8% (missed, −9.88%).

## What was graded

The screen published 136 rows on 27 days from 30 August to 4 December. A signal
stays up for several days, so that is **57 reports from 56 companies** (one
company reported twice; one company's two report dates five days apart were
one report). Each report is one trade, taken the first day it was published.

The trade: sell one put about a month out at the strike the screen published
(10% below the price it read), hold it to expiry, and keep the premium less
whatever the stock closed below the strike. Return is on the cash that backs
the strike.

Of the 57:

- **55 graded.**
- 1 still open (reported 1 December, expires 31 December).
- 1 not graded: its prices stop on 9 November in the store and Yahoo holds
  only two later closes.

## Where the premium came from

| Source | Trades |
|---|---|
| The bid the screen itself recorded with the signal | 11 |
| End-of-day bid in the free DoltHub option history | 26 |
| **Estimated** (Black-Scholes, the history test's method) | **18** |

So 37 of 55 are at a real bid and 18 are estimated. Where both exist (37
trades) the real bid is 1.03 times the estimate at the median, but anywhere
from 0.21 to 4.19 times on a single trade. The estimate is fair on average and
unreliable for any one trade.

## The result

"Line A" is the headline: the contract as it was published, sold on the day it
was published. "Line B" is the rule scored exactly as the history test scores
it (every premium estimated, entry at the close the screen read, held 30
sessions).

| | Trades | Won | Average, weighted by size | Average, unweighted | Median | Fifth-worst percentile | Worst |
|---|---|---|---|---|---|---|---|
| History test (2020 to Aug 2026) | 229 | 89.5% | +1.29% | | | −4.72% | −23.40% |
| **Line A: as published** | 55 | 85.5% | **+0.24%** | +0.08% | +0.68% | −9.88% | −41.66% |
| Line A, the 37 at a real bid | 37 | 83.8% | +0.38% | +0.45% | +0.68% | −9.88% | −14.79% |
| Line A, the 18 estimated | 18 | 88.9% | +0.04% | −0.66% | +0.80% | −41.66% | −41.66% |
| Line B: as the history test scores it | 55 | 83.6% | +0.32% | +0.30% | +1.82% | −14.79% | −42.88% |

The t value of Line A's unweighted average is 0.09. A t value says how far an
average stands from zero relative to its own scatter; about 2 is the usual bar
for "not luck". 0.09 means the forward average cannot be told from zero.

Nine of the 55 puts finished below the strike.

## By month of entry, and SPY over the same dates

Dollars are for $10,000 of cash behind every trade. SPY is $10,000 held from
each trade's entry day to its expiry day.

| Entry month | Trades | Won | Puts | SPY, same dates |
|---|---|---|---|---|
| August | 1 | 1 | +$228 | +$81 |
| September | 1 | 1 | +$415 | +$84 |
| October | 7 | 2 | −$1,787 | −$5,984 |
| November | 46 | 43 | +$1,605 | −$14,740 |
| **Total** | **55** | **47** | **+$463** | **−$20,559** |

SPY fell over 53 of the 55 holding periods, by 3.74% on average. Almost every
signal came in the two weeks before the November fall. SPY was above its
200-day average on all 55 entry days, so the rule's market check stopped none
of them.

## Why the average is near zero

Eight trades lost, and three of them took back what the other 47 made.

| Trade | Entered | Stock over the hold | Return on cash | Premium |
|---|---|---|---|---|
| MSTR | 9 Nov | −52.1% | −41.66% | estimated |
| COIN | 3 Nov | −26.4% | −14.79% | screen bid |
| LRCX | 23 Oct | −20.4% | −9.88% | DoltHub bid |
| FFIV | 30 Oct | −10.2% | −4.98% | DoltHub bid |
| HXL | 23 Oct | −8.4% | −2.32% | screen bid |
| NOW | 3 Nov | −15.0% | −1.26% | screen bid |
| SLM | 26 Oct | −11.8% | −0.68% | estimated |
| FIX | 26 Oct | −16.2% | −0.39% | DoltHub bid |

**One example each way.**

- A typical winner, QCOM. It reported on 4 November and fell 9.5%. The signal
  was published on 9 November with the stock at $171.47. The $150 put expiring
  4 December was bid $2.21. The stock closed at $161.97 on expiry, above the
  strike, so the $2.20 after commission was kept: **+1.47%** on the $150 of
  cash, in 25 days.
- The worst, MSTR. It reported on 4 November and fell 9.3%. The signal was
  published on 9 November with the stock at $125.59 and a strike of $116.04.
  No quote is held, so the premium is an estimate of $7.54. The stock closed at
  $60.16 on 11 December. The put cost $55.88 against $7.54 taken in:
  **−41.66%** of the cash. The premium is estimated, but the fall is real, and
  no plausible premium changes the size of that loss.

Without MSTR the unweighted average is +0.86%. That is the shape of the trade:
many gains of about 1% and an occasional loss many times larger. The history
test's worst trade was −23.4%; the forward record has already gone to −41.7%.
Size weighting helped because the screen gave MSTR a small size (0.39 of a
normal position) for its volatility, which is why the weighted average (+0.24%)
is above the unweighted (+0.08%).

## The forward record is not quite the rule

The rule sells a put 10% below the close after the fall. The screen read daily
bars that were usually a session or two old: **52 of the 55 signals were
published one or more sessions after the close they were calculated from.** By
the entry day the stock had moved, so the published strike was:

| Published strike against the entry-day close | Trades |
|---|---|
| 8% to 12% below (what the rule intends) | 16 |
| Less than 8% below (one was above the price) | 12 |
| More than 12% below | 27 |

The median was 11.3% below. Line B removes this delay and scores the rule as
the history test does. It comes to the same answer: +0.32% weighted, 83.6%
won, with a worse tail.

## Limits

- 55 trades from one earnings season, 46 of them entered between 3 and
  9 November. This is one stretch of market, not 55 independent tests.
- 18 premiums are estimated. A single estimate can be far off.
- Several DoltHub bids are the low side of a very wide quote (for example bid
  $0.25, ask $3.20). Selling at the bid is the cautious reading; a real fill
  would often have been better.
- Stock prices for 42 of the 57 names are Yahoo daily closes, because the
  TradePro store stopped loading those names on 9–10 November. Where the store
  and Yahoo overlap they agree within 0.6% on every day (apart from one name
  whose later split Yahoo has applied and the store has not).
- Cash earns nothing here, as in the history test. T-bills would add about
  0.3% over a month.
- Early assignment is ignored: each put is settled at the expiry close.

## Changes from the registered method

- The first run kept a DoltHub quote only if its strike was within 3% of the
  published strike. That limit is not in the registered method and was
  removed; it affected one trade.
- One name's stored bars had a two-week gap. The store is now used only when
  it holds every session, otherwise Yahoo.

## What this means

The idea did what a short put does. Through a market that fell nearly 4% over
the average holding period it won 47 times in 55 and did not lose money, while
SPY held over the same dates lost heavily. But the average gain, +0.08% to
+0.38% depending on the line, is a small fraction of the history test's +1.29%,
and one trade lost more than any trade in six years of history. On this record
there is no measured edge to fund, and no evidence that the idea is broken
either. Reviving the feed is the owner's decision; nothing was changed.
