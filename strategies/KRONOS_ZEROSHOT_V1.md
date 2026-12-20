# KRONOS_ZEROSHOT_V1: does a pre-trained candlestick model rank our names better than chance?

Status: pre-registered 20 Dec 2026. This file is committed before any forecast is drawn.
Owner decision: try it cheaply first. A LightGBM layer is built only if this passes.

## Why

The register holds 55 studies and none uses machine learning. Chart-only rules
(breakout_retest_v1, sector_washout_v1, spread_backtest_v1) have all failed, and
Kronos also sees only OHLCV, so the prior is "small edge at best". The test is
cheap: Kronos-small has 24.7M parameters.

## Model

- Kronos-small (Hugging Face `NeoQuasar/Kronos-small`) with `NeoQuasar/Kronos-Tokenizer-base`, max context 512.
- Code: github.com/shiyu-coder/Kronos at commit 67b630e6. Licence: MIT (checked 20 Dec 2026; the model card is re-checked before any commercial use).
- Zero-shot only. No fine-tuning in v1.
- Sampling: temperature 1.0, top-p 0.9, top-k off, seed 20261220.

## Universe

- The owner's two candidate lists as they stand on 20 Dec 2026. They are read from
  TradePro's own copy (settings `desk_verdict_lists`), not from the IBKR login
  (owner ruling 19 Dec). The names are not written into this repository.
- SPY, QQQ and the sector funds are benchmarks only and are never ranked.
- Survivorship: today's lists are survivors. The study is repeated on the harvest
  universe (every name the harvest is switched on for) as a check, reported, not gated.

## Leakage guard

Kronos was pre-trained on data up to about mid-2025 (paper submitted 2 Aug 2025).

- PRIMARY window: forecast dates from 1 Sep 2025 to the latest date with 20 sessions after it. Only this window counts for the gates.
- Secondary window: Jan 2023 to Aug 2025, reported for information only.

## Procedure

On the last session of each week, for each name:

1. Feed the last 400 daily bars (open, high, low, close, volume; split-adjusted, from the golden bar store). A name with fewer than 400 bars on that date is skipped and counted.
2. Draw 20 sample paths for the next 20 sessions.
3. Record the median path return at 5 and 20 sessions, the share of paths that end up, and the forecast volatility.

Outcomes: realised total return at 5 and 20 sessions minus SPY over the same days; realised 20-session volatility.

A week with fewer than 20 ranked names is dropped and counted.

## Measures (fixed before the run)

- **Rank IC**: weekly Spearman correlation across names between the median 20-session forecast return and the realised 20-session excess return.
- **t statistics**: weekly 20-session outcomes overlap, so every gate t uses Newey-West standard errors with 4 lags. The plain t is reported beside it.
- **Spread**: top fifth by forecast minus bottom fifth, equal weight, 20-session excess return, less 10 bp round trip on each leg (0.20 points off the spread).
- **Placebos**: (a) 3-month momentum rank (63-session return); (b) random ranks, 200 draws.
- **Adds to momentum (G3)**: each week the forecast rank is regressed on the momentum rank across names; the Rank IC of the residual against the realised excess return.
- **Volatility**: all in daily units. Kronos = standard deviation across the 20 paths of the 20-session log return, divided by √20. Naive = standard deviation of the last 20 daily log returns. Realised = standard deviation of the next 20. Error = mean absolute error over all name-weeks. The mean within-path daily standard deviation is reported as a second Kronos reading, not gated.

## Gates (horizon 20 sessions, primary window, the owner's lists)

| ID | Test | Pass if |
|---|---|---|
| G1 | Mean weekly Rank IC | at least 0.03 with t at least 2.5 |
| G2 | Top minus bottom fifth, after cost | positive with t at least 2.0 |
| G3 | Adds to momentum | residual Rank IC at least 0.02 with t at least 2.0 |
| G4 | Stability | mean Rank IC positive in both halves of the primary window (split by week count) |
| G5 | Volatility | Kronos error at least 5% lower than the naive error |

Horizon 5 is reported, not gated.

## Decision rule (fixed now)

- G1 to G4 pass: add `kronos_view` as a feature for a LightGBM study (KRONOS_LGBM_V1, specified separately) and as an informational desk column labelled "not proven" until the forward record agrees.
- Only G5 passes: use the Kronos volatility forecast in option scans, to flag rich or cheap premium against forecast volatility. No direction signal.
- Nothing passes: record FAIL in the register and drop it. No re-tuning to rescue it.

## Owner's trades (reported, not gated)

Kronos's view at the close before each of the owner's stock and fund entries since 1 July 2026, split into winners and losers. A winner is an entry whose close 20 sessions later is above the entry price; entries with fewer than 20 sessions after them are counted separately. The trades are read from the private report on the owner's Mac. Only counts and averages are committed: no tickers, prices or amounts.

## Limits known before the run

- About 63 weekly dates in the primary window, with overlapping outcomes: the test can detect a large edge, not a small one.
- The lists are today's survivors and were chosen with hindsight.
- 20 paths is a coarse estimate of a median.
- The bar store starts in September 2020, so the secondary window cannot start before mid-2022 in any case.
