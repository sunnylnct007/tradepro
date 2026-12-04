# SPREAD_REAL_CHAIN_V1 — real captured credits vs 20-year break-even (pre-registered 4 Dec 2026)

Written before the run. V1 and V2 modelled the credit. This study takes the
credit from TradePro's own captured chains (bid/ask, Aug–Dec 2026), and the
loss side from price history alone, with no option model.

## Units

For each name, and each monthly expiry captured 30–45 calendar days before it,
take the FIRST capture day in that window: one spread per (name, expiry, placement).
Names: the 23 of V1/V2.

## The spread (on the captured chain only)

- Placements: `d20` / `d30` = the captured put whose delta is closest to −0.20 / −0.30;
  `cr15` / `cr20` = the farthest captured strike whose mid credit is ≥ 15% / 20%
  of width.
- Long leg = the captured strike nearest (short − 4.44% of spot), strictly below
  the short. Width = the actual difference.
- Credit: **mid** (short mid − long mid) − 2 × ($0.03 slippage + $0.0065 commission)
  as the primary; **natural** (short bid − long ask) − 2 × $0.0065 also reported.

## Break-even (no option prices needed)

The same spread held to expiry: over every session of the name's history
(golden store, adjusted closes), the average loss at expiry as a share of width,
for the same short distance from spot, width share and sessions to expiry
(`spread_check.history_odds`). Also computed for each half of the history.

## PASS, per placement (hold to expiry, no stop)

1. at least 20 (name, expiry) units;
2. mean credit ≥ 1.5 × mean break-even, using the full history AND each half;
3. mean (credit − break-even) > 0.

Also reported, not part of PASS: the natural-credit version, and spreads
whose expiry has already passed (entry credit from the chain, payout from the
closing price on expiry day).

## Limits

- One market period (autumn 2026). Credits reflect that period's implied vol.
- Hold to expiry only: the 50% take-profit needs daily option prices through
  each trade's life, which the captures do not reliably hold.
- The capture covers a band of strikes, not the whole chain. A placement with
  no qualifying captured strike is counted as "no trade".
