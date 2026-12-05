# CORRELATED_WARNING_V1 — pre-registered gates (5 Dec 2026, before any result)

## Question

The owner, 5 Dec 2026: no single fixed rule works all the time; the key is to
find the trend quickly by reading sector, index, futures and option pricing
together with the stock; finding it quicker does not mean acting straight away
("like a stop loss, if we do not handle it properly it will fire many times");
a stock could have been sold and bought back instead of held through a sell-off.

Three questions, each graded separately:

1. **Warning** — before a stock's large drop, was a reading from its sector,
   the index, futures or option pricing already on?
2. **Information** — after a reading turns on, does the stock do worse than
   that same stock usually does?
3. **Acting** — would selling on the reading and buying back when it clears
   have beaten holding?

## Data

- Stocks: the spread-candidates universe today, names with at least 5 years of
  daily bars. Each stock is paired with its sector ETF from the one
  symbol→ETF map (`sector_rs`). A stock whose ETF has under 5 years of bars
  uses the ETF's available history only.
- Index: SPY. Sector breadth: XLK, XLF, XLE, XLV, XLI, XLY, XLP, XLU, XLB.
- Option pricing: VIX and 3-month VIX (index level; labelled fallback source).
- Futures: the SPY open against the prior close, which is the overnight
  futures move as a stock holder meets it.
- Period: 2007 to the latest bar. Halves split at the midpoint date.
- Golden bar store first; any Yahoo series is named in the result.

## Readings (state at each daily close)

| Family | Id | On when |
|---|---|---|
| Sector | SEC50 | sector ETF close below its 50-day average |
| Sector | SEC20 | sector ETF close below its 20-day average |
| Sector | SECREL | sector ETF 20-day return at least 3 points behind SPY's |
| Index | IDX50 | SPY close below its 50-day average |
| Index | BREADTH | fewer than half of the nine sector ETFs above their 50-day average |
| Options | TERM | VIX above 3-month VIX |
| Options | VOLUP | VIX at least 1.25× its 63-day median |
| Options | VOLJUMP | VIX up at least 20% over 5 sessions |
| Futures | GAP | SPY opened at least 1% below the prior close in the last 3 sessions |
| Stock | OWN50 | the stock's close below its own 50-day average (baseline) |
| Correlated | ANY2 | at least 2 of the 4 families on (Sector = SEC50, Index = IDX50, Options = TERM or VOLUP, Futures = GAP) |
| Correlated | ANY3 | at least 3 of the 4 families on |
| Correlated | ANY2+OWN | ANY2 and OWN50 together |

Each reading is run two ways: **raw** (on the first day) and **confirmed**
(on only after 3 sessions in a row; off only after 3 sessions in a row off).
13 × 2 = 26 variants.

## Measures

- **Drop**: a stock's close at least 15% below its highest close of the prior
  63 sessions. The peak is that high; the trough is the lowest close before
  the stock next makes a 63-session high. One drop per peak.
- **Warning**: for each drop, the first day from 5 sessions before the peak
  on which the reading is on, and what share of the peak-to-trough fall was
  still ahead on that day. A reading that is on more than 60% of all days is
  reported as "always on" and cannot pass the warning grade.
- **Information**: the stock's return over the 20 sessions after each day a
  reading turns on, minus that stock's average 20-session return over all days.
- **Acting**: sell at the next open after the reading turns on, buy back at
  the next open after it turns off, 0.10% cost each side, cash earns nothing.
  Compared with holding, as an equal-weight portfolio of every stock,
  rebalanced monthly. Also reported: round trips per stock per year, and the
  share of round trips where the buy-back price was below the sale price.

## Grading

- **WARNS** if, for at least 60% of drops, the reading was on with at least
  half the fall still ahead, and it is not "always on".
- **INFORMS** if the information measure is negative with a calendar-month
  block t of −2.5 or lower, and negative in both halves.
- **ACT** if the acting portfolio's monthly return beats holding with a
  calendar-month block t of 2.5 or higher, the difference is positive in both
  halves, and its worst peak-to-trough loss is shallower than holding's.
- **SOFTENS** (not ACT) if its worst peak-to-trough loss is at least a quarter
  shallower than holding's and it gives up no more than 2 points of annual
  return.

What each outcome does:

- ACT: the reading may be proposed to the owner as an exit-and-rebuy rule,
  after a point-in-time re-run. Nothing is automated by this test.
- WARNS and INFORMS together, or SOFTENS: the reading is shown on the desk as
  a warning with its measured false-alarm rate beside it.
- Anything else: not shown as a warning. It may appear only as a plain fact.

t of 2.5 rather than 2 because 26 variants are tried.

## Known limits, stated before the result

- **Survivor list.** Today's names all recovered from every past drop. That
  flatters holding and buying back alike, so absolute returns here are not to
  be trusted; only the difference between a rule and holding is graded. An ACT
  grade needs a point-in-time re-run before any use.
- **No stock-level option history.** The store holds weeks of single-name
  option quotes, not years. Option pricing here is index-level only.
- **Daily bars.** Sales and buy-backs at the next open; no intraday reaction.
- **Overnight futures** are read from the index open, not from a futures tape.
