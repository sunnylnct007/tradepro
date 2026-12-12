# SWING_RULE_TESTS_V1 — result (12 Dec 2026)

Gates: `SWING_RULE_TESTS_GATES_V1.md` (registered c8b0c599; Amendment 1 made
after the placebo and before any real data). Harness:
`backtests/studies/swing_rule_tests_v1.py`. Full numbers:
`backtests/swing_rule_tests_v1_result.json`.

Universe: S&P 500 members on the day, 601 priced names, entries 2016 to
November 2026. Unpriced members: 23% in 2016 falling to 2% in 2026.

## Verdicts

| Test | Trades | Mean a trade | Won | Bar | Verdict |
|---|---|---|---|---|---|
| 6: buy the pullback to the 50-day average | 17,116 | +0.62% | 52.0% | +1.5% | **FAIL** |
| 6a: with SPY above its 20-week average | 13,672 | +0.73% | 52.5% | +1.5% | **FAIL** |
| 7: sell strength, buy back at the 20-day average | 4,245 | +0.06% | 60.6% | above +1%, t ≥ 2 | **NO EDGE** |
| 8: short rallies in a downtrend | 16,215 | −0.87% | 40.9% | +1.0% | **FAIL** |

## Test 6

- Mean +0.62% a trade after costs (t 1.9). Halves: +0.92% (2016–2020) and
  +0.39% (2021 on). Positive in 8 of 11 years; worst year 2022, −1.53%.
- **Buying the same names on any uptrend day, same exits: +0.47%.** The
  trigger adds +0.19% a trade over that (t 0.6); second half −0.05%.
- Against SPY over each trade's own dates: −0.34% a trade.
- On today's survivor list the same rule shows +0.82%, and any uptrend day
  shows +0.99%. The other agent's +4% on six names is the survivor effect
  plus a small sample.
- By volatility: low +0.45%, middle +0.27%, high +1.13%. By sector:
  technology +1.19%, financials +1.02%, utilities −0.11%. None reaches +1.5%.
- Worst trade −81.6% (exits are on daily closes; not traced to its event).
- 6b, earnings: dates are held for 2,810 of the 17,116 trades. With a report
  inside the window +1.12%; without +0.43%. Skipping earnings did not help
  where it could be measured. Coverage is too thin for a verdict.
- 6c, put spread at the 50-day average: cost at expiry 41.5% of width,
  against 39.2% for the same strike distance on any uptrend day. Inside the
  ±3-point noise band: no difference. A spread at the money needs a credit
  above about 42% of width to break even.

## Test 7

Mean +0.06% per attempt (t 0.1); first half +0.61%, second half −0.25%;
positive in 5 of 11 years; 16.5% of attempts were forced at 30 sessions. The
registered reject line was a mean at or below zero, which +0.06% misses by a
rounding error. It is nowhere near the keep line. On today's survivor list
it loses 1.78% per attempt (t −2.4): on the strong names the owner actually
holds, selling strength gives shares away.

## Test 8

Mean −0.87% a trade (t −2.9), −0.87% in each half, positive in 1 of 11
years. Borrow cost would make it worse.

## Placebo

Random-walk prices: test 6 against its null 0.00% (t 0.04); test 7 +0.01%
(t 0.07) after Amendment 1; test 8 −0.11% (costs).

## What it means

No scanner and no alerts follow from this result. The CRWD, LLY and PANW
alert levels in the work list come from test 6 and are not set up.
