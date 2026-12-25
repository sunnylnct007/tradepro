# PUT_SPREADS_ONE_ACCOUNT_V1 — result (25 Dec 2026)

Method: `PUT_SPREADS_ONE_ACCOUNT_GATES_V1.md` (registered da42aca8, before
the harness was written). Harness:
`backtests/studies/put_spreads_one_account_v1.py`. Full numbers:
`backtests/put_spreads_one_account_v1_result.json`.

**Report only. No verdict and no rule change.**

## What was done

The 350 put spreads kept by the price rule judged on the bid/ask credit
were replayed in date order as one account, one contract each (average
width $1,604 a contract). The account took at
most one new spread a day and held at most one spread a sector, with a
limit of 3, 5 or 10 open at once, or none. When several qualified on a day
it took the one with the highest bid/ask credit relative to its past loss.

## Held to expiry

| Account | Trades taken | Total profit | Win rate | Average a trade | Worst fall from a peak | Worst month | Most open at once | Most at risk at once |
|---|---|---|---|---|---|---|---|---|
| Limit 3 | 69 | $2,162 | 84.1% | $31 | −$5,824 (2026-05-22 to 2026-07-24) | 2026-07: −$5,383 | 3 | $6,505 |
| Limit 5 | 82 | $2,978 | 85.4% | $36 | −$5,397 (2026-03-20 to 2026-07-24) | 2026-07: −$4,257 | 5 | $7,249 |
| Limit 10 | 84 | $3,369 | 85.7% | $40 | −$5,006 (2026-03-20 to 2026-07-24) | 2026-07: −$4,257 | 6 | $8,374 |
| No limit | 84 | $3,369 | 85.7% | $40 | −$5,006 (2026-03-20 to 2026-07-24) | 2026-07: −$4,257 | 6 | $8,374 |
| For reference: all 350, no account rules | 350 | $50,204 | 90.0% | $143 | −$9,931 (2026-06-12 to 2026-07-31) | 2026-07: −$8,105 | 35 | $57,307 |

Profit by the year a spread ended:

| Account | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|
| Limit 3 | 271 | 258 | -365 | 432 | 881 | 3,240 | -2,554 |
| Limit 5 | 271 | 258 | -21 | 432 | 881 | 3,289 | -2,132 |
| Limit 10 | 271 | 258 | -21 | 432 | 881 | 3,289 | -1,741 |
| No limit | 271 | 258 | -21 | 432 | 881 | 3,289 | -1,741 |
| For reference: all 350, no account rules | 478 | 1,617 | 19,830 | 1,018 | 4,712 | 7,967 | 14,583 |

## Why the account makes so much less than the 350

- **The 350 are mostly the same few names again and again.** They fall on
  192 days, 83 of them with more than one
  candidate, and 282 of the 350 are from 2022 and 2026. One name appears 45
  times. The 18 names sit in 8 sector groups.
- **One a sector removes 204 of them and one a day removes 62**, leaving 84.
  A limit of 10 never binds: with 8 sector groups the account never held
  more than 6 at once. A limit of 5 drops 2 trades and a limit of 3 drops 15.
- **The 84 taken did worse than the 266 skipped:** +4.59% of width against
  +9.76%. The account takes the first spread in a run of signals for a
  sector and is then closed to that sector until it expires; the later
  entries in the same run, which it skips, did better. Why the first did
  worse was not tested, and with 84 trades the gap is within what chance
  could give (t −1.7).
- **Ranking by credit over past loss did not pick better trades.** Across
  the 350 that ratio has no relation to the result (rank correlation
  −0.06).
- **One trade is larger than the whole profit.** The worst trade lost
  $4,432 (a spread $5,500 wide, entered 29 Jun 2026); the no-limit account
  made $3,369 in total over seven years. One contract each means a
  high-priced name carries three times the dollars of the average.
- **The fall from a peak is as large as the profit.** Every account falls
  $5,000 to $5,800 from its peak in spring and summer 2026, against a total
  of $2,162 to $3,369. All 350 with no rules make $50,204 with a fall of
  $9,931, but need up to 35 spreads open and $57,307 at risk at once.

## Closed at half the credit: not testable on these quotes

The quotes hold a spread's two strikes on a later day for under one day a
trade: 283 later quote days for 350 trades, and
86 of those lacked a leg. Only
3 spreads could be closed early, none of them among
those the accounts took, so every account's figures are identical to held
to expiry (all 350: $49,973 against $50,204). **This says nothing about
whether closing at half the credit helps.** It needs daily quotes for the
open strikes, which the bid-credit paper record will start to collect only
if strikes are stored daily (ONE_SIGNAL_V1, not built).

## Limits

- Profit is booked the day a spread ends, so the fall from a peak and the
  worst month are on closed results, not daily marks.
- 18 names, today's survivors; end-of-day quotes three days a week; quotes
  now used seven times. Which trades an account takes depends on order, so
  the totals move with small changes in the rules.
- 84 trades over seven years, 59 of them entered in 2022 and 2026, is a thin record.

## Addendum 1 (25 Dec 2026): the live maximum-loss limit. Final version

Method: `PUT_SPREADS_ONE_ACCOUNT_ADDENDUM_1.md` (registered 17bbeabd, before
the run). The owner: "This is the final version: no further variations,
whatever it shows." Limit of 5 open, one new spread a day, one a sector,
held to expiry. Report only.

73 of the 350 have a maximum loss above $1,500 for one contract
(10 names). Line A skips them and takes the next qualifying spread. Line B
skips nothing and sizes every trade to $1,500 of maximum loss (a fraction
of a contract for wide spreads, more than one for narrow ones); at most
$7,500 is at risk at once. t uses one observation a month of entry.

| Line | Trades | Total profit | Win rate | t | Worst fall from a peak | Worst month | Worst trade |
|---|---|---|---|---|---|---|---|
| A: live limit, one contract | 74 | $2,158 | 83.8% | 1.97 | −$3,066 (2026-03-20 to 2026-06-05) | 2022-09: −$1,619 | −$1,266 |
| B: every trade scaled to $1,500 of maximum loss | 82 | $6,405 | 85.4% | 2.91 | −$3,984 (2026-03-20 to 2026-07-24) | 2022-09: −$2,190 | −$1,507 |
| C: line A's trades, scaled | 74 | $3,615 | 83.8% | 2.01 | −$4,893 (2026-03-20 to 2026-06-05) | 2022-09: −$2,190 | −$1,507 |

Profit by the year a spread ended:

| Line | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|
| A | 271 | 258 | 949 | 432 | 0 | 1,149 | -902 |
| B | 460 | 547 | 980 | 647 | 366 | 3,987 | -583 |
| C | 460 | 547 | 1,651 | 647 | 0 | 1,885 | -1,576 |

- **Line A (the live limit) makes $2,158 on 74 trades, t 1.97**, just under
  2. Its worst fall is $3,066 against $5,397 without the limit: the limit
  removes the $4,432 loss and cuts the worst trade to $1,266. The fall from
  a peak is still larger than seven years of profit. It takes no trade in
  2024.
- **Line B (every trade scaled) makes $6,405 on 82 trades, t 2.91**, with a
  worst fall of $3,984. Equal risk a trade roughly doubles the profit of
  one contract each ($2,978) and lowers the fall, because no single wide
  spread dominates and narrow spreads carry more than one contract.
- **Both lines lose in 2026** (−$902 and −$583), the year with the most
  trades, and the worst fall in every line runs from 20 Mar 2026.
- Equal risk does better than the cap on these trades, but that is one
  comparison on 74 to 82 trades from 18 surviving names, read after six
  earlier uses of the same quotes. Fractions of a contract cannot be
  traded: B is a sizing reference, not an account that could have been run.
