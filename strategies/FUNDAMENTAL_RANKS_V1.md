# FUNDAMENTAL_RANKS_V1 — which stocks to hold, ranked on reported figures and longer-horizon technicals

Written and committed on 18 Dec 2026, before any return in this study was computed.

## Why this study

The register holds 45 studies. Nearly all asked the same question: when the chart does X, does buying for a few days beat a random day in the same stock. None used a reported figure, because the desk held only today's fundamentals, and a test of a 2019 price against today's P/E can see earnings nobody had yet.

`fundamentals_pit` (FUNDAMENTALS_PIT_V1) now gives each company's reported figures with the date each was filed. This study asks a different question: **ranked on a measure once a month, does the top fifth of the S&P 500 beat the rest, and beat the index.**

## Universe and data

- **Stocks:** S&P 500 members as the list stood on each rebalance day (the `rotation_pit_v1` membership file), so companies later dropped or delisted are included.
- **Prices:** the `rotation_pit_v1` price cache. Returns use adjusted closes. Market value uses the unadjusted close.
- **Fundamentals:** the SEC company-facts cache built by `backtests/studies/fundamentals_pit_build.py`. A figure counts only if it was filed on or before the rebalance day.
- **Share count:** as filed, scaled for any split between the count's date and the rebalance day. A split is a one-day change of 20% or more in the ratio of unadjusted to adjusted close.
- **Window:** rebalances from the last session of January 2012 to the latest month the caches cover. Earlier years lack enough filed history for a trailing year.
- **Halves:** the window split at its middle month.

## Measures

Each ranks the eligible stocks once a month. "Top" is the fifth expected to do best.

| Code | Measure | Top fifth is |
|---|---|---|
| V1 | Earnings yield: trailing-year net income ÷ market value | highest |
| V2 | Free cash flow yield: (operating cash flow − capital spending) ÷ market value | highest |
| Q1 | Return on assets: trailing-year net income ÷ total assets | highest |
| Q2 | Operating margin: trailing-year operating income ÷ sales | highest |
| T1 | 12-month return, skipping the latest month | highest |
| T2 | Closeness to the 52-week high | closest |
| T3 | One-year daily volatility | lowest |
| C1 | Average of the V1, Q1 and T1 ranks | highest |
| C2 | V2, among stocks above their 200-day average only | highest |

A stock is eligible for a measure in a month only if every input exists, the fundamentals are not stale (latest period within 200 days), and it has 252 sessions of price history. Negative earnings rank at the bottom of V1; they are not dropped.

Not in this version: the reaction after an earnings report and analyst estimate changes. Neither has dated history for the whole list yet.

## Portfolio rule

- Rank at the last close of the month using only what was known that day.
- Hold the top fifth in equal weights from that close to the next month's last close.
- Cost: 0.10% of the value traded, each way, on the names that change.
- A stock that stops trading mid-month takes its last price.

## What each measure is compared with

1. **The same stocks, equally weighted** — every eligible stock that month. This removes the effect of simply holding equal weights.
2. **SPY with dividends** — what the owner would hold otherwise.
3. **The bottom fifth** on the same measure.

## Gates

A measure PASSES only if all of these hold over the whole window, after costs:

- **V0 (enough data):** on average at least 300 stocks ranked per month and at least 70% of that month's members. Below this the measure is reported as UNDERPOWERED with no verdict.
- **G1 (size):** top fifth beats the equal-weighted eligible stocks by at least 2.0 percentage points a year.
- **G2 (both halves):** that excess is above zero in each half.
- **G3 (not luck):** t of the monthly excess at least 3.0. Nine measures are tested, so the usual 2.0 is too easy.
- **G4 (right way round):** the top fifth beats the bottom fifth.
- **G5 (beats the index):** top fifth beats SPY with dividends over the whole window.
- **G6 (drawdown):** worst peak-to-trough fall no more than 10 percentage points deeper than SPY's.

Reported for every measure with no gate: the same test within sectors (top fifth of each sector), turnover, and the five-fifths table.

### Added 18 Dec 2026, after the data was built and before any return was computed

The price cache covers 332 of 497 members in 2012, 399 of 506 in 2018 and 485 of 503 in 2026; the missing companies were later acquired, renamed or went bankrupt. Fundamentals cover every priced member but one. So, with no change to any gate:

- every measure is also reported for rebalances from January 2018 only, where at least four in five members are priced;
- G5 (against SPY) is stated for both windows, and the verdict uses the whole window as written;
- drawdowns in G6 are measured on month-end values.

## What a pass would and would not mean

A pass is a lead worth a forward paper record, the same treatment the rotation and relative-drop books get. It is not a reason to trade real money. The measures are well known and have been published for decades; a pass here means they still held in large US stocks since 2012, not that the desk found something new.

## Predictions, written before the run

- V1 and V2 (cheapness) fail G1 or G5: cheap large stocks lagged for most of this window.
- T1 (12-month return) fails: it failed the as-it-was rotation test on 4 Dec 2026.
- Q1 or Q2 (quality) is the most likely single measure to pass G1 to G4.
- G5 is the hardest gate for every measure, because a few very large companies carried the index and an equal-weight basket holds little of them.
- At most two of the nine pass everything.
