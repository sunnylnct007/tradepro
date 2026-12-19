# OWNER_HISTORY_V1 — do the owner's own executions show timing skill?

Registered 19 Dec 2026, before any figure was computed. Owner's point: "we have
real evidence of our own live execution". This test asks whether that evidence
is skill in choosing the day, or the names and the market doing the work.

## What was seen before registering

The broker's trade report was pasted into the session, so individual rows were
visible (names, prices, some large losing sales late in the period). No total,
average, win rate or comparison had been computed when these pass marks were
written. That is weaker than a blind registration and is stated here so the
result is read with it in mind.

## Data

- The owner's broker trade report, executions level, 20 May to 18 Dec 2026.
  It is private: it stays outside the repository, and so does the per-trade
  output. Only counts, percentages and pass/fail are committed. No names,
  strikes, prices or amounts.
- Daily bars from the golden bar store for each name traded.

In scope: US stock executions, both directions. Out of scope: currency
conversions, the London-listed fund purchases (cash parking and a regular
savings plan, not trading decisions).

Options are measured and reported, not graded: there is no stored option
history to build a fair comparison from.

## Unit

- Executions are grouped into orders. Lots are matched first-in first-out per
  name, in split-adjusted shares. The matched total must agree with the
  broker's own realised figure to within 1%, or the run stops.
- A **trade** is all lots opened in one name on one day in one direction,
  closed or not. Its return is net profit over entry cost, commissions
  included. Lots still open on 18 Dec are marked at that day's close.
- Stock received or delivered through option assignment is not a timing
  decision. Those lots are tracked from the strike, reported separately, and
  left out of the graded set.

## Comparison

For each trade, the same name and the same direction, entered at the close of
every other session between 20 May and 18 Dec 2026 and held the same number of
sessions (same-day trades: that session's open to close). The mean of those is
what picking a day at random in that name would have earned. **Excess** = the
trade's return minus that mean.

This removes the name and the period. It cannot remove the choice of names,
which was the owner's and may itself be the skill or the luck; that is
reported, not graded.

## Pass marks (graded set: stock trades entered on an exchange)

| | Test |
|---|---|
| O1 | At least 30 trades |
| O2 | Mean excess above 0 with t at least 2.0 |
| O3 | Mean return above 0 after commissions, and total net profit above 0 |
| O4 | No single name supplies more than 40% of total net profit |
| O5 | Mean excess above 0 in each half of the period, split at the middle trade by entry date |

All five pass = the owner's day selection has measurable skill in this sample.
Anything less = not shown. A pass here is still one seven-month stretch and
would be a lead for a forward test, not a rule.

## Reported, not graded

- Long and short separately. Same-day and overnight separately.
- Entry on a day the name was below its previous close at the fill, against
  entry on an up day.
- Entry with SPY above and below its 200-day average.
- By month. Share of trades and of profit in the three most traded names.
- SPY over each trade's span.
- Assigned stock: return from the strike, and from the assignment day's close.
- Options: positions opened, share closed for a gain, share assigned, premium
  kept as a share of premium sold, and the result with assigned stock marked at
  the assignment day's close.
- Entry fill against that session's close, buys and sells.

## Limits known in advance

- Seven months, one market stretch, a few dozen names, heavy in two or three.
- Trades in the same name on nearby days are not independent; the t value
  overstates confidence.
- The report starts at 20 May. Positions opened earlier and closed inside the
  window have no entry and are left out; the count is reported.
- Daily bars cannot judge the intraday timing of a same-day trade beyond open
  to close.
