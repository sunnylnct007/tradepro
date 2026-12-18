# FUNDAMENTAL_RANKS_V1 — result

Run on 18 Dec 2026 against the plan in `FUNDAMENTAL_RANKS_V1.md`. Window: month-end rebalances 2012-01-31 to 2026-12-02. Costs: 0.10% each way.

## Verdict

**None of the nine measures passes.** No top fifth beat SPY with dividends (14.2% a year) over the window, and none beat the same stocks held in equal weights by the 2 points a year the plan required.

| Code | Measure | Top fifth | Equal weight | Bottom fifth | Excess (pts/yr) | t | Halves | Worst fall | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| V1 | earnings yield | 11.9% | 13.3% | 12.8% | -1.42 | -0.29 | -1.1 / +0.1 | -42% | FAIL |
| V2 | free cash flow yield | 13.7% | 13.2% | 10.6% | +0.54 | 0.59 | +0.5 / +1.5 | -36% | FAIL |
| Q1 | return on assets | 14.0% | 13.3% | 13.3% | +0.67 | 0.41 | -0.0 / +1.1 | -29% | FAIL |
| Q2 | operating margin | 13.2% | 13.3% | 15.8% | -0.18 | -0.19 | -0.8 / +0.4 | -27% | FAIL |
| T1 | 12-month return, skipping the latest month | 13.5% | 13.4% | 10.0% | +0.17 | 0.06 | +0.2 / +0.1 | -20% | FAIL |
| T2 | closeness to the 52-week high | 10.7% | 13.4% | 12.2% | -2.64 | -1.45 | -2.0 / -3.4 | -19% | FAIL |
| T3 | low one-year volatility | 11.7% | 13.4% | 14.8% | -1.63 | -0.80 | +0.2 / -3.9 | -21% | FAIL |
| C1 | earnings yield + return on assets + 12-month return | 13.4% | 13.3% | 12.4% | +0.05 | 0.02 | -0.6 / +0.6 | -22% | FAIL |
| C2 | free cash flow yield, stocks above their 200-day average only | 13.7% | 12.8% | 10.5% | +0.88 | 0.61 | +0.7 / +1.4 | -27% | UNDERPOWERED |

SPY over the same months: 14.2% a year, worst month-end fall -24%.

## From 2018 only, within sectors, and turnover (no gate)

| Code | Top fifth 2018+ | Equal weight 2018+ | SPY 2018+ | t 2018+ | Within-sector excess (t) | Monthly turnover |
|---|---|---|---|---|---|---|
| V1 | 8.8% | 10.9% | 13.1% | -0.37 | -0.29 (0.12) | 0.20 |
| V2 | 10.7% | 10.9% | 13.1% | 0.18 | +0.43 (0.55) | 0.19 |
| Q1 | 12.8% | 10.8% | 13.1% | 0.80 | -0.58 (-0.60) | 0.09 |
| Q2 | 11.7% | 10.8% | 13.1% | 0.55 | +0.00 (-0.07) | 0.07 |
| T1 | 11.0% | 10.9% | 13.1% | -0.01 | +0.52 (0.20) | 0.49 |
| T2 | 8.4% | 10.9% | 13.1% | -1.03 | -0.62 (-0.56) | 1.06 |
| T3 | 9.1% | 10.9% | 13.1% | -0.69 | -1.83 (-1.19) | 0.15 |
| C1 | 11.1% | 10.9% | 13.1% | 0.02 | -0.12 (-0.17) | 0.38 |
| C2 | 10.4% | 10.4% | 13.1% | 0.10 | -0.13 (0.09) | 0.61 |

## What the result says

- **Cheapness (V1, V2):** the cheapest fifth did not beat the rest. Free cash flow yield separated the bottom fifth (the most expensive or cash-burning names did worst) but gave nothing at the top, and its worst fall was much deeper than the index's.
- **Quality (Q1, Q2):** no difference worth the name. The prediction that quality was the likeliest to pass was wrong.
- **Longer-horizon technicals (T1, T2, T3):** 12-month return added nothing, as on 4 Dec. Stocks near their 52-week high and low-volatility stocks both did worse than the rest.
- **Combinations (C1, C2):** nothing. C2 also ranks too few stocks to be judged.
- **Against the index:** equal-weighting these stocks earned about a point a year less than SPY before any selection, which is the handicap every basket here carries.

## A first run that was wrong, and why

The first run showed free cash flow yield passing every gate (+4.2 points a year, t 3.07). It was not real. The price cache's "Close" is already divided by every later share split, so multiplying it by the share count as filed understated the value of every company that later split — Apple in January 2012 came out near $15bn instead of $426bn. Companies split after their price has risen a long way, so the error made future winners look cheap: a view of the future. The harness now takes the split history and values each company with the splits that came after its share count. Checked: Apple $426bn (Jan 2012) and $785bn (Jan 2019), Nvidia $145bn (Jan 2020). The gates were not changed.

The fundamentals-only measures (Q1, Q2) and the price-only ones (T1, T2, T3) use no market value and were the same in both runs.

## Limits

- The price cache holds 332 of 497 members in 2012, rising to 485 of 503 in 2026; missing companies were later acquired, renamed or went bankrupt.
- Banks and insurers lack operating income and capital spending under the tags read, so V2, Q2 and C2 rank fewer stocks.
- Drawdowns are measured on month-end values.
- Not tested here: the reaction after earnings reports and analyst estimate changes.
