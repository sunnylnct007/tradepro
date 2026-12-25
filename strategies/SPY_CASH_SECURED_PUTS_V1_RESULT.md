# SPY_CASH_SECURED_PUTS_V1 — result (25 Dec 2026)

Pass mark: `SPY_CASH_SECURED_PUTS_GATES_V1.md` (registered 37d0e660, before
the harness was written). Harness:
`backtests/studies/spy_cash_secured_puts_v1.py`. Full numbers:
`backtests/spy_cash_secured_puts_v1_result.json`.

## What was done

An account held entirely in T-bills sold one SPY put at a time, about a
month out, at the bid on real end-of-day quotes, sized so the cash covered
the full strike. It held each put to expiry, paid any shortfall below the
strike, and sold the next on the first quote day after. 2020-01-06 to
2026-11-20, 83 months. Four versions: delta 0.20 and 0.30, each sold
every cycle or only with SPY above its 200-day average. Compared with
holding SPY with dividends.

## Verdict as registered: the two "always" versions PASS, the two gated versions FAIL. The pass does not survive a change of start day

"Return for the risk" is the return a year above T-bills divided by the
yearly volatility of monthly returns. The mark: above SPY's in both halves,
and a return above T-bills in both. The second half starts 2023-06.

| | Return a year | Volatility | Return for the risk | Worst fall (month-ends) | Worst month | First half: return / for the risk | Second half | Verdict |
|---|---|---|---|---|---|---|---|---|
| Hold SPY | 13.11% | 17.09% | 0.59 | -23.93% | 2020-03: -12.49% | 9.41% / 0.4 | 16.84% / 0.89 |  |
| 0.20 delta, always | 7.98% | 3.58% | 1.39 | -4.45% | 2022-04: -4.45% | 6.97% / 1.33 | 8.98% / 1.51 | PASS |
| 0.20 delta, SPY above its 200-day | 6.93% | 3.70% | 1.06 | -5.22% | 2026-11: -5.22% | 5.51% / 1.31 | 8.35% / 0.88 | FAIL |
| 0.30 delta, always | 8.17% | 5.41% | 0.95 | -9.22% | 2020-02: -5.64% | 7.41% / 1.0 | 8.91% / 0.9 | PASS |
| 0.30 delta, SPY above its 200-day | 8.24% | 5.34% | 0.98 | -8.58% | 2026-11: -7.08% | 7.22% / 1.18 | 9.25% / 0.8 | FAIL |
| T-bills | 3.02% | | | | | 1.32% | 4.69% | |

Each year (%):

| | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|
| Hold SPY | +17.68 | +28.73 | -18.18 | +26.18 | +24.98 | +17.73 | +1.86 |
| 0.20 delta, always | +6.66 | +8.52 | +4.39 | +10.31 | +7.43 | +11.04 | +6.97 |
| 0.20 delta, SPY above its 200-day | +2.86 | +8.52 | +3.18 | +11.21 | +7.33 | +10.14 | +5.01 |
| 0.30 delta, always | +7.73 | +13.09 | -0.66 | +8.94 | +12.70 | +12.52 | +2.95 |
| 0.30 delta, SPY above its 200-day | +1.88 | +13.09 | +5.55 | +7.19 | +12.70 | +11.08 | +5.97 |
| T-bills | +0.35 | +0.05 | +2.08 | +5.39 | +5.36 | +4.30 | +3.48 |

| | Puts sold | Expired below the strike | Average premium (share of strike) | Worst single put (share of account) | Sessions with no put open |
|---|---|---|---|---|---|
| 0.20 delta, always | 88 | 13.6% | 0.71% | -4.64% | 2.3% |
| 0.20 delta, SPY above its 200-day | 75 | 10.7% | 0.65% | -4.84% | 17.8% |
| 0.30 delta, always | 86 | 18.6% | 1.07% | -8.12% | 3.9% |
| 0.30 delta, SPY above its 200-day | 73 | 13.7% | 0.95% | -7.12% | 19.7% |

On the registered run, selling the 0.20-delta put every cycle made 7.98% a
year against SPY's 13.11%, with about a fifth of SPY's volatility and a
positive result in every year, 2020 and 2022 included.

## Why that result cannot be trusted as it stands (added after the result was seen)

The 2020 figure looked too good, so each put was read. The run was lucky
with its dates. Its February 2020 put expired on 2 March with SPY two
dollars under the strike; the next put was sold that day at a strike of 278
and expired on 30 March with SPY at 262, after SPY had been to 223 on
23 March. The account lost 4.6% on a fall that took SPY down 34%.

Two checks, neither in the registered method:

**1. The worst fall on daily values, not month-ends** (the open put still
marked at what it would cost at expiry):

| | Hold SPY | 0.20 always | 0.20 gated | 0.30 always | 0.30 gated |
|---|---|---|---|---|---|
| Worst fall, daily | -33.72% | -19.55% | -19.55% | -22.76% | -22.76% |

The month-end figure of −4.45% hid a fall of about 20% inside March 2020.

**2. The same rule started on each of the other quote days in January
2020** (ten different paths a version; later cycles shift with the start):

| | Paths that meet the mark | Return a year, lowest to highest | Worst fall on daily values, range | First-half return for the risk, lowest to highest (SPY 0.40) |
|---|---|---|---|---|
| 0.20 delta, always | 5 of 10 | 3.45% to 7.98% | -26.35% to -17.76% | -0.26 to 1.39 |
| 0.20 delta, SPY above its 200-day | 0 of 10 | 2.79% to 6.93% | -28.25% to -7.07% | -0.3 to 1.31 |
| 0.30 delta, always | 3 of 10 | 5.15% to 8.17% | -27.5% to -22.76% | 0.01 to 1.0 |
| 0.30 delta, SPY above its 200-day | 0 of 10 | 4.52% to 8.48% | -29.64% to -9.01% | -0.1 to 1.18 |

- The registered start day is the best or near-best of the ten in every
  version. Started on 24 Jan 2020 the 0.20 "always" account loses 27.8% on
  one put, makes 3.45% a year and ends 2020 down 16.4%.
- **The second half holds on every path** for the 0.20 "always" version:
  return for the risk 1.51 to 1.69 against SPY's 0.89. The first half is
  where the answer depends on the start day, and the first half is one
  event, March 2020.
- **The 200-day rule does not help.** It fails as registered and on all ten
  start days. SPY was above its 200-day average when the 2020 fall began,
  so the rule sold into it, then kept the account in T-bills during parts
  of the recoveries.

## What it means

- Selling cash-secured SPY puts made less than holding SPY on every path
  (2.8% to 8.5% a year across all versions against 13.1%), with smaller
  falls (7% to 30% at worst on daily values against 34%).
- Whether that is "a better return for the risk" depends on where a
  monthly cycle happened to fall in February and March 2020. As
  registered: PASS for the two "always" versions. Across start days: half
  the paths at 0.20 delta and three in ten at 0.30. That is not a result to
  act on.
- Since mid-2023 the 0.20 version has been steadier than SPY for its
  return on every path, in a period with no large fall.

## Limits

- Seven years and one index; the first half is decided by one month.
- Month-end and daily values mark an open put at its value if it expired
  that day, leaving out time value, so falls inside a cycle are understated
  and so is volatility, which flatters the puts' return for the risk.
- Assignment is treated as cash settlement at the expiry close.
- No live rule, lane or trade-list check was changed.
