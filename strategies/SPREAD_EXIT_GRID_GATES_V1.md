# SPREAD_EXIT_GRID_V1 — pre-registered gates (5 Dec 2026, before any result)

## Question

The owner's exit intent: "take 50–60% and close safely". Which take-profit and
which loss exit, together, give the best index put spread? Every combination is
run; the gates below decide which one is recommended.

## Data, pricing and trade set (unchanged from IVHV_INDEX_SPREADS_V1 / SPREAD_RULES_V1)

- SPY with VIX and QQQ with VXN, daily, from 2007 to the latest bar. Golden bar store first, Yahoo as a labelled fallback.
- Entry on every trend day (EMA50 > EMA200, close > EMA50).
- Short put at 0.30Δ, long put 5% of spot below it.
- Expiry: the engine's own rule, the first monthly 25–60 days out.
- Black-Scholes repricing every day from the VIX/VXN level. Two runs: flat vol, and with put skew.
- Costs: 3% of width to enter and 2% of width for any exit before expiry.
- P&L is measured as a fraction of width.

## The grid (every combination, 5 × 6 × 2 = 60)

- **Take profit:** none, 50%, 60%, 75%, 90% of credit kept.
- **Loss exit:**
  - none;
  - 30-day low (engine today): the close falls below the 30-day low at entry;
  - loss = 1× credit (spread value ≥ 2× credit);
  - loss = 2× credit (spread value ≥ 3× credit);
  - short strike touched (close ≤ short strike);
  - close 2% below the short strike.
- **Time exit:** none, or close with 7 calendar days left.

Exits are checked on daily closes, and the first one triggered wins.

## Grading

All grading is per cell (SPY flat, SPY skew, QQQ flat, QQQ skew), on trades of at least 250.

1. **Eligible** if:
   - the mean per trade is > 0 in all 4 cells;
   - the mean is > 0 in both halves of the period on both symbols (flat run);
   - its worst calendar year is shallower than hold-to-expiry's worst year on both symbols (flat run).
2. **Recommended:** among eligible combos, the highest mean averaged over the 4 cells.
3. **Guard against picking a lucky one out of 60:** the recommended combo must beat the CURRENT engine exit (50% take-profit + 30-day-low stop, no time exit) with a monthly-block t ≥ 2.5 on both symbols (flat run). If it doesn't, the engine's exit is not changed by this test.
4. If **no combo is eligible**, the result says so. The trade-off between average return and worst year is then shown as a table for the owner, with no recommendation.

## What this does not cover

- Index only. Single names add gap and earnings risk, so applying the result to the income engine's single-name scan needs its own check.
- Daily closes only: no intraday stops, and early assignment is ignored.
