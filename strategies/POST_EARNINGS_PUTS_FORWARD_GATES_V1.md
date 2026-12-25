# Post-earnings puts: grading the forward record — method registered first

**Registered 25 Dec 2026, before any trade was graded.** The rule is not
changed. The feed stays parked whatever this shows; reviving it is the owner's
decision.

## The question

`post_earnings_puts` passed its eight registered marks on history
(POST_EARNINGS_PUT_GATES_V1.md, version 2: 229 trades, 89.5% won, +1.29% a
trade weighted by size). It then published live signals from 30 August to
4 December 2026 and was parked on 29 November without those signals being
graded. This grades them.

## The record

`strategy_candidate_log`, strategy `post_earnings_puts`: 136 rows on 27 days,
56 companies. A signal stayed on the screen for up to five sessions, so one
report gives several rows.

**One trade per company per report.** Rows are grouped by company and report
date, and the first day the signal was published is the trade. Two report
dates for one company less than 45 days apart are one report (the calendar
corrected a date); the earlier publication counts.

## Line A (the headline): the contract as it was published

- **Entry day.** The day the signal was first published. The screen ran after
  the close, so the sale is at that day's closing quote. If that day was not a
  session, the next session.
- **Strike.** The published strike (10% below the price the screen read). With
  a real quote, the listed strike nearest to it.
- **Expiry.** The listed expiry nearest 30 calendar days after entry, between
  20 and 40 days, which is the screen's own tolerance. Without a listed chain,
  the Friday nearest 30 days.
- **Premium, in this order:**
  1. the bid the screen itself recorded with the signal on its first day
     (strike and expiry as it recorded them);
  2. the end-of-day bid for the entry day in the free DoltHub option history;
  3. an estimate.
  A real quote needs a bid above zero and an ask at or above the bid. The
  entry day is never moved to find a quote.
- **Estimate.** The history test's own method: Black-Scholes at the stock's
  volatility over the 60 sessions ending five sessions before the fall, less
  5% of the premium and $1 a contract. The price is the entry day's close.
- **Costs on a real quote.** Sold at the bid, less $1 a contract.
- **Result.** Held to expiry. Return on cash = (premium kept − any amount the
  close on the expiry day is below the strike) ÷ strike. Cash earns nothing,
  as in the history test. A split between entry and expiry is undone.
- **Open trades.** An expiry after the last close held is listed and left out
  of every total.

## Line B: the rule as the history test scores it

Every trade estimated, exactly as `scripts/post_earnings_put_study.py` does it:
entry at the close the screen read (the published price), published strike,
held 30 sessions, same premium estimate and costs. This is the like-for-like
comparison with +1.29% and 89.5%. It ignores the delay between the close the
screen read and the day it published.

## Reported, for each line

Trades; how many had a real bid and how many were estimated; share won (return
above zero); average return on cash weighted by the published size (the
history figure is weighted this way) and unweighted; median; fifth-worst
percentile; worst trade; totals by entry month in dollars for each $10,000 of
cash per trade; and SPY's total return over the same entry-to-expiry dates,
overall and by month. Whether SPY was above its 200-day average on each entry
day is shown.

Where a trade has both a real bid and an estimate, the two are compared. If at
least 10 trades have both, the estimated trades are also shown with their
premium multiplied by the median ratio of real bid to estimate. That is a
sensitivity, not the headline.

## Prices

TradePro's bar store where it holds the dates. Where it does not (names dropped
from the daily load in November), Yahoo daily closes, counted and labelled.

## How the result will be read

Against the history test's own marks, on Line A:

- **Holds up:** size-weighted average above +0.75%, at least 80% won, and the
  fifth-worst percentile no worse than −8%.
- **Does not hold up:** size-weighted average at or below zero.
- **Mixed:** anything else.

One quarter of reports is a small sample from one stretch of market, and the
result says so whichever way it falls.

## Seen before this was registered

The list of published signals; the entry-day closes (to match the published
prices to sessions); that the store's daily bars for about 35 of the names stop
on 9–10 November; and, while checking a split, one name's closes to
23 December. No return was computed and no other name's later prices were read.
