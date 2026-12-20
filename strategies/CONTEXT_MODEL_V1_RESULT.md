# CONTEXT_MODEL_V1 — result (stage 1)

**Verdict: FAIL. The logistic model passes 1 of 6 gates, LightGBM passes 0 of 6.** Reading index, sector and
stock technicals together does sort dip and pullback entries a little (the top fifth beats the bottom fifth),
but the top fifth is no better than the plain SPY regime rule, and well below the sector-washout near-miss.
Stage 2 (intraday) is not run, as the spec says.
Gates: `strategies/CONTEXT_MODEL_V1.md` (sections 1-8 of 19 Dec; section 11 of 20 Dec, commits d6c14d52 and 96a43309), written before any fit.

Run 20 Dec 2026. Point-in-time S&P 500 members, 48,258 events 2007-04-02 to 2026-11-17 in 591 names
(11,961 dips, 36,297 pullbacks), 53 features. Each event held 10 sessions, 10 basis points a round trip.
Excess = return less the same stock's mean 10-session return on other days above its 200-day.
Walk-forward: trained on everything before each year, scored on that year, 2014 to 2026: 34,982 scored events.
t-values are clustered by entry date.

## Gates

| Gate | Test | Logistic (M2) | Pass | LightGBM (M3) | Pass |
|---|---|---|---|---|---|
| C1 | top fifth mean excess at least +1.0 pts, t at least 2.0 | +0.66 pts, t 2.53 | no | +0.50 pts, t 1.39 | no |
| C2 | top minus bottom fifth at least +1.5 pts, t at least 2.0 | +1.34 pts, t 5.54 | no | +0.73 pts, t 2.65 | no |
| C3 | 2021 onward: top fifth above 0, t at least 1.5 | +0.43 pts, t 0.80 | no | +0.71 pts, t 0.55 | no |
| C4 | top fifth beats the regime rule by +0.5 pts (t 2.0) and matches the washout rule | +0.25 pts, t 0.87; washout rule 1.95 | no | +0.09 pts, t 0.31; washout rule 1.95 | no |
| C5 | positive in 70% of years, no year above 30% of the total | 76.9% positive; 2020 is 33.2% | no | 69.2% positive; 2021 is 48.3% | no |
| C6 | median 3 top-fifth events a week | 3 | yes | 2 | no |

## What the models were up against

| Rule on the same events, 2014-2026 | Events | Mean excess | t | Won |
|---|---|---|---|---|
| Every event | 34,982 | −0.10 pts | −2.34 | 53.7% |
| M0: SPY trending, volatility medium or high | 11,641 | +0.41 pts | 2.02 | 58.8% |
| M1: M0 and the sector fund below its 50-day | 6,492 | +0.69 pts | 1.05 | 61.3% |
| M1b: sector-washout near-miss (dips only) | 788 | +1.95 pts | 1.75 | 69.2% |
| Logistic top fifth | 6,998 | +0.66 pts | 2.53 | 59.6% |
| LightGBM top fifth | 6,998 | +0.50 pts | 1.39 | 59.0% |

- **The simple regime rule does about as well as either model.** The logistic top fifth is 0.25 points above M0 (t 0.87); LightGBM is 0.09 above (t 0.31).
- **The washout rule is three times better than either model on the events it picks**, though it picks only 788 in 13 years and its own t is 1.75.
- **Excess by fifth of score.** Logistic: −0.69, −0.36, −0.14, +0.01, +0.66. LightGBM: −0.23, −0.34, −0.28, −0.17, +0.50. The logistic ordering is clean; LightGBM separates only the top fifth.
- **The simpler model was the better one.** LightGBM's freedom to combine features did not help: it found more noise.

## By family (top fifth)

| Family | Logistic | LightGBM |
|---|---|---|
| Dip (close under the 20-day band, above the 200-day) | +1.16 pts, t 1.97, 2,137 events | +0.91 pts, t 1.74, 2,037 events |
| Pullback (within 2% of the 50-day) | +0.44 pts, t 2.26, 4,861 events | +0.33 pts, t 1.63, 4,961 events |

## By year (top fifth mean excess, points)

| Year | 2014 | 2015 | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Logistic | 0.56 | 0.80 | 0.42 | 0.89 | −1.30 | 1.70 | 3.42 | 1.17 | −1.10 | 0.61 | 0.57 | 1.55 | −1.20 |
| LightGBM | 0.43 | 0.31 | 1.29 | 0.61 | −1.90 | 0.87 | 0.82 | 2.21 | −0.69 | −0.58 | 0.99 | 1.12 | −0.24 |

- Both lose in 2018 and 2022, the two falling years, and in 2026 so far.
- **February-March 2020:** LightGBM put 40 events in its top fifth and they lost 14.9 points on average. The logistic model put 2 there (−17.8). Worst month for both: March 2020 (−15.5 and −23.6).

## Reported, not graded

**Which context matters (LightGBM, drop in ranking quality when a feature is shuffled; years in the top ten out of 13):**
share of members above their 50-day (11 years), VIX (9), QQQ against its 50-day (8) and 200-day (7), QQQ RSI (7), SPY against its 20-day (6), SPY trend state (6).
Every one of these is a market-wide reading. The first stock-level or sector-level feature (count of sector members dipping) carries about a tenth of the weight of breadth.
The model is mostly a market-state filter, which is what M0 already is.

**Realised excess by bucket (all scored events):**

| Variable | Bucket | Events | Mean excess |
|---|---|---|---|
| SPY regime | trend / high volatility | 5,060 | +0.57 |
| | trend / medium | 6,581 | +0.29 |
| | trend / low | 8,461 | −0.25 |
| | range / any | 12,097 | −0.41 to −0.61 |
| Sector members dipping that day | none | 14,726 | −0.23 |
| | up to 5% | 9,232 | −0.25 |
| | 5 to 15% | 6,973 | +0.01 |
| | over 15% | 3,804 | +0.56 |
| Dip with its sector (fund 5-day −2% or worse) | with sector | 10,484 | +0.27 |
| | alone | 23,705 | −0.27 |
| Stock-to-sector correlation | under 0.3 | 2,444 | −0.37 |
| | over 0.8 | 6,185 | +0.04 |

The two earlier leads hold up here as descriptions: sector-wide dips beat lone dips by about half a point, and trending, volatile markets beat ranging ones by about a point.

**Calibration.** Neither model's probabilities mean what they say. The lowest tenth was given a 33% chance and won 50-52% of the time; the highest tenth was given 68% and won 55%.

**Account simulation (top fifth, 5 slots, −8% close stop, 20-session cap).** Logistic: 12.3% a year, worst drawdown −18.6%, 51 trades a year. LightGBM: 5.0% a year, worst drawdown −22.0%. The top fifth is known only at the end of each year, so this could not have been traded as shown.

**Survivorship.** On today's harvest list treated as always in the universe (11,742 scored events), LightGBM's top fifth made +0.43 points and its bottom fifth −0.03.

**The owner's entries since 1 July 2026.** 66 stock and fund entries; 59 could be scored (7 were outside the cache or after its last bar). LightGBM scores are placed among that year's dip and pullback events:

| | Entries | Mean score | Mean percentile | In the top fifth |
|---|---|---|---|---|
| Winners (above entry after 10 sessions) | 17 | 0.478 | 33rd | 5.9% |
| Losers | 41 | 0.464 | 28th | 0% |
| Under 10 sessions | 1 | 0.584 | 80th | n/a |

The model scored the owner's entries low as a group and told winners from losers by five percentile points, which is nothing on 58 trades. Most of these entries were not dip or pullback events, so the model was scoring outside what it was trained on.

## Limits

- **Members without a price.** 28% of member-days had no price in 2014, 2% in 2026. The missing names are mostly ones that later failed or were taken over, which flatters every row above.
- **No high or low for members.** ATR is built from open and close, so it understates range.
- **Earnings dates known for 8.5% of events.** That feature could not contribute. No news feature at all.
- **Clustered t.** It averages by day first, so a row's t can disagree in sign with its pooled mean (for example range / high volatility).
- **Feature choice had seen 2019-2026** through the two earlier studies, as the spec states.

## What this settles

Per section 10 of the spec: combining index, sector and stock technicals does not rank trades better than the regime rule alone. The useful part of the context is the market state (breadth, VIX, trend) and sector-wide selling, both already known as single rules. No `context_score` column is built. CONTEXT_MODEL_V2 (adding the Kronos forecast) is open only if KRONOS_ZEROSHOT_V1 passes.
