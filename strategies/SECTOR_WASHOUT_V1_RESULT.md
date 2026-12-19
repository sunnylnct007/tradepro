# SECTOR_WASHOUT_V1 — result (19 Dec 2026)

Gates: `SECTOR_WASHOUT_V1.md` (registered 612d789a, before any number was
computed). Harness: `backtests/studies/sector_washout_v1.py`. Discovery
(committed d742b74b, before the hold-out was read):
`backtests/sector_washout_v1_discovery.json`. Hold-out:
`backtests/sector_washout_v1_holdout.json`.

Discovery 2008-01-01 → 2018-12-31 (2,769 sessions). Hold-out 2019-01-01 →
2 Dec 2026 (1,991 sessions). Twelve sector funds; breadth from S&P 500 members
on the day.

## Verdict

**No configuration passes. 0 of 13 carried configurations clear W1–W6.**

- Closest: buying the members that dipped (I2) after a sector fall of 5% in 10
  days with at least 3 members dipping and SPY above its 200-day. Hold-out
  excess +1.57 pts a trade, t 2.61, 108 trades. It clears 4 of 6 gates and
  misses two narrowly (one year is 45.8% of the profit against a limit of 40%;
  p 0.0045 against a bar of 0.0038).
- The sector fund itself (I1): excess about +1.0 pts in the hold-out, the same
  size as in discovery, with t between 0.9 and 1.4.
- Options (I3, I4, modelled): discovery t of 10 to 16 fell to between −0.9
  and +1.6 in the hold-out.

Per §9: the many-names-dip finding is recorded as description, and "sell after
a sector pullback" stays a judgement rule, not a tested one. Nothing is built.

## Discovery (2008–2018)

| | Count |
|---|---|
| Configurations run | 2,520 |
| With a trade list identical to an earlier one | 273 |
| With 60 or more trades | 1,300 |
| Of those, t ≥ 2 | 182 |
| Expected at t ≥ 2 by chance (2.3%) | 30 |

The configurations overlap heavily, so 182 is not 182 independent findings.
The whole grid leans positive in discovery: median t 0.83 (I1), 1.27 (I2),
0.30 (I3), 0.40 (I4); no family has a configuration at t ≤ −2.

## Carried list

SHA-256 of the list: `71a0ffd372ba3255d43ef952985a63dc37df741846484290f0cd83360c16e0f6`

Reading an id: `a` fund trend (1 below 50-day, 2 below 50-day and above
200-day), `b` 10-day fall (1 ≤ −3%, 2 ≤ −5%), `c` breadth (1 ≥ 10% of members
dipping, 2 ≥ 20%, 3 ≥ 3 members), `d` market (1 SPY regime gate on, 3 SPY
above its 200-day); 0 = not used.

| Configuration | Discovery: trades, excess, t | Hold-out: trades, excess, t | From 2021: excess, t | Gates passed |
|---|---|---|---|---|
| I1/e1/a2.b0.c2.d3 | 101, +1.04, 3.64 | 72, +1.04, 1.00 | +1.33, 1.14 | 2 |
| I1/e1/a2.b1.c2.d3 | 81, +1.24, 3.57 | 66, +1.06, 0.89 | +1.38, 0.97 | 2 |
| I1/e3/a2.b1.c0.d1 | 152, +1.90, 3.46 | 165, +1.07, 1.40 | +1.32, 1.40 | 2 |
| I2/sw/a1.b2.c3.d3 | 79, +2.22, 3.20 | 108, +1.57, 2.61 | +1.53, 2.01 | **4** |
| I2/sw/a0.b2.c3.d3 | 81, +2.27, 3.10 | 109, +1.51, 2.14 | +1.55, 1.70 | **4** |
| I2/sw/a2.b0.c2.d3 | 100, +1.17, 2.84 | 71, +1.79, 1.55 | +1.91, 1.53 | 3 |
| I3/x2/a2.b2.c0.d3 (modelled) | 87, +0.61, 15.58 | 120, +0.24, 1.58 | +0.11, 1.06 | 1 |
| I3/x2/a2.b1.c1.d3 (modelled) | 123, +0.46, 13.04 | 109, −0.42, −0.61 | +0.22, 0.70 | 0 |
| I3/x2/a2.b1.c2.d3 (modelled) | 71, +0.46, 10.00 | 55, +0.08, −0.29 | +0.50, 9.09 | 1 |
| I4/x2/a2.b1.c1.d3 (modelled) | 122, +9.00, 16.41 | 105, −3.67, −0.88 | −2.41, −0.62 | 1 |
| I4/x2/a2.b1.c2.d3 (modelled) | 71, +8.65, 13.41 | 55, +1.99, −0.33 | +2.38, −0.01 | 1 |
| I4/x2/a0.b2.c1.d3 (modelled) | 74, +9.48, 9.93 | 82, +3.01, 0.62 | +1.06, 0.16 | 1 |
| **P\*** I1/e1/a1.b0.c1.d0 | 307, +0.32, 0.85 | 251, +0.74, 0.92 | +0.87, 1.02 | 2 |

Excess is in points: against the same fund or names on any day (I1, I2), or
against the same put sold on any day, as % of capital at risk (I3, I4).

## Gates, by configuration

| Configuration | W1 size and t | W2 from 2021 | W3 agrees with discovery | W4 concentration | W5 tail | W6 p ≤ 0.0038 |
|---|---|---|---|---|---|---|
| I1/e1/a2.b0.c2.d3 | fail | fail | pass (ratio 1.00) | fail (2021 = 79%) | pass (−17.2%) | fail (0.16) |
| I1/e1/a2.b1.c2.d3 | fail | fail | pass (0.85) | fail (2021 = 84%) | pass (−17.2%) | fail (0.19) |
| I1/e3/a2.b1.c0.d1 | fail | fail | pass (0.56) | fail (2021 = 83%) | pass (−15.5%) | fail (0.081) |
| I2/sw/a1.b2.c3.d3 | pass | pass | pass (0.71) | fail (2021 = 45.8%) | pass (−15.3%) | fail (0.0045) |
| I2/sw/a0.b2.c3.d3 | pass | pass | pass (0.67) | fail (2021 = 47.1%) | pass (−15.3%) | fail (0.016) |
| I2/sw/a2.b0.c2.d3 | fail | pass | pass (1.53) | fail (2021 = 58.6%) | pass (−18.6%) | fail (0.061) |
| I3/x2/a2.b2.c0.d3 | fail | fail | pass (0.40) | fail (2021 = 48%) | fail (−22.6% of strike) | fail (0.057) |
| I3/x2/a2.b1.c1.d3 | fail | fail | fail (opposite sign) | fail (no profit) | fail (−33.4%) | fail (0.73) |
| I3/x2/a2.b1.c2.d3 | fail | pass | fail (0.16) | fail | fail (−20.5%) | fail (0.61) |
| I4/x2/a2.b1.c1.d3 | fail | fail | fail (opposite sign) | fail (no profit) | pass by construction | fail (0.81) |
| I4/x2/a2.b1.c2.d3 | fail | fail | fail (0.23) | fail | pass by construction | fail (0.63) |
| I4/x2/a0.b2.c1.d3 | fail | fail | fail (0.32) | fail | pass by construction | fail (0.27) |
| P\* I1/e1/a1.b0.c1.d0 | fail | fail | pass (2.30) | fail (2021 = 42.5%) | pass (−17.2%) | fail (0.18) |

W5 for I4 passes by construction (a spread's maximum loss is sized at 1.25% of
the account). All three I4 configurations had trades that lost the full width.

## What the hold-out shows

- **The members held up; the fund did not carry it.** All three member-basket
  configurations kept their sign and most of their size (+1.5 to +1.8 pts
  against +1.2 to +2.3 in discovery) and all three are positive from 2021
  (t 1.5 to 2.0). The fund's excess is about +1.0 pts with t at or below 1.4.
  The hypothesis that the washout is better traded through the fund is not
  supported.
- **The best member-basket configuration, year by year** (trades, mean
  excess): 2019 14, +2.33 · 2020 17, +1.11 · 2021 25, +3.11 · 2022 4, −3.11 ·
  2023 11, +1.17 · 2024 18, +2.77 · 2025 4, +0.11 · 2026 15, −0.69. Its 108
  trades fall on 68 dates.
- **A fall in the fund alone is not a signal.** Fund, exit at the 20-day
  average, no breadth test, hold-out excess: 10-day fall ≤ −3% −0.46 pts,
  ≤ −5% −0.20, ≤ −8% −0.51 (664, 418 and 190 trades). Positive in discovery,
  negative in the hold-out.
- **Breadth is what carries it.** Same instrument, no fall test, at least 20%
  of members dipping: +0.51 pts in discovery, +0.81 in the hold-out (t 1.0);
  with the fund also below its 50-day +0.56 and +1.14 (t 1.5).
- **Fund below its 200-day:** −0.08 pts in discovery, −0.25 in the hold-out
  (t −2.1, 1,745 trades).
- **Options.** The discovery t of 10 to 16 came from the profit-take exit: it
  caps every win at half the credit, so results barely vary until a large
  loss arrives, and with SPY above its 200-day none arrived in 2008–2018. In
  the hold-out the same rules met February 2020: worst trades −20.5% to
  −33.4% of the strike on puts, full width on spreads.

## Reported, not graded

**Sectors, best member-basket configuration (hold-out mean excess, trades).**
SMH +2.98 (17), XLV +2.93 (7), XLU +2.83 (5), XLP +2.74 (2), XLB +2.24 (9),
XLRE +1.79 (6), XLI +1.33 (10), XLC +1.32 (3), XLF +1.14 (11), XLK +0.93 (19),
XLY +0.72 (10), XLE −0.74 (9). Without SMH: +1.31 pts.

**SMH separately.** Members: best sector for the baskets (+2.4 to +3.2 pts).
Fund: +0.08 pts (16 trades) on the two top fund configurations. Options:
negative on all six option configurations (−0.3 to −1.0 pts of strike on
puts, −3.6 to −8.2 on spreads).

**Share of triggers in SMH or XLK.** 17% for P\*, 24% to 42% for the others.

**Real chain (XLK only).** The cache holds real quotes for SPY and XLK; the
QQQ file has no rows; DIA is partial. Of each option configuration's XLK
hold-out entries, between 1 and 7 fall on a snapshot day with a usable quote.
That is too few to say anything. For the record, puts on 7 entries: +1.13%
of strike against +0.07% on any snapshot day.

**Option model against real quotes, −0.25 delta put, 2019 on.**

| Fund | Days | Real premium (% of strike) | Model | Model ÷ real | Real bid/ask (% of mid) |
|---|---|---|---|---|---|
| XLK | 450 | 1.52 | 1.47 | 0.97 | 32.4 |
| SPY | 286 | 1.03 | 0.92 | 0.89 | 0.6 |

The model's premium is close to the real one. The XLK quotes are wide: the
median bid/ask is 32% of the mid, so a fill a quarter of the way in is not
assured and the modelled 2% entry cost is low for a sector fund.

**Account simulation.** Not run: no configuration passed.

## Checks on the harness

- The fast t statistics match the house functions they stand in for
  (`regime_regrade_v1.clustered_t`, `real_chain_index_spreads_v1.month_t`).
- One fund trade and its control recomputed by hand to the third decimal; one
  basket trade's trigger conditions read back from the raw series.
- No entry falls inside an earlier position in the same sector.
- The hold-out stage checks the carried list against its recorded hash before
  grading.

## Limits

- 38% of 2008 members and 17% of 2019 members have no price history. They are
  mostly names later delisted, so member results are flattered.
- Sector labels are today's GICS sectors applied to the past. SMH members are
  a fixed list of 19 names.
- XLRE can trigger from August 2016 and XLC only in the hold-out.
- Fund prices are from Yahoo (adjusted for splits, not dividends); the bar
  store's copy of the sector funds on this machine has false moves at joins
  between adjusted and raw rows.
- The regime labels start 1 August 2008, so d1 cannot fire before then.
- No third Friday falls 25–50 days ahead on about 18% of sessions; an option
  trigger on such a day is not traded.
- "Largest by market value" is by 60-session median dollar volume.
- Option results are modelled. The real chain covers one fund on three days a
  week.
- 2019–2026 has now been read. It cannot serve as a clean hold-out for any
  further version of this idea.

## What it means

- Three studies now agree on the description: swing dips pay when many names
  in a sector dip together, and that held from 2019 on at about +1.5 pts a
  trade. It is short of the bar set for a grid of this size.
- The owner's "sell puts after a sector pullback" rule is not supported by
  the model and cannot be checked on real quotes with the data held.
- A further test of the member basket would need new data: a forward paper
  record is the only clean one. That is the owner's decision.
