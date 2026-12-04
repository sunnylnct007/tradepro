# SPREAD_REAL_CHAIN_V1 — result (4 Dec 2026): PASS at mid, thin evidence

Rules: `SPREAD_REAL_CHAIN_GATES_V1.md` (committed before the run). Credits come
from TradePro's captured chains: 18 names, expiries 16 Oct 2026 – 15 Jan 2027,
first capture 30–45 days out, 44–53 spreads per placement. Break-even comes from
each name's whole price history, held to expiry.

| placement | n | credit (mid, net) | credit (natural) | break-even | mid ÷ BE | verdict |
|---|---|---|---|---|---|---|
| d20 (Δ −0.20) | 44 | 14.1% | 11.4% | 7.2% | 1.96 | PASS |
| d30 (Δ −0.30) | 52 | 23.4% | 19.8% | 13.2% | 1.77 | PASS |
| cr15 | 53 | 20.2% | 14.9% | 11.0% | 1.84 | PASS |
| cr20 | 53 | 24.0% | 19.2% | 13.7% | 1.75 | PASS |

Both history halves give nearly the same break-even (within 0.6% of width).

## Read with these, or not at all

1. **Mid fills only.** At the natural price (sell the bid, buy the ask), the
   ratio is 1.26–1.50. Using break-even from days with similar volatility
   (below), every placement drops under 1.5×. The pass depends on filling near
   mid.
2. **A high-volatility period.** Realised vol at capture was about 1.4× each
   name's 20-year median. Break-even computed only from days with HV30 within
   ±25% of the capture day's (a sensitivity check, not pre-registered) rises to
   8.1 / 14.3 / 11.8 / 14.8%. Mid credit is then 1.63–1.73× break-even;
   natural is 1.26–1.40×.
3. **What actually happened, in about two expiries.** For the spreads already
   expired (21–23 per placement, mostly the 20 Nov expiry): d20 +5.8% of width
   (3 lost); d30 −3.6% (7 lost); cr15 −4.6% (7 lost); cr20 −3.1% (8 lost).
   These trades sat in a single sell-off and are not independent, but they do
   not support the paper margin either.
4. **One period, about four expiries.** 52 spreads but roughly 4 independent
   market outcomes.
5. **Not the entry trigger.** These are spreads opened on capture days, not on
   trigger days. V1 and V2 found the trigger adds nothing. Any edge here is in
   the premium itself.
6. Hold to expiry only. Earnings are not excluded on either side.

## What it means

In autumn 2026 the real market paid more for these put spreads than history
says they cost: about 1.6–1.9× at mid. That is a lead about option premium,
not an entry signal, and it needs filling at or near mid. The evidence is one
volatile period, and the trades that have expired lost money in three of four
placements. Enough to keep capturing chains and to record fills against mid on
real trades; not enough to fund a strategy.
