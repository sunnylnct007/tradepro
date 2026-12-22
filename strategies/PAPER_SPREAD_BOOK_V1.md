# PAPER_SPREAD_BOOK_V1 — INCOME_PUT_SPREADS_V1 amendment: the paper spread book

Date: 22 Dec 2026. Status: for build. Registered name: `PAPER_SPREAD_BOOK_V1`.
This file is committed before the first row is written. The rule in §3 does not
change until the readouts in §8.

It is §14 of `INCOME_PUT_SPREADS_V1.md` (§13 is used in SHARED_CONTEXT for the
owner-history work).

Public repo: the owner's money figures are not in this file. The maximum loss a
spread is sized to (§5) is held in settings (`paper_spread_book`, key
`max_loss_gbp`).

## 1. What this adds, and why

TradePro finds and prices put spreads every night, but nothing follows them
forward. No paper lane trades them, and the order system cannot hold an option
yet (`OPTION_EXECUTION_SCOPE.md`, stages S2 to S5).

This book records spreads at in-session IBKR quotes and marks them daily. It
sends no orders, paper or live. It should answer three questions:

1. Does the best-tested rule make money going forward?
2. How much of the result depends on filling near mid?
3. Is it better to close at 50% of the credit or hold to expiry?

Owner decision, 22 Dec 2026: signals are TradePro's core job, put spreads come
first, and forward trades count for more than backtests.

## 2. How it relates to what exists

| Existing piece | Relationship |
|---|---|
| `IV_RANK_NO_EARNINGS_V1` (16 Dec, FAIL, closest spread rule) | Source of the entry rule. +4.90% of width, t 3.54, 84% won, but 92% of the profit came from 2026 and it lost 2.06% at bid/ask |
| `SPREAD_REAL_CHAIN_GATES_V2` (accumulating to mid-2027) | Unchanged. It replays after-close captures with a different entry (momentum, 18 to 24 days, 0.30 delta). This book uses in-session quotes |
| `spread_candidates` | Not used to choose trades. It ranks by credit against break-even, which favours far strikes (one 22 Dec candidate was 0.13 delta), not the tested 0.25 |
| `income_put_spreads_manual_trades` ledger | Not used. It holds the owner's live trades. Paper rows must never mix with it |
| `options_paper_position` (migration 050) | Not used. It has one strike and a wheel state machine |

## 3. The rule (frozen)

Same as `IV_RANK_NO_EARNINGS_GATES_V1` unless marked (new).

| Item | Rule |
|---|---|
| Names | `spread_candidates.universe()`. Tag each row `single` or `etf` |
| Expiry | 30 to 45 calendar days out, nearest to 37. None in range = no trade |
| Short put | Delta nearest 0.25, inside 0.20 to 0.30 |
| Long put | Strike nearest 5% of spot below the short, inside 2.5% to 8% |
| Earnings | None between entry and expiry, using `income_spreads._earnings`. Unknown = left out. ETFs exempt |
| IV rank | One-year rank, 100 × (IV now − low) ÷ (high − low), at least 100 readings. This is not a percentile |
| Repeat entries (new) | One unit per (name, expiry), entered on the first day it qualifies for its arm |
| Trend (new) | Recorded, not a filter. The tested rule had none |

### Arms

| Arm | Condition |
|---|---|
| RULE (judged) | IV rank 50 or more |
| CONTROL | IV rank under 50, everything else the same |
| UNRANKED | Fewer than 100 readings. Recorded, never judged |

A name entered as CONTROL may later enter RULE for the same expiry if its rank
rises to 50. Mark the second row `also_control = true`.

Recording CONTROL costs nothing, because there are no orders. It is the only way
to tell whether the IV rule helps or whether put spreads simply did well.

### Daily signals

Of the day's new RULE rows, the two with the highest IV rank get
`signal = true`. These feed the owner's daily message. The book records every
qualifying row, so the two-a-day limit does not bias the result.

## 4. Quotes: in-session only

Known fault this must guard against. On 22 Dec at 11:26 UTC, `spread_recheck`
returned PASSES for a spread labelled "IBKR live chain". Every leg matched the
previous evening's capture to the cent; only spot had moved. The response did
say `market_open: false`, but the verdict still read as a live pass.

A row may be written only if all of these hold:

1. The US session is open by the exchange calendar, including holidays and
   half-days. `us_session_open()` checks weekday and hours only, so do not rely
   on it alone.
2. Both legs are two-sided, with ask ≥ bid > 0.
3. The two legs' four quotes are not all identical to the last capture from an
   earlier session. If they are, reject as `held_quotes`.
4. The source is IBKR. Never use the Yahoo fallback.

Otherwise write no trade, and log the name with the reason. A missed name is
never filled in later from another day's price.

## 5. Fills and exits

Record three prices for every entry and every daily mark:

| Fill | Entry credit | Cost to close |
|---|---|---|
| mid | mid | mid |
| q25 (judged) | mid − 25% of (mid − bid/ask credit) | mid + 25% of (bid/ask cost − mid) |
| natural | bid/ask credit | bid/ask cost |

Fees: 0.2% of width on entry, and again on any close or in-the-money expiry.

Each spread is followed under three exits at once, at each fill:

| Exit | Rule |
|---|---|
| X1 | Close when the cost to close is 50% of the entry credit or less, at the same fill |
| X3 | Hold to expiry |
| X2 (reported only) | Close when the cost to close reaches 3× the credit |

- Checks happen once a day, at the daily mark. No intraday triggers.
- Expiry settles on the official close: loss = min(max(short − close, 0), width).
- A day without valid quotes is `mark_missing`. It is counted, not estimated.
- X1 and X2 are not judged for a spread missing more than a quarter of its
  marks. X3 still is.
- Results are in % of width. Also show money at the number of contracts that
  fits the owner's maximum loss per spread (settings, see the top of this file).

## 6. Schedule

One run each US session at 14:45 New York. On half-days, run 75 minutes before
the close. In order:

1. Mark every open spread and apply exits.
2. Settle anything that expired on an earlier session.
3. Record new entries.
4. Publish `today-setups/paper_spread_book`, with the day's signals.

This leaves about 15 minutes before a 20:00 London message.

Host: Fargate, not the Mac. On 21 Dec the Mac slept and captured 2 of 128 names.

IBKR login: logging in to the live account can take the market-data session from
the paper login. If the chain is dark, retry until 15:30 New York, then record
the day as missed and alert.

Deploys: none between 12:00 and 16:15 New York. On 22 Dec `pre_trade_check`
failed at 10:38 UTC as the API restarted.

## 7. Build

### Before the first day

- Backfill one year of IV for the book's names with the existing
  `cli/iv_backfill.py`. Own history was about 80 days for one name on 22 Dec,
  and the rule needs 100. Without this, those names go to UNRANKED. It needs the
  Gateway, so use the timed IBKR pause and stay out of US hours.
- Report the readings held per name. Do not start with RULE empty for lack of
  history.

### Storage (next free migration)

`paper_spread_book`, one row per spread:

- `id, book_version, arm, also_control, signal`
- `symbol, kind, entry_at_utc, expiry, dte`
- `short_strike, long_strike, width, spot, short_delta, short_iv`
- `short_bid, short_ask, long_bid, long_ask`
- `credit_mid, credit_q25, credit_natural`
- `iv_rank, iv_rank_readings, iv_low_1y, iv_high_1y, hv30`
- `next_earnings, earnings_basis`
- `trend_label, spy_above_200d, sector, git_sha`

Unique on `(book_version, symbol, expiry, arm)`.

`paper_spread_mark`, one row per spread per session: `spread_id, session,
status`, four leg quotes, `spot, cost_mid, cost_q25, cost_natural`.

`paper_spread_exit`, one row per spread, exit and fill: `spread_id, exit, fill,
closed_session, reason, pnl_share_of_width`.

Entry rows are never edited after they are written.

### Code

| Need | Reuse |
|---|---|
| Names | `spread_candidates.universe()` |
| Live chain | `income_spreads._live_chain()` plus the §4 checks |
| Earnings | `income_spreads._earnings()` |
| Strike choice | Same steps as `trades()` in `backtests/studies/rich_iv_spreads_v1.py` |
| Trend label | `spread_candidates.trend_of()` |
| Publish | `cli/income_spreads._publish()` |

New: `paper_spread_book.py`, `cli/paper_spread_book.py` and an MCP tool
`get_paper_spread_book` returning open spreads, today's signals, the record by
arm, exit and fill, and missed days.

## 8. Readouts

Thirty spreads that share two expiry dates are close to two market outcomes, not
thirty. There are therefore two readouts.

**First read:** 30 closed RULE spreads under X1, taken at the next monthly
review. It answers:

- Do entries and marks arrive every day?
- What is the gap between mid, q25 and natural?
- Which way is it heading?

It cannot fund the strategy, and no rule changes because of it.

**Verdict:** at least 100 closed RULE spreads across at least 12 independent
expiries (dates at least 21 days apart). Judged at q25, separately for X1 and X3:

| # | Test | Pass |
|---|---|---|
| P1 | Mean result after fees | Above zero, t ≥ 2 clustered by expiry |
| P2 | Each half, split by date | Above zero in both |
| P3 | RULE minus CONTROL | Above zero, t ≥ 2 clustered by expiry |
| P4 | Concentration | No name or calendar quarter over 40% of the profit |
| P5 | Coverage | At least 90% of expected marks present |

Always report mid and natural beside the judged figure. If q25 passes and
natural loses, say so in the headline.

X1 against X3 is reported on the same spreads as a paired difference.

## 9. What to expect at the start

January will be slow. Most companies report before the 19 Feb expiry. Of the 58
names on the 21 Dec desk list, 11 have a next report after it. Some of those
dates are estimates, and a name also needs an IV rank of 50 for RULE.

| Expiry | Entry window (30 to 45 days) |
|---|---|
| 29 Jan 2027 | up to 30 Dec 2026 |
| 19 Feb 2027 | 5 to 20 Jan 2027 |
| 19 Mar 2027 | 2 to 17 Feb 2027 |

Weekly expiries add some. An empty day is a correct result. Do not loosen the
rule to fill it.

## 10. Acceptance tests

1. Held quotes: both legs identical to the previous session's capture → no row, reason `held_quotes`.
2. Market closed, holiday or after an early close: no row.
3. Strike choice: on a fixed chain, picks the same strikes as `rich_iv_spreads_v1.trades()`.
4. Earnings: a report before expiry → left out. An estimate within 7 days after expiry → left out as unknown.
5. IV rank: 99 readings → UNRANKED; 100 readings at rank 50 → RULE; at 49.9 → CONTROL.
6. Fills: mid 1.00 and natural 0.60 → q25 credit 0.90. Mid cost 0.50 and natural cost 0.70 → q25 cost 0.55.
7. X1: closes at mid on a day when natural has not reached 50%, and leaves natural open.
8. Expiry: 100/95 spread, close 97 → loss of 3.00, or 60% of width, before credit and fees.
9. Re-run: running twice in one session adds no duplicates.
10. No orders: `placed_orders` is 0 and no order route is imported.

## 11. Not in this amendment

- Real paper orders. They follow `OPTION_EXECUTION_SCOPE.md` once the order system can hold two-leg options.
- Anything on the live account.
- Call spreads. They lost 7.8% to 8.5% of width in `RICH_IV_SPREADS_V1`.
- New entry filters. Ideas go on the list for the next monthly review.
