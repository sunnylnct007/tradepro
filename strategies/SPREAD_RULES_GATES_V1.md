# SPREAD_RULES_V1 — rulebook vs income engine, three rules (pre-registered 5 Dec 2026)

Written and committed BEFORE any result was computed. Owner, 5 Dec 2026, on the
rule differences between the proposed spread rulebook and the income engine:
test them before aligning.

## The three rules under test

| | Rulebook | Income engine today |
|---|---|---|
| R1 exit | hold to expiry (50% take-profit allowed, no stop) | 50% take-profit + close on a close below the 30-day closing low at entry |
| R2 expiry | 21–30 calendar days | the nearest MONTHLY (third Friday) 25–60 days out |
| R3 trend | close > EMA50 and > EMA200 | close > 200-day SMA and > Ichimoku cloud top (`income_spreads.technicals`, the equity trader's cloud) |

## Data and pricing — as IVHV_INDEX_SPREADS_V1 (gates 438f7fe7)

SPY and QQQ daily bars (golden store, adjusted), implied vol = VIX / VXN through
the strangle desk's loader (bar store first, Yahoo fallback; matches IBKR's
series on the 2022–2026 overlap). Black–Scholes, r = 4%, short put at −0.30Δ
on the vol index, long 5% of spot below. Costs 3% of width at entry, 2% more if
closed early. Flat pricing primary; skew σ(K) = σ_atm × (1 + 2 ln(S/K)) as the
sensitivity. Every qualifying day is an entry. P&L in % of width.

Expiry mechanics: the expiry is a real trading date. R2-rulebook = the Friday
(or the last trading day of that week) 21–30 days out nearest to 25 days —
this assumes weekly expiries, which SPY/QQQ only listed from ~2010–2011, so it
is a modelling assumption before then (stated, not corrected). R2-engine = the
last trading day on or before the third Friday of the first month whose
expiry is 25–60 days out.

## Comparisons (each holds the other two rules at the RULEBOOK setting)

- C1 exit: same entries, same strikes; rulebook = hold to expiry, engine = TP50 + 30-day-low stop. Paired.
- C2 expiry: same entry days; rulebook 21–30 days vs engine first monthly 25–60. Paired by entry day.
- C3 trend: different entry days; rulebook EMA50+EMA200 vs engine SMA200+cloud. Compared by monthly block means in months that hold both.
- C0 (reported, graded the same): all three rulebook settings vs all three engine settings.

## Statistics

Monthly blocks of entry dates (entries overlap; no per-trade t). Block diff =
rulebook mean − engine mean in months holding both; t = mean / (sd/√months).

## Grades, per comparison, per symbol, per pricing

- **RULEBOOK BETTER**: block t ≥ 2.0, the diff is positive in each half (calendar midpoint), and the rulebook variant's worst calendar year is no worse than the engine variant's.
- **ENGINE BETTER**: block t ≤ −2.0.
- **NO DIFFERENCE**: anything else.
- INCONCLUSIVE if either side has < 250 entries.

## Decision, fixed now

- A rule moves to the rulebook setting only if it grades RULEBOOK BETTER for
  BOTH SPY and QQQ under BOTH flat and skewed pricing.
- It stays as the engine has it if it grades ENGINE BETTER for both symbols.
- Otherwise NO DIFFERENCE: the engine keeps its rule, and the choice is the
  owner's, with these numbers in front of him/her.

## Limits

- Index only. The engine trades mostly single names, where a no-stop exit
  carries gap and earnings risk an index does not. A pass here is evidence for
  the index, and only an argument for single names.
- Modelled credits from a real implied vol; daily closes; no early assignment.
