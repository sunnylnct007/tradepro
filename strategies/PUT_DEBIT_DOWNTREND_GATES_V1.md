# PUT_DEBIT_DOWNTREND_V1 — pre-registered gates (12 Dec 2026, before any result)

Owner hand-over of 12 Dec 2026 (another agent's spec). That agent's run: QQQ,
January 2018 to 11 December 2026, put debit spreads opened below the 200-day
average. Its own finding: the result rests on 2022 and fails with 2022
removed. The request here: the same test over 2006–2026, by episode, with and
without any single episode. Harness: `backtests/studies/put_debit_downtrend_v1.py`.
Test only. Nothing goes live from it.

## Data

Golden daily bars for QQQ, SPY and SMH, close × adjustment factor, first bar
(QQQ and SMH January 2006, SPY August 2006) to 11 December 2026. The 200-day
average needs 200 sessions, so entries start in late 2006 (SPY mid-2007).
2008 is inside the sample.

## Trade

- Gate: the fund's own close below its own 200-day simple average at the
  entry close. (The spec's four-input stress score is not defined in the
  hand-over and is not tested.)
- Put debit spread bought at the entry close: long strike at the close,
  short strike 10% below (primary) and 7% below; expiry 20 sessions
  (primary) and 40 sessions later.
- Measure: **payoff at expiry as a share of width**, the largest debit that
  still breaks even. No option price is used; none is held for these years.

## Episodes

A downtrend episode is a run of gate-on days; runs separated by fewer than
20 gate-off sessions are one episode. Each episode is one block.

## Reported

All days, gate-on days, gate-off days; each half (to 2016, from 2017); each
episode with its dates, entries and mean payoff; the gate-on mean with each
single episode removed; non-overlapping entries (one per life); share of
entries that pay anything.

## Pass (QQQ and SPY each; SMH reported)

The gate-on payoff must exceed the all-days payoff by at least 5 points of
width:

1. over the full sample, with a delete-one-episode jackknife t of 2 or more;
2. in each half;
3. with the largest episode removed (largest = most entries), and with the
   episode that contributes most removed.

A pass here says only that the break-even debit is higher in a downtrend. It
does not say the trade pays: put prices rise in sell-offs, and the real debit
is not known. That half needs captured chains at bid/ask across 12
independent expiries and is not part of this run.

Nothing in this file changes after the run.
