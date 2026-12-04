# SPREAD_BACKTEST_V1 — result (4 Dec 2026): FAIL

Rules: `SPREAD_BACKTEST_GATES_V1.md`, committed before the first run.
Data: golden bar store, Oct 2006 – 3 Dec 2026, 23 names (income seed 14 +
momentum non-semis 9), split at 9 Nov 2016. Full output: settings-kv
`spread_backtest_v1_result`, MCP `spread_backtest`.

## Verdict (primary model, IV/HV adjusted): FAIL on every criterion

| | trades (indep. weeks) | credit | break-even | edge / trade | trigger − random days |
|---|---|---|---|---|---|
| full | 1,081 (470) | 7.6% | 12.4% | −4.8% of width (t −13) | −0.01% |
| half 1 | 484 | 6.8% | 12.9% | −6.2% | +1.0% |
| half 2 | 597 | 8.3% | 12.0% | −3.7% | −0.8% |

Credit is 0.6× break-even; the rule needs 1.5×. The trigger is
indistinguishable from opening the same spread on any day.

- HV-only model: same verdict (credit 0.73× break-even, edge −3.9%, trigger −0.1%).
- Exits: 789 take-profit, 288 stop, 4 time, 0 expiry. Full losses: 0, because
  the range stop closes the trade before the short strike is reached. The
  stop is what makes the losses smaller than the width, and it fires on 27% of
  trades.
- FOMC/CPI inside the life: edge −4.1% (n 432) vs −5.2% clear (n 649). No
  rescue either way.
- Both groups fail: income seed −4.7%, momentum non-semis −4.9%.

## Secondary view: the owner's ticket rule (credit ≥ 10% of width, ≥ $1.00)

Added after a 2-name smoke run (dated note in the gates file); NOT the verdict.
132 trades remain (15 in half 1, so INCONCLUSIVE). Edge +0.3% of width
(t 0.25); credit 1.02× break-even against the 1.5× needed; trigger beats
random days by +2.5%. Under the HV-only model: 193 trades, edge +1.2% (t 1.0),
1.07× break-even. That is break-even trading, not a margin.

## What it means

Selling this spread below the support range does not pay for its stopped
trades. The thin credits a range-bottom strike earns (7–8% of width) are
smaller than the average buy-back cost, and the entry trigger adds nothing over
a random day. A credit around 15–18%, the owner's live level, roughly breaks
even, with no 1.5× margin. Not a strategy to build on.

## Limits

Modelled option prices (Black–Scholes on HV × an IV/HV ratio calibrated on
autumn 2026 chains); daily-close exits only; earnings not excluded; today's
name lists (survivor and momentum bias flatter the absolute numbers, which
still fail). 1,581 trigger days had no monthly expiry 30–45 days out and were
not traded; 209 had no credit left after costs.
