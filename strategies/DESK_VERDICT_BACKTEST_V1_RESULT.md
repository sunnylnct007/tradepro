# DESK_VERDICT_BACKTEST_V1 — result

**Verdict: FAIL, 2 of 5 gates.** On daily bars, a desk-verdict BUY day was not measurably
better than any other day in the same names. Gates: `strategies/DESK_VERDICT_BACKTEST_V1.md` (cb24b6a2), written first.

Run 19 Dec 2026. 15 trend-lane names, golden bar store, entries 2007-01-23 to 2026-11-19,
1301 entries, 20 sessions held, 10 basis points a round trip.

## Gates

| Gate | Test | Result | Pass |
|---|---|---|---|
| B1 | at least 150 entries | 1301 entries | yes |
| B2 | 20-session excess vs SPY above 0, t at least 2.0 | 0.15 pts, t 1.52 | no |
| B3 | 20-session excess vs the name's own average above 0, t at least 2.0 | 0.14 pts, t 0.53 | no |
| B4 | B3's mean above 0 in both halves | 0.03 / 0.25 pts | yes |
| B5 | no name above 40% of the summed excess vs own average | largest share 48.7% | no |

## What the numbers say

- **The entries made money, but so did the names.** Mean 20-session return 1.38%, 59% of entries up.
  Against SPY over the same sessions: +0.15 points (t 1.52). Against the same name's
  average 20 sessions: +0.14 points (t 0.53). Neither is distinguishable from zero.
- Halves, against the name's own average: +0.03 points before 2017, +0.25 from 2017.
- One name carries 48.7% of the summed excess, above the 40% line.

## Reported, not graded

| Group | Entries | 20-session return | vs SPY | vs own average |
|---|---|---|---|---|
| All BUY entries | 1301 | 1.38% | +0.15 (t 1.52) | +0.14 (t 0.53) |
| Uptrend pullback | 974 | 1.23% | +0.13 (t 1.2) | -0.04 (t 0.03) |
| Bottom of range | 327 | 1.83% | +0.2 (t 0.73) | +0.69 (t 1.35) |
| List names of 19 Dec (flattered by today's uptrend) | 2003 | 1.37% | +0.16 (t 1.9) | +0.04 (t -0.2) |

- **5 sessions:** 0.34% mean, -0.02 points vs SPY (t -0.18).
- **The rule's own exit** (close below the stop, close at target 2, or 60 sessions): mean 0.86%, only 36% of
  entries up, 63% ended at the stop, 32% at the target, median hold 9 sessions;
  -0.11 points against the name's average over the same time (t -0.77). The stop sits close; most entries are stopped.
- **What the other verdicts did** (every such day, 20 sessions, against the name's own average):
  NO for a daily downtrend +0.47 points (18578 days);
  WAIT too extended -0.46 (29638 days);
  WAIT no setup +0.11; every BUY day +0.31.
  Days the list would have refused for a downtrend did **better** than average, not worse. These are overlapping days, so no t is given.
- **The five BUY names of 18 Dec, their own past entries (20 sessions, vs own average):** AAPL +0.74 (n 83, t 0.83); ACN -0.7 (n 81, t -0.96); COST +0.09 (n 84, t 0.14); HD -1.02 (n 79, t -1.44); WMT +0.43 (n 97, t 0.71).

## Limits

- Earnings within 2 sessions, 30-minute swing highs and news are not replayed. A live BUY also passes those, so the live list is a subset.
- Entry is the close of the signal day; the live list is read after that close.
- Both name sets were picked with today's knowledge. Every gate therefore compares against the same names, not against zero.
- Same finding as SWING_RULE_TESTS_V1 (12 Dec 2026): a pullback buy in an uptrend was no better than any uptrend day.

## What it means for the desk list

The list stays what its label says: judgement rules, not proven. This result is evidence against expecting an edge
from the daily-bar rules alone. The forward record from 21 Dec still runs, because it includes the steps this test could not replay.
