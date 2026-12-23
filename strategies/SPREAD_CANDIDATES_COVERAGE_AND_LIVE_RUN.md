# Spread candidates: scan the owner's names, at live prices

Date: 22 Dec 2026. Status: for build. This is a fix to the existing spread_candidates list, not a new
strategy. The price rule does not change. Read against main at a1497bc.

The repo is public: the owner's names are held in settings and are not written here. Where the owner's
text named them, this copy says how many.

## 1. The problem

The owner had to name four stocks himself on 22 Dec. The list should have brought them to him. Measured
from the list published at 02:39 UTC on 22 Dec, against his two watchlists (58 different names):

| What happened | Count |
|---|---|
| Never scanned: not in universe() | 15 |
| Scanned, but no expiry 14 to 60 days out was held | 2 |
| Every pair set aside as too wide on closing quotes | 4 |

So 21 of 58 names got no real answer. In the high-volatility list it was 9 of 14, and that list is where
the option premium is highest.

The list is also built once, overnight, from closing quotes. On 22 Dec chips fell 5% to 9% after it was
built and nothing re-ran.

## 2. What stays as it is

- The price rule: credit at least 1.5 times the average historical loss (full record and each half), at
  least 10% of width, at least $1, and the maximum loss in settings.
- The nightly list and its schedule.
- PAPER_SPREAD_BOOK_V1. It keeps its own names, rule and 14:45 New York run.
- No orders, paper or live.

## 3. Fix A: scan every watchlist name

- Add the missing names to the existing setting option_capture_extra_symbols. _income_universe() already
  reads it. Append to the current value. Do not replace it.
- Add a setting owner_watchlist_symbols holding all 58 names. The paper login cannot be assumed to see the
  live account's watchlists, so this is a stored copy that the owner updates.
- After each scan, publish coverage.owner_names: how many were priced, and every name that was not, with
  the reason. Show it at the top of the list.

Before adding the names, check each has daily bars. The rule needs history, and judge_symbol cannot price a
name without it. Harvest any that are missing. Names with a short history must say so on the row.

PAPER_SPREAD_BOOK_V1 uses the same universe(), so Fix A would also widen the paper book without anyone
deciding to. Keep the new names out of that book until the monthly review on 29 Jan 2027: skip them there
with the reason added_later. They also have no year of IV readings yet, so they could not be ranked anyway.

## 4. Fix B: always hold a usable expiry

Two names were in the scan but held only 19 Mar 2027. The cause is not diagnosed. Find it first: check what
the main pass (35 days) and second_expiry_pass (21 days) returned for both names on 21 Dec, and whether the
March rows came from a different job.

Then, whatever the cause:

- After a name's capture, check that at least one stored expiry is 14 to 60 days out.
- If none is, ask IBKR again with prefer_monthly=False at 35 and then 21 days.
- If there is still none, report the name as no_expiry in coverage.owner_names. Do not count it as scanned.

## 5. Fix C: a live run during the session

| Item | Choice |
|---|---|
| When | 10:00 and 13:00 New York. Skip US holidays. On half-days, 10:00 only |
| Where | Fargate. The nightly job already used 739 of Lambda's 900 seconds |
| Quotes | IBKR in-session only, never Yahoo |
| Output | New artifact today-setups/spread_candidates_live. The nightly list is not overwritten |

10:00 New York is 30 minutes after the open, so spreads have had time to narrow. 13:00 catches a news day
and finishes before the paper book's 14:45 run.

Which names. Reading every chain live is too slow. Take, in this order, up to 45 names:

1. Watchlist names that got no real answer overnight (§1).
2. The remaining watchlist names that moved 3% or more since the last close.
3. Last night's candidates.
4. Near misses: credit at least 70% of what the rule needed.
5. The remaining watchlist names.

List any name left out because of the cap.

How. Read each chain live, then judge it with judge_symbol / best_spreads, using the live price as the last
close, as recheck_pair does. judge_symbol checks that bars reach the last settled session, so pass the live
price as an added bar. Search all pairs, not just last night's strikes. Both puts and calls.

Quote guards. Reuse §4 of PAPER_SPREAD_BOOK_V1: session open by the exchange calendar, both legs two-sided,
and not identical to an earlier session's capture.

Storage. Do not write these quotes to option_quote_daily. That table feeds tests that assume closing quotes.

When IBKR is dark. The code notes that live prices go dark while the live account is logged in. Retry every
5 minutes for 30 minutes. If still dark, publish "no live prices" with the time. Never publish last night's
numbers as live.

MCP. spread_candidates should return the live list when it is under 3 hours old and the session is open.
Otherwise return the nightly list, clearly labelled.

## 6. Fix D: put the usable ones first

The owner dropped most of last night's candidates for the same two reasons. Do that sorting for him. These
are labels and ordering, not a change to the rule. Nothing is hidden.

Every row shows:

- distance below the 52-week high
- the desk verdict for that name, and its reason
- the nearest stored swing low (puts) or swing high (calls), and whether the short strike is beyond it
- next earnings date

Then publish top, at most 5 rows. A put row is left out of top if:

- the price is within 5% of its 52-week high (setting near_high_pct)
- the desk verdict is a daily downtrend
- earnings fall before expiry
- the short strike is above the nearest swing low

A call row is left out if earnings fall before expiry, or if the short strike is below the nearest swing
high. The existing call timing condition still applies.

Rows left out stay in the full list with the reason. If top is empty, say "nothing passes today" and show
the three nearest misses with the credit each one needs.

The 5% is a starting value, not a tested one. Review it on 29 Jan 2027.

## 7. Fix E: spread_check should price the strikes it is asked about

On 22 Dec it often fell back to delayed Yahoo quotes, with messages such as "IBKR quoted 5 legs but not
strike(s) 490" (seen on five names). spread_recheck avoids this by asking IBKR for a window around the pair
(recheck_window). Check whether spread_check can use the same window.

If a Yahoo quote is used while the US session is open, the reply should say quotes_delayed: true beside the
verdict.

## 8. Names to add

Fifteen names, in settings only. Not committed to the public repo.

## 9. Done when

- Every one of the 58 names is either priced or listed with a reason.
- The two names of §4 hold an expiry 14 to 60 days out.
- On a normal session, the 10:00 run is published by 10:30 New York.
- Every row in the live list carries an IBKR quote time from that session.
- A test with held or one-sided quotes produces no row.
- A test with IBKR dark publishes "no live prices", not last night's list.
- Existing spread tests still pass, and the nightly list gives the same verdict as before for any name
  whose data did not change.

## 10. Build order

| Step | What | Code? |
|---|---|---|
| 1 | Fix A: keep the new names out of the paper book, then add them in settings | One small check |
| 2 | Fix B, the missing expiry | Yes |
| 3 | Fix C, the live run | Yes, plus a schedule in ccit-infra |
| 4 | Fix D, top and the labels | Yes |
| 5 | Fix E, spread_check strikes | Yes |

Owner, 23 Dec 2026: build in the order A, C, B, D, E. For B, find the cause before changing any code.
No deploys 17:00 to 21:15 UK.
