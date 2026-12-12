# PUT_DEBIT_DOWNTREND_V1 — result (12 Dec 2026)

Gates: `PUT_DEBIT_DOWNTREND_GATES_V1.md`. Harness:
`backtests/studies/put_debit_downtrend_v1.py`. Full numbers:
`backtests/put_debit_downtrend_v1_result.json`.

Put debit spread, long strike at the close, short strike 10% below, 20
sessions. Figures are the payoff at expiry as a share of width: the largest
debit that still breaks even.

| Fund | All days | Below the 200-day | Lift | t (by episode) | Without its biggest bear market |
|---|---|---|---|---|---|
| QQQ (2006–2026) | 14.0% | 21.5% | +7.5 | 1.3 | 16.6% (2022 removed) |
| SPY (2007–2026) | 11.9% | 20.2% | +8.3 | 1.4 | 14.4% (2007–09 removed) |
| SMH (2006–2026) | 18.7% | 25.8% | +7.1 | 1.3 | 21.4% (2007–09 removed) |

**Verdict: FAIL** on QQQ and SPY.

- The lift needs t of 2 across episodes; it reaches 1.3 and 1.4.
- With the largest episode removed the lift falls to +2.6 (QQQ) and +2.5
  (SPY), under the 5-point bar.
- QQQ's first half (to 2016) shows +3.5, under the bar, even with 2008 in it.
- QQQ by episode: 2008–09 paid 32.2% and 2022 paid 34.8%. Of the other
  twelve episodes of ten entries or more, nine paid less than the all-days
  figure of 14.0%, and eight paid under 4%. 2020 paid nothing: the gate
  switched on after the fall.
- 40 sessions is no better (QQQ lift +5.4, t 0.8).

Adding 2008 to the other agent's 2018–2026 sample does not rescue the idea.
It adds a second bear market that paid and eight more episodes that did not.
The gate marks "a bear market may be under way"; it pays only when one is.
The real debit was not tested and no longer needs to be for this gate.
