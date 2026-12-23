# TRADE_LIST_V1: one trade list for spreads

Owner's request, 23 Dec 2026: "TradePro is not doing its job if we don't have it in one place."

Status: built. This finishes docs/COHERENT_CANDIDATES_PLAN.md (phases 3 and 4) for spreads. It joins parts
that already exist. It adds no new price rule, sends no orders and changes no paper book. Existing rules stay
fixed until the 29 Jan 2027 review. The repo is public: the owner's names are in settings, not here.

## What it is

One artifact (`today-setups/trade_list`), one MCP tool (`trade_list`), one table at the top of the
Candidates page. Label on the list: "Fixed screening rules, not a proven edge." Checks 3 to 5 are the owner's
chart rules and have not been tested.

## Names, in this order

1. The owner's two lists (settings `desk_verdict_lists`). Every name appears every day, with a result or a reason.
2. The rest of the names the spread scan covers.
3. Names from the owner's IBKR screens (settings `ibkr_screen_names`: a list, or `{"names": [...], "updated": "YYYY-MM-DD"}`).
   TradePro cannot run those screens: they sit under his live login. Empty or old: the list says so and carries on.

## Checks, in order. The first failure names the row.

| # | Check | Put spread | Call spread |
|---|---|---|---|
| 1 | Data | At least 200 daily closes, last close is the last session | Same |
| 2 | Earnings | None on or before expiry. Unknown date = CHECK, not a pass | Same |
| 3 | Trend | Latest swing low above the one before, and close above the 50-day average | Latest swing high below the one before, close below the 200-day average, above the 20-day, and between 4% below and 3% above the 50-day |
| 4 | Not at a peak | Close at least 5% below the highest close of the last 12 months | Not used |
| 5 | Strike | Short strike below the latest swing low, and that low at least 3% below the price | Short strike above the latest swing high |
| 6 | Price | The existing price rule, unchanged | Same |

Swing point: a close that is the highest or lowest of the 4 sessions before it and up to 4 after it (at least
2 after), over the last 75 closes.

If no pair with a strike beyond the swing level passes the price rule, the row fails at check 6. The strike is
not moved closer to make it pass.

## Result on each row

- READY: passes all six on quotes read in the current session.
- CLOSE: fails one check only, by a small margin: a credit of at least 80% of what the rule needs, or a close
  within 2% of the average it must cross. The row shows the exact price or credit that would make it READY.
- CHECK: a quote or an earnings date is missing, and the row says which. A row that passes on stored quotes is
  CHECK with "passes on last night's prices".
- NO: anything else, with the failed check in one line.

Outside US hours nothing can be READY. No row is READY on a stored, delayed or one-sided quote.

Fields: symbol, side, result, reason, price now, swing level used, strikes, expiry, credit now, minimum credit,
max loss in GBP, take-profit (half the credit), exit (a daily close through the swing level), earnings date,
desk verdict, sector, quote time, quote source.

Order: READY first, then by credit divided by the average historical loss.

## When it runs

After the nightly spread list, then inside each live spread run (10:00 and 13:00 New York). READY and CLOSE
names are read first in the live run's 45 places.

## The record

Every READY and CLOSE row is stored with its date and graded at expiry (hold to expiry: credit minus what the
spread is worth at the expiry close). Stored passes and the scan's price-only spreads are stored beside them, so
the 29 Jan 2027 review can see whether the chart checks help against spreads that pass on price alone. These
rows are not added to PAPER_SPREAD_BOOK_V1.

## Acceptance

- One call to `trade_list()` returns every owner name with a result and a reason. None missing.
- On the 22 Dec 2026 closes, about 19 names pass checks 1 to 5 on the put side and about 6 on the call side.
- No row is READY on a stored, delayed or one-sided quote.
- If a source is down, the list still publishes and names the source.

## Later, not now

Thirteen names from the owner's IBKR screens had no price history in TradePro on 23 Dec 2026. Add them to the
nightly harvest when convenient.
