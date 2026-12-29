# ONE_SIGNAL_V1: one signal, done properly

Registered 25 Dec 2026 from the owner's spec of that date. It replaces the 24 Dec request "make all clear
mean the desk can be used". Build only what is here until the 29 Jan 2027 review.

**Goal.** Every US trading day TradePro publishes one table of option spreads that pay enough for their
risk, on live prices, without being asked.

**Nothing here places an order.** The checks below are the trade list's existing checks
(`ONE_TRADE_LIST_V2`, frozen until 29 Jan 2027). This file does not change them.

## 1. The one strategy

Credit spreads, puts and calls, on all scan names (137 on 24 Dec).

1. No earnings on or before expiry.
2. Credit at least 1.5 times the average past loss, in the full record and in both halves. Credit at
   least 10% of the width and at least $1.
3. Credit at least 1.5 times the average loss of similar movers.

Trend, averages and news are shown for information only. They never pass or reject a trade.

## 2. The data it needs

| Data | State on 24 Dec | Needed |
|---|---|---|
| Live option bid and ask, both legs | The live scan failed: no in-session share price at 15:31 UTC | IBKR quotes for all scan names, 14 to 60 days out, 3% to 25% from the price, puts and calls |
| Stored daily option quotes | Patchy: in a replay of five names, 75 test spreads had no later price for the same strikes | Once a strike is stored or signalled, keep storing it daily until expiry |
| Daily share prices | 239 of 239 current | No change |
| Earnings dates | One company name had none; two funds were held as "not known" | Dates for every company name; a fund has no earnings |
| Trading calendar | The 24 Dec half day was read as missing data | Expected hours and bar counts per session |
| IBKR connection | 20 of 96 health checks failed in 24 hours | One owner for the session; retry a failed scan after 5, 15 and 30 minutes, then report it |

## 3. The output

One table at 14:50, 16:30 and 19:30 UK time (New York hours when the clocks differ: 09:50, 11:30 and
14:30 New York; on half days the first run only).

Columns: name, side, strikes, expiry, credit now (mid), credit at bid/ask, minimum credit, result, most
you can make, most you can lose, past % safe, quote time.

- READY: passes on quotes from this session.
- CLOSE: within 10% of the minimum credit, with the credit needed.
- One email when something becomes READY, through the existing alert watcher.
- Nothing passes: "nothing today". Prices failed: "scan failed" and why. Old prices are never shown as today's.

## 4. The record

Every READY signal is stored when published, traded or not, with: credit at mid and at bid/ask; a daily
value until expiry; the result if held to expiry and the result if closed at half the credit. The price
rule was tested to expiry only, so the half-profit exit is unproven.

Also stored, for information: any other strikes on a name that pass checks 1 to 3. Today one pair per side
gets check 3. To learn from, not to trade.

## 5. Stop or park

Not feeding the strategy above, and each has failed a test or lost money on paper:

- the desk verdict buy list;
- momentum rotation, momentum pullback, mean-reversion swing, swing playbook: no new paper buys, open
  ones finish;
- new intraday, chart or stock-direction studies.

Left running untouched: the four-asset core and the relative-drop paper record.

## 6. Finished when

Five sessions in a row:

1. All scheduled tables arrive on time, or a "scan failed" message does.
2. At least 90% of names not blocked by earnings have live two-sided quotes.
3. Every READY signal is in the record and gets a daily value.

## What already existed on 25 Dec 2026

- The checks and the table: `trade_list.py` (four checks, READY / CLOSE / CHECK / NO, the shortlist),
  `spread_candidates.py` (the price rule), `spread_check.py`.
- Live prices: `spread_candidates_live.py` and `spread_live_fast.py` (prices by stored contract ID,
  `LIVE_QUOTES_FAST_READ_V1` Parts A to C), runs at 10:00 and 13:00 New York, first run only on a half day.
- A dark-feed retry: every 2 minutes for 30 minutes with one sign-out and sign-in (#722).
- Stored option quotes: the nightly `option_chain_capture` and the `option_contract` table.
- The record: the trade list record (36 rows on 24 Dec, none graded) and `PAPER_SPREAD_BOOK_V1`.
- The calendar: `UsEtfPlugin.expected_bar_count` and the early-close list (#724).
- The alert watcher: `price_levels` in `trade_alerts`, every 15 minutes, one email per level.
- Readiness desk checks, including "live scan priced" (#725).

## Build record

**25 Dec 2026, section 2, earnings dates.** The trade list held four names at "earnings date not known":
two funds, one company whose dates are stored under its other share class, and one company with no date in
the store. Funds: the fund list now holds every fund on the scan list. The other share class: the lookup
reads the class the store holds. The fourth: an estimated next date stored with the existing
`earnings_fill_next` tool (source `yahoo_estimate`, shown as an estimate).

**29 Dec 2026, sections 2 and 3, run times and retries.** The live run is scheduled at 09:50, 11:30 and
14:30 New York. A run that priced under 90% of its names is tried again 5, 15 and 30 minutes later; the
fullest try stays published, and a run with nothing priced after the last try reads "scan failed" with the
reason. Under 75% priced the list carries a warning. Not yet seen in a real session.

**Not built yet:** all scan names in the live run (the fast run is limited to 80
names and took 678 s for 80 on 24 Dec); credit at bid/ask and the new columns; the READY email; the record's daily value and two
results; storing a signalled strike daily until expiry; the other pairs that pass checks 1 to 3; section 5.
