# SECTOR_WASHOUT_FORWARD_V1 — paper forward test (spec + pre-registered grading)

Version 1.0 · 19 Dec 2026 · Owner request.
Status: build a paper feed; no orders, no live money. Committed before the
first trigger is published.

The repository is public. Money sizes in the spec as received are written
here as a share of the account; the arithmetic and gates are unchanged.

## 0. Why a forward test

SECTOR_WASHOUT_V1 (PR #635) found no configuration that passed all six gates.
The closest — buying the S&P members that dip together with their sector, in a
healthy market — cleared 4 of 6 and missed the other two narrowly:

| | Discovery 2008–2018 | Hold-out 2019 → 2 Dec 2026 | From 2021 |
|---|---|---|---|
| I2/sw/a1.b2.c3.d3 | 79 trades, +2.22 pts, t 3.20 | 108 trades, +1.57 pts, t 2.61 | +1.53, t 2.01 |

Misses: one year (2021) 45.8% of profit (limit 40%); p 0.0045 (bar 0.0038).
Three studies agree on the description (SWING_MOMENTUM_REGIME_PIT_V1, the
owner's live put record, SECTOR_WASHOUT_V1). 2019–2026 has now been read, so
forward data is the only clean evidence left. This spec runs the rule exactly
as tested, on paper, and grades it against fixed bars.

## 1. The rule (frozen — identical to the tested configuration)

Evaluated after the US close on day t, data to t only.

Trigger, per sector fund (XLK, XLF, XLE, XLV, XLI, XLY, XLP, XLU, XLB, XLRE,
XLC, SMH):

- Fund close < its 50-day average (a1).
- Fund 10-day return ≤ −5% (b2).
- At least 3 current S&P 500 members mapped to that fund (`GICS_SECTOR_ETF`;
  SMH = the fixed 19-name list used in the study) meet the live swing dip
  condition on day t: close < mean20 − 2.25σ20 (strict) and close > SMA200
  (c3).
- SPY close > SPY 200-day average (d3).
- Cool-down: no open paper position from an earlier trigger in the same
  sector.

Trade: buy the members that met the dip condition, up to 5, chosen by
60-session median dollar volume (largest first), equal weight, at the close of
t (paper fill = official close).

Exit (live swing exit): close ≥ mean20, or close ≤ entry × 0.92, or 20
sessions — each name separately.

Nothing in §1 may change during the test. A change is a new version (V2) with
its own record.

## 2. Feed and log

New strategy key `sector_washout` with:

- `get_sector_washout_candidates()` — today's triggers (sector, fund 10-day
  return, breadth count, SPY vs 200-day) and the names to buy; when SPY is
  below its 200-day it returns none and says "market gate off".
- Append-only log via `get_candidate_log("sector_washout")`: trigger date,
  sector, names, paper entry prices.
- Grading by `simulate_signals("sector_washout")` against the golden bar store
  (not the broker).
- Daily brief line: gate state; triggers today; open paper trades; closed
  count, mean, excess, win rate since start.
- `book_risk` overlap flag on every trigger: whether that sector is already
  over cap in the live book (owner sees it; the paper test still records the
  trade).

## 3. Measures

- ret per name-trade after costs (the study's cost model).
- excess = ret − the same name's mean return over random days above its
  200-day with the same hold length (as in the study).
- Per trigger (basket): mean ret and excess of its names. Clustered by trigger
  date for t.

## 4. Grading (fixed now)

Review points: after 15 closed baskets and after 30 closed baskets, or on
31 Dec 2027, whichever comes first.

| # | Test | Pass at the review |
|---|---|---|
| F1 | Mean basket excess | > 0 at 15 baskets; ≥ +0.75 pts with clustered t ≥ 1.5 at 30 |
| F2 | Win rate (basket ret > 0) | ≥ 55% |
| F3 | Worst basket | ≥ −12% (mean of its names) |
| F4 | No single sector > 50% of total excess | at 30 baskets |
| F5 | Consistent with the backtest | the 30-basket mean excess lies inside the hold-out's 90% interval (report the interval from the hold-out trades) |

- At 15: F1–F3 pass → continue; any fail → owner review (stop or continue to
  30, owner's choice).
- At 30: F1–F5 pass → propose live: about 4% of the account a name (at most
  about 21% a basket), max 2 open baskets, sectors over cap in `book_risk`
  skipped. Owner decides.

## 5. Reported, not graded

- Triggers per month and the share of sessions with the market gate on.
- Sector mix (SMH was the best sector in the hold-out at +2.98 pts; report
  with and without SMH).
- Each basket's names, entry, exit, reason for exit.
- Shadow variants, logged only, never graded or promoted from this test:
  (a) the sector fund instead of the members; (b) breadth ≥ 20% instead of
  ≥ 3 names; (c) the same trigger with SPY below its 200-day. They exist so V2
  can be specified with forward data.
- No options variant: options sold after sector pullbacks failed the hold-out
  on the February 2020 tail (SECTOR_WASHOUT_V1).

## 6. Acceptance tests

- Replaying 2019–2026 through the feed reproduces the study's 108 trades for
  I2/sw/a1.b2.c3.d3 (same dates, names, exits) — proves the feed is the tested
  rule.
- With SPY below its 200-day (e.g. 18 Dec 2026), the feed publishes nothing
  and the headline says "market gate off".
- A sector with an open paper basket does not trigger again until all its
  names have exited.
- A name that is not an S&P member on the day is never selected.

## 7. Outputs

`strategies/SECTOR_WASHOUT_FORWARD_V1.md` (this spec, committed), the feed,
and review files `strategies/SECTOR_WASHOUT_FORWARD_V1_REVIEW_15.md` and
`_30.md` in house format.
