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

## 8. Implementation notes (fixed by the building agent before the first trigger was published, 19 Dec 2026)

1. **The rule is one module**, `tradepro_strategies/signals/sector_washout.py`,
   used by the replay check and by the nightly feed. The dip and the exit are
   `signals.mean_reversion`'s own functions. As tested, breadth also needs at
   least 5 priced members in the sector that day, and a sector is free again
   the session after its last name exits.
2. **Acceptance test 1 passed before the feed was wired**
   (`backtests/studies/sector_washout_forward_v1_replay.py`, output
   `backtests/sector_washout_forward_v1_replay.json`): 108 study trades, 108
   feed baskets, no difference in date, names, exit date or return.
3. **F5's interval, from the hold-out trades:** the mean basket excess over
   30 baskets, resampling the hold-out's 68 trigger dates with replacement
   (19 dates a draw, 20,000 draws, seed 20261219): **−1.45 to +4.08 points**
   (5th to 95th percentile). The method was chosen before any forward basket
   existed.
4. **The forward test starts on the session of 21 Dec 2026.** No session
   before it is evaluated for a trigger. If a night is missed, the next run
   evaluates every session since the last one it published, in order.
5. **Members on the day** = the S&P 500 list the API holds on the night of the
   run (`/api/universes/sp500`, refreshed from the public constituents list),
   mapped to funds by GICS sector; SMH = the fixed 19 names, counted only
   while they are members. A recorded basket's names are never re-chosen.
6. **Prices** (revised 19 Dec 2026, before the first publish: the first
   draft read members from a separate Yahoo file, which the one-golden-store
   ruling in `docs/DATA_ARCHITECTURE.md` does not allow). Every price is read
   from the golden bar store. Only 123 of the 503 members are in the main
   nightly harvest, so before the rule is evaluated the store's own harvester
   brings the others to the session in a members' tree (`us_equity`; IBKR
   first, a labelled fallback after it; three years on first sight, ten days
   after). Closes are adjusted for splits only — the convention of the cache
   the study ran on. The artifact counts the providers used and lists members
   with no bar for the session. If fewer than 90% of mapped members have a
   bar for the session, nothing is published and the run fails.
7. **A trigger is withheld** when the fund has a price join flagged in its
   last 10 sessions (`bar_cache_seam_check.recent_join_flag`): the artifact
   says so and the sector stays untriggered that day.
8. **Excess**, per name-trade: ret − the name's mean return over the same
   number of sessions from its days above its 200-day average that were not
   dip days, over the history held in the member file (three years to the
   run date). Basket excess = mean of its names. t is clustered by trigger
   date.
9. **The record is the candidate log** (`get_candidate_log("sector_washout")`):
   one row per name per trigger date, entry = that day's close, the sector(s)
   in `detail`. Open and closed baskets, exits and the F1–F4 figures are
   recomputed each night from that log and current bars — the log is never
   rewritten. `simulate_signals("sector_washout")` returns this basket
   grading (the generic replay takes a name once only and has no baskets).
10. **Shadow variants** are logged under `sector_washout_shadow_fund`,
    `sector_washout_shadow_breadth_20pct` and
    `sector_washout_shadow_spy_below_200d`, each with its own cool-down. They
    are shown, never graded.
11. **Book overlap**: a trigger is flagged when any of its names sits in a
    segment the latest live-book publish marks over its cap. If the book
    cannot be read the flag says "not read", never "clear".
12. **No orders.** The feed publishes a list; nothing in it reaches a broker.
13. **Member set reduced (owner, 22 Dec 2026, before any trigger was published).**
    The feed reads only the S&P 500 members the desk harvests every night
    (about 225 of 503), not all members. The first nightly run of the full load
    took 5 h 08 min and left 282 names unreached. Breadth and baskets are
    therefore measured on the tracked names, which lean to large, liquid
    stocks; the tested configuration used every member. The artifact states the
    count in `data.member_set`. Nothing else in the rule changed.
