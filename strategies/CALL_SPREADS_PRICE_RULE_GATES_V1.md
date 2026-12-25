# CALL_SPREADS_PRICE_RULE_V1 — pre-registered pass mark (25 Dec 2026, before any result)

Owner request of 25 Dec 2026, for the 29 Jan 2027 review: repeat the two
leads from `PRICE_RULE_ON_REAL_CHAINS_V1_RESULT.md` (put spreads) on
single-stock call spreads, 2019 to 2026, with the same pass mark, and report
rising and falling markets separately. Harness:
`backtests/studies/call_spreads_price_rule_v1.py`. Test only. No orders.

Written before the harness was run. No call-spread figure under either
filter has been seen.

**What a result here can and cannot do.** These call quotes were used once
before (CALL_ENTRY_DAY_V1, 13 Dec) and the two filters were chosen from the
put result. The names are those liquid and listed today: that list is made
of stocks that rose, which works against selling calls. A pass or a fail is
evidence for the review. The trade list checks stay frozen until then.

## Trades

The mirror of REAL_CHAIN_STOCK_SPREADS_V1, on the free DoltHub end-of-day
call quotes (Mondays, Wednesdays and Fridays, from 10 May 2019, the same 38
names): expiry 21–45 days out, nearest 30 (the call download starts at 22
days); short call nearest +0.25 delta (0.18 to 0.33); long call nearest 5%
of spot higher (2.5% to 8%); a positive credit at bid/ask; held to expiry.
Costs: 0.2% of width to open, 0.2% more if it expires in the money. Spot
as in the parent test, with the chain's own spot taken from the calls. The
price at expiry is the entry spot moved by the adjusted-close return, which
includes dividends and so slightly overstates a call's cost.

## The two tests

Common to both: the price rule as it stood on the entry day, exactly as in
`PRICE_RULE_ON_REAL_CHAINS_GATES_V1.md` but for calls
(`spread_check.history_odds` with right "C", closes up to the entry day
only, full record and each half, at least 250 sessions); credit at least
10% of width and at least $1; verified no earnings report from the entry
day to the expiry, a trade that cannot show this left out.

- **Test A, judged on the bid/ask credit.** The credit in every part of
  the rule is the bid/ask credit (sell the bid, buy the ask), at 1.5 times
  the average past loss.
- **Test B, the 2-times band.** The credit is the midpoint credit and must
  be 2 times or more the average past loss (the largest of the full record
  and its halves). A trade is first left out when its midpoint credit as a
  share of width is more than 5 points above the short call's delta or
  more than 5 points below the long call's, or the long call has no delta.

Not applied, as in the put test: the maximum loss in pounds, open
interest, the 3%–25% distance window. The live list's call timing
condition (at resistance after a rally) is not part of the price rule and
is not applied.

## Pass mark (the same as the put test), each test separately

Result is profit as a share of width, after costs, reported at the
bid/ask, halfway to the midpoint, and at the midpoint. A line passes when:

- the average is above zero,
- the monthly-block t is 2 or more (one figure a calendar month of entry),
- the average is above zero in each half, split at 11 Feb 2023.

At least 100 kept trades to grade. **The verdict for each test is its
bid/ask line.** Meeting the mark only at a better fill is "pays only if
filled better than the quote", not a pass.

## Rising and falling markets (reported, no verdict)

For each test, each fill:

- **Known on the entry day:** SPY's close above its 200-day average
  (rising) or at or below it (falling).
- **What the market then did (hindsight, description only):** SPY higher
  or lower at the trade's expiry than at its entry. This cannot be known
  on the day and is not a filter.

## Also reported

For each test and fill: trades, win rate, average, t, each half, worst
calendar month, each year. With no verdict: how many trades each part
removed; the unfiltered call spreads; the rule as it stands (midpoint, 1.5
times) for comparison; the 1.5 to 2 band; trades 1–3 sessions after
earnings; by name; without the five best names.

Nothing in this file changes after the run. Corrections go in a result file.
