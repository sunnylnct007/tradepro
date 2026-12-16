# IV_RANK_NO_EARNINGS_V1 — result (16 Dec 2026): FAIL, close

Put spreads (30–45 days, 0.25 delta, 5% wide) sold only when the one-year IV
rank is 50 or more and no earnings fall before expiry. Gates:
`IV_RANK_NO_EARNINGS_GATES_V1.md`, committed first. Harness:
`backtests/studies/iv_rank_no_earnings_v1.py`. Figures:
`backtests/iv_rank_no_earnings_v1_result.json`.

Real end-of-day option quotes, September 2020 to November 2026. 15,796
trades had a rank; 7,012 were verified free of earnings, 3,897 had earnings
inside, and 4,887 could not be verified and were left out. The rule took
1,194 trades in 36 names. These quotes were partly seen in test 13.

| | Trades | Credit ÷ cost | Mean P&L, % of width | t | Wins |
|---|---|---|---|---|---|
| **Rule** | 1,194 | 1.42 | +4.90 | 3.54 | 83.8% |
| First half (to Oct 2023) | 367 | 1.10 | +1.13 | 1.89 | 79.8% |
| Second half | 827 | 1.61 | +6.57 | 2.97 | 85.5% |
| No earnings, any rank | 7,012 | 1.10 | +1.13 | 0.18 | 81.6% |
| No earnings, rank under 50 | 5,818 | 1.04 | +0.35 | −0.63 | 81.1% |

| Gate | Test | Result | Pass |
|---|---|---|---|
| G1 | credit ÷ cost ≥ 1.5, all and each half | 1.42; 1.10; 1.61 | no |
| G2 | mean above zero, t ≥ 2, both halves positive | +4.90%, t 3.54; +1.13%; +6.57% | yes |
| G3 | beats the same names at any rank, t ≥ 2, both halves | +3.43 (t 1.65); −0.78; +5.30 | no |
| G4 | no name or year over 40% of profit; positive without the five best names | MU 17%; 2026 92%; +2.86% | no |

## Reading

The best spread result on this desk so far, and still not a rule. 2026 gives
92% of the profit; 2021 and 2025 lost money. In the first half the rank added
nothing over the same names. It also depends on the fill: +7.22% of width at
mid, −2.06% at bid/ask.

Reported: SPY above its 200-day +5.89% (821 trades), below +2.71% (373).
Chips and storage +8.08% (373), everything else +3.45% (821). An account
risking 1.5% a trade made 2.8% a year with a worst fall of 14.9%.

## Limits

As test 13: a list of names liquid today, one free source, hold to expiry.
