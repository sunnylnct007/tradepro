# QUALITY_SHOCK_RECOVERY_V1 — Amendment 1: index, sector and catalyst (pre-registered 18 Dec 2026)

Committed BEFORE any run. Amends `QUALITY_SHOCK_RECOVERY_GATES_V1.md` (8 Dec),
against which nothing has been run. Every gate and definition in that file
stays as written; this file adds three hypotheses read at short horizons.
Harness: `backtests/studies/quality_shock_context_v1.py`.

## The question

Does a hard fall bounce better when the index, the sector and the news behind
it are read together, instead of one chart trigger alone?

## What is already known (context, not a gate)

| Study | Result | Gap |
|---|---|---|
| `REGIME_CONDITIONING_GATES_V1` (27 Sep) | swing dip-buy best in medium vol + trending (+1.56% a trade) | graded on raw return, no control |
| `NEWS_SHOCK_GATES_V1` (4 Oct) | −8% shock above the 200-day: +0.91% excess at 10 days, worst −78%. FAIL | never split by catalyst |
| Owner-side scouting, 18 Dec | 12 names, 3% dips, 16 cells searched: stock-specific +2.0 points over control (206 events, t 2.18); sector-wide −0.5 | chosen after a search, so it grades nothing |

## Event

The shock of the base file, unchanged: one-day fall ≥ 8% or three-day fall
≥ 12%, on volume ≥ 2 × the prior 20-session mean, first qualifying session a
name per 20 sessions. Tag EARNINGS / NEWS / UNKNOWN as in the base file.

## Columns added to every event

1. **SPY regime on `t`**, as `REGIME_CONDITIONING_GATES_V1`: 20-day realised
   vol third against the trailing 2 years (low / med / high) × ADX(14) on SPY
   (range < 20, neutral 20–25, trend ≥ 25). Plus: SPY close above its 200-day.
2. **Sector-relative move on `t`**: the stock's one-day return minus its
   sector fund's. STOCK-SPECIFIC = the stock fell at least 2 points more than
   the sector. SECTOR-WIDE = every other event. Plus: sector fund close above
   its 50-day.
3. **Catalyst**: CATALYST-MATCHED if the `catalysts` table holds a row for the
   name within ±1 session of `t`; CATALYST-ABSENT if the feed was running and
   holds none; NO-FEED before the feed's first row. NO-FEED is reported and
   never pooled with ABSENT.

## Universe and data (fixed before the run)

* **Primary: the published tradeable universe**, 244 names
  (`today-setups/universe`, as published 24 Aug 2026), prices from the golden
  daily store as stored.
* **Funds are not stocks.** A name that is itself an index, sector, bond or
  commodity fund is removed before the run and counted.
* **Sector fund for a stock**: the curated map, then the universe's GICS label,
  then the point-in-time study's sector file. A stock with none is left out of
  H1 only, and listed.
* **Excluded before the run, listed by name**: any name with a one-day close
  move over 35% inside the window (the shadow books' corrupt-bar guard). This
  also removes a few real collapses; the list makes that visible.
* **Robustness column only**: point-in-time S&P 500 members on the
  `rotation_pit_v1` research cache, same definitions. It grades nothing alone.
* **Window**: shocks from 2018-01-01 to the last session with 20 sessions
  after it. Halves split at the midpoint date.
* **Earnings dates**: the research earnings history. A name-year with no
  earnings date held is UNKNOWN, never NEWS. "Non-earnings" means NEWS only.
* **Catalyst feed measured before the run (no outcomes read): first row
  15 May 2026.** H2 can only use events after that date.

## Grading

* **Entry the close of `t`, exit the close of `t+5`, `t+10`, `t+20`.** 0.10%
  round-trip cost off every event return.
* **Excess** = event return − the same symbol's mean return over the same
  horizon from all its other sessions in the window that closed above its
  200-day. No raw figure is reported without its excess.
* **t-statistics clustered by date**: events on the same date are averaged
  first; the t is over dates. For a difference between two arms, Welch's t on
  the two series of date means.
* If an arm has fewer than 300 events it is **UNDERPOWERED**. The universe is
  not widened and the trigger is not loosened after the run.

## Hypotheses

* **H1 sector-relative.** Among NEWS shocks with SPY above its 200-day and the
  sector fund above its 50-day, STOCK-SPECIFIC beats SECTOR-WIDE.
* **H2 catalyst.** CATALYST-ABSENT shocks beat CATALYST-MATCHED ones.
* **H3 regime.** Shocks in SPY TREND regimes beat shocks in RANGE regimes, on
  excess.

| # | Gate, for each hypothesis | Pass |
|---|---|---|
| V0 | events in each arm | ≥ 300 |
| G1 | +10-session excess, better arm minus the other | ≥ +1.0 point |
| G2 | that difference has the same sign in both halves | both |
| G3 | clustered t of the difference | ≥ 2.5 |
| G4 | better arm's worst +10-session outcome | ≥ −35%, or the stop arm below passes G1–G3 and G5 |
| G5 | better arm's own +10-session excess | > 0, clustered t ≥ 2.0 |

**Stop arm (G4 only)**: exit at the first close below (low of `t`) × 0.95,
else the horizon. It is a separate named arm, never merged into the headline.

A failed hypothesis is recorded as failed. No arm is re-cut after the run.

## Reported, no verdict

* **The scouted dip on the wider list**: one-day fall ≥ 3% in a stock above its
  200-day, SPY above its 200-day, sector fund above its 50-day, no earnings
  within ±1 session, STOCK-SPECIFIC vs SECTOR-WIDE, same grading. The scouting
  chose this cell after a search, and the 12 scouted names are inside the 244,
  so this is a lead at most: if it clears G1–G5 the next step is a forward
  paper record, not a rule.
* Every hypothesis at +5 and +20; EARNINGS and UNKNOWN shocks; the 3 × 3 regime
  table of shocks; SPY below its 200-day; events per year.

## D. Re-grade of the 27 Sep regime table

`regime_conditioning_v1.swing_trades` re-run unchanged on today's store, each
trade given an excess = its return − the same symbol's mean return over the
same number of sessions from its other sessions above the 200-day, and a
date-clustered t per cell. Same gates as that file, read on excess. The store
has changed since 27 Sep, so the trade count is reported, not assumed.

## Not in this run

Live tagging (E), IBKR news wiring (F) and the analyst data tools (G) of the
owner's note are builds. They are decided after the verdicts, not before.

## Predictions, recorded before the run

* H1: UNDERPOWERED. An 8% fall that stays within 2 points of its sector is
  rare, so the SECTOR-WIDE arm will not reach 300. The scouted 3% dip will show
  a smaller gap than the scouting did (+0.5 to +1.0 point) and t under 2.5.
* H2: NOT TESTABLE. Seven months of feed cannot hold 300 shocks an arm.
* H3: fails on excess; under 0.5 point between trend and range.
* D: the medium-vol + trending lead shrinks by more than half on excess.

Nothing in this file changes after the run. Corrections go in a result file.
