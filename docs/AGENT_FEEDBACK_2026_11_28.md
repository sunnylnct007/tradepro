# Agent feedback — live use of the new tools, 28 Nov 2026 (evening)

Tested against the live book after #495–#506 shipped. These are defects and small
additions found in use. They are fixes to shipped items, not new build-list items.
Account figures are left out on purpose.

## A. Defects (fix first, in this order)

1. **put_book: no cash, so no ACCEPT.** `cash_available_usd` is null, so every
   want-to-own put reads HOLD instead of ACCEPT, and every month of the cash calendar
   reads "unknown". Read cash from the Flex cash report. Until that exists, show the
   owner input on the card with the date it was last set, and turn the row amber when
   it is more than 3 days old.
2. **put_book: earnings inside the expiry only acts within 20 days.** SNOW has
   earnings on 2 Dec inside two short puts (Jan and Feb). Both rows read HOLD, with
   `earnings_inside_expiry: true` and no warning. Rule: any earnings inside a short
   put's life gives an `EARNINGS_INSIDE` flag with "decide by <day before>", whatever
   the DTE. Closing stays the owner's call. The 20-day rule can stay as the
   auto-CLOSE trigger.
3. **put_book: `cheap_exit` fires on 12 of 14 rows.** "+10% off the 10-day low" is
   true of nearly everything after a bounce, so it carries no information. Require the
   bounce to reach the name's 20-day average or a marked resistance, and the sector
   ETF not to be on a down day. Rank the rows and show the top 3 only.
4. **earnings_moves: claims a clean result with no data.** For SNOW it returned
   `n: 0, verified: true`, although the store holds 12 report dates and the daily bars
   exist. Compute the moves from the report-date store plus daily bars. Any `n: 0`
   must read `verified: false` with a gap message.
5. **Earnings store: provisional dates sit next to the real one.** Examples: NVDA
   17 and 25 Nov; MRVL 26 Nov, 30 Nov and 1 Dec; CRDO 30 Nov, 1 Dec and 2 Dec;
   ORCL 8 and 14 Dec; SNOW 1 and 2 Dec. Within ±10 days keep the row uploaded last.
   After the event, keep only rows uploaded after the report date. `get_events`
   picked the right dates today; `get_earnings_calendar` did not, and anything else
   that reads the raw store will be wrong too.
6. **income_monitor is incomplete.**
   - The QQQ Dec 11 call spread and the SMH four-leg position are missing.
   - Closes are from 25 Nov on 28 Nov.
   - ABBV Jan 15 is unpriced ("IBKR returned NO strikes for conid … JAN27"). The Jan
     15 contract is a monthly expiry, so the lookup is probably using the wrong month
     or trading class.
7. **put_book: no owner override.** NVDA Dec 205 reads CLOSE because of rule 5 (gap
   more than 10% below the effective cost). The owner has decided to take assignment.
   Add a per-contract override (settings-kv `put_overrides`: contract, decision,
   reason, date). Show it on the row as "OWNER: ACCEPT (28 Nov)" next to the engine's
   verdict, and never hide the engine's verdict.
8. **fomc_stress and covered_calls return "no block yet".** They only fill when the
   live-risk publish runs, which last ran at 14:50, before they shipped. Re-run the
   publish after each deploy that adds a block. Until the block exists, the error
   should say when the next publish is due.

## B. Small additions to shipped items

9. **Early-assignment flag on each short put.**
   - Time value = mark − intrinsic.
   - Time value ≤ $1: `EARLY_ASSIGNMENT_LIKELY`, "can be assigned any day". Today's
     NVDA Dec 205 has about $0.40 left.
   - Time value ≤ $5: `EARLY_ASSIGNMENT_WATCH` (GOOGL, CRDO and SKHY sit at $2–4).
   - Show it on the put-book card and in the cash calendar.
10. **Make the cash calendar cumulative, with a "plan" column.**
    - Shares assigned in one month use cash before the next month. December's
      assignments must reduce January's free cash.
    - Add a second column, "after planned closes": puts the owner has marked to close
      are taken out, using the same overrides as item 7.
    - The month at risk is the first one where cumulative assignments exceed free cash
      above the reserve. Today that is January.
11. **Do not build a "fade the earnings pop" recipe.** The pre-registered study
    (`strategies/EARNINGS_POP_FADE_*_V1.md`, PR #500) failed:
    - After a gap-up of at least 4% with the sector below its 50-day average, the
      stock was lower 5 days later only 34% of the time. The median 5-day move was
      +2.4%.
    - A call about 7% above the entry close was crossed within 10 days 45% of the time.

    The trade-fit panel (#506) must not suggest a short or a call spread because a
    name gapped up on earnings.
12. **Show history depth honestly.** In the bar store, CRDO and CRWV start in 2025
    and SKHY in July 2026. Any statistic computed for these names (earnings moves,
    trend reads, correlation) should show its sample size and start date beside the
    number.

## C. Checks to run after the fixes
- The put-book card shows: CRDO close (earnings 1 Dec); MRVL flagged (earnings
  1 Dec); both SNOW puts flagged (earnings 2 Dec); NVDA owner ACCEPT with early
  assignment likely.
- The cash calendar shows December assignments reducing January's free cash.
- `earnings_moves SNOW` returns at least 10 moves.
- `fomc_stress` and `covered_calls` return data.

## D. Income scan board (owner screenshot, 29 Nov) and trade-fit coverage

13. **Leaders are missed.** PANW, at its highest close since the 17 Nov report
    (+10% and +6% on 3–5× volume, holding up while XLK is 11% off its high), was not
    on the board. `trade_fit` refused it ("not in the scored list"). Two fixes:
    - `trade_fit` scores any symbol asked for.
    - The income scan adds a relative-strength feed: names above their 20-day average
      while their sector ETF is below its 50-day, after earnings, with no event inside
      45 days.
14. **A naked put is on the board.** "SELL A PUT IWM 265 … risk $26,140 (NO floor)"
    breaks the defined-risk rule. A row with no long leg is not shown as a trade.
    "max loss not priced" rows (NVDA, ORCL, COST, MSFT) are the same case: until the
    long leg is priced, show "not priced — no trade".
15. **The EV does not agree with the chance shown.** For a spread, the breakeven
    probability is risk ÷ (risk + credit). Examples:
    - DIA 490/462: $2,452 risk against $348 credit needs about 88% to break even. The
      board shows 65% "expires worthless" and EV +0.64%.
    - MS: needs about 89%, shows 62%.
    - UNH: needs about 85%, shows 65%.

    Either the EV model counts partial outcomes it doesn't show, or it's wrong. Show
    the breakeven probability next to the chance, and print the EV's inputs.
16. **Credit-rule failures still appear.** MS (13% of width), DIA (14%), UNH (18%),
    CVX and GOOGL (20%) are below the owner's 20–25% (index / low-vol) and ⅓ (volatile)
    minimums. Rows that fail the owner's class minimum go below a "fails owner rule"
    divider, not in the main list.
17. **Rows the book already blocks still show.** NVDA (semis segment over its cap),
    GOOGL/GOOG ("no more of this name") and ORCL (held) should read BLOCKED with the
    reason, as `trade_fit` already does.
18. **Payoffs that are too small.** INTC 50/48 ($48 credit) is below the owner's
    minimum worthwhile trade. Add a minimum credit in dollars per trade (owner input)
    and hide rows below it.
19. **The FOMC is not named on the rows.** Every 21–34-day row crosses the 9 Dec FOMC
    and the 10 Dec CPI. Show the events on each row (the `get_events` names already
    exist).

## E. Progress tracker target (owner decision, 29 Nov)

20. **Monthly income target: £3,000.** That is covered-call premium plus realised
    put-spread profit, net of realised spread losses.
    - Add `income_target_gbp_month` as an owner input.
    - The tracker (review item 9) shows this month's booked income against it.
    - Show a split row: covered calls vs spreads.
    - Show the count and total of realised losses beside it, so a month that hits
      target by taking large losses is visible.
