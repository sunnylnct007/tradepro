# OWNER_HISTORY_V1 — result

19 Dec 2026. Pass marks: `OWNER_HISTORY_V1.md` (commit 8b7925af, before any
figure). Harness: `backtests/studies/owner_history_v1.py`; aggregates:
`backtests/owner_history_v1_result.json`. The broker report and the per-trade
detail are private and are not in the repository.

## Verdict: FAIL, 1 of 5. Day selection is not shown.

84 stock trades entered on an exchange, 20 May to 18 Dec 2026, 24 names.
Against the same name bought on any other day in the period and held as long,
the owner's trades were 0.41 points worse on average (t −0.37): no different
from picking the day at random. The first half of the trades beat that
comparison by 4.10 points and the second half lost to it by 4.70.

| | Test | Result | |
|---|---|---|---|
| O1 | At least 30 trades | 84 | pass |
| O2 | Mean excess above 0, t at least 2.0 | −0.41 pts, t −0.37 | fail |
| O3 | Mean return and total net profit above 0 | mean −4.62%, total below 0 | fail |
| O4 | No name above 40% of total net profit | total net profit not above 0 | fail |
| O5 | Mean excess above 0 in each half | first +4.10 pts, second −4.70 pts | fail |

Lot matching agrees with the broker's own realised figure to 0.0% on every
exchange close. Positions still open are marked at the 18 Dec close.

## What the trades do show

- **More winners than losers, and the losers were far larger.** 55% of trades
  made money and the median trade made 0.82%; the mean was −4.62% and the
  return on all money put in was −6.74%.
- **August and September were good on both measures.** 30 trades, 75 to 78%
  winners, 2.7 and 5.0 points better than a random day in the same names
  (t 2.8 and 3.6). **October undid it:** 42 trades, half of the whole sample,
  43% winners, mean −9.96%, 4.64 points worse than a random day (t −2.8).
- **One name supplied 80% of the net loss; the next supplied 11%.** The three
  most traded names are 61% of trades and ran 2.22 points behind a random day
  (t −1.5). Everything else, 33 trades, ran 2.57 points ahead (t 1.65), and
  still lost 3.46% on the money put in.
- **Same-day trades are the nearest thing to a lead.** 16 trades, 69% winners,
  mean +1.22%, 1.21 points better than that session's open to close (t 1.85).
  Too few to call.
- **Shorts were flat.** 17 trades, mean +0.34%, excess +0.48 points (t 0.8).
- **Positions held to the end carry most of the damage.** 9 trades still
  partly open average −24.95% at the 18 Dec close. The 75 fully closed trades:
  mean −2.18%, excess +0.37 points (t 0.3).
- **Entries were well placed inside the day.** Buys filled 0.50% below that
  session's close on average (median 0.27%). 57 of 65 long entries were made
  below the previous close; buying the dip did no better than a random day
  (−0.64 points).
- SPY over the same spans as the long trades: −1.58% on average. Only 7 trades
  were entered with SPY below its 200-day average.

## Options (measured, not graded)

108 contracts opened and closed, 98 of them by selling. 80% closed for a cash
gain; 4 expired worthless and 6 were assigned. Net option cash was 13.4% of the
premium sold. With the three positions of assigned stock marked at the
assignment day's close it was −3.7%: the assignments cost more than all the
premium kept. 35 contracts were still open and are not measured.

Stock received through assignment (3 positions): −27.85% from the strike on
average at the 18 Dec close, +12.23% from the assignment day's close. Three
stock positions that were called away (entered on an exchange) averaged +8.92%
and are outside the graded set, as registered.

## Limits

- Individual rows had been seen before the pass marks were written (stated in
  the registration).
- Seven months, one stretch, 24 names. Trades cluster in a few names and days,
  so the t values overstate confidence in both directions, including for the
  August to September result.
- The comparison removes the name and the period. It says nothing on whether
  the names were well chosen. The choice of one name decided the total.
- Two names have no stored bars (3 trades with no comparison; they are in the
  returns).
- Same-day trades are compared with open to close only.
- Option legs are counted per contract, so a spread is two contracts.

## What follows

Nothing here is a rule to trade. Two things are worth a forward look on paper,
both already running or cheap: the same-day trades (the swing playbook's fast
lane is the written form of that), and a hard limit on how much of the book
one name may take, which this sample says mattered more than the day chosen.
