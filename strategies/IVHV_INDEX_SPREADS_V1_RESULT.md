# IVHV_INDEX_SPREADS_V1 — RESULT: FAIL (5 Dec 2026)

Gates: `IVHV_INDEX_SPREADS_GATES_V1.md`, committed (438f7fe7) before this run.
Code: `tradepro_strategies/ivhv_index_spreads.py`. Data: SPY 2007-05 → 2026-12
and QQQ 2006-10 → 2026-12 (golden bar store), VIX / VXN daily closes (Yahoo,
labelled). Every trend-qualified day is a trade.

## Verdict: FAIL on both symbols, flat and skewed pricing

Primary cell: 0.30Δ short, long 5% below, 20 sessions (~28 days), hold to
expiry, trend = close above EMA50 and EMA200, ratio = vol index / HV30.

| | SPY flat | SPY skew | QQQ flat | QQQ skew |
|---|---|---|---|---|
| days with IV/HV ≥ 1.15 | 72% | 72% | 64% | 64% |
| mean, ALL (% of width) | +3.8% | +3.4% | +3.9% | +3.1% |
| mean, IV/HV ≥ 1.15 | +4.2% | +3.8% | +4.2% | +3.4% |
| mean, IV/HV < 1.15 | +2.8% | +2.4% | +3.5% | +2.6% |
| win rate ≥ 1.15 / < 1.15 | 84% / 83% | 84% / 83% | 83% / 84% | 83% / 84% |
| block t (HIGH − LOW), need ≥ 2.0 | 1.01 | 0.93 | 1.00 | 0.93 |
| worst year, ≥ 1.15 | 2008 −63% | 2008 −63% | 2008 −67% | 2008 −68% |
| worst year, ALL | 2022 −41% | 2022 −42% | 2022 −73% | 2022 −75% |

Criteria 1–3 pass (enough trades, HIGH positive, HIGH beats LOW in both
halves). Criterion 4 fails everywhere: the gap, about +1 point of width on SPY
and +0.7 on QQQ, is inside what chance produces month to month. On SPY
criterion 5 also fails: the filtered set's worst year (2008) is worse than the
unfiltered worst year. In a sell-off implied vol is high AND realised vol is
high, so the ratio does not keep you out of the year that hurts.

Thresholds 1.0 and 1.3 (shape only, not graded): on SPY, 1.0 separates more
(LOW = the 10% of days when VIX sits below realised vol, +0.6%; t 2.04), 1.3
less (t 0.68). On QQQ neither separates (t −0.2, −0.5). 1.15 is not a natural
break on either.

## What the run also showed (reported, not graded — the gates graded the filter, not these)

- **Index put spreads held to expiry made money on real implied vol**: about
  +3–5% of width per trade after 3% costs, ~84% winners, across 2007–2026 —
  with or without the filter. The edge is the volatility premium itself, not
  the 1.15 cut.
- **Exits.** In every cell on both symbols, holding to expiry beat taking 50%
  profit, and the income engine's current stop (a close below the 30-day low
  at entry) was the worst exit: mean −0.6% to −3.0% of width, negative in all
  16 cells. This agrees with SPREAD_BACKTEST_V2 (the stop choice cost more
  than any strike choice) and with the proposed rulebook's "no stop, hold to
  expiry".
- **0.30Δ beat 0.20Δ** at expiry (+3.8% vs +1.2% SPY); ~38-day holds were a
  little better than ~28-day (+4.7% vs +3.8% SPY).
- **Loss years are large**: 2008 and 2022 cost 40–75% of width per trade on
  average for that year's entries. A year like that removes roughly 10–20
  normal years' profit at this size. Max loss per trade must be sized for it.

## Why Yahoo for the vol index, and the IBKR cross-check

IBKR serves both indices (VIX conid 13455763, VXN 13455757) through the API's
price-history route, but that route returns at most 1,000 daily bars: from
9 Dec 2022 only. That misses 2008, 2020 and the 2022 sell-off, which are the
point of the test. So the 2006–2022 history comes from Yahoo, through the
strangle desk's loader (bar store first, Yahoo as its labelled fallback).

On the overlap (Dec 2022 → Dec 2026) the two agree: VIX within 0.1 point on
97.7% of 1,000 days (mean difference 0.02), VXN on 99.9% of 999 days (mean
0.006). The Yahoo history is the same series IBKR serves where both exist.

## Limits

- Index only; single-name IV/HV behaves differently. A FAIL here weakens the
  single-name claim (47 trades, 8 expiries, one autumn) but does not end it.
- Credits are modelled from real implied vol; skew sensitivity did not change
  any verdict. Daily closes, no intraday stops, early assignment ignored.
- In flat cells r_short equals r_atm by construction (no skew), so the r_short
  rows repeat; in skewed cells it differs and verdicts are the same.

## So what

- IV/HV ≥ 1.15 stays a RANKING input, as agreed 5 Dec, not a hard rule. This
  test gives no reason to promote it.
- Exits, strike delta and holding period are candidates for alignment with the
  rulebook. They are observations from this run, not graded gates. Each should
  be pre-registered on its own before the engine changes.
