# CALL_ENTRY_DAY_V1 — pre-registered gates (13 Dec 2026, before any result)

Owner work list, "test 10": for a call strike chosen in advance, does waiting
for a green day to sell it give a better result than selling on Monday?
Harness: `backtests/studies/call_entry_day_v1.py`. Test only.

Written before any call quote was downloaded.

## What the question reduces to

The strike and the expiry are fixed on Monday. A call sold on Wednesday and
the same call sold on Monday pay out the same amount at expiry: same strike,
same date, same stock. So between entry days the breach rate is identical by
construction, and the whole difference in P&L is the difference in the price
the call was sold for. The spec expects "the breach rate rises too" on green
days; with a strike fixed in advance it cannot.

That leaves one thing to measure: **is the same contract sold for more by
waiting?** And one trap: a week that contains a green day is, by selection, a
week in which the stock rose, so the call is dearer on that day. Comparing
only those weeks would show a gain that no rule can collect, because on
Monday nobody knows whether a green day is coming. The graded comparison is
therefore between two rules that can each be followed on Monday.

## Data

- Call quotes: DoltHub `post-no-preference/options`, snapshots on Mondays,
  Wednesdays and Fridays, May 2019 to Dec 2026, the option scan's stock list
  of 12 Dec 2026 plus the five names in the owner's spec. Survivor list.
- **Only three days a week are quoted.** "The first green day" means the
  first of Monday, Wednesday, Friday on which the stock closed at least 1%
  above the previous session's close. Tuesdays and Thursdays cannot be
  entry days. Red is the mirror: at least 1% below.
- The same contract must be quoted on the later day. The source lists a
  limited set of strikes and its expiries roll, so some weeks will have no
  match. The share matched is reported; a week with no match on the day a
  rule needs is dropped from every comparison it enters.
- Prices: golden daily bars, on the same footing as
  REAL_CHAIN_STOCK_SPREADS_V1 (entry spot from the store, or from the chain
  where a split separates them; adjusted returns to expiry).

## Strikes, fixed at Monday's close

Expiry 30–45 days out, nearest 37.

- **A, resistance:** the first listed call strike at or above the highest
  daily high of the last 20 sessions.
- **B, trend line:** only when Monday's close is below the 50-day EMA: the
  first listed strike at or above the 50-day EMA.
- Bear call spread: the same short strike, long strike the listed one
  nearest 7.5% of spot above it (5–10% above).

## Rules compared (each can be followed without knowing the future)

| Rule | When the call is sold |
|---|---|
| MON | Monday |
| WAIT-GREEN | the first green snapshot day of the week; if there is none, Friday |
| WAIT-RED | the first red snapshot day of the week; if there is none, Friday |
| GREEN-ONLY | the first green snapshot day; if there is none, nothing is sold that week |

Sold at the bid (spread: short at the bid, long at the ask).

## Graded

For each name and week, the credit under WAIT-GREEN less the credit under
MON, as a share of Monday's spot. Because the payoff is identical, this is
the P&L difference.

**WAIT-GREEN passes** (strike A, covered call) if the mean difference is
above zero with a calendar-month block t of 2 or more, and above zero in
each half. The same test is reported for strike B, for the call spread, and
for WAIT-RED.

GREEN-ONLY against MON is graded on total option P&L (credit less payoff at
expiry, zero in weeks with no sale), same thresholds, because it sells in
fewer weeks and so keeps more upside.

## Reported, not graded

- The conditional view the spec describes: weeks with a green day on
  Wednesday or Friday, credit that day against Monday's. Labelled as
  selected on the outcome.
- Credit ÷ distance to the strike on the entry day, and the breach rate, by
  rule (the breach rate differs between rules only through which weeks are
  traded).
- Covered call sold on Monday against holding the stock alone over the same
  dates: total return of each, and the upside given up.
- The share of weeks with a green day, with a red day, and with neither.

## Prediction recorded before the run

A call's price drifts with the stock and loses a little to time each day.
Waiting for a green day sells at a higher price when one comes and at a
lower one (Friday, after the stock did not rise) when it does not. I expect
the two to cancel and time decay to leave WAIT-GREEN slightly behind MON.
The conditional view will look good and mean nothing.

Nothing in this file changes after the run. Corrections go in a result file.

## Amendment 1 — 13 Dec 2026, after the download, before any result

Only counts had been read when this was written (a counts-only run of the
harness; no credit, difference or P&L).

- The source quotes mostly two expiries on a Monday: about 25 days out
  (10,840 name-Mondays) and about 46 days out (6,049). The registered 30–45
  day window is met on 2,806 name-Mondays of 12,378, and the same contract
  is quoted again on the later day in about half of those.
- **The graded test is unchanged**: 30–45 days, as registered, on the
  smaller sample.
- **Added, reported with no verdict:** the same comparison on the expiry
  22–29 days out and on the one 46–50 days out. If either disagrees in sign
  with the graded result, the result says so.
