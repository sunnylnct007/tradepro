# LIVE_QUOTES_FAST_READ_V1: read the owner's names live in minutes

Date: 23 Dec 2026. From the owner's assistant, for the TradePro agent. Revised the same evening: Part D (the
day's movers) added, the live status became Part E, and one item was added for the 29 Jan review list.

Amends Fix C (section 5) of SPREAD_CANDIDATES_COVERAGE_AND_LIVE_RUN.md. It feeds TRADE_LIST_V2.

This changes how prices are read, not how trades are judged. The four checks, the price rule, similar
movers, the results and the order stay frozen until the 29 Jan 2027 review. No orders, live or paper.

The repo is public. The owner's names stay in settings, not in this file, code or tests.

## 1. The problem

The first live run, on 23 Dec, took 837 seconds and read 9 names. 36 of its 45 names failed with
"Too Many Requests".

From the code on main (6e25d43):

- `live_quotes` makes 4 chain reads for each name: puts and calls at two expiries, up to 40 strikes each.
- `ChainEndpoints` resolves each strike with its own secdef/info call. That is up to about 160 lookups for
  a name before any option price is read.
- `ReleaseLinesAsync` then sends one unsubscribe for each contract.
- Resolved contracts are held only in `_optContractCache`, in memory. Every deploy or restart empties it.

#715 stops the hammering by using one worker and a 10-minute wait. It does not cut the number of requests,
and its own note says 45 names may not fit in 25 minutes.

The second run, with #715 in place, published at 13:48 New York. It had 39 names with live quotes out of
136, and many call rows still had no quote. Better, but slow and still short of the owner's 62 names.

## 2. The change

Do the slow, unchanging work overnight. In the session, ask only for prices, in batches.

| When | Work | IBKR calls |
|---|---|---|
| Overnight | Find and store contract IDs, then run the history checks | Many, slowly paced |
| In session | Price the few contracts that matter | Few, in batches |

## 3. Part A: store the contract IDs

- Add a table, for example `option_contract`: symbol, expiry, strike, right, conid, trading class,
  multiplier, underlying conid, resolved_at, last_seen_at. Key: symbol, expiry, strike, right, trading class.
- Fill it from the nightly capture. The chain reply already carries ConId on each leg, and the capture drops it.
- Make `_optContractCache` read through this table, so a restart costs nothing.
- After the nightly capture, resolve what is still missing for every owner name, both sides, for the
  expiries the trade list can use. This includes names whose chain came from Yahoo and names with no chain
  stored. Run it slowly and let it resume where it stopped.
- Re-resolve a contract after a split or symbol change, or if IBKR rejects its ID.

Do not change order placement. It should go on resolving contracts afresh, as it does now.

## 4. Part B: the fast live run

Replace the full chain reads in the live run with these steps:

1. Share prices. Read all owner names, then the other READY and CLOSE names, in batched snapshots.
2. Choose what to price. Using the live share price and last night's stored implied volatility, estimate
   the credit on the stored strikes. Keep the best 2 pairs for each name and side that could pass or come
   close. This estimate only decides what to read. It is never shown as a price and never sets a result.
3. Option prices. Read only those legs, using stored IDs, in the existing batches of 50. Keep the existing
   repeat reads for a cold first answer.
4. Judge with the existing trade_list code, unchanged.
5. Publish as each group finishes, so a late failure does not lose the names already read.

Limits:

- No contract lookups during the session. A missing ID gives CHECK, "contract ID missing", and goes on
  tonight's list to resolve.
- One shared request limiter for the whole IBKR session, not one for each job. Start at 5 requests a second
  and make it a setting. Count unsubscribes too. `IBKRMarketDataLines` limits open lines and says itself
  that it is not a rate limiter.
- After a "Too Many Requests" reply, stop, wait and continue with the names that are left. Do not start again.
- Keep the line leases and the unsubscribe on the way out.

Rough size, to be checked: 62 names x 2 sides x 2 pairs x 2 legs is about 500 contracts. That is 10 batches
with repeats, plus about 500 unsubscribes. At 5 requests a second it is about 2 minutes, plus waits for
cold quotes.

## 5. Part C: a shortlist the assistant can price on its own

This is the backup when TradePro's prices are dark. The owner's assistant can price up to 50 contracts in
one call on the live account, but only if it already has the contract IDs.

Add `trade_list(shortlist=true)`. It returns at most 15 pairs, best first, in under 10 KB, and works even
when the live run has failed. Each pair has:

- symbol, side, expiry, short and long strikes
- short and long contract IDs, and the underlying's
- result and reason, last credit, quote time and source
- earnings date, max loss, take-profit
- the minimum credit at five share prices: the reference price, and 1% and 2% either side. Use the existing
  checks 3 and 4, and take the higher of the two

The five prices matter because the credit needed changes as the share moves. On 23 Dec one name's need went
from $2.98 to about $2.75 on a move of roughly 0.4%.

Rank by credit divided by minimum credit. A pair with an earnings date on or before expiry is never included.

## 6. Part D: the day's biggest movers, every run

Owner's request, 23 Dec 2026: checking the day's gainers and losers should be a standing part of the process.

- In each live run, add the day's top 15 gainers and top 15 losers to the names that are read. Source: the
  existing `get_market_movers` list. Large, liquid US stocks only: market value over $10bn, price over $20.
  Skip funds.
- Judge them with the same four checks, puts and calls. A big move is a reason to look, never a reason to pass.
- Label the row "today's mover" with the % move and the latest headline, for information only.
- Fix the data first. On 23 Dec at least eight of the day's large movers had daily bars that stopped on
  9 Nov 2026, so nothing could judge them. Restore nightly bars for every US stock over $10bn that trades
  more than $200m a day. That screen matched 543 stocks on 23 Dec.
- Store contract IDs (Part A) for a mover on the night it first appears, so it can be priced from the next
  day. On the first day it shows CHECK, "contract ID missing", and the assistant prices it by hand.

The owner's names are always read first. Movers use what is left of the time.

## 7. Part E: say clearly whether the prices are live

Add one status to the top of the list, the MCP reply and the Candidates page:

| Status | Meaning |
|---|---|
| LIVE | At least 90% of owner names priced this session |
| PARTIAL | 50% to 89%. Show the count |
| NOT LIVE | Under 50%, or no run. Give the reason |

- Headline example: "LIVE: 60 of 62 of your names priced at 15:04 UK. 1 READY, 6 CLOSE."
- Every scheduled run publishes something within 20 minutes of its start, including a failure and its reason.
- Delayed or Yahoo quotes never count as live and never give READY.
- "0 READY" must always sit beside the number of names priced.

## 8. Bugs to fix with it

1. The 13:00 New York run on 23 Dec took about 48 minutes to publish. Record where the time went.
2. Eight owner names have no option chain stored, and one chain dates from 18 Dec. The trade list's CHECK
   rows name them.
3. Funds with no earnings report show "earnings date not known". Mark them exempt.
4. One share class has no earnings date while its sister class has one. Use the sister's date.

## 9. Not in scope

- Any change to checks, thresholds, ranking rules or paper books. Ideas go on the 29 Jan review list.
- For that review list: the earnings check misses early results. One name marked READY on 23 Dec issued
  preliminary results on 14 Jan last year, ahead of its earnings date. The same this year would fall before
  the spread expires.
- Live chains for all 136 names, or a price feed that runs all day.
- A second IBKR login or a paid data feed. Consider one only if this fails its test in section 10.

## 10. Done when

1. Two live runs in a row, on two trading days, each price at least 90% of owner names within 5 minutes.
2. Both runs make zero secdef calls and get zero "Too Many Requests" replies. Log both counts, plus total
   requests and seconds, on every run.
3. An API restart just before a run changes neither result.
4. Calls are priced as well as puts on names that have both.
5. With IBKR switched off in a test, the list says NOT LIVE within 20 minutes and the shortlist still
   returns contract IDs and minimum credits.
6. For 5 names, the assistant compares the legs with the live account within a minute of the read. The mid
   credit differs by no more than $0.10 or 5%, whichever is larger.
7. On the same quotes, the trade list gives the same results before and after this change. Covered by a test.
8. The day's movers appear in both runs with a result or a reason, and none has daily bars older than the
   last session.

If test 1 fails after Parts A and B, report the measured numbers before building anything else.

## 11. Build order

1. Part A, and check the table is filled after one night.
2. Part C. It needs only Part A and gives the backup straight away.
3. Part B, then Part E.
4. Part D. Its missing daily bars can be repaired at any time.
5. The bugs in section 8.

---

# Build record

## 23 Dec 2026: Part A built; Parts C, B, E and D not started

Built (one step, as the build order says; the next step waits for the table to be seen filled after one night):

- Migration 089: `option_contract` (key: symbol, expiry, strike, right, trading class) and
  `option_contract_unlisted` (strikes IBKR answered "not listed" for, by month), so those are not asked
  again in the session either.
- `OptionContractStore`. The chain route (`GET /api/ibkr/chain/{symbol}`) reads it before each secdef/info
  and writes every answer back. A stored answer is used for 4 days (`OptionContracts:MaxAgeDays`), which
  covers a weekend plus one failed night. `fresh=true` asks IBKR for every strike; `resolveOnly=true`
  returns contract IDs without asking for any option price; `maxAgeHours` narrows the age. The reply now
  carries `contractsFromStore` and `secdefCalls`.
- The nightly capture asks afresh (`TRADEPRO_CHAIN_FRESH`, set by the capture itself), so the table is
  confirmed by IBKR every night. A contract IBKR no longer lists stops being confirmed and ages out in 4
  days; a changed ID replaces the old one the night it changes.
- After the capture (cloud image only), `confirm_contract_ids` makes the live run's own four chain requests
  for every owner name, IDs only. What was confirmed that night costs IBKR nothing; the rest is resolved.
  One second between requests, a 40-minute budget, one 10-minute wait on "too many requests" and a stop on
  the second. The catch-up run later the same evening continues it. Run-log kind `contract_ids`.
- Read routes `GET /api/options/contracts` and `/api/options/contracts/{symbol}`; MCP tool `option_contracts`.
- Order placement is untouched: `ResolveOptionConidAsync` does not read the store.

Not built in Part A, said plainly:

- "If IBKR rejects its ID": nothing detects a rejected ID in a price reply yet. The nightly confirmation and
  the 4-day limit are the only repair. Part B reads prices by stored ID and is where a rejection is seen.
- Each chain read still makes its own calls for the months list, the strikes list and the share price.
  Part B removes those from the session.

## 23 Dec 2026: the shared request limit, brought forward from Part B on the owner's word

Around 20:00 UTC both health probes read 429 on IBKR's sign-in (/oauth2/token, /iserver/accounts), and the
Fargate 5-minute harvest of 20:08 UTC hit its 420-second limit with 103 of 242 symbols not reached. Every one
of those callers reaches IBKR through the API's one client and one login. `IbkrRequestLimiter` now spaces
every request that client sends, sign-in steps and unsubscribes included: 5 a second by default, setting
`IBKR__MaxRequestsPerSecond`. A caller waits its turn; nothing is dropped. Orders wait their turn too; the
queue is as deep as the number of callers at that moment, so the wait is a fraction of a second.

Not done: the limiter keeps a count of requests sent and requests that waited, but no run logs those counts
yet (section 10, test 2). The news Gateway is a separate program on the same login and is not under this limit.

## Section 8, bug 1: where the 48 minutes of the 13:00 New York run on 23 Dec went

Recorded from the run log and the published board:

- 17:57 and 18:00 UTC: the IBKR health probe read "auth valid but snapshot dark" (SPY served no price,
  lines 0 of 80). At 18:12 the quote was still dark; at 18:15 the probe was clean. Nothing of ours restored it.
- The run waits for a dark feed in five-minute steps (up to 30 minutes) before reading any name. Its first
  name was read at 18:24:16 UTC.
- It then read one name at a time (#715) until its 25-minute reading limit, and published at 18:48:48 UTC:
  run time 2,881 seconds, 39 names read, 6 not read ("the run's 25-minute limit was reached first"), no
  "Too Many Requests".
- So: a dark feed at the start (24 minutes) plus a full 25-minute read. The run publishes nothing while it
  waits, which is why the board still showed 15:15 UTC at 18:33. Part E's "publish something within 20
  minutes" closes that.
- Not found: why the paper feed was dark at 18:00 UTC. It was also dark before the 15:00 UTC run.

## 24 Dec 2026: Part A table checked after one night; Part C built

**Part A, the morning after.** `option_contract` held 140 symbols and 26,552 contracts; all 58 owner names
held IDs on both sides at some expiry 14 to 60 days out. Two faults:

- The first capture with fresh reads timed out at the gateway (60 seconds) on 10 of its first 76 names, and
  those sides were filled from Yahoo. A timed-out fresh read is now read again with the stored IDs (#718).
- One owner name holds no January put IDs: IBKR answered "No Contracts retrieved" for them. "Both sides
  held" counts any expiry 14 to 60 days out, so it did not show this. The shortlist says so on the row.

**Part C.** `trade_list(shortlist=true)`:

- Each row with a pair now carries `min_credit_by_price`: the credit checks 3 and 4 need, the higher of the
  two, at the reference price and 1% and 2% either side. Same two checks, only the distance from the price
  changes. Where a check has no answer (the strike is through the price, or too little history) the value is
  null. It never passes, rejects or ranks a row; a test holds the result unchanged.
- The shortlist takes the last published list, drops any pair with earnings on or before expiry, ranks by
  credit over minimum credit and keeps 15. It then reads the stored contract IDs for those names. A contract
  read that fails costs that name's IDs and never the list.
- Under 10 KB: reasons are cut to 40 characters (the full ones are on the main list) and dropped altogether
  before the reply would pass the limit. Measured on the 24 Dec nightly list: 15 pairs, 14 with both IDs,
  9.5 KB, 0.9 seconds.
- Not built: the shortlist does not re-rank on a new share price; the assistant reads the five prices.
  Until the next list is built, rows built before this change carry no five-price table.

## 24 Dec 2026: Part B built (the fast live run)

**What the run does now.**

1. Share prices: one batched snapshot request for every owner name and every READY or CLOSE name, by the
   underlying's stored contract ID. A closing price that IBKR writes into the last-trade field (marked "C")
   is filed as a prior close and is never an in-session price.
2. Choosing: last night's stored implied volatility and the live share price give an estimate for each
   stored strike. The price rule's own pair search runs on those estimates and keeps at most two pairs a
   name and side. The pair a READY or CLOSE row already shows is always read again. The estimate is never
   published and never sets a result.
3. Option prices: only those legs, by stored contract ID, at most 50 to a request, with one repeat for a
   name whose side came back with no two-sided leg.
4. Judging: the list's and the trade list's existing code, unchanged, on the rows read.
5. The list and the trade list are published after each group of 20 names, then once more at the end.

**New API route.** `POST /api/ibkr/live-quotes` takes up to 50 stock and 50 option contract IDs and returns
their snapshots. It looks nothing up. `GET /api/ibkr/request-counts` gives the requests, waits and "Too Many
Requests" replies since the API started.

**Limits kept.**

- No contract lookup during the session. A name or side with no stored ID gets the reason "contract ID
  missing" and is named in `contract_ids_to_resolve`. The nightly pass already asks for every owner name.
- After a "Too Many Requests" reply the run waits 10 minutes once and continues with what is left. A second
  one stops the reading; the names left say so. Nothing already read is read again.
- Line leases and unsubscribes are the client's, per batch, as for a chain read.

**Logged on every run** (run log and `read` on the list): names priced, contract lookups (0), "Too Many
Requests" replies, snapshot requests, contracts asked, the API's IBKR request count during the run, and the
seconds spent on share prices, choosing, option prices and judging.

**Rehearsal before the session, on stored data:** 58 owner names, 265 legs chosen, 6 option requests. The
full-chain run asked for about 230 chain reads for the same names.

**The name limit** is 80 for the fast read (it was 45).

**Switch.** Setting `spread_live_full_chains` = true, or `--full-chains`, reads whole chains as before.

**Not built or not yet known:**

- Not measured in a session yet. The first fast run is 15:00 UTC on 24 Dec.
- A stored ID that IBKR no longer accepts is not detected: its leg comes back with no quote.
- The API's request count covers every job on the IBKR login during the run, not this run alone.
- A name with no stored implied volatility has no legs chosen and says so.
- The early publish and the final publish each rebuild the trade list.
- Part E (the LIVE / PARTIAL / NOT LIVE status) and Part D are not started.

## 24 Dec 2026: first session numbers for Part B (test 1 not met)

**Dry run from the Mac, 14:33 to 14:45 UTC, nothing published.** 80 of 80 names got option prices, 0
contract lookups, 0 "too many requests" seen by the run, 22 snapshot requests for 536 contracts, 1,346 IBKR
requests by the API. It took 678 seconds against the 300-second target: share prices 131 (this includes
loading stored IDs and daily bars), choosing legs 19, option prices 229, judging and publishing each group
234, final judging 102. The first group of 20 was ready 4 minutes in. 15 of 58 owner names produced a priced
spread; 24 had quotes too wide (3 to 10 minutes after the open), 4 no quotes, 1 open interest too low, and
14 were not read.

**Fault fixed:** those 14 owner names were cut by the 80-name limit, because last night's other candidates
come before the remaining owner names in the read order. The limit no longer cuts an owner name.

**Scheduled run on AWS, 15:00 UTC:** published "no live prices" at 15:31 UTC. IBKR served no in-session
share price for SPY from 15:00 to 15:31 (the health probe says the same at 15:00, 15:15 and 15:30); it was
back at 15:36. The cause is not known. So there is no scheduled fast run measured in a session yet.

**Also seen:** the AWS 5-minute harvest finished 0 to 13 of 247 symbols a run from 14:42 UTC on, and the
API's count of "too many requests" replies from IBKR went from 0 before the open to 21 by 15:36.

**Not changed, per section "If test 1 fails":** the run time. Where the time goes is above.
