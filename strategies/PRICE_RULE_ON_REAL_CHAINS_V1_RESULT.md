# PRICE_RULE_ON_REAL_CHAINS_V1 — result (25 Dec 2026)

Pass mark: `PRICE_RULE_ON_REAL_CHAINS_GATES_V1.md` (registered a5bd4c83,
before the harness was run). Harness:
`backtests/studies/price_rule_on_real_chains_v1.py`. Full numbers:
`backtests/price_rule_on_real_chains_v1_result.json`.

The real-chain stock put spreads of REAL_CHAIN_STOCK_SPREADS_V1, 10 May 2019
to 27 Nov 2026, 38 names, 29,470 trades with a bid/ask credit. Kept: the
1,213 trades (21 names) that passed the owner's price rule on the entry day
with verified no earnings to expiry.

## Verdict: FAIL at the bid/ask. It pays only if filled better than the quote

Result is profit as % of width a trade, after costs.

| Fill | Trades | Win rate | Average | t | First half | Second half | Worst month | Pass mark |
|---|---|---|---|---|---|---|---|---|
| At the bid/ask | 1,213 | 84.3% | +1.11 | 1.77 | +2.48 | +0.07 | Aug 2022: −34.67 (27 trades) | no: t under 2 |
| Halfway to the midpoint | 1,213 | 84.5% | +3.70 | 3.63 | +4.45 | +3.13 | Aug 2022: −33.58 | met |
| At the midpoint | 1,213 | 84.7% | +6.29 | 5.21 | +6.41 | +6.20 | Aug 2022: −32.49 | met |

The halves hold 523 and 690 trades. The verdict is the bid/ask line, as
registered. The source cannot show that a halfway or midpoint fill was
available, so those two lines are not a pass.

For scale, the same trades with no filter: −3.48 at the bid/ask (t −2.65),
−1.11 halfway, +1.26 at the midpoint. The rule lifts the result by about
4.6 points of width at every fill.

## Each year (trades, win rate, average)

| Year | Trades | Win rate | At the bid/ask | Halfway | At the midpoint |
|---|---|---|---|---|---|
| 2020 | 38 | 100.0% | +8.92 | +12.43 | +15.94 |
| 2021 | 50 | 98.0% | +8.81 | +11.81 | +14.81 |
| 2022 | 425 | 84.5% | +1.37 | +3.10 | +4.83 |
| 2023 | 40 | 77.5% | +2.50 | +4.80 | +7.10 |
| 2024 | 16 | 100.0% | +13.22 | +17.10 | +20.99 |
| 2025 | 194 | 87.6% | +3.83 | +6.28 | +8.74 |
| 2026 | 450 | 80.0% | −2.39 | +0.94 | +4.26 |

No trade was kept in 2019. Win rates are at the bid/ask; the other fills
differ by under a point. 2022 and 2026 hold 875 of the 1,213 trades: the
rule lets trades through mostly when prices have been falling and credits
are high.

## Trades 1–3 sessions after earnings, shown separately

| Group | Trades | Win rate | At the bid/ask (t) | Halfway (t) | At the midpoint (t) | Halves at the bid/ask |
|---|---|---|---|---|---|---|
| 1–3 sessions after a report | 92 | 89.1% | +2.69 (0.48) | +5.38 (1.16) | +8.07 (1.84) | +7.06 / −1.31 |
| All other kept trades | 1,121 | 83.9% | +0.98 (1.65) | +3.56 (3.31) | +6.14 (4.76) | +2.06 / +0.17 |

The after-earnings group is under 100 trades, too few to grade. Its worst
month is a single trade (Jan 2023, −69.58). By year at the bid/ask: 2020
+8.68 (5), 2021 +4.28 (5), 2022 +9.58 (32), 2023 −16.39 (3), 2024 +15.97
(1), 2025 +3.67 (12), 2026 −3.94 (34). The other kept trades' worst month
is Apr 2022, −37.63 on 6 trades.

## What each part of the rule removed

Of 29,470 trades, judged on the credit at the midpoint:

- 21,409 fail 1.5 times the average past loss (full record or a half).
- 12,729 fail $1 a share; 2,947 fail 10% of width.
- 4,745 pass all three price parts. Of those, 1,565 have an earnings
  report before expiry and 1,967 have report dates that cannot show either
  way. 1,213 are kept.

The kept trades took 17.03% of width at the midpoint and 11.84% at the
bid/ask, against 13.27% required and 10.50% lost at expiry. The bid/ask
credit is below what the rule required: the rule judges a price the quote
did not offer.

## Reported with no verdict

- **The rule judged on the bid/ask credit, graded at the bid/ask:** 350
  trades, 18 names, wins 90.0%, average +8.52, t 4.61, halves +10.17 and
  +7.02, positive in every year (2026: +4.50 on 134). Worst month Aug
  2022, −34.88 on 5 trades. This cut was named before the run and carries
  no verdict. It is the strongest figure in the file and goes on the
  29 Jan 2027 review list as a lead, not a result.
- **Price parts only, earnings allowed** (4,745 trades): −1.72 at the
  bid/ask, +4.95 at the midpoint. **No earnings only, no price rule**
  (13,418): −2.49 at the bid/ask. The price rule does the lifting; the
  earnings rule adds about 3 points on top of it.
- **Without the five best names** (MU, MRK, AMD, NVDA, GOOGL; 1,064 trades
  left): −0.19 at the bid/ask (t 0.06), +2.39 halfway, +4.97 at the
  midpoint.
- **By name at the bid/ask:** 12 of 21 positive. Best MU +14.30 (51),
  MRK +10.62 (17), NVDA +8.13 (55), GOOGL +7.17 (24), UNH +6.44 (77).
  Worst PG −13.10 (32), UAL −11.68 (4), XOM −9.47 (35), CAT −8.42 (34),
  PEP −6.44 (68).

## Limits

- **Not unseen data, and a survivor list.** The fourth test on these
  quotes, on names that are liquid and listed today.
- End-of-day quotes are wider than midday quotes, so a worked order may do
  better than the bid/ask line. This source cannot measure by how much.
  The live record of READY rows (credit at the midpoint and at the bid/ask)
  is the place that can.
- 9,568 of the 29,470 trades have report dates that cannot show whether
  earnings fell inside; they were left out, as registered. Earnings dates
  cover 27 of the 38 names.
- The parent harness now also records each trade's two strikes. Its
  figures are unchanged apart from 171 more trades that have expired since
  13 Dec (no filter, at the bid/ask: −3.48 against −3.51 then).
- Hold to expiry only, three entry days a week, seven and a half years.

The rule was not changed. The trade list checks stay frozen until
29 Jan 2027.

---

# Addendum 1 (25 Dec 2026): a quote check and two bands of the rule

Registered before it was run: `PRICE_RULE_ON_REAL_CHAINS_ADDENDUM_1.md`
(01046d92). Asked for after the result above was read, so **these cuts
carry no verdict and the verdict above stands.** The rule is not changed.

## The quote check removed 8 of 1,213 trades

A trade is left out when its midpoint credit as a share of width is more
than 5 points above the short leg's delta or more than 5 points below the
long leg's. All 8 removed were above the short delta; none was below the
long delta and every long leg had a delta. The 8 show why the check is
fair: +22.91 at the midpoint and −1.65 at the bid/ask.

## The two bands (1,205 trades), % of width a trade after costs

| Band | Fill | Trades | Win rate | Average | t | First half | Second half | Worst month | Meets the original mark |
|---|---|---|---|---|---|---|---|---|---|
| 1.5 to 2 times | bid/ask | 753 | 81.4% | −1.17 | 0.67 | −0.52 | −1.69 | Aug 2022: −38.12 (25) | no |
| 1.5 to 2 times | halfway | 753 | 81.5% | +1.14 | 2.09 | +1.37 | +0.96 | Aug 2022: −37.01 | yes |
| 1.5 to 2 times | midpoint | 753 | 81.7% | +3.45 | 3.39 | +3.26 | +3.61 | Aug 2022: −35.91 | yes |
| 2 times or more | bid/ask | 452 | 89.2% | +4.96 | 4.72 | +7.74 | +2.94 | Feb 2026: −23.47 (22) | yes |
| 2 times or more | halfway | 452 | 89.4% | +7.84 | 7.18 | +9.84 | +6.39 | Feb 2026: −18.94 | yes |
| 2 times or more | midpoint | 452 | 89.6% | +10.72 | 9.21 | +11.94 | +9.83 | Feb 2026: −14.41 | yes |
| Both | bid/ask | 1,205 | 84.3% | +1.13 | 1.62 | +2.48 | +0.09 | Aug 2022: −34.67 (27) | no |
| Both | halfway | 1,205 | 84.5% | +3.65 | 3.37 | +4.45 | +3.04 | Aug 2022: −33.58 | yes |
| Both | midpoint | 1,205 | 84.6% | +6.18 | 4.93 | +6.41 | +6.00 | Aug 2022: −32.49 | yes |

Halves: 333 and 420 trades in the lower band, 190 and 262 in the upper.
No past loss was zero. In the lower band at the bid/ask the pooled average
is negative while the t is positive: the average month gains a little and
the busy months lose.

## Each year at the bid/ask (trades, win rate, average)

| Year | 1.5 to 2 times | 2 times or more |
|---|---|---|
| 2020 | 20, 100.0%, +7.28 | 18, 100.0%, +10.75 |
| 2021 | 33, 100.0%, +8.95 | 17, 94.1%, +8.54 |
| 2022 | 271, 79.7%, −1.99 | 154, 92.9%, +7.29 |
| 2023 | 31, 80.6%, +3.25 | 7, 57.1%, −2.47 |
| 2024 | 13, 100.0%, +13.15 | 3, 100.0%, +13.49 |
| 2025 | 147, 85.7%, +2.29 | 44, 95.5%, +10.65 |
| 2026 | 238, 75.6%, −5.86 | 209, 84.7%, +1.37 |

Halfway and midpoint figures by year are in the result JSON
(`addendum_1`).

## Reading it

- The loss sits in the 1.5 to 2 band. At the bid/ask it loses in both
  halves, and in 2022 and 2026, the two years with most trades.
- Two times or more is positive at the bid/ask in both halves with a t of
  4.72. It is 452 trades, 363 of them in 2022 and 2026, and 2023 is
  negative on 7 trades.
- This band was looked at after the first result and on quotes now tested
  five ways, on surviving names. It is a lead for the 29 Jan 2027 review
  beside the bid/ask-judged cut above (350 trades, +8.52), which overlaps
  it. Neither is a pass.
