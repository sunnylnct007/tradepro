# REAL_CHAIN_STOCK_SPREADS_V1 — result (13 Dec 2026)

Gates: `REAL_CHAIN_STOCK_SPREADS_GATES_V1.md` (registered f73d5f82, before
any stock quote was read). Harness:
`backtests/studies/real_chain_stock_spreads_v1.py`. Full numbers:
`backtests/real_chain_stock_spreads_v1_result.json`.

Real end-of-day bid/ask from the free DoltHub chain history, 10 May 2019 to
16 Nov 2026 (last expired entry), 38 names, 33,803 put spreads. Short put
nearest 0.25 delta, about 5% of spot wide, 21–45 days, held to expiry.
Six names on the list have no quotes in the source and were dropped: LNG,
NET, NTSK, S, WPM, ZS.

## Verdict: FAIL on all three splits

% of width a trade, after costs, at bid/ask.

| Split | Trades | Credit | Cost at expiry | Credit ÷ cost (halves) | Mean P&L (halves) | t | Stock over the same dates |
|---|---|---|---|---|---|---|---|
| (a) any day | 29,328 | 11.27 | 14.54 | 0.78 (0.74 / 0.81) | −3.51 (−4.19 / −3.00) | −2.71 | +1.33% |
| (b) 1–3 sessions after earnings | 1,093 | 11.41 | 10.61 | 1.08 (1.16 / 1.03) | +0.57 (+1.30 / +0.12) | −0.54 | +1.76% |
| (c) pullback in an uptrend | 2,209 | 11.41 | 15.43 | 0.74 (0.63 / 0.84) | −4.27 (−6.80 / −2.47) | −1.21 | +1.05% |

| # | Test | (a) | (b) | (c) |
|---|---|---|---|---|
| S1 | credit ÷ cost ≥ 1.5, full and each half | no | no | no |
| S2 | mean P&L > 0, monthly-block t ≥ 2, each half > 0 | no | no | no |
| S3 | mean P&L ≥ the stock's mean return | no | no | no |
| S4 | better than the same name on any day, t ≥ 2 in both halves | – | no: +3.27 points, t 2.25; halves t 1.32 and 1.87 | no: −0.99 points, t −0.42 |

- **Any day** loses in every calendar year, 2019 to 2026 (best −0.5% in
  2021, worst −7.1% in 2022). Wins 79.9% of the time; loses the full width
  8.9% of the time.
- **After earnings** is the only split with a positive mean, and its
  monthly-block t is negative (the pooled mean is carried by a few busy
  months; the average month loses). It beats the same names' any-day result
  by about 3 points, and the full-sample t clears 2, but neither half does.
  It is the nearest thing to a lead in this file and it does not pass.
  Earnings dates cover 27 of the 38 names.
- **Pullback** is worse than any day, as the stock-only version was
  (SWING_RULE_TESTS_V1, test 6).

## Why it loses: the bid/ask on two legs

A fill midway between bid/ask and mid gives −1.15% (any day), +2.37% (after
earnings), −1.99% (pullback). Crossing the quoted spread on both legs costs
about 4% of width, more than the whole premium over fair value. At ten per
cent of spot wide (reported, no gate) the any-day result is −1.50% with
credit ÷ cost 0.88: wider is less bad, still negative.

## Reported with no verdict

- **Names positive: 5 of 38** (NVDA, TRV, JPM, V, KO). None has a t of 2;
  the best, NVDA, is +4.56% with t 1.35. Without those five: −4.39%, t −3.22.
- The five names in the owner's spec, any day: NVDA +4.56 (credit ÷ cost
  1.36), MU −0.21 (1.00), AMD −0.38 (0.99), GOOGL −0.84 (0.96), MSFT −1.24
  (0.92). Each of these stocks rose 1.3–4.2% over the average trade's life.
- Worst names are high-priced or thinly quoted: MTD −20.4, APP −21.2,
  DOCU −15.8, MRNA −13.5, MCO −12.4.
- Earnings report inside the trade's life: −0.89% (credit ÷ cost 0.95)
  against −2.61% (0.83) with none. Carrying a report was not the problem.
- Per-name figures for all 38 names are in the result JSON.

## Model check

Real credit at mid ÷ model credit (Black–Scholes at 20-session realised
volatility, no skew): 1.03 pooled, 0.99–1.10 by year. For single names the
model credit at mid was about right. What the model left out is the bid/ask.

## Limits

- **Survivor list.** The names are liquid and listed today, which flatters
  put selling. The test fails anyway.
- One free source, end-of-day quotes, three days a week. Closing quotes are
  wider than midday quotes, so a worked order would do better than the
  graded figure; the midway figures above bound that.
- 12.1% of entries used the chain's own spot (the store's close was more
  than 5% away, mostly stock splits).
- Hold to expiry only. Early exits cannot be tested on this source.
- Seven and a half years with one 2020 and one 2022.
