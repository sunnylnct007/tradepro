# SPREAD_EXIT_GRID_V1 — RESULT (5 Dec 2026): close at 3× credit, no early take-profit

Gates: `SPREAD_EXIT_GRID_GATES_V1.md` (28325ccb, committed before the run).
Data: SPY 2007–2026 and QQQ 2006–2026, implied vol from VIX/VXN (Yahoo, labelled).
Trades: 0.30Δ short put, long put 5% below it, the engine's monthly expiry 25–60 days out.
Costs: 3% of width to enter, 2% to exit early. Full table for all 60 combinations:
`backtests/spread_exit_grid_v1_result.json`.

## Decision: RECOMMEND `no take-profit | close when the spread costs 3× the credit | no time exit`

It was the only one of the 60 combinations to pass every eligibility check, and it beats the
current engine exit with block t 3.1 on both SPY and QQQ (gate: ≥ 2.5).

| exit (flat vol) | SPY mean | QQQ mean | SPY win | worst year SPY / QQQ |
|---|---|---|---|---|
| **3× credit close, no take-profit (recommended)** | **+2.95%** | **+2.76%** | 80% | 2008 −54% / 2022 −54% |
| hold to expiry, no stop | +3.40% | +3.58% | 84% | 2008 −70% / 2022 −80% |
| 50% take-profit + 30-day-low stop (engine today) | −1.00% | −1.32% | 84% | 2008 −41% / 2022 −57% |
| 50% take-profit, no stop | −0.36% | +0.28% | 92% | 2008 −54% / 2022 −75% |
| 60% take-profit, no stop | +0.01% | +0.88% | 90% | 2008 −70% / 2022 −80% |
| 90% take-profit + 3× credit close | +1.34% | +1.60% | 82% | 2008 −54% / 2022 −54% |

All figures are % of width per trade.

## What it says

- **Early take-profit (50–60%) wins 9 trades in 10 and still loses money on average.** It
  banks a small gain each time but keeps the full loss on the bad trades. Every grid row with
  take-profit at 75% or below has an average across the four cells under +0.6%.
- **Tighter stops near the strike (touch, 2% below, loss = 1× credit) cut the worst year to
  about −20 to −35%, but they cost most of the average.**
  - The best of them is a close 2% below the strike with no take-profit: +1.0% a trade, worst years −35% / −32%. It failed eligibility because QQQ lost money in the first half.
  - Combined with a 50–60% take-profit, all three are negative.
- **The 30-day-low stop with 50% take-profit** (the engine today) is negative in both halves.

## Limits

- This is a model: daily closes, Black-Scholes priced off VIX/VXN, with flat vol or a fixed skew.
- Real exits on a vol crush may be kinder to early profit-taking than this.
- Index only. Single names add gaps and earnings, so moving the income engine's single-name
  scan to this exit needs its own check.
- Loss years remain large (about −54% of width per trade in 2008 and 2022). Position size
  carries that risk, not the exit.

## Not changed by this result

The income engine's exit setting changes only when the owner approves.
