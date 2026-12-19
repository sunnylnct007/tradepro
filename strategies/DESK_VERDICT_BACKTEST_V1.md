# DESK_VERDICT_BACKTEST_V1 — do the desk-verdict BUY rules beat holding the same names?

Owner's question of 19 Dec 2026, after the first usable list (5 BUY): "if we
do backtest on these names how are they doing". Gates written before any
number was produced.

## What is tested

The BUY verdict of DESK_VERDICT_V1 as amended, on daily bars only:

- step 1: no daily downtrend (swing highs and lows over 63 sessions);
- step 6: not more than 2% above the 50-day average;
- step 7: uptrend pullback, or close within 3% of the 3-month low.

The verdict function itself is called for every past day, so the test and the
live list cannot drift apart.

**Not tested, because the history does not exist here:** step 3 (earnings
within 2 sessions), step 4 (30-minute swing highs) and step 5 (news). A live
BUY also had to pass those, so the live list is a subset of what is tested.

## Names

- **Set A (graded): the 15 trend-lane names**, fixed in SWING_PLAYBOOK_V1:
  AAPL, XOM, PG, ACN, MSFT, JNJ, KO, WMT, COST, JPM, CVX, HD, V, MA, MRK.
  Golden bar store, every session held (from 2006–2008).
- **Set B (reported): the names on the 19 Dec list** (core candidates plus
  set A). The core names are on the list because they are in an uptrend
  today, so their past is flattered. Reported, never graded.

Both sets were chosen with today's knowledge of which companies are large and
alive. That bias lifts the names' returns in general; it is why every gate
compares a BUY day with **the same names on other days**, not with zero.

## Trades

- An entry is the close of the first BUY day of a run. No new entry in a
  name while an earlier one is inside its 20-session window.
- Graded outcome: the return over the next 20 sessions, close to close,
  less 10 basis points for the round trip.
- Excess vs SPY: minus SPY's return over the same sessions.
- Excess vs the name: minus that name's average 20-session return over all
  its days in the test period.

## Gates — all must hold on set A

| Gate | Test |
|---|---|
| B1 | At least 150 entries |
| B2 | Mean 20-session excess vs SPY above 0, t at least 2.0 (one observation per entry date) |
| B3 | Mean 20-session excess vs the name's own average above 0, t at least 2.0 |
| B4 | B3's mean above 0 in both halves (before and from 1 Jan 2017) |
| B5 | No single name carries more than 40% of the summed excess vs own average |

## Reported, not graded

- The same at 5 sessions.
- Pullback entries and range-low entries separately.
- The rule's own exit: a close below the stop, a close at or above target 2,
  or 60 sessions, whichever is first.
- What the other verdicts did over 20 sessions: NO (daily downtrend), WAIT
  (too extended), WAIT (no setup).
- Set B.
- The five names that were BUY on the 18 Dec close: their own past entries.

## Prior to state with the result

SWING_RULE_TESTS_V1 (12 Dec 2026) found a pullback buy in an uptrend was no
better than any uptrend day (+0.19%, t 0.6) on point-in-time members.
