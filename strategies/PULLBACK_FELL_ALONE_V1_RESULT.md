# PULLBACK_FELL_ALONE_V1 — result (25 Dec 2026)

Pass mark: `PULLBACK_FELL_ALONE_GATES_V1.md` (registered 8169f843, before
the harness was written). Harness:
`backtests/studies/pullback_fell_alone_v1.py`. Full numbers:
`backtests/pullback_fell_alone_v1_result.json`.

S&P 500 members as the list stood on the signal day, 2008 to Nov 2026,
660 names with bars. Signal: close above the 200-day
average, 50-day average rising over 10 sessions, a 5-session fall of at
least one normal move and at least 5 points worse than SPY, three down
closes in a row. Bought at the next close, sold at the first close above
the 5-day average or the fifth close. 0.10% cost a round trip.

## Verdict: FAIL

The rule makes money, but no more than buying the average member on the
same day for the same number of sessions.

| Gate | Test | Result | |
|---|---|---|---|
| P1 | at least 300 trades | 5734 trades | pass |
| P2 | mean return after cost above 0, t at least 2.0 | 0.31%, t 4.88 | pass |
| P3 | excess over the same-day all-member average above 0, t at least 2.0 | 0.08 pts, t 1.47 | **fail** |
| P4 | P3's mean above 0 in both halves | 0.17 / 0.05 pts | pass |
| P5 | no calendar year above 40% of the summed P3 excess | largest year 2026: 46.9% | **fail** |

5,734 trades on 572 names in 222 months. Won
63.9%. Average hold 2.79 sessions;
4,805 ended on a close above the
5-day average and 929 at the fifth close. Worst
trade -22.04%; 1.3% of trades lost
more than 10%. The excess is the trade after cost less the member average
with no cost taken off.

## Variants (reported, not graded)

Return is % a trade after cost. Excess is points over the same-day
all-member average. Halves are the excess before and from 1 Jan 2017.

| Version | Trades | Won | Return | t | Excess | t | Halves | Worst |
|---|---|---|---|---|---|---|---|---|
| The rule (fell alone) | 5,734 | 63.9% | +0.31 | 4.88 | +0.08 | 1.47 | +0.17 / +0.05 | -22.04 |
| Fell with the market (less than 5 points worse than SPY) | 15,980 | 65.9% | +0.25 | 1.16 | -0.09 | -2.22 | -0.05 / -0.11 | -41.64 |
| The 5-point condition dropped | 20,137 | 65.6% | +0.27 | 1.7 | -0.04 | -1.33 | -0.02 / -0.05 | -41.64 |
| Without three down closes | 11,416 | 62.5% | +0.20 | 2.47 | +0.02 | 1.05 | +0.08 / -0.00 | -40.1 |
| Volatility measured before the 5-session window | 5,669 | 64.3% | +0.34 | 5.42 | +0.09 | 1.91 | +0.18 / +0.06 | -32.78 |
| SPY above its 200-day | 5,259 | 63.4% | +0.25 | 1.13 | +0.07 | 0.8 | +0.07 / +0.06 | -22.04 |
| SPY at or below its 200-day | 475 | 69.7% | +1.02 | 4.58 | +0.25 | 1.25 | +0.92 / -0.21 | -18.84 |

- **"Fell alone" adds about 0.17 points** over "fell with the market"
  (+0.08 against −0.09). Neither figure is a tradable edge after the
  comparison, and the +0.08 has a t of 1.47.
- Most of the +0.31% is the general bounce after a weak week: the average
  member bought on the same days made about +0.23% over the same sessions
  at no cost.
- The rule did best with SPY below its 200-day (+1.02% a trade), but only
  475 trades and the excess there is negative in the second half.
- No trade had a one-day move over 35% and no name's bars ended inside a
  hold. 1 signal had no bar the next
  session; 6 were open at the last
  bar and are left out.

## Each year

| Year | Trades | Won | Return | Excess |
|---|---|---|---|---|
| 2008 | 75 | 68.0% | +0.64 | +0.61 |
| 2009 | 286 | 64.0% | +0.55 | +0.31 |
| 2010 | 236 | 64.0% | +0.86 | +0.45 |
| 2011 | 195 | 65.1% | +0.52 | +0.24 |
| 2012 | 192 | 66.1% | +0.40 | +0.10 |
| 2013 | 233 | 62.7% | +0.20 | -0.12 |
| 2014 | 150 | 58.0% | +0.02 | +0.07 |
| 2015 | 112 | 67.9% | +0.55 | -0.13 |
| 2016 | 169 | 63.9% | +0.27 | +0.08 |
| 2017 | 259 | 65.6% | +0.18 | -0.01 |
| 2018 | 253 | 56.9% | -0.75 | -0.17 |
| 2019 | 258 | 68.2% | +0.27 | -0.03 |
| 2020 | 309 | 67.3% | +0.68 | +0.27 |
| 2021 | 667 | 64.9% | +0.49 | +0.15 |
| 2022 | 234 | 59.0% | -0.01 | -0.28 |
| 2023 | 339 | 58.7% | -0.06 | -0.19 |
| 2024 | 532 | 64.7% | +0.13 | -0.15 |
| 2025 | 481 | 64.2% | +0.32 | +0.09 |
| 2026 | 754 | 64.7% | +0.52 | +0.29 |

The excess is negative in 8 of 19 years. 2026 alone carries 46.9% of the
summed excess (gate P5).

## Against quality_shock_context_v1

That study (18 Dec) found a one-day 3% dip above the 200-day did **worse**
when the fall was specific to the stock: −0.42 points against sector-wide
dips at 10 sessions (t −1.57), and −1.28 on members on the day (t −2.43).
This study finds "fell alone" slightly **better**. The two do not agree in
sign. What the tables show:

| Signals, graded the 18 Dec way (signal close, 10 sessions, against the name's own ordinary sessions) | Signals | Return | Excess | t |
|---|---|---|---|---|
| This rule's signals (fell alone) | 8,754 | +0.64 | +0.19 | 1.47 |
| Fell with the market (added after the result was seen) | 24,057 | +0.37 | -0.04 | 1.06 |

| This rule's trades, by the signal day alone | Trades | Return | Excess over members | t |
|---|---|---|---|---|
| Fall 2 points or more worse than SPY on the signal day | 2,599 | +0.48 | +0.25 | 2.6 |
| Other | 3,135 | +0.17 | -0.05 | -0.27 |

- **The grading does not explain it.** Graded the 18 Dec way, this rule's
  signals are still ahead of the fell-with-the-market ones (+0.19 against
  −0.04). So the hold length and the comparison are not the cause.
- **The events are different.** The 18 Dec event was a single 3% day judged
  against the stock's sector fund on that day, with no earnings within a
  session, SPY above its 200-day and the sector above its 50-day. This rule
  is a slide over five sessions with three down closes in a row and a
  rising 50-day average, judged against SPY over the five sessions. A
  single 3% day on which the sector did not move is usually company news;
  a five-session slide need not be.
- **Not tested here:** which of those differences (one day against five,
  sector fund against SPY, the earnings and sector conditions) carries the
  change of sign. Each would be a new test.
- **Both studies give the same practical answer:** neither finds that a
  stock which fell on its own is a reliably better buy. The 2-point split
  above (+0.25, t 2.6, both halves positive) is a cut seen after the run on
  the same trades: a lead at most.

## Limits

- **Missing dead names.** The cache has no price for 32.7% of member-days in
  2008, 19.2% in 2017 and 2.4% in 2026. Names that were removed and failed
  are the ones most often missing, which flatters a buy-the-fall rule. The
  rule failed even with that help.
- Daily closes; buying at the next close assumes a fill at that close.
- No live rule, paper lane or trade-list check was changed.
