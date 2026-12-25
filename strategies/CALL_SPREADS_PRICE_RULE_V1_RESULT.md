# CALL_SPREADS_PRICE_RULE_V1 — result (25 Dec 2026)

Pass mark: `CALL_SPREADS_PRICE_RULE_GATES_V1.md` (registered 278eaff2,
before the harness was run). Harness:
`backtests/studies/call_spreads_price_rule_v1.py`. Full numbers:
`backtests/call_spreads_price_rule_v1_result.json`.

Free DoltHub end-of-day call quotes, 10 May 2019 to 27 Nov 2026, 38 names,
27,270 call spreads with a bid/ask credit (short call nearest 0.25 delta,
about 5% of spot wide, 21–45 days, held to expiry).

## Verdict: TOO FEW on both tests. Neither lead carries over to calls

Result is profit as % of width a trade, after costs. 100 kept trades were
needed to grade.

| Test | Fill | Trades | Win rate | Average | t | First half | Second half | Worst month |
|---|---|---|---|---|---|---|---|---|
| A: judged on the bid/ask credit | bid/ask | 52 | 82.7% | −2.48 | 0.02 | −27.82 (11) | +4.32 (41) | Oct 2022: −85.63 (2) |
| A | halfway | 52 | 82.7% | −0.95 | 0.24 | −26.76 | +5.97 | Oct 2022: −84.62 |
| A | midpoint | 52 | 82.7% | +0.57 | 0.46 | −25.70 | +7.62 | Oct 2022: −83.60 |
| B: 2 times or more | bid/ask | 87 | 79.3% | −5.74 | −2.14 | −16.70 (19) | −2.67 (68) | Aug 2025: −77.95 (1) |
| B | halfway | 87 | 79.3% | −1.98 | −1.58 | −14.02 | +1.38 | Aug 2025: −74.63 |
| B | midpoint | 87 | 80.5% | +1.77 | −1.01 | −11.33 | +5.42 | Aug 2025: −71.30 |

Neither test would meet the mark at any fill even if the count were
ignored: no line has a t of 2 and no bid/ask line is positive. Test A kept
9 names, test B 12; 29 trades are in both.

The rule seldom lets a call spread through. On the same quotes the two
put tests kept 350 and 452 trades.

## Rising and falling markets

**Known on the entry day: SPY above or below its 200-day average.**

| Test | Market | Trades | Win rate | At the bid/ask | Halfway | At the midpoint |
|---|---|---|---|---|---|---|
| A | SPY above its 200-day | 35 | 91.4% | +5.91 | +7.51 | +9.12 |
| A | SPY at or below | 17 | 64.7% | −19.75 | −18.38 | −17.01 |
| B | SPY above its 200-day | 62 | 83.9% | −2.35 | +1.64 | +5.64 |
| B | SPY at or below | 25 | 68.0% | −14.13 | −10.98 | −7.84 |

Call spreads sold while the market was below its 200-day average did
worst: those were the rebounds of 2022. No t here reaches 2 in either
direction and every cell is small.

**What the market then did (hindsight, cannot be known on the day).**

| Test | SPY from entry to expiry | Trades | Win rate | At the bid/ask | Halfway | At the midpoint |
|---|---|---|---|---|---|---|
| A | rose | 39 | 76.9% | −7.25 | −5.52 | −3.80 |
| A | fell | 13 | 100.0% | +11.84 | +12.76 | +13.69 |
| B | rose | 60 | 73.3% | −9.37 | −6.09 | −2.81 |
| B | fell | 27 | 92.6% | +2.34 | +7.14 | +11.94 |

## Each year at the bid/ask (trades, win rate, average)

| Year | Test A | Test B |
|---|---|---|
| 2020 | 1, 100.0%, +13.40 | 3, 66.7%, −4.15 |
| 2021 | none | 2, 50.0%, −27.95 |
| 2022 | 10, 50.0%, −31.94 | 14, 57.1%, −17.79 |
| 2023 | none | none |
| 2024 | 3, 66.7%, +4.64 | 1, 100.0%, +13.70 |
| 2025 | 12, 100.0%, +10.60 | 14, 64.3%, −13.15 |
| 2026 | 26, 88.5%, +1.39 | 53, 90.6%, −0.21 |

Halfway and midpoint figures by year are in the result JSON.

## What each part removed

Of 27,270 call spreads: 12,660 have verified no earnings, 6,210 have a
report inside, 8,400 cannot show either way.

- Test A: 234 pass the three price parts at the bid/ask credit; 52 of
  those have verified no earnings.
- Test B: 534 pass the price parts at 2 times on the midpoint credit; the
  quote check removed 7 of the clean ones; 87 kept.

Kept trades took 12.93% of width at the bid/ask (A) and 9.16% (B), and
lost 15.17% and 14.65% at expiry, against a past loss of 7.10% and 6.33%.
**What these calls then cost was about twice what their past record
said.** That is the reason the rule does not work here: for names that
went on rising, past rises understated the next one.

## Reported with no verdict

| Group | Trades | At the bid/ask (t) | Halfway | At the midpoint |
|---|---|---|---|---|
| Every call spread, no filter | 27,270 | −9.19 (−8.72) | −7.03 | −4.86 |
| No filter, SPY above its 200-day | 21,959 | −9.00 (−6.69) | −6.90 | −4.80 |
| No filter, SPY at or below | 5,311 | −9.97 (−4.27) | −7.55 | −5.14 |
| The rule as it stands (midpoint, 1.5 times) | 266 | −8.74 (−2.67) | −5.68 | −2.61 |
| 1.5 to 2 times, with the quote check | 169 | −10.49 (−2.58) | −8.16 | −5.83 |

- Unfiltered call spreads lose in every year at the bid/ask (2019 to
  2026), and in both markets by about the same amount.
- **The live price rule did not help calls on these quotes:** −8.74 with
  it against −9.19 without.
- Trades 1–3 sessions after earnings: 2 in test A and 5 in test B, all
  winners, too few to say anything.
- By name at the bid/ask, test A: ACN +4.32 (14), MSFT +5.59 (9), IBM
  +7.79 (7), HD −20.16 (6), UNH −19.32 (6), PEP −24.70 (5), MU +12.70 (3),
  JNJ +13.40 (1), XOM +14.60 (1). Test B: ACN −3.63 (37), IBM +7.72 (9),
  PEP −22.27 (9), UNH −24.26 (7), MSFT −7.96 (6), and seven names with 4
  or fewer.
- Without the five best names: test A −9.67 on 31 trades, test B −9.04
  on 70.

## Limits

- **Survivor list, and it cuts against calls.** The 38 names are liquid
  and listed today, so they are names that rose. A list with the fallers
  left in would be kinder to call selling. This result says the rule does
  not rescue calls on rising names; it does not show call spreads lose on
  every stock.
- Too few trades for any reading by year, name or market to carry weight.
- End-of-day quotes, three entry days a week, hold to expiry only.
- Call quotes start at 22 days to expiry, puts at 18.
- Adjusted closes include dividends, which slightly overstates a call's
  cost.

No rule was changed. The trade list checks stay frozen until 29 Jan 2027.
