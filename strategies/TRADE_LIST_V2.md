# TRADE_LIST_V2: one trade list for spreads

Owner's request, 23 Dec 2026: "TradePro is not doing its job if we don't have it in one place."

Status: built. Replaces TRADE_LIST_V1 of the same day. Version 1 used chart checks to pass or reject a trade.
They were then tested on six years of prices and did not reduce losses. They are now shown for information
only, and a price comparison with similar movers is added.

This finishes docs/COHERENT_CANDIDATES_PLAN.md (phases 3 and 4) for spreads. It joins parts that already
exist. It sends no orders, changes no paper book, and leaves spread_check and its price rule as they are until
the 29 Jan 2027 review. The repo is public: the owner's names are in settings, not here.

**Frozen until 29 Jan 2027.** After this version nothing in the checks changes before the 29 Jan review: not
from the owner's assistant, and not from the builder. Fix bugs only. New ideas go on the review list, with
their evidence.

## What it is

One artifact (`today-setups/trade_list`), one MCP tool (`trade_list`), one table at the top of the Candidates
page. Label on the list: "Screening rules, not a proven edge."

## Names, in this order

1. The owner's two lists (settings `desk_verdict_lists`). Every name appears every day, with a result or a reason.
2. The rest of the names the spread scan covers.
3. Names from the owner's IBKR screens (settings `ibkr_screen_names`). TradePro cannot run those screens: they
   sit under his live login. Empty or old: the list says so and carries on.

## Checks, in order. The first failure names the row. The same checks apply to puts and calls.

| # | Check | Passes when |
|---|---|---|
| 1 | Data | At least 200 daily closes, and the last close is the last session |
| 2 | Earnings | None on or before expiry. An unknown date gives CHECK, not a pass |
| 3 | Price rule | The existing spread_check rule, unchanged, including the maximum loss |
| 4 | Similar movers | The credit is at least 1.5 times the average loss of similar movers |

Check 4, similar movers. spread_check compares a stock with its own past, which flatters a stock that has
recently become jumpier. This check compares it with every stock that was moving about as much.

- All names in the scan universe, one test date every 5 sessions, from January 2021 onwards.
- Keep dates where the stock's 30-day historical volatility was within 25% of today's value for the candidate.
- At each date, place the same spread: same percentage distance, same width as a percentage of price, same
  number of sessions to expiry.
- Average loss = the average share of the width lost at expiry.
- Only data available on each date is used. The row shows the number of rows and of separate months.
- Under 300 rows or 24 separate months: CHECK, not a pass.

## Shown on each row, never used to pass, reject or rank

- Trend label, latest swing high and low, distance to the 20-, 50- and 200-day averages, distance from the
  12-month high.
- Desk verdict and news headlines.
- Strike distance divided by the normal move to expiry: distance % / (60-day daily volatility x square root of sessions).
- 30-day volatility divided by its own one-year median.

## Result on each row

- READY: passes all four on quotes read in the current session.
- CLOSE: fails only check 3 or 4 on price, with a credit of at least 80% of what is needed. The row shows the
  credit that would make it READY.
- CHECK: a quote, an earnings date or enough history is missing, and the row says which. A row that passes on
  stored quotes shows "passes on last night's prices".
- NO: anything else, with the failed check in one line.

Outside US hours nothing can be READY. No row is READY on a stored, delayed or one-sided quote.

Fields: symbol, side, result, reason, price now, strikes, expiry, credit now, minimum credit (the higher of
checks 3 and 4), max loss in GBP, take-profit (half the credit), earnings date, sector, quote time, quote
source, plus the information fields above.

Order: READY first, then by credit divided by the similar-mover average loss.

## When it runs

After the nightly spread list, then inside each live spread run (10:00 and 13:00 New York). READY and CLOSE
names are read first in the live run's 45 places.

## The test behind this version

Run on 23 Dec 2026 by the owner's assistant, outside TradePro: 47 names, 11,554 test dates from Jan 2022 to
Nov 2026, 17 sessions to expiry, spread width 5% of price, strike one normal move away, held to expiry.

| Check | Average loss, passes | Average loss, fails | Difference, 95% range |
|---|---|---|---|
| Rising swing lows | 8.5% | 8.0% | -1.3 to +2.2 points |
| Above the 50-day average | 8.4% | 8.1% | -1.8 to +2.2 |
| At least 5% below the 12-month high | 8.4% | 8.0% | -1.7 to +2.6 |
| All put chart checks together | 9.3% | 8.1% | -0.6 to +3.1 |
| All call chart checks together | 13.7% | 12.1% | -2.5 to +6.0 |
| 30-day volatility over 1.5 times its one-year median | 5.0% | 8.8% | -5.9 to -1.8 |

Average loss by strike distance, in normal moves: 0.5 = 18.2%, 0.75 = 12.4%, 1.0 = 8.3%, 1.25 = 5.4%, 1.5 = 3.4%.

The chart test above used the same 47 names, so its figures carry the same limit as the first draft's check 4
figures.

Limits: today's surviving names only, expiry only (no early exits), no option prices in the test, and the
volatility result was found on this same data, so it is not yet a rule.

Owed before the 29 Jan review: repeat it independently on TradePro's own bars, using the full universe and any
earlier years, and register the result. If TradePro's numbers disagree, report that instead of changing the checks.

## The record

Every READY and CLOSE row is stored with its date, checks and information fields, and graded at expiry. These
rows are not added to PAPER_SPREAD_BOOK_V1.

## Acceptance

- One call to `trade_list()` returns every owner name with a result and a reason. None missing.
- Check 4 gives these average losses on the 22 Dec 2026 closes, for the 15 Jan 2027 expiry: one name's
  490/460 puts 12.5%, another's 290/270 puts 10.9%, a third's 265/255 puts 18.8%. These are TradePro's own
  figures (136 scan names from January 2021). The owner confirmed them on 23 Dec 2026 in place of the first
  draft's about 8%, 8% and 20%, which came from only 47 names.
- No row is READY on a stored, delayed or one-sided quote.
- No chart field changes a result or the order. Covered by a test.
- If a source is down, the list still publishes and names the source.

## Later, not now

Thirteen names from the owner's IBKR screens had no price history in TradePro on 23 Dec 2026. Add them to the
nightly harvest when convenient.
