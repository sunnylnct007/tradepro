# Intraday rules 2 and 7 in bear tapes — pre-registered (4 Dec 2026)

Written BEFORE the backfilled bars were read. Harness:
`backtests/studies/intraday_bear_gate_v1.py`. Not edited after the run;
corrections go in a result file.

## Why

TECHNICAL_SHORTS_V1 (18 Nov) found rules 2 and 7, gated on SPY's prior close
below its 200-day, positive but on 29 and 28 trades: the 5m store started
Aug 2024 and held 55 bear sessions. The forward record (SHADOW_BOOKS_V1) is
accumulating them at about 15 trades a month. On 4 Dec IBKR was measured
serving 5m back to Jan 2016, and the 31 names below were backfilled
2016-01 → 2024-07 (each from its listing). That window holds the 2016,
Q4 2018, 2020 and 2022 bear tapes.

## Rules (verbatim: `tradepro_strategies/intraday_shadow.py`, unchanged)

* **Rule 2**: gap down ≥ 2%; 10:00–11:25 a 5m close below the 09:30–09:55 low,
  below session VWAP, QQQ below its VWAP; short at that close; stop +1.5%,
  target −1.5%, else flat at the close; at most 2 a day.
* **Rule 7**: 09:30 candle volume ≥ 2× its 20-session average; long on a close
  above its high (up candle) / short below its low (down candle); stop at the
  other end; else flat at the close. Both sides, as in the forward record.
* $10,000 a trade, 0.06% round trip, fills at the 5m close (the rules' model).
* **Gate**: the PRIOR session's SPY close below its 200-day SMA (daily store),
  exactly as `shadow_books.intraday_gate`.

Universe: the 29 names in `universe/intraday_shadow.json` (today's list).
Sessions: every complete session held for each name, 2016-01-04 → 2026-12-03.

## Pass mark, per rule (gated trades only). ALL must hold

1. n ≥ 150.
2. Mean ≥ +0.15% a trade after costs (the forward record's pass mark).
3. t ≥ 2.5.
4. Positive in both halves (trades split in two by date).
5. No single calendar year supplies more than half the gated total P&L. The
   edge must not be one crash.

Reported, not graded: the ungated record of the same rule over the same
years (does the gate add anything?), rule 7 split long/short, results by
bear episode and by year, and bar coverage per name.

A pass earns rule placement on PAPER with orders (owner decision). A fail
closes the rule. The forward record keeps running either way.

## Known biases, stated before the run

* **Survivorship and selection**: the 29 names are 2026's most-traded
  momentum names, picked with hindsight. That flatters rule 7 longs and works
  against every short. It cannot be removed with this universe.
* Names listed after 2016 (ARM, GEV, SNDK, PLTR, ...) add trades only from
  listing; the early bear tapes rest on the older names.
* Fills at the 5m close are optimistic for a real stop order in a fast tape.
