# INDEX_SPREAD_YIELD_AND_EARLY_CLOSE_V1 — result (12 Dec 2026)

Gates: `INDEX_SPREAD_YIELD_AND_EARLY_CLOSE_GATES_V1.md` (registered 4c411bee;
Amendment 1 after the placebo, before real data). Harness:
`backtests/studies/index_spread_yield_early_close_v1.py`. Full numbers:
`backtests/index_spread_yield_early_close_v1_result.json`.

SPY 2007–2026 (4,910 entries) and QQQ 2006–2026 (5,055 entries). Put spread
short at 0.20 delta, call spread short at 0.15 delta, 2.5% of spot wide,
expiry 21–30 days out.

## Item 2 — yield filter: FAIL (REAL data)

Cost at expiry as a share of width. No condition meets the bar (2 points,
year-block t of 2.5, both halves, and with 2022 removed, on both funds).

| Side | Condition | SPY: in state / other days | t | QQQ: in state / other days | t |
|---|---|---|---|---|---|
| Put | 10-year up > 25bp | 12.1% / 8.5% | 0.8 | 13.2% / 10.0% | 0.6 |
| Put | 10-year down > 25bp | 10.2% / 8.9% | 0.4 | 12.7% / 10.1% | 0.8 |
| Put | curve inverted | 8.1% / 9.2% | −0.3 | 8.0% / 11.0% | −1.1 |
| Call | 10-year up > 25bp | 2.4% / 2.1% | 0.3 | 4.7% / 4.7% | 0.0 |
| Call | 10-year down > 25bp | 4.8% / 1.8% | 1.9 | 8.0% / 4.2% | 1.4 |
| Call | curve inverted | 3.1% / 2.0% | 0.9 | 7.5% / 4.1% | 0.9 |

- Rising yields and put spreads: the 3.6-point gap on SPY is all 2022. With
  2022 removed it is −0.9 (SPY) and −2.1 (QQQ).
- Correlation of the 20-session yield change with put cost: +0.05 (SPY),
  +0.03 (QQQ). The other agent's +0.10 was already nothing.
- The nearest thing to a lead: call spreads opened after yields fell cost
  more (same sign in both halves and without 2022 on both funds), but t is
  1.9 and 1.4 against a bar of 2.5.

## Item 3 — early-close rule: FAIL (MODEL)

"Close when the profit left is less than 15% of the risk left" means: close
when the spread is worth less than 13% of its width. A 0.20-delta spread
2.5% wide is sold for about 14–15% of width, so the rule fires almost at
once: 96% of put spreads closed, after 3 sessions on average; 99% of call
spreads, after 1 session.

| MODEL, % of width a trade after costs | Hold | Early close | Difference | t |
|---|---|---|---|---|
| SPY put (skew) | +2.23 | −3.17 | −5.40 | −5.9 |
| QQQ put (skew) | +1.59 | −3.07 | −4.65 | −5.0 |
| SPY call | +3.99 | −4.71 | −8.70 | −24.7 |
| QQQ call | +1.90 | −4.94 | −6.83 | −10.9 |

The rule pays the exit cost and gives up nearly all the credit. It loses in
both halves on both funds. The failure is far outside the model's own error
(placebo bias +0.9% of width), so it is believable. The rule only makes
sense for spreads sold for well over 13% of width; it was not tested there.

Owner's price rule, holding to expiry (MODEL credit ÷ real cost): SPY puts
1.58 (1.59 / 1.57 by half), QQQ puts 1.44 (1.42 / 1.46).

## Model check — the model overstates credits

Captured chains, 28 days from late November 2026, mostly after-close Yahoo
quotes, expiries 21–45 days out, same strikes as the model.

| | Real credit at mid | Model (skew) | Real ÷ model |
|---|---|---|---|
| SPY put spread | 11.5% of width | 15.9% | 0.72 |
| QQQ put spread | 14.2% | 17.3% | 0.83 |
| SPY call spread | 1.5% | 10.2% | 0.15 |
| QQQ call spread | 3.7% | 10.6% | 0.35 |

- **Calls:** the model is wrong by three to seven times. It has no call
  skew. Every model figure for call spreads above, and any iron-condor
  comparison on this model, is unusable.
- **Puts:** real credits were 17–28% below the model. On the captured
  days the lower strike's implied volatility sat about 2.5 points above the
  short strike's; the model's skew gives it under 1. At 0.72 of the model
  credit, SPY's 1.58 becomes about 1.14, under the 1.5 bar.
- **Limit:** 28 days in one falling market, where skew is steepest. It does
  not show the 20-year average is overstated by this much. It does show the
  index put-spread result of 5 December cannot be called proven on this
  model.
