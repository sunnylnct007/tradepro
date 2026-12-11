# CYCLE_AND_SHORT_HOLD_V1 — result (11 Dec 2026)

**This is a model result.** Every option price is Black–Scholes at the
stock's 20-session volatility, the same volatility in and out. A change in
implied volatility between entry and exit, which is most of the claimed edge
in both ideas, is not measured. Rules: `CYCLE_AND_SHORT_HOLD_GATES_V1.md` with
Amendments 1–3, all committed before any real price was read.

Run: `python -m tradepro_strategies.cycle_short_hold`, bars to 2026-12-10,
entries from 2014-01-02, 153–156 months.

## Verdict

- **Test F (red in, green out): FAIL** on the six single names and on the
  index funds, at every cost level.
- **Test D4 (cycling a mostly-captured call spread): FAIL** at every cost
  level.
- **The owner's hypothesis** ("works on index funds, not on single names,
  where the round trip takes the bounce"): the single-name half is confirmed.
  The index half is not shown by this model; it would need implied volatility
  to fall about 2 points between entry and exit, which only real quotes can
  show.

## The cost input

Share of the mid credit lost by selling at the bid/ask, per-name median over
captured sessions, for the tested put spread:

| SPY | IWM | QQQ | NVDA | SNDK | AMD | MU | STX | WDC |
|---|---|---|---|---|---|---|---|---|
| 4% | 5% | 10% | 12% | 52% | 96% | 132% | 191% | 190% |

Every captured quote was taken after the close and most are from Yahoo, so
these are likely too wide. No in-session quote and no fill record is held.
Results are therefore given at three levels: full (graded), half, and mid.

## Test F — put spread sold at a red close, closed on a green one

Net model P&L per trade as a share of width. F = red close on a `market` or
`sector` day; F0 = any close, same exits; FH = the F entry held to expiry.

**Six single names** (1,682 F trades, 496 independent, SNDK on 459 sessions):

| Cost level | F | F0 | F − F0 (t) | FH |
|---|---|---|---|---|
| Full haircut (graded) | −43.3% | −33.8% | −11.1% (−10.0) | −30.4% |
| Half haircut | −22.0% | −17.1% | −5.7% (−8.2) | −14.8% |
| Mid, commissions only | −0.7% | −0.5% | −0.2% (−0.5) | +0.8% |

**SPY, QQQ, IWM** (1,740 F trades, 366 independent):

| Cost level | F | F0 | F − F0 (t) | FH |
|---|---|---|---|---|
| Full haircut (graded) | −0.95% | −0.79% | −0.2% (−0.5) | −0.43% |
| Half haircut | −0.33% | −0.36% | +0.0% (0.1) | +0.03% |
| Mid, commissions only | +0.36% | +0.05% | +0.3% (1.0) | +0.49% |

What it says:

- With no bid/ask cost at all, the red-day entry on single names is worth
  nothing against any-day entry (−0.2% of width, t −0.5). The stock's bounce
  alone does not pay for the trade. Costs then decide it.
- Holding the same spread to expiry did better per trade than the early
  exit at every cost level. Per day at risk the early exit is ahead only for
  the index funds at mid.
- Average hold 2.6–3.2 sessions. Single names: 18% of trades hit the 2×
  stop, 11% hit it before any green close; 2% saw no green close in 5
  sessions. A 3× stop on single names changes nothing (−43.3%, stop rate 8%).
- A third of single-name entries had a model credit under 10% of width: a
  short strike under the 20-session low is far from the price, the credit is
  small, and the bid/ask on two legs is large against it. That is where the
  haircuts above 100% come from.
- By reason for the move, single names, full cost against F0: market −9.6%,
  sector −12.3%, idiosyncratic −17.5%, quiet −1.1%. No reason helps.
- Halves, single names, full cost: −41.5% (2014–19), −44.3% (2020–).
- Earnings exit applied where dates exist (from Sep 2020): 47% of
  single-name trades are "earnings unknown".

**Sensitivity, not graded:** with implied volatility 2 points higher at a red
entry and 2 points lower at a green exit, the index funds show +2.3% of width
a trade at full cost, +1.2% over F0 (t 3.7, both halves). Single names stay
at −44%. So on index funds the idea stands or falls on whether implied
volatility really falls on the green day. This test cannot say.

## Test D4 — buy back at 75% captured on a red close, resell on a green one

105,811 events on 117 names, 12,335 independent. Gain of CYCLE over HOLD per
event, share of the original width. Haircut for this shape: median 50% of
credit across the 99 names with 5 or more captured sessions.

| Cost level | CYCLE − HOLD | t |
|---|---|---|
| Full haircut (graded; bar +2%, t 3) | −11.9% | −44.7 |
| Half haircut | −6.5% | −25.4 |
| Commissions only | −1.0% | −4.2 |
| Mid, no cost | +0.76% | 3.5 |
| Placebo at mid (random-walk prices) | +0.7% | — |

- The gain at mid equals what the model shows on prices with nothing in
  them. There is no gain to find before costs.
- No qualifying green day came before expiry in 25% of events. Where a
  spread was resold, it finished in the money 23% of the time.
- No reason for the red day helps: every move label is between −11.3% and
  −12.7% at full cost.
- 73% of events are "earnings unknown".

Not modelled: on a repair or covered position the days with no call spread
carry risk this test does not price.

## What this allows

Per the rules file: both flags keep the label "the owner's stated condition",
with these numbers beside them. The desk goes on recording real quotes for
every flagged cycle and every flagged red-in / green-out candidate; a second
verdict on real bid/ask is due at 30 independent cases. The short-hold lane
is not built (owner-delegated decision of 10 Dec 2026).

## Limits

- No implied-volatility history. The main limit.
- Haircuts are from after-close quotes; the truth is probably between the
  "half" and "full" rows for liquid names.
- Daily closes only; today's survivor list; six related names are one bet.
- NTSK, S and ZS had too few bars and were skipped in D4.
