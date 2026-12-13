# REAL_CHAIN_INDEX_SPREADS_V1 — result (13 Dec 2026)

Gates: `REAL_CHAIN_INDEX_SPREADS_GATES_V1.md` (registered 9c04cf26;
Amendment 1 before any result; Amendment 2 after the first result, stated as
such). Harness: `backtests/studies/real_chain_index_spreads_v1.py --symbols SPY`.
Full numbers: `backtests/real_chain_index_spreads_v1_result.json`.

SPY, real end-of-day bid/ask from the free DoltHub chain history, 10 May 2019
to 11 Dec 2026, 1,050 snapshot dates, 959 put spreads. Short put nearest 0.20
delta, about 2.1% of spot wide, 21–45 days, held to expiry.

## Verdict: FAIL

| # | Test | Result | Pass |
|---|---|---|---|
| P1 | credit ÷ cost ≥ 1.5, full and each half | 1.11 (1.03 / 1.19) | no |
| P2 | mean P&L > 0, monthly-block t ≥ 2, each half > 0 | +0.83% of width, t 0.44 (+0.14% / +1.36%) | no |
| P3 | fully backed account ≥ holding SPY | −10.7% a year against +14.8% | no |

- Credit 10.62% of width at bid/ask (11.0% at mid). Cost at expiry 9.57%.
- Wins 87.6% of the time; loses the full width 6.2% of the time.
- By year: 2019 +9.4, 2020 +1.8, 2021 +6.5, 2022 −7.5, 2023 +3.1, 2024 +1.5,
  2025 +0.9, 2026 0.0 (% of width a trade).
- P3 as registered backs each trade's full width with the whole account, so
  two full losses end it (worst fall −99.6%). That is the registered
  comparison and it stands. Not registered, run afterwards: at a quarter of
  the account a trade the series made 10.3% a year with a −43.4% worst fall,
  against SPY's 14.8% and −33.7%. Lower return and a deeper fall.

## The owner's price rule as a filter (Amendment 2, added after P1–P3): FAIL

Take the trade only when the bid/ask credit is at least 1.5 times the
historical break-even (8.2–9.5% of width over the period).

| | Trades | Mean P&L | t | First half / second half |
|---|---|---|---|---|
| Taken at 1.5× | 133 (14%) | +1.14% | 0.84 | −0.23% / +7.04% |
| Rejected at 1.5× | 826 | +0.78% | 0.43 | +0.26% / +1.09% |
| Taken at 1.25× | 369 (38%) | −0.45% | −0.14 | −0.55% / −0.31% |
| Rejected at 1.25× | 590 | +1.63% | 0.38 | +0.90% / +2.00% |

The rule takes trades when credits are rich, and credits are rich when the
market is falling: 74 of the 133 trades it took were in 2022, at −5.9% a
trade. It does not separate good entries from bad ones.

## Iron condor against the put spread: not better

- Call spread (short 0.14 delta): −1.82% of width a trade, credit ÷ cost
  0.86, negative in both halves.
- Condor: −0.43% a trade. Condor minus put spread on the same dates: −2.0
  points, t −1.07, negative in both halves.

## Model check

Real credit at mid ÷ the model credit (VIX with skew): 0.78 over the period,
between 0.69 and 0.93 by year. The 20-year model results for SPY put spreads
overstate credits by about a fifth. At 0.78 of the model credit the model's
credit ÷ cost of 1.58 becomes about 1.2, which is what the real quotes show.

## What was not run

- **QQQ:** the source holds none (Amendment 1). Untested at real prices.
- **XLK:** run and discarded. XLK split in the period; the store's closes
  are split-adjusted and the source's strikes are as listed, so the harness
  compared prices on different footings. No XLK figure is reported.
- **DIA:** the download did not complete. Not run.
- Amendment 1 said XLK and DIA would be reported as side cases. They are
  not; the SPY verdict does not depend on them.

## Limits

- One free source. Checked against TradePro's own capture on 23 SPY quotes
  over three days in December 2026: identical at mid.
- Seven and a half years with one 2020 and one 2022. Hold to expiry only;
  no early exit can be tested on this source.
- End-of-day quotes. A working order may fill better than bid/ask; the
  result at mid (credit ÷ cost 1.15) fails P1 as well.
