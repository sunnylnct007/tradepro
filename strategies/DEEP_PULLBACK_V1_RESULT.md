# DEEP_PULLBACK_V1 — result

**Verdict: FAIL, 3 of 5 gates.** A member 8% or more below its 50-day average did better over the next
20 sessions than that name usually does, but no better than the average S&P member bought on the same day.
The day matters; the fallen name does not. Gates: `strategies/DEEP_PULLBACK_V1.md` (423970ea), written first.

Run 19 Dec 2026. Point-in-time S&P 500 members, entries 2008-01-02 to 2026-11-03, 15,144 entries in
602 names over 227 months, 20 sessions held, 10 basis points a round trip. t-values use one observation per month.

## Gates

| Gate | Test | Result | Pass |
|---|---|---|---|
| D1 | at least 1,000 entries | 15144 entries | yes |
| D2 | excess over the same-day all-member average above 0, t at least 2.0 | 0.12 pts, t 1.01 | no |
| D3 | excess over the name's own average above 0, t at least 2.0 | 0.52 pts, t 3.14 | yes |
| D4 | D2's mean above 0 in both halves | 0.01 / 0.18 pts | yes |
| D5 | no calendar year above 40% of the summed D2 excess | largest year 2021: 44.4% | no |

## What the numbers say

- **Against the name's own average: +0.52 points, t 3.14.** Positive in both halves
  (+0.56, t 2.25; +0.49, t 2.19). So it is not true that any day is as good as another.
- **Against every member on the same day: +0.12 points, t 1.01.** The whole gain is the day,
  not the stock: deep falls bunch in market sell-offs, and after a sell-off the average member rises as much as the fallen one.
- Against SPY: +0.23 points (t 1.72); +0.57 before 2017, +0.01 since.
- One year (2021) carries 44.4% of the summed excess over all members.

## Reported, not graded

| Group | Entries | 20-session return | Up | vs all members, same day | vs own average | Down more than 20% |
|---|---|---|---|---|---|---|
| Fall of 8% or more (graded) | 15,144 | 1.52% | 57% | +0.12 (t 1.01) | +0.52 (t 3.14) | 3.9% |
| Fall of 4% to 8% | 29,364 | 1.31% | 56% | -0.04 (t 0.16) | +0.27 (t 1.89) | 2.6% |
| Fall of 15% or more | 497 | 4.01% | 57% | +2.6 (t 1.59) | +3.0 (t 1.82) | 6.8% |
| 8%+ and above its 200-day | 2,416 | 2.17% | 58% | +0.6 (t 1.27) | +0.9 (t 2.58) | 3.2% |
| 8%+ and below its 200-day | 12,728 | 1.39% | 57% | +0.02 (t -0.29) | +0.44 (t 2.5) | 4.1% |
| 8%+, SPY above its 200-day | 8,208 | 1.17% | 56% | +0.04 (t 0.11) | +0.2 (t 0.53) | 3.1% |
| 8%+, SPY below its 200-day | 6,936 | 1.92% | 59% | +0.21 (t 1.47) | +0.9 (t 2.79) | 4.9% |

- 5-session hold: -0.02 points against all members; 10 sessions: -0.01.
- Worst entry -80.99%; 3.9% of entries lost more than 20% in 20 sessions.
- Leads, none of them a result: a fall of 15% or more (+2.6 points, t 1.59, 497 entries);
  a deep fall in a name still above its 200-day (+0.6, t 1.27).

## Limits

- **Dead names are missing.** 32.7% of member-days had no price in 2008, 21.3% in 2016, 5.2% in 2024.
  The missing names are mostly those taken over or failed. A rule that buys falls is flattered by their absence, so the true result is no better than shown.
  No entry's bars ended inside its hold, for the same reason.
- Closes only; entry at the close of the signal day.
- The 8% line was chosen after seeing the 15-name table in the gates file. The members data had not been looked at for this measure.
