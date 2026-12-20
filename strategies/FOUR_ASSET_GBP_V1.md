# FOUR_ASSET_GBP_V1: the four-asset hold, in pounds, with London-listed funds

Status: pre-registered 20 Dec 2026. This file is committed before any data is downloaded or any number computed.
Owner spec of 20 Dec 2026. Sizes are given as a share of the account; the owner's figures are not in this repository.

Builds on TREND_ALLOCATION_V1 (12 Dec 2026). Its variant A (SPY, QQQ, TLT, GLD at 25% each, rebalanced, no
trend rule) made 10.31% a year, Sharpe 0.76, worst fall −26.8%, against SPY at 10.53%, 0.50 and −55.2%.
This study does not re-open the trend rule, which failed. It asks whether variant A holds for a pound account
that can only buy UCITS funds.

## Owner's purpose

A hands-off core of about 55–60% of a pound account held by a UK company at IBKR, so that it grows, with no
withdrawals. Option income and momentum trades run beside it in the rest of the account.

## Question

Measured in pounds, with UCITS funds the account can buy, does the four-asset hold still give close to equity
returns with about half the worst fall?

## Instruments

| Sleeve | UCITS fund | London line used (pounds) | US proxy before the fund's own history |
|---|---|---|---|
| S&P 500 | iShares Core S&P 500 (CSPX) | CSP1 (VUAG as a check) | SPY |
| Nasdaq 100 | Invesco EQQQ | EQQQ | QQQ |
| Long US Treasuries | iShares $ Treasury Bond 20+yr (IDTL) | IDTG | TLT |
| Gold | iShares Physical Gold | SGLN | GLD |
| Hedged S&P 500 (A-hedged) | iShares S&P 500 GBP Hedged | IGUS | none |
| Hedged Nasdaq 100 (A-hedged) | Invesco EQQQ GBP Hedged | EQGB | none |
| Global tracker (benchmark) | Vanguard FTSE All-World | VWRP, VWRL before it | VT, in pounds |

- Each line is looked up in IBKR before the run. If a line named here does not exist there, the nearest pound line of the same fund is used and the result says so.
- For each fund the result records: accumulating or distributing, and UK reporting-fund status. Reported, not graded.
- Returns are total returns (distributions reinvested) whichever class is used.

## Data

- Yahoo daily adjusted closes for the London lines and the US proxies, and Yahoo GBPUSD daily. A research cache, labelled as such in the result. The London lines' last 12 monthly returns are compared with IBKR's price history and the largest gap is reported.
- **Splice.** Up to 31 December of the calendar year in which a London line first has prices, the sleeve's return is the US proxy's return converted to pounds each day with GBPUSD, less the fee difference (UCITS fee minus the proxy's fee, spread evenly over 252 days; it can be negative). From 1 January of the next year the London line's own return is used.
- **Bad prints.** London lines on Yahoo sometimes switch between pence and pounds. Any day on which a London line's return differs from its proxy-in-pounds return by more than 10 points is replaced by the proxy's return. The count is reported.
- **Tracking gap.** Over the overlap (the fund's first full year to the latest month): the yearly return of the fund less the yearly return of the proxy-in-pounds, and the standard deviation of the monthly differences. London closes at 16:30 and New York later, so daily differences are noise; months are used.
- Fund fees used for the splice are the published ongoing charges on 20 Dec 2026, listed in the result with their sources.
- Cash rate for the Sharpe ratio: Bank of England Bank Rate, daily.

## Variants (fixed now; nothing is added after results)

| ID | Mix |
|---|---|
| A | 25% in each sleeve, rebalanced at each quarter-end (March, June, September, December) |
| A-band | 25% in each sleeve at the start; at each month-end, if any sleeve is below 20% or above 30% of the total, all four are reset to 25% |
| A-hedged | as A, with the two equity sleeves in the pound-hedged lines. Run from the later of the two lines' first full years. Reported, not graded |
| A-3 | S&P 500, Nasdaq 100, Treasuries at one third each, rebalanced quarterly (gate G4) |

A decision at a month-end close takes effect at the close of the next session. The first purchase is on the
first session of January 2006.

Benchmarks, all in pounds, same dates, no trading cost after the first purchase:

- the S&P 500 sleeve alone ("CSPX alone");
- 60% S&P 500 sleeve, 40% Treasury sleeve, rebalanced quarterly;
- the global tracker. VT starts in June 2008, so this benchmark runs from July 2008 and variant A is shown over the same dates beside it.

## Costs

- Fund fees are inside the prices (and inside the fee-adjusted proxies).
- Trading: 10 basis points on each pound traded, at the first purchase and at every rebalance. Pound lines are bought with pounds, so no currency conversion is charged.
- Every variant is reported with and without trading costs.

## Period

- Primary: January 2006 to the last complete month.
- Reported separately: 2006–2015, 2016 to latest, 2022 alone, and the worst 12 months (rolling, month-ends).
- Halves for G3: split at the midpoint date of the primary period.

## Gates (variant A, in pounds, after costs)

| ID | Test | Pass if |
|---|---|---|
| G1 | Return | A's yearly return is no more than 2.5 points below CSPX alone |
| G2 | Worst fall | A's worst fall (daily closes) is no more than 60% of CSPX's |
| G3 | Sharpe | A's Sharpe is higher than CSPX's in both halves |
| G4 | Without gold | A-3's worst fall is no more than 60% of CSPX's. If not, the result says plainly that gold carries it. A-3's Sharpe is reported |
| G5 | Costs | the mean fund fee of the four sleeves plus the yearly return lost to trading is under 0.35 points a year |

PASS needs G1, G2, G3 and G5. G4 is graded and reported, and does not decide the verdict: the owner's spec
asks for a plain statement, not a veto.

## Also reported (not graded)

- Mean monthly gain in pounds per £100,000 of core, sized at the start of each month, and the share of months with a gain.
- Longest stretch below a previous high, in months.
- What the mix did from 1 July 2026 to the latest close. The owner's account return over the same dates is private and is not read by this study (owner ruling 19 Dec: studies do not read the live book). The owner sets the two side by side himself.
- The stress inputs from TREND_ALLOCATION_V1 (credit, dollar and the others), re-read on the latest month-end, for information.
- A-band's number of rebalances and its turnover beside A's.

## Decision rule (fixed now)

- Pass: paper-hold variant A at the core share from the next month-end and record it monthly. The owner decides on live money after 3 months.
- G2 or G3 fails: no core. The owner keeps the cash reserve plus the active sleeve, and the global tracker is shown as the simple alternative.
- G1 or G5 fails with G2 and G3 passing: FAIL as registered; the owner decides whether the shortfall matters.

## Limits known before the run

- One long history, four or five crises. The same sample as TREND_ALLOCATION_V1, so this is not independent evidence for variant A: it tests the currency and the funds, not the idea.
- Before each fund's own history the sleeve is a US fund converted at a daily rate. The tracking gap says how good that is, over the overlap only.
- Sterling fell in 2008, 2016 and 2022. A pound investor in dollar assets was cushioned in those years. That is part of the answer, and it may not repeat.
- Gold's 2025–26 run flatters every mix that holds it; G4 shows the mix without it.
- Bonds rose for most of the sample and fell hard in 2022.
- Tax is not modelled.
- Yahoo is not the golden bar store. The check against IBKR covers the last 12 months only.

Nothing in this file changes after the run. Corrections go in the result file.
