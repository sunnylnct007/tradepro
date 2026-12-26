# QUALITY_SHOCK_RECOVERY_V1 — result: all three arms FAIL

26 Dec 2026. Gates: [QUALITY_SHOCK_RECOVERY_GATES_V1.md](QUALITY_SHOCK_RECOVERY_GATES_V1.md) (8 Dec) and
[QUALITY_SHOCK_RECOVERY_V1_AMENDMENT_2.md](QUALITY_SHOCK_RECOVERY_V1_AMENDMENT_2.md) (26 Dec, commit 35bd80da),
both committed before the run. This is the first run of the study: the 8 Dec harness had never been written.
Reproduce: `python3 backtests/studies/quality_shock_recovery_v1.py`. Every figure, every cell and the event
list: `backtests/quality_shock_recovery_v1_result.json`.

Data: point-in-time S&P 500 members and the `rotation_pit_v1` price cache (the lists and bars of #740), prices
to 3 December 2026. Verdicts are read on events from 1 January 2018.

## The strong-faller arm (the owner's extra arm) — FAIL, 2 of 5

**What was tested.** A member closes 20% or more below its highest close of the past year, and over the five
years to that day it has returned more than SPY. Buy at that close, hold 250 sessions, 0.1% a side. One event a
name per 120 sessions.

**What it was compared with.** The same company bought on its ordinary days in the same years (the "random
dates" control), and SPY over the same 250 sessions.

| Gate | Needed | Got | |
|---|---|---|---|
| S0 | 300 events | 1,296 events, 402 names | pass |
| S1 | +3.0 points over the same names on random dates | +3.11 points (events +19.58%) | pass |
| S2 | t of the monthly means at least 2.5 | −0.87 | fail |
| S3 | positive in both halves (split 17 Dec 2021) | +10.89 / −2.88 | fail |
| S4 | worst tenth no worse than the control's | −25.11% vs −23.35% | fail |

**In plain words.** These trades made money: +19.6% on average over a year, and 70% of them ended up. But the
market made slightly more. SPY over the same 250 sessions beat them by 1.75 points on average. Against the same
companies on ordinary days the average gain is +3.1 points, and that is one period, not a pattern: the falls of
2020 (243 events, +27.8 points) and 2025 (+10.5) carry it. In 2021, 2022 and 2024 buying the fall did 9 to 14
points worse than buying the same companies on any other day. Weigh each month equally and the average is below
zero, which is why t is negative. Since the end of 2021 the edge is −2.9 points.

| Year of the fall | Events | Return % | Over random dates, pts | Over SPY, pts |
|---|---|---|---|---|
| 2017 | 35 | +4.06 | −7.60 | −9.85 |
| 2018 | 185 | +15.71 | −0.75 | −0.34 |
| 2019 | 61 | +16.35 | −1.71 | +6.00 |
| 2020 | 243 | +43.50 | +27.80 | −5.61 |
| 2021 | 79 | −3.79 | −13.79 | −4.32 |
| 2022 | 319 | +6.37 | −8.99 | −1.29 |
| 2023 | 142 | +20.55 | +6.92 | −10.10 |
| 2024 | 83 | +5.29 | −12.48 | −11.23 |
| 2025 | 184 | +31.58 | +10.53 | +10.39 |

(The year rows use the all-years control; 2017 is outside the verdict window.)

**Two example trades.** AAPL closed 23.7% below its high on 20 November 2018, and was ahead of SPY over five
years. Bought that day and held 250 sessions it made +52.5%, 32 points more than SPY. GNRC closed 20.2% below
its high on 1 December 2021, also ahead of SPY over five years. Held 250 sessions it lost 75.3%. Both passed
the same test on the day; a five-year lead over the index did not tell them apart.

**The bad cases.** 29% of events were below their entry after 250 sessions. On average a position fell a
further 18.5% from the entry at its lowest close while held. 49% regained the old high within 250 sessions.

### 2017 onwards, shown separately

| | Events | Return % | Median % | Ended up | Over random dates, pts | Over SPY, pts |
|---|---|---|---|---|---|---|
| From 2018 (verdict) | 1,296 | +19.58 | +16.36 | 70% | +3.11 | −1.75 |
| From 2017 | 1,331 | +19.17 | +16.03 | 70% | +2.62 | −1.96 |
| All years, from 2011 (biased) | 1,878 | +18.35 | +15.94 | 70% | +2.42 | −1.94 |

From 2017 the average over random dates is below the +3.0 mark. Members with no price: 19% in 2017, 13% in
2020, 5% in 2024, 2% in 2026. The missing names are mostly failures, so even these figures are kind.

### The three exits (comparison only, not graded)

Same entries, daily closes. "Over SPY" compares with SPY held for the full 250 sessions; money from an early
sale earns nothing until then.

**From 2017, all names (1,331 events; 52% reached +30%)**

| Exit | Mean % | Median % | Ended up | Worst % | Over SPY, pts | Sessions held |
|---|---|---|---|---|---|---|
| Hold 250 sessions | +19.17 | +16.03 | 70% | −86.17 | −1.96 | 250 |
| Sell all at +30% | +13.42 | +29.89 | 74% | −86.17 | −7.71 | 178 |
| Sell half at +30% | +16.30 | +20.48 | 73% | −86.17 | −4.84 | 214 |

**From 2017, without the best five stocks (NVDA, AMD, LRCX, FTNT, KLAC; 1,279 events; 51% reached +30%)**

| Exit | Mean % | Median % | Ended up | Worst % | Over SPY, pts | Sessions held |
|---|---|---|---|---|---|---|
| Hold 250 sessions | +17.27 | +15.28 | 70% | −86.17 | −4.03 | 250 |
| Sell all at +30% | +13.06 | +29.85 | 73% | −86.17 | −8.24 | 180 |
| Sell half at +30% | +15.17 | +19.66 | 73% | −86.17 | −6.14 | 215 |

**From 2018 (verdict window), all names (1,296 events; 53% reached +30%)**

| Exit | Mean % | Median % | Ended up | Worst % | Over SPY, pts | Sessions held |
|---|---|---|---|---|---|---|
| Hold 250 sessions | +19.58 | +16.36 | 70% | −86.17 | −1.75 | 250 |
| Sell all at +30% | +13.68 | +29.91 | 74% | −86.17 | −7.65 | 177 |
| Sell half at +30% | +16.63 | +20.70 | 73% | −86.17 | −4.70 | 214 |

Without the best five from 2018 (1,245 events): hold +17.70 (−3.80 over SPY), all at +30% +13.33 (−8.17), half
at +30% +15.52 (−5.98).

**Reading.** Selling at +30% makes more trades end as winners (74% against 70%) and lifts the typical trade
(the median goes from +16% to +30%). It lowers the average by about 6 points, because the gain of this arm
comes from the few trades that go far beyond +30%: NVDA bought on 28 December 2022 made +252% held and +36.5%
sold at the target. The target does nothing for the losers: a trade that never reaches +30% is held the full
250 sessions either way, so the worst case is the same −86%. Selling half sits between the two. The five best
stocks are worth about 2 points of the hold's average and under half a point of the sell-all average. None of
the three beats SPY.

### Other entries on the same events (verdict window, 250 sessions, no target)

| Entry | Events | Return % | Over random dates, pts | Over SPY, pts |
|---|---|---|---|---|
| Close of the day (primary) | 1,296 | +19.58 | +3.11 | −1.75 |
| Next open | 1,296 | +18.97 | +2.51 | −2.48 |
| Wait for a new 10-day closing high | 1,282 | +19.00 | +2.66 | −1.89 |
| Close 20 sessions later, if above the event close | 747 | +17.97 | +1.86 | −3.69 |

Waiting for the fall to stop did not help.

## The shock — FAIL, 3 of 5

One-day fall of 8% or three-day fall of 12% on twice the usual volume; buy the next open, hold 120 sessions.

| Gate | Needed | Got | |
|---|---|---|---|
| S0 | 300 events | 2,047 events, 493 names | pass |
| S1 | +3.0 points over random dates | +5.55 points (events +9.73%) | pass |
| S2 | t at least 2.5 | 2.05 | fail |
| S3 | positive in both halves | +7.93 / +4.04 | pass |
| S4 | worst tenth no worse than the control's | −24.94% vs −20.01% | fail |

The closest of the three. A shocked stock did beat its own ordinary days by 5.5 points over 120 sessions, in
both halves, but not reliably enough month by month, and the bad tenth is 5 points worse than usual. Against
SPY over the same dates it is −0.75 points. From 2017: 2,160 events, +5.18 points over random dates, −0.70 over
SPY. Most of the gain comes from shocks while SPY was below its 200-day (+13.1 points, 700 events) against
+1.6 above it (1,347 events). 74% regained the pre-shock close within 250 sessions, half of those within 44.

**Quality shocks (680 events): FAIL**, +4.89 points, t 0.73, worst tenth −24.57% vs −20.02%.
**Q1 fails:** quality shocks returned +9.98% against +9.42% for non-quality, a gap of +0.56 points (needed
+2.0); on excess over random dates quality is 1.05 points behind. The quality test was expected to be
untestable on free data; the point-in-time SEC filing cache made it testable, and it shows nothing.

## Arm D, the slow fall — FAIL, 3 of 5

First close 20% below the 252-session high, any member; wait for a new 10-day closing high, hold 250 sessions.

| Gate | Needed | Got | |
|---|---|---|---|
| S0 | 300 events | 3,745 events, 533 names | pass |
| S1 | +3.0 points over random dates | +6.60 points (events +17.68%) | pass |
| S2 | t at least 2.5 | 0.80 | fail |
| S3 | positive in both halves | +13.83 / +1.03 | pass |
| S4 | worst tenth no worse than the control's | −28.14% vs −24.91% | fail |

The same shape as the strong-faller arm: 2020 carries the average (640 events, +44.6 points). Over SPY −1.95
points. From 2017: 3,901 events, +6.31 over random dates, −1.98 over SPY. 35% of events were below their entry
after 250 sessions, the mean further fall to the lowest close was 19.2%, and 38% regained the old high within
250 sessions. **Quality events (1,162): FAIL, 2 of 5; Q1 fails** (quality 1.13 points behind non-quality).
The deeper band, 30% below the high (2,111 events): +14.52 points over random dates, t 1.58, worst tenth
−29.55% vs −25.49%: also a fail.

Adding "ahead of SPY over five years" to arm D did not improve it: the excess over random dates falls from
+6.6 to about +3 points.

## Predictions against results

- 8 Dec: "S1 fails on all shocks." Wrong: S1 passed (+5.55). The shock failed on S2 and S4.
- 26 Dec: "Arm X fails S1." Wrong by a hair (+3.11 against +3.0); it failed S2, S3 and S4.
- 26 Dec: "The +30% exits will show more winning events and a lower mean than the hold." Right.

## Corrections and limits

- **No daily lows in the cache.** Entry E3 and the stop use the close of the event day where the 8 Dec file
  says its low. No primary cell uses either, so no gate is affected.
- **Dead names.** No event in any arm had its prices stop while held, because the cache simply lacks most
  names that died. Every figure is flattered by that, most before 2018.
- **Earnings tags** exist only for 244 names from late 2020; 73% of shocks are tagged UNKNOWN. The NEWS and
  EARNINGS splits in the JSON are therefore a recent subset of today's names and are not read here.
- By sector, by drop size, every entry × hold × exit cell and the names that never regained their old level are
  in the result JSON.

## What follows (from the 8 Dec file)

"S1 or S2 fails → the idea is closed for shares. It is not re-run with different thresholds." S2 fails in all
three arms. No rule, feed or paper lane changes.
