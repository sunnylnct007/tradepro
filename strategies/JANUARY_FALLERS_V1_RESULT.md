# JANUARY_FALLERS_V1 — result: FAIL (0 of 3)

26 Dec 2026. Pass mark and method: [JANUARY_FALLERS_V1.md](JANUARY_FALLERS_V1.md), committed (9641d108) before
the run. Reproduce: `python3 backtests/studies/january_fallers_v1.py`. Numbers: `backtests/january_fallers_v1_result.json`.

## What was tested

On the last session of each December, 2007 to 2025, take every S&P 500 member of that day whose close was 20% or
more below its highest close of the past year. Buy them all in equal amounts at that close, sell at the last
close of January, and take off 0.1%. Compare with buying every member the same way, and with SPY.

## Answer

Over 19 Januaries the fallers made +1.19% and all members +0.57%: a difference of +0.62 points, against the
+1.5 needed. The difference is not distinguishable from chance (t 0.89 against 2), and it is negative in the
second half.

| Gate | Needed | Got | |
|---|---|---|---|
| J1 | +1.5 points or more over all members | +0.62 points | fail |
| J2 | t of at least 2.0 | 0.89 | fail |
| J3 | above zero in both halves | +1.77 (2008 to 2016) / −0.42 (2017 to 2026) | fail |

## Why it fails

The fallers do bounce harder than the rest in some Januaries, and fall harder in others. They beat all members
in 11 of 19 years. The whole average comes from the early years: +1.77 points a year in 2008 to 2016, and −0.42
in 2017 to 2026. Take out the one best year (2012, +5.53) and the 19-year average drops to +0.34.

The early years are also the ones the data flatters. In December 2007 the cache has no price for 41% of the
members, and those are mostly companies that later failed or were taken over. A beaten-down company that went
on to fail is exactly what this rule would have bought, and it is missing. By December 2025 only 5% are missing,
and in those cleaner years the rule loses.

**One example, January 2026.** On 31 December 2025, 128 members were 20% or more below their high. Bought
equally and sold on 30 January 2026 they made +0.77% after cost. All members made +3.50% and SPY +1.47%. The
best five were MRNA +49.4%, TXN +25.1%, GNRC +23.2%, TPL +21.3% and CF +20.5%; the worst five were NOW −23.6%,
TTD −20.1%, CRM −19.9%, GDDY −19.0% and TYL −18.6%. The fallers were a mix of rebounds and names that kept
falling, and the two cancelled out below the market.

## Each January

| January | Fallers | Fallers % | All members % | SPY % | Over members, pts | Members with no price |
|---|---|---|---|---|---|---|
| 2008 | 108 | −0.63 | −4.76 | −6.05 | +4.14 | 41.2% |
| 2009 | 261 | −8.52 | −8.22 | −8.21 | −0.30 | 40.4% |
| 2010 | 29 | +0.38 | −3.43 | −3.63 | +3.81 | 37.7% |
| 2011 | 24 | +5.64 | +2.57 | +2.33 | +3.07 | 36.2% |
| 2012 | 122 | +11.55 | +6.02 | +4.64 | +5.53 | 34.0% |
| 2013 | 43 | +8.79 | +6.75 | +5.12 | +2.04 | 32.2% |
| 2014 | 14 | −1.54 | −2.82 | −3.52 | +1.28 | 31.2% |
| 2015 | 37 | −5.22 | −2.79 | −2.96 | −2.44 | 30.1% |
| 2016 | 109 | −6.58 | −5.38 | −4.98 | −1.20 | 27.5% |
| 2017 | 44 | +3.60 | +2.29 | +1.79 | +1.31 | 24.3% |
| 2018 | 33 | +1.64 | +4.49 | +5.64 | −2.85 | 21.6% |
| 2019 | 218 | +12.13 | +9.55 | +8.01 | +2.58 | 19.4% |
| 2020 | 30 | −6.42 | −1.58 | −0.04 | −4.84 | 16.0% |
| 2021 | 85 | +0.25 | −1.12 | −1.02 | +1.37 | 13.9% |
| 2022 | 57 | −4.18 | −4.65 | −5.27 | +0.47 | 12.1% |
| 2023 | 233 | +12.13 | +7.47 | +6.29 | +4.66 | 8.5% |
| 2024 | 71 | −4.49 | −0.71 | +1.59 | −3.78 | 7.6% |
| 2025 | 125 | +3.27 | +3.68 | +2.69 | −0.42 | 6.0% |
| 2026 | 128 | +0.77 | +3.50 | +1.47 | −2.73 | 4.6% |

Against SPY the fallers' January average is +0.98 points (t 1.12); +2.35 in the first half, −0.24 in the second.

## The same rule in every month

Fallers picked at the last close of the month before, sold at the last close of the month named.

| Month held | Years | Fallers % | All members % | Over members, pts | t | Years ahead |
|---|---|---|---|---|---|---|
| January | 19 | +1.19 | +0.57 | +0.62 | 0.89 | 58% |
| February | 19 | +0.43 | +0.72 | −0.29 | −0.41 | 37% |
| March | 19 | +0.49 | +1.04 | −0.55 | −0.95 | 42% |
| April | 19 | +2.77 | +2.59 | +0.18 | 0.30 | 47% |
| May | 19 | −0.53 | +0.61 | −1.13 | −1.49 | 47% |
| June | 19 | +0.02 | +0.01 | +0.02 | 0.02 | 53% |
| July | 19 | +3.50 | +2.86 | +0.64 | 0.97 | 58% |
| August | 19 | +0.13 | +0.29 | −0.16 | −0.23 | 53% |
| September | 19 | −1.52 | −1.01 | −0.51 | −0.89 | 42% |
| October | 19 | +0.13 | +0.73 | −0.60 | −1.19 | 37% |
| November | 19 | +2.71 | +2.90 | −0.19 | −0.29 | 47% |
| December | 18 | +2.16 | +1.23 | +0.93 | 1.60 | 72% |

January ranks third of twelve, behind December and July, and no month reaches t 2. Across the other eleven
months together the fallers trail all members by 0.16 points a month (208 months, t −0.81). So January is not
special: it sits where one of twelve months would sit by chance.

## What this does not say

- It does not test a longer hold, a deeper fall, or a quality screen on the fallers. None was registered.
- The missing dead names make every figure here kinder to the rule than the truth, most of all before 2017.
  Free data cannot close that gap; the rule already fails without closing it.
