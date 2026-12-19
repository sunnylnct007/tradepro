# RECOVERY_AFTER_FALL_V1 — result

**Verdict: FAIL, 2 of 5 gates.** Large names mostly do come back after a 20% fall, but slowly, and buying the
fall did not beat holding the index by a margin that can be told from chance. A big run-up before the peak did
not slow the recovery: the names that had run up most regained their highs slightly more often, not less.
Gates: `strategies/RECOVERY_AFTER_FALL_V1.md` (0b032249), written first.

Run 19 Dec 2026. Point-in-time S&P 500 members, events 2008-01-02 to 2025-12-01, 4,117 events in 576 names,
of which 528 in the 50 largest by dollar volume on the day (112 names). Held 252 sessions, dividends included,
10 basis points a round trip. t-values use one observation per calendar quarter.

## Gates

| Gate | Test | Result | Pass |
|---|---|---|---|
| R1 | at least 300 events in large names | 528 events | yes |
| R2 | large names: mean 252-session excess over SPY above 0, t at least 2.0 | 2.36 pts, t 0.36 | no |
| R3 | R2's mean above 0 in both halves | 1.6 / 3.02 pts | yes |
| R4 | top run-up third regains its high within 252 sessions less often than the bottom third by 10 points or more | 8.2 pts more often (7.6 / 8.6) | no |
| R5 | no calendar year above 40% of R2's summed excess | largest year 2025: 41.0% | no |

## View 1: good names come back after a fall

| Large names after a 20% fall | Result |
|---|---|
| Regained the old high within 6 months | 27% |
| within 1 year | 46% |
| within 2 years | 65% |
| within 3 years | 76% |
| Median time to regain it | 325 sessions (about 15 months) |
| Up after 1 year | 65% |
| Mean 1-year return | +17.29% (median +12.94%) |
| Beat SPY over that year | 48% |
| Down a further 20% or more after 1 year | 19.7% |
| Worst | -97.3% |

- **They come back, three times in four within three years.** One in four had not regained the old high after three years.
- **Coming back is not the same as beating the index.** The mean excess over SPY is +2.36 points with t 0.36; fewer than half the events beat SPY. The index was also rising.
- **Large names were no different from the rest.** Other members: 44% back within a year, 75% within three, +15.78% mean, -0.53 points against SPY.
- One event in five was down a further 20% a year later. These figures leave out names that later vanished (see limits), so the true share is higher.

## View 2: a name that ran up abnormally takes longer to reverse

All member events, cut into thirds by the name's return over the year before its peak:

| Run-up before the peak | Median run-up | Events | Back within 6 months | within 1 year | within 3 years | Median sessions | 1-year return | vs SPY | Down 20%+ more |
|---|---|---|---|---|---|---|---|---|---|
| Lowest third | +9% | 1,337 | 19% | 41% | 74% | 334 | +18.55% | +0.82 | 14.9% |
| Middle third | +34% | 1,324 | 24% | 44% | 76% | 316 | +16.16% | -1.89 | 15.8% |
| Highest third | +67% | 1,329 | 33% | 49% | 78% | 282 | +16.61% | +0.13 | 17.3% |

- **The view is not supported, and the sign is the other way.** Names with the biggest run-up regained the old high sooner and more often, in both halves (+7.6 and +8.6 points at one year).
- The 1-year return is about the same in all three thirds. The one figure on the view's side: the highest third is a little more often down a further 20% (17.3% against 14.9%).
- Among large names the same order holds: 38% / 48% / 51% back within a year.
- The highest third's median run-up is +67%. A name up several hundred per cent in a year is a far rarer case than this test's thirds describe; there are too few to test on their own.

## Deeper falls

| Fall | Group | Events | Back within 1 year | within 3 years | Median sessions | 1-year return | vs SPY (t) |
|---|---|---|---|---|---|---|---|
| 30% | large | 303 | 31% | 66% | 487 | +23.52% | +5.61 (1.55) |
| 30% | rest | 2,078 | 30% | 66% | 483 | +22.87% | +2.47 (0.47) |
| 40% | large | 156 | 17% | 54% | 646 | +26.99% | +10.59 (0.66) |
| 40% | rest | 1,171 | 22% | 58% | 558.5 | +32.74% | +9.32 (-0.28) |

The deeper the fall, the larger the average rebound and the longer the wait for the old high. None reaches t 2.0. A lead only: large names 30% down, +5.61 points, t 1.55.

## TSLA, AAPL, GOOGL — their own 20% falls while members

A description of three names chosen today, not evidence.

| Name | Falls | Regained the high | Median sessions to regain | Beat SPY over the next year | Worst next year |
|---|---|---|---|---|---|
| AAPL | 9 | 9 of 9 | 222 | 6 of 9 | -47.9% (2008) |
| GOOGL | 9 | 9 of 9 | 129 | 6 of 9 | -48.2% (2008) |
| TSLA | 5 | 5 of 5 | 239 | 3 of 5 | -50.1% (Dec 2021) |

All 23 falls were regained. The longest waits: GOOGL 1,179 sessions from January 2008, TSLA 753 sessions from December 2021.
Each of the three had one fall that was down about half a year later.

## Limits

- **Dead names are missing**: 32.7% of 2008 member-days and 5.2% of 2024's have no price. Names that fell and never came back are the ones most likely to be missing, so every recovery share here is too high.
- "Large" is a size reading, not a quality reading. No point-in-time quality rank is held.
- Events overlap heavily in 2008, 2020 and 2022; the per-quarter t allows for that, the percentages do not.
- A fixed one-year hold was graded. No exit rule was tested.
