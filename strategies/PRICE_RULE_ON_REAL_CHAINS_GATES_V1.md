# PRICE_RULE_ON_REAL_CHAINS_V1 — pre-registered pass mark (25 Dec 2026, before any result)

Owner request of 25 Dec 2026. REAL_CHAIN_STOCK_SPREADS_V1 graded 33,803 put
spreads at real bid/ask and failed. It never asked which of those trades the
owner's price rule would have let through. This test does. Harness:
`backtests/studies/price_rule_on_real_chains_v1.py`. Test only. No orders.

Written before the harness was run. No filtered figure has been seen.

**Not unseen data.** These quotes have been through three tests already
(13, 15 and 16 Dec). The names are those liquid and listed today, which
flatters put selling. A fail is strong evidence. A pass is weak and earns
a place on the 29 Jan 2027 review list only. The trade list checks stay
frozen whatever the result.

## Trades

The trades of REAL_CHAIN_STOCK_SPREADS_V1, unchanged: free DoltHub
end-of-day put quotes, Mondays, Wednesdays and Fridays, 10 May 2019 to
Nov 2026, 38 names, expiry 21–45 days out, short put nearest −0.25 delta,
long put about 5% of spot lower, held to expiry, a positive credit at
bid/ask. Costs as there: 0.2% of width to open, 0.2% more if it expires in
the money.

## The filter: the price rule as it stood on the entry day

A trade is kept when all of these hold, using nothing dated after its
entry day.

1. **Credit at least 1.5 times the average past loss.** The average loss
   comes from `spread_check.history_odds`, the function the live rule uses:
   the same two distances from the price, over the same number of sessions,
   replayed from every earlier start day whose expiry falls on or before the
   entry day. It must hold on the full record to that day and on each half
   of that record. The record is the name's daily closes up to the entry
   day, adjusted for splits and dividends so a split is not counted as a
   fall. At least 250 sessions of record, as the live rule asks.
2. **Credit at least 10% of the width.**
3. **Credit at least $1 a share.**
4. **No earnings report from the entry day to the expiry, both included.**
   The held report dates must start before the entry, reach past the
   expiry, and have no gap above 110 days around the trade. A trade whose
   dates cannot show this is left out, not assumed clean.

The credit in parts 1 to 3 is the credit at the midpoint, because that is
what the live rule judges. The multiple, the 10% and the $1 are read from
`spread_check.RULE_DEFAULTS`, not typed here.

Not applied, because the owner's request does not list them or the source
cannot show them: the maximum loss in pounds, open interest, the 3%–25%
distance window, and the block on a bid/ask credit under half the midpoint.

## Pass mark

Result is profit as a share of width, after costs. Applied to the kept
trades, at each of three fills:

- **at the bid/ask** (sell the bid, buy the ask),
- **halfway** between the bid/ask credit and the midpoint,
- **at the midpoint**.

A fill passes when all three hold:

- average result above zero,
- a monthly-block t of at least 2 (one figure a calendar month of entry,
  all names together, as in the parent test),
- average result above zero in each half. The halves split at 11 Feb 2023,
  the parent test's split date.

At least 100 kept trades are needed to grade. **The verdict is the
bid/ask line.** A pass only at halfway or at the midpoint is reported as
"pays only if filled better than the quote", which is not a pass: the
source cannot show that such a fill was available.

## Reported

For each fill: number of trades, win rate, average result, t, each half,
the worst calendar month (by average, with its number of trades), and
each year.

Shown separately, with no verdict of their own: kept trades entered 1–3
sessions after an earnings report, and the kept trades that were not.

Also reported with no verdict: how many trades each part of the filter
removed; the same filter judged on the bid/ask credit and graded at
bid/ask; the result by name; the result without the five best names.

## Limits stated before the result

- Report dates are the dates the reports happened. On the entry day the
  date of the next report was usually announced but not always.
- Adjusted closes use dividends paid later. The effect on a 30-day
  percentage move is a fraction of a percent.
- One free source, end-of-day quotes, three entry days a week, hold to
  expiry only, seven and a half years.
- Entries overlap and names move together, which is why the t uses
  calendar-month blocks.

Nothing in this file changes after the run. Corrections go in a result file.
