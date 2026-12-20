# CONTEXT_MODEL_V1 — spec and pre-registered gates

Version 1.0 · 19 Dec 2026 · Owner request: "we need the correlation of index
and sector to the stock, along with VWAP, ORB, RSI — all the different
technicals".
Status: test only. Committed before any model is fitted.
Revised the same day, before any model was fitted: the "Overseas" feature
group was added by the owner's revised handover.

## 0. Why this is different from what is already on the register

Every rule tested so far asked one condition at a time (a dip, a regime, a
sector state, an opening range) and most failed. Two things have held up: the
SPY regime splits swing results (PIT_V1: gate adds +0.77 pts, t 2.06), and
sector-wide dips beat stock-specific ones (+1.43 vs −0.14, t 2.62). Nobody has
asked whether the combination of index, sector and stock context, read
together, ranks trades better than any single filter.

This study builds that dataset once and lets a simple, constrained model
answer it, with strict out-of-sample walk-forward so it cannot memorise the
past. A model that only matches the single best filter is a fail.

## 1. Events (what gets scored)

**Stage 1 (daily, broad):** every entry candidate from two families on the
point-in-time S&P 500 universe (`rotation_pit_v1` cache), 2008 → latest:

| Family | Event |
|---|---|
| E-DIP | live swing condition (strict close < mean20 − 2.25σ, close > SMA200) |
| E-PULL | close within 2% of its 50-day average, 20-day > 50-day, close > SMA200 (the pullback family) |

**Stage 2 (intraday, narrow):** the same events on names with 5-minute history
(`universe/intraday_shadow.json` 29–31 names, 2016 →; plus the ORB study's 7
names, 2024 →), entered the next session at a time chosen by intraday features
instead of at the close.

## 2. Features (all known at decision time; prior close for daily, bar-by-bar for intraday)

| Group | Features |
|---|---|
| Index (SPY, QQQ) | regime label (vol tercile × ADX trend/range, `build_regimes`); close vs 20/50/200-day; 10-day return; RSI(14); VIX level and 20-day change; % of S&P members above their 50-day (breadth) |
| Sector fund (`GICS_SECTOR_ETF`) | close vs 50/200-day; 10-day return; RSI(14); relative strength vs SPY (20-day); share of members meeting E-DIP that day (breadth) |
| Stock | RSI(2), RSI(14); distance to 20/50/200-day in ATR units; 20-day σ; ATR%; 5-day and 20-day return; gap at open; volume ÷ 20-day average; days since and to earnings; relative strength vs sector (20-day); 60-day correlation and beta to sector fund and to SPY |
| Correlation context | stock-to-sector 60-day correlation; sector-to-SPY 60-day correlation; whether the stock's dip is with its sector (sector 5-day return ≤ −2%) or alone |
| Overseas (semis/memory names) | same-day Asian semis basket return (closes ~06:30 UTC, before the US open); its 5-day return; SK Hynix / Samsung / TSMC / Tokyo Electron / Advantest individual moves; ASML (Europe, open during the US pre-market) |
| Intraday (stage 2 only) | opening range (first 15 and 30 min) break up/down; price vs session VWAP at 10:00, 10:30, 11:00; stock vs sector-fund VWAP alignment; QQQ vs its VWAP; first-hour relative volume |

No fundamentals in V1 (FUNDAMENTAL_RANKS_V1: none of nine passed). No news
feature (the feed starts May 2026; too short) — reported as a gap.

## 3. Target

- **Daily:** excess over 10 sessions = trade return − the same stock's mean
  10-session return on random days with close > SMA200 (as
  `regime_regrade_v1.with_excess`). Binary label = excess > 0, plus the
  continuous value.
- **Intraday:** return from the chosen intraday entry to the close of session
  t+10, less the return from the plain close-of-t entry (does intraday timing
  add anything?).

## 4. Models (fixed now; no others may be added after results)

| ID | Model | Why |
|---|---|---|
| M0 | Baseline rule: SPY gate ON (trend, vol med/high) — the PIT_V1 lead | the bar to beat |
| M1 | M0 + sector fund below its 50-day | the second lead, as a rule |
| M1b | Sector-washout near-miss (SECTOR_WASHOUT_V1, I2/sw/a1.b2.c3.d3): sector fund 10-day ≤ −5%, fund below its 50-day, ≥ 3 sector members meeting the dip condition that day, SPY above its 200-day | the best result so far (hold-out +1.57 pts, t 2.61); a model must beat this too |
| M2 | Logistic regression, L2-regularised, all daily features standardised | simple, readable coefficients |
| M3 | Gradient-boosted trees, depth ≤ 3, ≤ 200 trees, learning rate 0.05, min 200 events a leaf | captures interactions (index × sector × stock) |

Hyper-parameters above are fixed; no tuning beyond them.

## 5. Walk-forward (no look-ahead)

- Train on all events before year Y, predict year Y; Y = 2014 … latest. Re-fit
  each January.
- Within each year, rank that year's events by model score; trade the top 20%
  (top quintile).
- Embargo: events within 20 sessions before a training cut-off are dropped
  from that training set (overlapping holds).

## 6. Gates (graded on the walk-forward predictions only)

| # | Test | Pass |
|---|---|---|
| C1 | Top-quintile mean excess, M2 or M3, all out-of-sample years | ≥ +1.0 pts, clustered t ≥ 2.0 |
| C2 | Top-quintile minus bottom-quintile | ≥ +1.5 pts, t ≥ 2.0 |
| C3 | 2021 → latest alone | top-quintile excess > 0 with t ≥ 1.5 |
| C4 | Beats the baselines | top quintile − M0's trades ≥ +0.5 pts, t ≥ 2.0, and top quintile ≥ M1b's mean excess over the same years (if a model cannot beat the simple rules, it is not worth running) |
| C5 | Stability | positive in ≥ 70% of out-of-sample years; no year > 30% of total excess |
| C6 | Capacity | median ≥ 3 top-quintile events a week (enough to trade) |

PASS = M2 or M3 clears C1–C6. Stage 2 (intraday) is run only if stage 1
passes, with its own gate: intraday-timed entry beats close entry by ≥ +0.25
pts, t ≥ 2.0, both halves.

## 7. Reported, not graded

- Feature importance (M3 permutation importance; M2 standardised
  coefficients), by year — which context actually matters and whether it is
  stable.
- Partial-dependence of excess on: SPY regime, sector breadth,
  stock-vs-sector correlation, dip "with sector" vs "alone".
- Calibration: predicted vs realised hit rate by decile.
- Account simulation of the top quintile: 5 slots, equal weight, −8% close
  stop, 20-session cap; CAGR, worst drawdown, turnover, costs.
- Survivorship: same run on today's list (U-LIVE) to show the gap.

## 7a. Findings carried in from SECTOR_WASHOUT_V1 (19 Dec 2026)

These become explicit features or checks, not new hypotheses:

- Breadth inside the sector (count and share of members meeting the dip
  condition) — the variable that carried the washout result.
- Fund below its 200-day — negative in the hold-out (t −2.1); kept as a
  feature so the model can learn to avoid it.
- Member vs fund — the edge sat in the dipping members, not the fund; this
  study scores members only.
- Option tail — options sold after sector pullbacks looked strong in 2008–2018
  only because no crash occurred with SPY above its 200-day; the walk-forward
  must include February–March 2020 and 2022 in its scored years, and the
  result must report the worst month.

## 8. Limits stated up front

- Point-in-time cache ends 2 Dec 2026; unpriced members (23% in 2016 → ~2% in
  2026) flatter results.
- Intraday history covers only today's most-traded ~30 names (survivor list) —
  stage 2 can only ever be a lead.
- With ~40 features and ~20 years, a model can still find noise; C3–C5 and the
  baseline test C4 are there to catch that.
- **Prior knowledge of 2019–2026.** SECTOR_WASHOUT_V1 and
  SWING_MOMENTUM_REGIME_PIT_V1 have already read these years, and their
  findings (breadth matters, SPY above its 200-day matters, fund below its
  200-day hurts) shaped the feature list. The walk-forward itself never sees
  the future, but the feature choice did. So a PASS here still goes to a
  forward test before any money, and the feature list is frozen at this
  commit.

## 9. Outputs

`backtests/context_model_v1_dataset.parquet` (the event × feature table —
reusable for later questions), `backtests/context_model_v1_result.json`,
`strategies/CONTEXT_MODEL_V1_RESULT.md` (house format).

## 10. Owner decision after the run

- PASS → a daily `context_score` column on TradePro's candidate lists (score +
  top three reasons), paper forward test first.
- FAIL → the conclusion is recorded: combining index, sector and stock
  technicals does not rank trades better than the regime rule alone.

## 11. Clarifications of 20 Dec 2026 (committed before any model is fitted; gates and feature list unchanged)

From the owner's note:

1. M3 is LightGBM with max_depth 3 (num_leaves 8), 200 trees, learning_rate 0.05, min_data_in_leaf 200. No tuning.
2. Stage 1 (daily) runs first. Stage 2 only if stage 1 passes.
3. The Kronos forecast is not a feature in V1. If KRONOS_ZEROSHOT_V1 passes, adding it is CONTEXT_MODEL_V2, registered separately.
4. Reported, not gated: the model score at the close before each of the owner's stock and fund entries since 1 July 2026, split into winners and losers (close 10 sessions after the entry above the entry price). Read from the private report on the owner's Mac; only counts and averages are committed. Entries in names outside the point-in-time cache, or after its last bar, are counted and not scored.

How the spec is read where it left a choice (fixed now):

- **Events.** One event per name per family while no earlier event of that family is inside its 10-session hold. Entry at the close of the signal day, exit at the close 10 sessions later, 2 × the house cost, as the swing studies. Both families are pooled in one model; results are also shown by family.
- **Walk-forward ranking.** Scores are ranked within each out-of-sample year. Top fifth = top quintile.
- **M2.** Missing values take the training-set median with a "missing" flag; standardised on the training set; L2 strength C = 1.0.
- **M0, M1, M1b.** Applied as filters to the same events: M0 = SPY regime trend with medium or high volatility; M1 = M0 and the sector fund below its 50-day; M1b = dip-family events where the fund's 10-day return is −5% or less, the fund is below its 50-day, at least 3 sector members meet the dip condition that day and SPY is above its 200-day.
- **t statistics.** Clustered by entry date, as `regime_regrade_v1.clustered_t`. Differences use the two clustered standard errors.
- **C5.** A year's share is its summed top-quintile excess over the total across years.
- **C6.** Median over every calendar week in the out-of-sample years, weeks with no event counted as zero.
- **Partial dependence** is reported as mean realised excess and mean model score by bucket of each named variable over the out-of-sample events.

Data limits found before the run:

- The point-in-time cache holds open, close and volume for members, not high or low. ATR for stocks is built from open and close: the largest of |close − prior close|, |open − prior close| and |close − open|. Funds and SPY have full bars.
- Earnings dates are held for 244 names, mostly from late 2020. "Days since and to earnings" is blank elsewhere and the model is told it is blank. This is a gap, reported with its coverage.
- XLRE (from 2015) and XLC (from 2018) did not exist earlier: sector-fund features are blank before then.
- Overseas features are set for the semiconductor names only (the SMH list of SECTOR_WASHOUT_V1) and blank elsewhere.
- VIX is the cash index from the overseas snapshot.
- 2026 is a part year: the cache ends on 2 Dec 2026 and an event needs 10 sessions after it.
- **Label.** M2 and M3 are both fitted to the binary label (excess above 0) and ranked by predicted probability; the continuous excess is used only for grading.
- **Dataset file.** The event × feature table is written to the private cache on the Mac (`~/.cache/tradepro/context_model_v1/`), not to the repository, if it is larger than 5 MB.
