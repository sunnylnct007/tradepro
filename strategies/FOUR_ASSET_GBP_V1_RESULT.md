# FOUR_ASSET_GBP_V1 — result

**Verdict: PASS (G1, G2, G3 and G5). G4 fails: without gold the worst fall is 61% of the S&P fund's, one
point over the 60% line, so gold carries the smaller fall.** In pounds, with London-listed funds, the
four-asset hold made 11.79% a year against 12.08% for the S&P 500 fund alone, with a worst fall of −13.9%
against −34.9%. Under the decision rule variant A is held on paper at the core share from the 31 Dec 2026
month-end and recorded monthly; the owner decides on live money after three months.
Gates: `strategies/FOUR_ASSET_GBP_V1.md` (commit b9c329a4), written before any data was downloaded.

Run 20 Dec 2026. 3 Jan 2006 to 30 Nov 2026 (the last complete month), daily, in pounds. 10 basis points on
every pound traded. Sharpe is measured over Bank of England Bank Rate. Halves split at the midpoint date
(mid-June 2016). Prices are a Yahoo research cache, not the golden bar store.

## Gates (variant A: 25% each, rebalanced quarterly)

| Gate | Test | Result | Pass |
|---|---|---|---|
| G1 | yearly return no more than 2.5 points below CSPX alone | 11.79% against 12.08% | yes |
| G2 | worst fall no more than 60% of CSPX's | −13.9% against −34.9% (40%) | yes |
| G3 | Sharpe above CSPX's in both halves | 0.88 against 0.45; 0.89 against 0.86 | yes |
| G4 | without gold: worst fall no more than 60% of CSPX's | −21.2% against −34.9% (61%); Sharpe 0.78 | no |
| G5 | mean fund fee plus trading under 0.35 points a year | 0.14 + 0.02 = 0.16 | yes |

G4 was registered as graded but not deciding. **Gold carries the result on the downside**: take it out and
the worst fall goes from −13.9% to −21.2%, and 2022 from −11.9% to −19.1%. The return hardly moves
(11.68% against 11.79%).

## Every mix and benchmark (pounds, after costs, Jan 2006 – Nov 2026)

| Mix | Yearly | Sharpe | Volatility | Worst fall | 2006–2015 | 2016–latest | 2022 | Worst 12 months |
|---|---|---|---|---|---|---|---|---|
| **A: 25% each, quarterly** | **11.79%** | **0.88** | 11.0% | **−13.9%** | 10.72% | 12.78% | −11.9% | −11.8% (to Dec 2022) |
| A-band: reset outside 20–30% | 11.94% | 0.89 | 11.1% | −13.5% | 10.90% | 12.90% | −11.5% | −11.5% (to Dec 2022) |
| A-3: no gold, thirds | 11.68% | 0.78 | 12.6% | −21.2% | 11.06% | 12.26% | −19.1% | −19.0% (to Dec 2022) |
| CSPX alone | 12.08% | 0.62 | 17.4% | −34.9% | 8.72% | 15.25% | −9.1% | −21.2% (to Feb 2009) |
| 60/40 CSPX / Treasuries | 9.79% | 0.69 | 11.5% | −19.8% | 9.71% | 9.86% | −14.4% | −14.4% (to Dec 2022) |

Each sleeve alone, for scale: S&P 500 12.08% (worst fall −34.9%), Nasdaq 100 16.21% (−34.4%), long
Treasuries 4.18% (−49.2%), gold 10.97% (−41.1%). Four assets that each fell 34% to 49% at some point made a
mix that never fell more than 14%, because they did not fall together.

- **A-band is no worse than A and trades far less**: 17 resets in 21 years against 83 quarterly ones, and 0.15 points a year more return. It was not the graded variant and is not selected on this result.
- **The second half is close.** From mid-2016 the S&P fund's Sharpe is 0.86 against the mix's 0.89. In that half the mix gave up 3.2 points of return a year (12.23% against 15.44%) for a worst fall of −13.9% against −25.5%.
- **2022 is the mix's worst year, and it was worse than equities alone**: −11.9% against −9.1%. Bonds and equities fell together; the pound's fall cushioned both.

## Against the global tracker (from July 2008, when the tracker's history starts)

| | Yearly | Sharpe | Worst fall | 2022 |
|---|---|---|---|---|
| A | 12.92% | 1.00 | −13.9% | −11.9% |
| Global tracker (VT in pounds, then VWRL, then VWRP) | 10.92% | 0.57 | −31.7% | −8.4% |
| CSPX alone | 14.26% | 0.75 | −31.5% | n/a |

## Hedged equity sleeves (reported, short history: from Jan 2018)

| Jan 2018 – Nov 2026 | Yearly | Sharpe | Worst fall |
|---|---|---|---|
| A-hedged (IGUS and EQGB for the equity sleeves) | 10.90% | 0.81 | −19.0% |
| A | 11.66% | 0.84 | −13.9% |
| CSPX alone | 13.91% | 0.74 | −25.5% |

Hedging the equity sleeves made the worst fall deeper, not shallower: when equities fell the pound usually
fell too, and the unhedged dollar holding gained from it. Nine years only.

## What it would have felt like (variant A, not graded)

- Mean monthly gain £980 per £100,000 of core, sized at the start of each month; median £836. The owner scales this by his own core size.
- 64.0% of 250 months showed a gain. Worst month: −£5,547 per £100,000.
- Longest stretch below a previous high: 24 months.
- CSPX alone for comparison: mean £1,038, 63.2% of months up, worst month −£9,085, longest stretch 33 months.

## The mix since 1 July 2026 (to 18 Dec 2026)

A: −2.89%. S&P 500 sleeve −0.26%, Nasdaq 100 −6.15%, long Treasuries −1.13%, gold −5.34%. All four fell.
The owner's account return over the same dates is private and was not read; he sets the two side by side.

## Stress inputs from TREND_ALLOCATION_V1 (information only)

At the 30 Nov 2026 month-end all four were on: high-yield against Treasuries below its 10-month average,
Treasuries against short bills below, the dollar above, semiconductors against the Nasdaq below. In
TREND_ALLOCATION_V1 these inputs did not pass as timing rules, and this study has no timing rule.

## Funds

| Sleeve | Fund and London pound line | In IBKR | Fee | Income | UK reporting fund | Own prices used from |
|---|---|---|---|---|---|---|
| S&P 500 | iShares Core S&P 500, CSP1 | yes | 0.07% | accumulating | yes (HMRC list, from 2010) | 2011 |
| Nasdaq 100 | Invesco EQQQ, EQQQ | yes | 0.30% | distributing, quarterly | yes (from 2010) | 2010 |
| Long Treasuries | iShares $ Treasury Bond 20+yr, **IBTL** | yes | 0.07% | distributing, twice a year | yes (from 2015) | 2016 |
| Gold | iShares Physical Gold, SGLN | yes | 0.12% | none | yes (from 2011) | 2012 |
| Hedged S&P 500 | iShares S&P 500 GBP Hedged, IGUS | yes | 0.20% | accumulating | yes | 2011 |
| Hedged Nasdaq 100 | Invesco EQQQ GBP Hedged, EQGB | yes | 0.35% | accumulating | yes | 2018 |
| Global tracker | Vanguard FTSE All-World, VWRP (VWRL before) | yes | 0.14% | accumulating (VWRL distributes) | yes | 2020 (VWRL 2013) |

- **IDTG, named in the owner's spec, is the pound-hedged class of the Treasury fund.** The plain pound line is IBTL, and that is what was tested.
- **Two of the four sleeves have no accumulating class in pounds in London**: EQQQ and the Treasury fund (their accumulating classes trade in dollars or euros, or are hedged). A hands-off core in those two receives cash distributions that must be reinvested by hand, about 0.4% and 4.5% a year of the sleeve.
- Reporting-fund status is from HMRC's list dated 4 Dec 2026. Fees are from issuer factsheets of 30 Nov 2026, except VUAG (secondary source). How a UK company is taxed on the gold security was not found in the issuer's documents. Tax is not modelled.
- Proxy fees used before each fund's own history: SPY 0.0945%, QQQ 0.20%, TLT 0.15%, GLD 0.40%, VT 0.06%.

## How good the proxies are (overlap, to Nov 2026)

| Sleeve | Years | Fund | Proxy in pounds, fee-adjusted | Gap a year | Monthly gap, standard deviation |
|---|---|---|---|---|---|
| S&P 500 (CSP1 against SPY) | 15.9 | 14.57% | 14.88% | −0.31 | 1.17 pts |
| Nasdaq 100 (EQQQ against QQQ) | 16.9 | 19.07% | 19.45% | −0.38 | 1.15 pts |
| Long Treasuries (IBTL against TLT) | 10.9 | 0.43% | 0.45% | −0.03 | 0.87 pts |
| Gold (SGLN against GLD) | 14.9 | 6.81% | 6.85% | −0.04 | 1.05 pts |

The equity funds run about a third of a point a year behind the US funds, which is the tax withheld on US
dividends inside an Irish fund. The proxy years (2006 to 2009–2015) are therefore flattered by about that
much on the two equity sleeves, for the mix and the S&P benchmark alike. VUAG against CSP1: 0.01 points a year apart.
IBKR month-end closes for the four lines, Dec 2025 to Nov 2026, against Yahoo: largest monthly return gap
0.24 (CSP1), 0.25 (EQQQ), 0.58 (IBTL) and 0.31 (SGLN) points.

## Corrections to the registered method (made before any gate number was computed)

The tracking check, which was registered, showed two faults in the data and both were fixed before the mixes were run.

1. **Distributions.** Yahoo's adjusted close leaves out the distributions of EQQQ and IBTL (the Treasury fund read −2.98 points a year against its proxy). Their total return is rebuilt from the plain close plus the distributions Yahoo lists. EQQQ's distributions before 2014 are not listed, which understates that sleeve by roughly 0.3 to 0.5 points a year for 2010–2013.
2. **Bad prints.** The registered rule replaced any day whose return differed from the proxy's by more than 10 points. That mishandled real timing gaps (London shuts before New York: 9 April 2025 was counted twice) and missed runs of days priced in dollars. Replaced by: a close more than 10% away from the 251-session median of fund ÷ proxy is dropped and the last good close carried. Dropped: 40 (CSP1), 46 (EQQQ), 5 (IBTL), 26 (SGLN) in each line's whole history, most of them before the year its own prices are used.

Also fixed where the spec was open: the global tracker's fee adjustment uses today's 0.14% throughout.

## Limits

- The same 21 years and the same crises as TREND_ALLOCATION_V1. This confirms the currency and the funds; it is not new evidence for holding four assets.
- **Sterling did part of the work.** The S&P fund's worst fall is −34.9% in pounds against −55.2% in dollars, because the pound fell in 2008. The mix's −13.9% leans on the same cushion (it was −26.8% in dollars). A crisis in which the pound rises would be worse than anything in this sample.
- Gold's 2025–26 run is in the result, and G4 shows the fall protection depends on gold.
- Bonds rose for most of the sample. From 2016 the Treasury fund made 0.43% a year in pounds.
- 2006 to 2009–2015 uses US funds converted at Yahoo's daily pound rate, which is not checked against a second source.
- The pass is against the registered gates. A Sharpe margin of 0.03 in the second half is not a margin anyone should lean on.
- The paper hold is not built yet. It starts at the 31 Dec 2026 month-end.
