# Panic score history test: result (30 Dec 2026)

Gates: `GATED_DIP_PAPER_V1.md` §5a and its implementation notes (commit 6e8836d4, before any score was
computed). Harness: `backtests/studies/panic_score_v1.py`. Full numbers:
`backtests/panic_score_v1_result.json`. One run, no variations.

**Verdict: FAIL (3 of 5 marks). The score is dropped (owner, 30 Dec). Nothing is built on it.**

## What was tested

The 7,552 dip trades of the 19 Dec study (S&P 500 members on the day, 2016 to 2 Dec 2026, gate on and off
together), each given a score from 0 to 5 on its signal day: SPY volatility high, sector fund below its 50-day
average, 3 or more sector members dipping, sector fund RSI(2) below 10, sector fund volume 1.5 times its
20-day average. 7,451 trades have a score. 101 do not: 53 have no sector fund and 48 are Communication
Services names before its fund had 50 sessions.

Each trade is compared with the same stock held for the same number of sessions on other days when it was
above its 200-day average. "Excess" is the trade's return minus that.

## Marks

| # | Test | Pass mark | Result | |
|---|---|---|---|---|
| P1 | Mean excess, score 4 or 5 | ≥ +1.0 pts, t ≥ 2.5 | +1.16 pts, t 1.83 (1,964 trades, 226 dates) | **FAIL** |
| P2 | Score 4 or 5 minus score 0 to 2 | ≥ +1.0 pts, t ≥ 2.5 | +1.23 pts, t 2.81 | pass |
| P3 | Halves | above zero in both | +0.63 (2016–2020), +1.80 (2021 on) | pass |
| P4 | Concentration | no year over 40% | largest year 35.6% (2021) | pass |
| P5 | Do oversold and volume add anything? | with a new point beats with none | +0.65 against +0.80: −0.16 pts | **FAIL** |

## Why it failed

**P1.** High-score trades did better than low-score ones: +1.16 pts against −0.06. But the gain is not
reliable enough from one signal date to the next. The 1,964 trades come from 226 dates, and 1,356 of them sit
on 50 crowded dates. Trades on one date rise and fall together, so the test counts dates, and across dates
the average is +0.65 pts with 63% of dates positive. Example: 5 Feb 2018 gave 83 high-score trades averaging
+2.80 pts (one of them bought at that close and sold 8 sessions later at its 20-day mean for +5.5%).
25 Feb 2020 gave 43 averaging −8.92 pts. A handful of dates like the second undo many like the first.

**P5.** Among trades that already had the three older points (index, sector, breadth), the 869 that also had
oversold or high volume made +0.65 pts. The 106 that had neither made +0.80. The two new readings added
nothing, which is the result §5a names: "volume and oversold add nothing and the gate stands alone".

## Reported, not graded

| Score | Trades | Signal dates | Mean return | Excess | t | Won |
|---|---|---|---|---|---|---|
| 0 | 1,211 | 774 | +0.02% | −0.30 | −0.51 | 61.7% |
| 1 | 1,401 | 728 | +0.20% | −0.15 | −0.69 | 62.7% |
| 2 | 1,539 | 583 | +0.51% | +0.20 | 0.60 | 66.1% |
| 3 | 1,336 | 384 | +0.86% | +0.51 | 1.09 | 68.3% |
| 4 | 1,413 | 209 | +1.86% | +1.53 | 1.99 | 75.9% |
| 5 | 551 | 46 | +0.53% | +0.22 | 0.27 | 68.1% |

- Results rise from score 0 to 4 and fall at 5. Score 5 is 551 trades on 46 dates.
- Score 4 or 5 by year, trades (dates): 2016 236 (20), 2017 77 (10), 2018 401 (36), 2019 147 (19),
  2020 218 (19), 2021 295 (24), 2022 127 (28), 2023 54 (10), 2024 156 (13), 2025 137 (25), 2026 116 (22).
  Share of the total excess: 2020 −22.8%, 2022 −4.8%, 2023 −2.3%; every other year positive.
- Overlap with sector washout (its conditions without the cool-down): 28.9% of score 4 or 5 trades, 12.7% of
  score 3, 0.5% of score 0 to 2.
- How often each point is earned: index 24.6%, sector 55.7%, breadth 57.6%, oversold 48.0%, volume 40.8%.
- Data note. The fund readings use one Yahoo download. With the bar store's fund series instead, 322 of 7,451
  scores change and 102 trades move into or out of the 4-or-5 group; 72 of the changes are in 2026. The bar
  store's fund volume mixes Yahoo and IBKR rows, which report different volumes. Any future rule that reads
  volume needs one source.

## What follows

- The score is not recorded on new trades. Step 3 of §10 is reduced to the 5-session exit.
- The gate in §3 stands as it is.
- `tradepro_strategies/panic_score.py` is kept as the study's definition. No job or feed imports it.
