# SWING_RULE_TESTS_V1 — pre-registered gates (12 Dec 2026, before any result)

Owner work list of 12 Dec 2026 ("swing rule tests", tests 6, 7, 8). Harness:
`backtests/studies/swing_rule_tests_v1.py`. Test only: nothing goes live from
this result. A scanner or an alert is built only after a pass and an owner
ruling.

## Data

- **Membership**: daily S&P 500 member lists, fja05680/sp500 at the commit
  pinned in `rotation_pit_v1.py`. A name can trigger only on a day it was in
  the index. A position already open is held to its exit.
- **Prices**: the yfinance daily bars cached for `rotation_pit_v1` (open and
  split-adjusted close, to 3 Dec 2026). Research cache, not the golden store.
  Dividends are ignored: this understates longs and flatters shorts slightly.
- **Nasdaq-100**: the owner's spec names it. No point-in-time Nasdaq-100 list
  is held, so it is not in the verdict. The same tests on today's harvest list
  (which holds the large Nasdaq names) are reported beside the verdict as
  **C0, survivor list**, to show how much a survivor list flatters each rule.
- **Verdict window**: entries 2016-01-01 to the last entry with a full life
  ahead (11 calendar years, 2026 part). Halves: 2016–2020 and 2021–2026.
  2008–2015 is reported and labelled biased (20–37% of members unpriced).
- **Known gap**: members with no free price history (acquired, bankrupt,
  private) cannot trigger. Share unpriced per year is reported. A buy in a
  name that later failed is missing, which flatters test 6 and hurts test 8.
- Removed-name tickers reused by a later company are dropped (30-day rule of
  `rotation_pit_v1`).

## Indicators

EMA(20), EMA(50) and Wilder RSI(14) on the split-adjusted close, using data
up to and including the signal close. A name needs 100 sessions of bars.

## Test 6 — buy the pullback to the 50-day average in an uptrend (primary)

- Signal at the close: EMA20 > EMA50, close ≤ EMA50 × 1.02, RSI(14) < 45.
- Buy at the next session's open.
- Exit at the first daily close where the return from entry is ≥ +10% or
  ≤ −7%, else at the close of the 25th session after entry.
- One position per name. Costs 0.05% a side.

Variants:

- **6a**: add SPY's close above the average of its last 20 completed weekly
  closes.
- **6b**: skip a signal when an earnings report falls inside the next 25
  sessions. Earnings dates are held for about 244 names from 2020. Graded
  only on names and dates with coverage; the coverage is stated.
- **6c**: a bull put spread in place of the stock: short strike at the
  EMA50 on the signal day, long strike 5% below it, life 25 sessions
  (about 35 calendar days). No option-price history is held, so the measure
  is the **cost at expiry as a share of width**, the credit the trade needs
  to break even. It is compared with the same spread opened on any uptrend
  day in the same name. A model credit (Black–Scholes, 20-session volatility,
  no skew) is shown beside it and is not graded. 6c cannot pass on a profit
  figure; it can only show whether the trigger lowers the cost.

Reported: trades, mean %, win rate, worst trade; mean per year and the worst
year; each half; by GICS sector (today's sector); by tercile of 60-session
volatility at entry.

**Owner's pass bar (6, 6a, 6b):** mean above +1.5% a trade after costs,
positive in both halves, positive in at least 70% of the calendar years
(8 of 11).

**Second bar, added here and reported as its own verdict:** the trigger must
add something over buying the same names on any uptrend day. Null: same
names, entry on every day with EMA20 > EMA50 while a member, same exits, one
position per name. Each trade's return is taken against its own name's mean
over all its null trades. The rule beats the null if its mean is higher by
0.5% a trade with a delete-one-month jackknife t of 2 or more, in both
halves. Also reported: the mean return less SPY's return over each trade's
own dates. Reason: every swing study so far that looked good on its own
return had the same return on any day in a rising market.

A result that passes the owner's bar and fails the second bar is reported as
"pays, but no better than buying any uptrend day".

## Test 7 — sell into strength, buy back at the 20-day average

- Signal at the close: RSI(14) > 70 and close > EMA20 × 1.08.
- Sell at the next open. Buy back at the first close at or below EMA20, or
  at the close of the 30th session.
- Result per attempt = sale price ÷ buy-back price − 1, less costs. Positive
  means the shares came back cheaper.
- Reported: attempts, mean, share bought back cheaper, share forced at 30
  sessions, each half, each year.
- **Reject (retire the idea)** if the mean is at or below zero in the verdict
  window. **Keep for a closer look** only if the mean is above +1% with a
  jackknife t of 2 or more in both halves.

## Test 8 — short rallies in a downtrend (low priority)

- Signal at the close: EMA20 < EMA50, close ≥ EMA20, RSI(14) > 55.
- Short at the next open. Exit at the first close where the short's return is
  ≥ +8% or ≤ −6%, else at the close of the 20th session. Costs 0.05% a side;
  borrow cost is not modelled.
- **Pass**: mean above +1.0% a trade, jackknife t of 2 or more, positive in
  both halves. Earlier short studies (TECHNICAL_SHORTS_V1, SHORT_TIGHT_TARGETS)
  all failed; a pass here would need explaining.

## Placebo

The harness is run once on random-walk prices before the real data. Test 6
against its null, and tests 7 and 8, must sit within noise there (|t| under
2.5). If they do not, the grading is wrong and no real result is quoted.

## Limits stated before the result

- Exits are on daily closes; an open gap through the stop is taken at the
  close, so the worst trade can exceed −7%.
- Sector is today's sector.
- The other agent's check (six names, 1–2 years, 32 trades, about +4%) used
  hand-picked winners. It is a hint and carries no weight here.

Nothing in this file changes after the run. Corrections go in a result file.

## Amendment 1 — 12 Dec 2026, after the placebo, before any real data

The placebo (random-walk prices) was run first, as registered. It exposed two
measures that report an effect where none exists. Both are corrected here. No
real price had been read by the harness at this point.

1. **Test 7 measure.** "Sale price ÷ buy-back price − 1" averaged +0.63%
   (t 5.6) on random walks: a ratio with the uncertain price underneath is
   positive on average by arithmetic alone. The measure is now
   **1 − buy-back price ÷ sale price**, the cash saved per dollar sold. On
   the placebo: +0.01%, t 0.07. Thresholds unchanged.
2. **Test 6c comparison.** The trigger requires the close to sit at the
   50-day average, so its spread is at the money, while on an ordinary
   uptrend day the same strike is far below the price. The registered
   comparison measured that difference in strike distance (+20.6 points of
   width on the placebo), not the trigger. The any-uptrend-day spread now
   uses the same strike distance: close × the median (short strike ÷ close)
   of the rule's trades. A residual of +1.7 points remains on the placebo,
   so a 6c difference inside ±3 points of width is reported as no difference.
