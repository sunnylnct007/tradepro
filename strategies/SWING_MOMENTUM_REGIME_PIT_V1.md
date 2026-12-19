# SWING_MOMENTUM_REGIME_PIT_V1 — spec and pre-registered gates

Version 1.0 · 19 Dec 2026 · Owner request.
Status: spec for build + pre-registration. This file is committed before any
result is computed. The gates below are fixed; they may not be moved after the
run.

Scope: one study (Part A, test only) and, only if it passes, one build (Part B:
revive the swing feed behind a regime gate as a paper forward test). TradePro
places no orders; nothing here changes live settings without the owner's
approval of the result.

## 0. Why

| Known | Source | Open question |
|---|---|---|
| Swing excess by SPY regime: med/trend +1.18% (t 3.95, 5,806 trades), high/trend +0.76% (t 2.43), high/range −0.56% | `QUALITY_SHOCK_RECOVERY_V1_AMENDMENT_1_RESULT.md` §D, `regime_regrade_v1.py` | Run on today's name list (survivors). Does it hold point-in-time? |
| Swing paper, Nov 2026: 21 closed, 48% won, against ~71% in the backtest | owner's 24 Nov review | Nothing was gated on regime; Nov was high-vol ranging |
| Rotation: 23.6% CAGR on survivors → 11.5% point-in-time; loses to equal-weight and SPY | `MOMENTUM_ROTATION_RESULT_V5_POINT_IN_TIME.md` | Survivorship can remove an edge entirely |
| Momentum pullback: +1.42%/trade on the live universe, worst −36.7% (fails G5); regime never graded | `get_strategy_rules("momentum")` caveats; `REGIME_CONDITIONING_GATES_V1.md` §Momentum (deferred) | Point-in-time edge? Regime? |
| Point-in-time S&P 500 membership + bars, 601 priced names | `rotation_pit_v1` cache, used by `swing_rule_tests_v1.py` | Already built; reuse |

Not re-tested (already rejected): swing earnings veto
(`SWING_EARNINGS_VETO_RESULT.md`), sigma-band and robust-sigma variants,
pullback-to-50-day (`SWING_RULE_TESTS_V1` test 6).

# PART A — Study (test only)

## A1. Harness

New file: `backtests/studies/swing_momentum_regime_pit_v1.py`.

Reuse, do not re-implement:

- universe + bars: `rotation_pit_v1.membership()`, `member_frame()`, cache
  `~/.cache/tradepro/rotation_pit_v1` (as loaded by
  `swing_rule_tests_v1.load_real()`);
- regime labels: `regime_conditioning_v1.build_regimes(spy)` (20-day realised
  vol, trailing terciles over `TRAILING_YEARS`, Wilder ADX(14): range < 20,
  neutral 20–25, trend ≥ 25);
- swing entries/exits: the live constants imported from the signal module
  (`SIGMA`, `BB_WINDOW`, `TREND_WINDOW`, `STOP_PCT`, `MAX_HOLD`) — not copied
  numbers;
- momentum pullback entries/exits: the live momentum signal module's constants;
- excess: `regime_regrade_v1.with_excess` logic (same stock, random days above
  its 200-day, same hold length), ported to the PIT frames;
- clustered t: `regime_regrade_v1.clustered_t` (cluster = entry date).

Output: `backtests/swing_momentum_regime_pit_v1_result.json`; write-up
`strategies/SWING_MOMENTUM_REGIME_PIT_V1_RESULT.md` (house format: verdict
first, gate table, reported-not-graded, limits).

## A2. Universes

| ID | Definition | Role |
|---|---|---|
| U-PIT | S&P 500 members on the entry date, priced (as `swing_rule_tests_v1`), entries 2016-01-01 → latest bar | graded |
| U-LIVE | today's live screen (`live_universe_symbols`, 180) over the same dates | reported only — measures the survivorship gap |

Report the unpriced-member share by year. A PASS on U-PIT is still
survivor-flattered where members are unpriced; say so.

## A3. Rules (exactly the live code — record the module path and git sha in the result JSON)

**Swing**

- Entry (on the close): close ≤ mean20 − 2.25 × σ20 (population stdev) and
  close > SMA200; ≥ 210 bars of history; member on the day.
- Exit (on the close): close ≥ mean20, or close ≤ entry × 0.92, or 20 sessions.

**Momentum pullback**

- Entry: close > SMA200 and SMA20 > SMA50 and close > SMA20 and
  close ≤ SMA10 × 1.005 and previous close > previous SMA10; ≥ 220 bars;
  member on the day.
- Exit: close ≤ entry × 0.92, or close ≤ peak_since_entry × 0.92, or 60
  sessions.

Costs: each harness's existing cost model (state it). One position per name at
a time. No re-entry on the exit bar.

## A4. Regime gate

- Label at entry = `build_regimes` label for the prior session's close (no
  look-ahead).
- Gate ON = trend state `trend` and volatility `med` or `high`.
- Gate OFF = every other labelled session. `neutral` sessions are OFF.
  Unlabelled sessions are dropped and counted.

## A5. Measures

- ret = trade return after costs (%).
- excess = ret − that stock's mean return over control entries (random days
  with close > SMA200, same hold length, entry days of real trades excluded).
- Clustered t by entry date. Halves: H1 = 2016-01-01 → 2020-12-31,
  H2 = 2021-01-01 → latest.

## A6. Gates — T1 Swing (primary verdict)

| # | Test | Pass |
|---|---|---|
| T1a | mean excess, Gate ON, U-PIT | ≥ +0.50 pts and clustered t ≥ 2.0 |
| T1b | same, each half | > 0 in H1 and H2 |
| T1c | Gate ON − Gate OFF (mean excess) | ≥ +0.50 pts, clustered t ≥ 2.0 |
| T1d | concentration, Gate ON | no calendar year > 40% of total excess and mean excess > 0 with the five best names removed |
| T1e | win rate, Gate ON (raw ret > 0) | ≥ 60% |

PASS = all five. Then Part B is built. FAIL = swing stays parked; Part B is
not built.

## A7. Gates — T2 Momentum pullback (separate verdict)

| # | Test | Pass |
|---|---|---|
| T2a | mean excess, all three trend cells together, U-PIT | ≥ +0.50 pts, clustered t ≥ 2.0, > 0 in H1 and H2 |
| T2b | trend group − range group | ≥ +0.50 pts, clustered t ≥ 2.0 |
| T2c | tail in the trend group | worst trade ≥ −25%, or report the position cap at which a −40% gap costs ≤ 1% of account and the CAGR at that cap (account sim: 20 slots, equal weight, cash otherwise) |

PASS = all three → momentum pullback gets its own Part-B spec later (not built
here). FAIL → stays parked.

## A8. Reported, no gate (do not tune on these)

- U-LIVE vs U-PIT, both strategies, Gate ON and OFF: the survivorship gap in
  points.
- Full 3 × 3 regime table (trades, raw, excess, t) for both strategies on
  U-PIT.
- Swing, Gate ON split by sector fund above / below its 50-day at entry
  (sector fund per `sectors.json`; ETFs as in `regime_regrade_v1`). One add-on
  only.
- Gap losses: trades worse than −15% and −25%, Gate ON vs OFF.
- Capacity: signals per gate-ON month; average concurrent positions if capped
  at 3.
- Calendar: Gate ON share of sessions by year (how often the strategy would be
  allowed to trade).
- Account sim for swing Gate ON: 3 slots, equal $ size, cash otherwise — CAGR,
  worst drawdown, worst month.

## A9. Multiple-testing note

Only T1 (swing, Gate ON, U-PIT) can license Part B. T2 is a separate pre-named
hypothesis. Everything in A8 is description. No threshold, window, sigma, ADX
cut-off or vol tercile may be changed after results are seen; a change needs a
new pre-registered version.

# PART B — Build only if T1 passes: regime-gated swing feed (paper forward test)

## B1. Feed

- Un-park swing (settings-kv `parked_feeds` → remove `swing`).
- New setting settings-kv `swing_regime_gate`:

```yaml
swing_regime_gate:
  enabled: true
  on_when: {trend: ["trend"], vol: ["med", "high"]}
  label_source: regime_conditioning_v1.build_regimes   # same code as the study
  exclude_segments_over_cap: true                      # from book_risk segments
  max_open: 3
  paper_size_usd: 15000
```

- `get_swing_candidates` returns, every run:
  `gate: {on: bool, vol, trend, adx, rv20, as_of}`. When the gate is OFF it
  publishes no candidates and says so in the headline
  ("gate off: high-vol range").
- Every published candidate carries its regime label and the T1 result
  reference.

## B2. Forward record

- Every candidate appended to `get_candidate_log("swing")` with regime label.
- Paper outcome graded by `simulate_signals("swing")` against the golden bar
  store (not the broker reconciler).
- Daily brief line: gate state; open paper trades; closed count, win rate and
  mean since start.

## B3. Promotion to live (owner decision, not automatic)

Recommend live only when the forward record shows ≥ 15 closed gated trades,
win rate ≥ 60%, mean ret > 0. Live terms then proposed: $15k a trade, max 3
open, segments over cap in `book_risk` excluded, no earnings filter (rejected
5 Sep).

## B4. Acceptance tests

- Gate OFF day (e.g. 18 Dec 2026, high/range): `get_swing_candidates` returns
  0 rows, `gate.on = false`, headline names the regime.
- Gate ON replay day from history: candidates match the study's entries for
  that date.
- Regime label uses the prior close only (unit test: changing today's bar does
  not change today's label).
- A name in a segment over cap in `book_risk` is excluded; included when the
  segment is not over cap.
- `simulate_signals("swing")` grades a known closed paper trade identically to
  the study harness.

## Owner notes

- Market state on 18 Dec 2026: high volatility, range (per
  `core_candidates.market_state`) — Part B would publish nothing today. That
  is intended.
- If T1 fails on U-PIT, the 18 Dec regime lead was a survivor effect and the
  forward test is not worth running.

---

# Implementation notes — fixed by the building agent before the run

These settle points the spec leaves open or where the code on `main` differs
from the wording above. They were written before any number was computed and
are part of the pre-registration.

1. **The rule is the live function, called.** Swing:
   `tradepro_strategies.signals.mean_reversion.entry_signal` and
   `exit_decision`. Momentum: `tradepro_strategies.signals.momentum_pullback.entry_signal`
   and `exit_decision`. A vectorised pre-filter only narrows which bars are
   passed to them; the live function decides. Where the wording in A3 and the
   live code differ, the live code governs (A3: "exactly the live code"). Known
   difference: the live swing entry is `close < mean20 − 2.25σ` (strict), with
   `MIN_BARS = 210`.
2. **Prices.** The cache's `Close` (adjusted for splits, not for dividends).
   Entry at the close of the signal bar, exit at the close of the exit bar.
   Cost 0.05% a side (`swing_rule_tests_v1.COST`), both strategies.
3. **No trade is discarded for a large one-day move.** The 35% one-session
   discard in `regime_conditioning_v1.swing_trades` is not applied: this cache
   holds names that were later delisted and their falls are real. The same
   tables with the discard applied are reported in A8, not graded.
4. **Unfinished trades.** A trade with no exit by the last bar in the cache is
   dropped and counted.
5. **SPY for the regime labels** comes from the golden bar store (the loader
   `regime_regrade_v1` used), because the point-in-time cache holds no highs or
   lows. The label for an entry on session D is the label of the last SPY
   session before D. If that session has no label the trade is unlabelled.
6. **Control for excess.** Same stock; every session from 2016-01-01 on which
   it is a member, has ≥ 210 bars and closes above its 200-day average, entry
   days of that strategy's real trades removed; return from that close to the
   close `hold` sessions later; no cost deducted (the trade pays costs, the
   control does not). Every qualifying day is used rather than a random draw:
   that is the mean a random draw estimates, and it is what `with_excess` does.
   Control returns of 105% or more in absolute size are left out, as there.
7. **Statistics.** "Mean excess" is the mean over trades. Its t is
   `regime_regrade_v1.clustered_t` (cluster = entry date). For a difference of
   two groups (T1c, T2b) the groups fall on different dates, so
   t = (mean A − mean B) / √(se A² + se B²), each se the cluster-robust
   standard error of that group's trade mean with clusters = entry date.
8. **T1d.** Year share = that calendar year's summed excess ÷ total summed
   excess over Gate ON trades; a total at or below zero fails. "Five best
   names" = the five symbols with the largest summed excess.
9. **T2 groups.** Trend group = trend state `trend`, any volatility. Range
   group = trend state `range`, any volatility. T2c worst trade = lowest `ret`
   in the trend group.
10. **Account sims.** Start 2016-01-01, marked daily at the close; position
    size = account value ÷ slots at entry; when signals exceed free slots the
    live module's `reward_risk` ranks them; cash earns nothing.
11. **U-LIVE** = `universe_symbols(strict=False)`. Bars from the point-in-time
    cache where it holds the symbol, otherwise the golden bar store; no
    membership filter; the count from each source is reported.
12. **Sector fund split.** GICS sector from the cache's `sectors.json` →
    `sector_rs.GICS_SECTOR_ETF`; fund closes from the golden bar store; above
    or below its 50-day simple average at the entry-day close. Trades with no
    sector or no fund history that day are counted and left out of the split.
