# LONG_HOLD_EXIT_V1 — result, 17 Dec 2026: the three timing rules FAIL

Rules and marks: LONG_HOLD_EXIT_GATES_V1.md. Numbers:
`backtests/long_hold_exit_v1_result.json`. "Excess" is the move after the
decision close, less similar-volatility stocks over the same sessions.

| Rule | Cases | Excess | t | To 2021 / from 2022 | Needed | Result |
|---|---|---|---|---|---|---|
| 1. Do not sell on the first rebound day (5 sessions on, 2018–2026) | 4,780 | −0.03% | −0.3 | +0.06 / −0.09 | +0.30%, t 2 | FAIL |
| 2a. A rejection at resistance marks a good sale (10 sessions on) | 18,711 | −0.08% | −1.7 | −0.01 / −0.14 | −0.30%, t −2 | FAIL |
| 2b. Waiting up to 21 sessions for a rejection gets a better price | 20,014 | +0.08% | 2.8 | +0.04 / +0.13 | +0.30%, t 2 | FAIL |

**Rule 1.** Waiting past the rebound day is a coin flip: the price was higher
5 sessions later in 50.5% of cases. 2008–2017 gives +0.01%. No horizon from 1 to 21
sessions, no looser definition and no focus on volatile names changes that.

**Rule 2.** After a rejection the average stock still rose (+0.69% in 10
sessions), about as much as its peers. The nearest to something is the 200-day
average (−0.25%, t −2.1), picked from three levels after the result and still
under the mark. The wait-for-rejection gain is steady but tiny. A rejection
came within 21 sessions 54% of the time.

**Started after a 5% fall and rebound** (reported only): +0.32%, t 1.4,
5,564 cases. Not graded, and not distinguishable from luck.

**Rule 5, sector events** (reported only). Chip names after results, 25 events each:

| Leader | 1 session: mean, fell | 5 sessions: mean, fell | Worst 5 sessions |
|---|---|---|---|
| MU | +0.56%, 44% | +1.74%, 36% | −8.4% |
| NVDA | +0.38%, 36% | +0.99%, 32% | −8.7% |

Trimming before the event gave up a gain on average in these years, which
were strong ones for chips. It limits a bad outcome; it does not raise the average.

## What is used

- No rebound-day or resistance rule in `pre_trade_check`, as a block or a signal.
- The one-third limit is added there as a warning, because it limits size and
  makes no claim about price. It counts all of a day's sales in the name.
- The short-call rule was already there and stays a STOP.

## Limits

- Rule 3 (act on the close) and the floor in rule 5 were not tested.
- Parts 2a and 2b use today's list of names. The control comes from the same list.
- Closing prices stand in for the price a holder would get.
