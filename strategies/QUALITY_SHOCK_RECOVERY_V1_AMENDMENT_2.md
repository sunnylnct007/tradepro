# QUALITY_SHOCK_RECOVERY_V1 — Amendment 2: the strong-faller arm and three exits (pre-registered 26 Dec 2026)

Committed BEFORE any run. `QUALITY_SHOCK_RECOVERY_GATES_V1.md` (8 Dec) was registered but its harness was never
written and nothing has been run against it: this is the first run. Every gate and definition in that file
stays as written. This file adds one arm at the owner's request, fixes the readings the base file left open,
and names the data.

## The owner's request (26 Dec 2026)

> Please run quality_shock_recovery_v1 with the extra arm I sent (20%+ below the 52-week high and ahead of SPY
> over 5 years, held 250 sessions), including the exits at +30%. Use the same member lists as #740, and show
> 2017 onwards separately, where few prices are missing.

> On the extra arm (20%+ below the high, ahead of SPY over 5 years), also report three exits on the same
> entries: hold 250 sessions; sell all at +30% or at 250 sessions; sell half at +30% and the rest at 250
> sessions. Use daily closes. The pass mark stays on the 250-session hold, and the other two are for comparison
> only. Show each with and without the best five stocks.

The note that first defined the extra arm did not reach this repository, so the readings below are mine, fixed
here before any number exists. The owner can replace any of them; that would be a new registration.

## Arm X — strong fallers

- **Event:** an arm D event (first close at or below 0.80 × the highest close of the 252 sessions ending at
  `t`; one event a name per 120 sessions; member on `t`) where, in addition, the name's total return over the
  1,260 sessions ending at `t` is above SPY's total return over the same sessions. A name without 1,260
  sessions of prices before `t` cannot be judged and is left out. With prices from June 2006, arm X events
  start in mid-2011.
- **Primary cell (the pass mark):** entry at the close of `t`, hold 250 sessions, no target, no stop. The owner
  describes a name bought when it is 20% down and held; arm D's wait for a new 10-day high (E2) is reported
  beside it, as are E1 and E3.
- **Gates:** S0 to S4 of the base file, read at 250 sessions, on the base file's verdict window (events from
  1 January 2018). Arm X has its own verdict; it carries no other arm and no other arm carries it. Q1 is not
  read on arm X.

## The three exits (arm X primary entries, comparison only)

All on daily closes, 10 basis points a side, measured from the entry close:

| Exit | Rule |
|---|---|
| Hold | sell at the close 250 sessions after entry |
| All at +30% | sell everything at the first close 30% or more above the entry, else at 250 sessions |
| Half at +30% | sell half at the first close 30% or more above the entry; the rest at 250 sessions |

Money from an early sale earns nothing until the 250 sessions are up. Each exit is shown with and without the
best five stocks: the five names with the largest summed return under the plain hold, removed from all three.
Reported for each: events, mean and median return, share above zero, worst event, mean excess over SPY for the
same 250 sessions, share of events that reached +30%, and mean sessions held. Nothing here is graded.

## Windows

- **Verdict window:** events from 1 January 2018, as the base file. Halves split at its midpoint date.
- **2017 onwards:** shown separately for every arm's primary cell and for the three exits, at the owner's
  request. It grades nothing.
- **All years** (2008 on; arm X from 2011): shown, labelled biased.
- An event needs its full hold inside the price history (to 3 December 2026); a name whose prices stop while
  held is closed at the last price and listed.

## Readings the base file left open, fixed here

- **Prices:** the `rotation_pit_v1` cache as it stands, not refreshed (the member lists and bars of #740).
  Triggers use split-adjusted closes; returns include dividends. E1's open is scaled by that day's
  adjusted-to-raw close ratio.
- **Random-date control:** for a name, the mean close-to-close return over the hold from every day in the
  window on which it was a member, had a price, and was not within 20 sessions after one of that arm's own
  events for it; the same cost is taken off. Control days need the full hold inside the price history, with a
  stopped price carried at its last value, as for events. Computed for plain holds only: cells with a target or
  a stop are reported as raw return and excess over SPY.
- **S4:** the control's 10th percentile is taken over the pooled control-day returns of the names that had
  events in the arm.
- **S2:** months with at least one event; t = mean ÷ (standard deviation ÷ √months).
- **Quality proxy source:** the point-in-time SEC filing cache (`fundamentals_pit_v1`, built 18 Dec), not the
  four-period free statements the base file expected. Definition unchanged: the latest annual (10-K) figures
  whose fiscal year ended at least 90 days before `t` — diluted EPS above 0, operating income ÷ revenue at
  least 15%, operating cash flow minus capital spending above 0. The cache also holds the filing date; a
  figure filed after `t` is not used. Any of the three missing = UNRATED.
- **Earnings dates:** the research earnings history (244 names, from late 2020). Any other name-year is
  UNKNOWN, as the base file says.
- **Sector:** the point-in-time study's sector file; a name without one is "none".

## Not produced in this run

Of the base file's "reported, no gate" list, the distribution of sessions taken to regain the pre-shock close
is given as a median and quartiles, and the list of names that never regained it is written to the result JSON,
not the result page. Everything else on that list is produced.

## Prediction, recorded before the run

Arm X fails S1. RECOVERY_AFTER_FALL_V1 (19 Dec) found large names bought on a 20% fall did not beat SPY over a
year, and a five-year lead over SPY selects names that had already run. The +30% exits will show a higher share
of winning events and a lower mean than the hold, because the hold's mean comes from a few large winners.

Nothing in this file changes after the run. Corrections go in a result file.
