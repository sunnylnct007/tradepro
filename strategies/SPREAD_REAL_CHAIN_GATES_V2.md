# SPREAD_REAL_CHAIN_V2 — single-name put spreads on captured chains, real fills on both sides (pre-registered 8 Dec 2026)

Committed BEFORE any scoring. Successor to `SPREAD_REAL_CHAIN_GATES_V1.md`
(result: PASS at mid, thin evidence — one volatile period, about four
independent expiries, and the pass depended on filling near mid).
Harness (to be written against this file): `backtests/studies/spread_real_chain_v2.py`.

## What V2 adds

V1 took the entry credit from captured chains and the loss from price
history, held to expiry. V2 uses captured quotes on the way IN and on the way
OUT, tests three exits, compares three entry filters, and judges fills worse
than mid.

**Changed before any scoring (8 Dec 2026, same day):** the gated entry filter
is the 6-month momentum ranking, not the 50/200-day uptrend. The owner's
reviewing agent reported from its own 40-name, four-year sample that the
top quarter by momentum ended below the short strike less often (15.1% vs
17.7%) while the uptrend filter did not help (18.8%). That sample is a lead,
not evidence: today's large caps, overlapping weekly setups, no significance
test. It is checked on 20 years of point-in-time data in
`SPREAD_MOMENTUM_BREAKEVEN_GATES_V1.md`; this study then tests it on real
quotes. The uptrend filter stays in as an arm so the two can be compared.

## Data

TradePro's own captured option quotes (`/api/options/quotes-daily`): bid and
ask per leg per capture day. First captures 9 Sep 2026; 30 to 55 capture days
a name at the date of this file. Price history for the break-even side: the
golden bar store.

## The trade

* **Names**: every single name with captured chains. Index funds are reported
  separately and carry no gate here.
* **Entry day**: the first capture day 18 to 24 calendar days before an
  expiry. One unit per (name, expiry), in each arm it qualifies for.
* **Entry arms**, judged on the settled close before the entry day:

  | Arm | Filter |
  |---|---|
  | **M — gated** | the name is in the top quarter of the captured single names by 6-month return skipping the latest month (close 21 sessions ago ÷ close 126 sessions ago), AND the correlation cap below |
  | U | close above both its 50-day and 200-day exponential averages (the 4 Dec 2026 rule) |
  | ALL | no filter |

  Momentum quarters 1 to 4 are also reported side by side, without the cap.
* **Correlation cap (arm M)**: for each expiry, names are taken in momentum
  order, strongest first; a name is skipped if its daily returns over the 60
  sessions before entry correlate above 0.7 with a name already taken for an
  expiry whose life overlaps. Skipped names are counted.
* **Short put**: the captured strike whose delta is closest to −0.30.
* **Long put**: the captured strike nearest (short − 10% of spot), strictly
  below the short (guardrail G2). A second width, nearest (short − 5% of
  spot), is reported for comparison with V1 and carries no gate.
* **Size**: not modelled. The £3,000 maximum loss a trade is a sizing rule;
  results are in % of width.
* **IV ÷ HV at entry**: recorded and reported by thirds. Never a filter
  (`IVHV_INDEX_SPREADS_V1_RESULT.md`: it failed as one).

## Fills, on entry AND on exit

With `mid` and `natural` (sell the bid, buy the ask) taken from the same
capture:

| Fill | Price |
|---|---|
| F0 | natural |
| F25 | mid − 25% of (mid − natural) |
| **F50 — primary** | mid − 50% of (mid − natural) |

Commission $0.0065 a share a leg, each way. A leg with no two-sided quote on
the entry day = no trade, counted.

## Exits

| | |
|---|---|
| X1 | close when the spread can be bought back for 50% of the credit; else expiry |
| X2 | no take-profit; close when the spread costs 3× the credit (`SPREAD_EXIT_GRID_V1_RESULT.md`); else expiry |
| X3 | hold to expiry |

Exit tests use each later capture day's quotes at the same fill level. A day
with no two-sided quote on either leg is skipped and counted. A unit missing
more than a quarter of its days is excluded from X1 and X2 (they cannot be
judged) and counted; X3 needs only the entry quote and the closing price on
expiry day.

## Gates

Read on arm M, at F50, 10% width.

| # | Test | Pass |
|---|---|---|
| R0 | Independent expiries with at least one unit — expiry dates at least 21 days apart, so holding periods do not overlap | ≥ 12 |
| R1 | Mean entry credit ≥ 1.5 × mean break-even (`spread_check.history_odds`, held to expiry), on the full history and on each half | all three |
| R2 | Mean realised result of expired units, % of width, after costs — for the exit being judged | > 0 |
| R3 | The exit's mean realised result is positive in each half of the expiries, split by date | both |

Each of X1, X2 and X3 gets its own R2 and R3. R1 is one test, shared.

Reported beside them, no gate: the same four numbers for arm U and arm ALL,
and for each momentum quarter. Arm M "works" only relative to these: a pass
on M with the same result on ALL means the premium paid, not the filter.

## This study cannot be scored yet

At the date of this file the captures hold about four independent expiries.
**R0 fails by construction, so the status is ACCUMULATING, not FAIL.**

* The harness may be run at any time and reports every number.
* Until R0 passes, the report is headed ACCUMULATING and no exit is adopted,
  dropped or changed because of it.
* The first scoring that counts is the first run with R0 ≥ 12 — at one
  independent expiry about every three weeks, around the middle of 2027.
* No rule in this file changes between now and then. A change of rule is a V3
  with its own start date.

## Limits

* One market so far, autumn 2026, with realised volatility about 1.4× each
  name's long-run median.
* Captures cover a band of strikes. A unit with no captured strike near the
  target long leg is "no trade", counted.
* Units opened in the same week share one market outcome; that is why R0
  counts expiries, not units.
* Earnings inside the life are tagged and reported, not excluded: the owner's
  rule allows a spread to carry earnings with a warning.

Nothing in this file changes after the first scoring that counts. Corrections
go in a result file.
