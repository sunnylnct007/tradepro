# IVHV_INDEX_SPREADS_V1 — does "IV/HV ≥ 1.15" pick better put spreads? (pre-registered 5 Dec 2026)

Written and committed BEFORE any result was computed.

## Why

A proposed rulebook makes IV/HV ≥ 1.15 a hard rule for bull put spreads. Its
evidence is 47 trades on 10 names over 8 expiries in one rising autumn (Sep–Dec
2026), with the 1.15 cut chosen on the same data. TradePro's own real-quote
store reaches only two expired monthlies at 21–30 DTE, so it cannot test the
filter across regimes. The owner asked for a test with data we actually have.

What we have: 20 years of SPY and QQQ daily bars (golden store) and the CBOE
volatility indices VIX (SPY) and VXN (QQQ), which ARE the market's implied vol
for those underlyings, every day, through 2008, 2020 and 2022. Our earlier
modelled-price studies priced options from realised vol and so could not see
the premium at all; here the implied vol is real.

## Data

- Underlying: SPY 2006-08 →, QQQ 2006-01 → , daily OHLC from the golden bar
  store, dividend-adjusted (adj_factor) for returns and HV; strikes and payoffs
  on the same adjusted series (one consistent price scale).
- Implied vol: daily close of ^VIX (SPY) and ^VXN (QQQ) from Yahoo, labelled
  as the source. Not in the golden store; used for research only.
- Dates where either is missing are skipped and counted.

## The measures

- HV30 = std of the last 30 daily log returns × √252 (the income engine's
  definition, `income_spreads.technicals`).
- Primary ratio R_atm = vol index / 100 / HV30.
- Secondary ratio R_short = modelled short-leg IV / HV30, where the short-leg
  IV adds skew (below). The income engine uses the short leg's own IV, so this
  is the closer analogue; it is reported and graded the same way, but the
  verdict rests on R_atm because it is measured, not modelled.

## The trade (every trading day is a candidate — the rulebook has no entry timing)

- Trend (rulebook step 2): close > EMA50 and close > EMA200.
- Expiry: a fixed horizon of 20 sessions (≈ 28 calendar days, the rulebook's
  21–30 band). Secondary horizon 27 sessions (≈ 38 days) reported.
- Short put: the strike at put delta −0.30 (primary) and −0.20 (secondary),
  Black–Scholes, r = 4%, no dividend; strikes continuous (no grid).
- Long put: short strike − 5% of spot.
- Pricing: Black–Scholes. Primary σ = vol index (flat). Skew sensitivity:
  σ(K) = σ_atm × (1 + 2.0 × ln(S/K)) for K < S, applied to both legs; the
  verdict must hold under BOTH flat and skewed pricing.
- Costs: 3% of width at entry; another 2% of width if closed before expiry.
- Exit, primary: hold to expiry, settle at intrinsic on the expiry-day close.
  Reported alongside (same criteria, graded but not the headline):
  (b) take profit at 50% of credit, repriced daily with that day's vol index
  and remaining time; (c) (b) plus a stop on a close below the 30-day closing
  low at entry (the income engine's current exit).
- P&L in % of width.

## Groups compared (same trades, split by the filter)

- ALL: trend-qualified days.
- HIGH: trend-qualified AND R ≥ 1.15.
- LOW: trend-qualified AND R < 1.15.
Thresholds 1.0 and 1.3 are reported for shape only; they are not graded.

## Statistics

Daily entries overlap (20-session holds), so no per-trade t-statistic is used.
Each calendar month of entries is one block: block mean = mean P&L of that
month's entries. t = mean(block diff) / (sd / √months), where block diff =
HIGH − LOW mean in months that hold both.

## PASS (primary: R_atm, 0.30Δ, 20 sessions, hold to expiry, trend on)

For EACH of SPY and QQQ, under BOTH flat and skewed pricing:
1. n(HIGH) ≥ 250 and n(LOW) ≥ 250 entries (else INCONCLUSIVE);
2. mean(HIGH) > 0;
3. mean(HIGH) − mean(LOW) > 0 in each half (split at the calendar midpoint);
4. block t of HIGH − LOW ≥ 2.0;
5. the worst calendar year of HIGH is no worse than the worst year of ALL.

PASS if all five hold for both symbols. FAIL if any fails. INCONCLUSIVE only on
criterion 1.

## What a result can and cannot say

- It speaks to INDEX spreads. Single-name IV/HV runs on a different scale
  (event premia, idiosyncratic vol); a PASS here does not license the filter on
  single names, and a FAIL weakens but does not end it.
- Credits are modelled from a real implied vol, so absolute P&L carries skew
  and fill error; the comparison HIGH vs LOW shares that error and is the
  usable result.
- Daily closes only; no intraday stops; early assignment ignored.
