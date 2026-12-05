# SPREAD_RULES_V1 — RESULT (5 Dec 2026): no rule moves automatically; the exit is a trade-off for the owner

Gates: `SPREAD_RULES_GATES_V1.md` (d42d33f6, wording fix before the run).
Code: `tradepro_strategies/spread_rules.py`. SPY 2007-05 → 2026-12, QQQ
2006-10 → 2026-12; VIX/VXN as implied vol; ~3,350 / ~3,490 entries per variant.
P&L in % of spread width per trade, after costs. Flat pricing shown; skewed
pricing gives the same grades.

## R1 exit — hold to expiry (rulebook) vs 50% take-profit + 30-day-low stop (engine)

| | SPY | QQQ |
|---|---|---|
| mean per trade, rulebook / engine | **+2.9% / −1.0%** | **+2.5% / −1.1%** |
| win rate, rulebook / engine | 84% / 87% | 83% / 87% |
| block t (need ≥ 2.0) | 2.10 (skew 2.29) | 2.47 (skew 2.73) |
| diff in each half | +1.4 / +3.0 | +1.0 / +4.6 |
| worst year, rulebook / engine | 2022 −45% / 2022 −33% | 2022 −72% / 2022 −51% |
| grade | NO DIFFERENCE | NO DIFFERENCE |

Holding to expiry earns about 3–4 points of width more per trade, and the
engine's exit LOSES money on average. But it misses "rulebook better" on the
pre-registered worst-year test: in 2022 holding lost more. The stop wins more
often (87% vs 84%) and loses less in the worst year, and pays for that every
other year. A genuine trade-off, so per the gates: the engine keeps its rule
and the choice is the owner's.

## R2 expiry — 21–30 days (rulebook) vs first monthly 25–60 days (engine, avg ~40 days)

Mean +2.9% vs +3.4% (SPY), +2.5% vs +3.6% (QQQ); block t −1.09 / −1.37.
NO DIFFERENCE. The longer monthly earns a little more per trade (and per
trade, not per day held); the shorter one had a milder worst year on SPY.

## R3 trend — EMA50 + EMA200 (rulebook) vs 200-day SMA + cloud (engine)

The two filters pick almost the same days (SPY 3,350 vs 3,333). Block t 0.74 /
−0.81. NO DIFFERENCE — the choice does not matter.

## C0 — all three rulebook settings vs all three engine settings

SPY: RULEBOOK BETTER (+3.3 points, t 3.09, worst year 2022 −45% vs 2008 −81%).
QQQ: t 2.23, both halves positive, but worst year worse (−72% vs −46%) → NO
DIFFERENCE. Not on both symbols → no automatic change. Nearly all of the
package difference is R1, the exit.

## Decision (as fixed in the gates)

No rule meets "rulebook better on both symbols under both pricings". The
engine keeps all three. R1 goes to the owner with these numbers:

- **Hold to expiry**: about +3 points of width more per trade on average over
  20 years; worst year deeper (2022: −45% SPY, −72% QQQ per trade that year).
- **Keep the stop**: loses ~1 point per trade on average; worst year shallower.
- A third option, not tested here: hold to expiry with smaller size, so the
  2022-type year is absorbed by sizing rather than by a stop. It would need its
  own pre-registration.

R2 and R3 can follow the rulebook or stay; the data does not separate them.

## Limits

Index only. A no-stop exit on single names adds gap and earnings risk an index
does not have. Modelled credits from real implied vol; daily closes; weekly
expiries assumed before they were listed (~2010–11).
