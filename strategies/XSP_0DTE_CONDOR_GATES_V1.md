# XSP_0DTE_CONDOR_V1 — an intraday, defined-risk short condor on the S&P 500, low-volatility days only (pre-registered 8 Dec 2026)

Committed BEFORE any run. A port of the intraday short strangle
(`SHORT_STRANGLE_GATES_V1.md`) to a structure with a known maximum loss.
Harness (to be written against this file): `backtests/studies/xsp_0dte_condor_v1.py`.

## The question

Does a short iron condor on same-day S&P 500 options, opened mid-morning on
low-volatility days and closed before the bell, make money after costs?

## The largest weakness, stated first

**Every option price in this study is modelled. TradePro holds no historical
same-day option quotes.** Same-day prices depend heavily on the skew and on
how implied volatility moves during the session, and both are assumptions
here. So:

* a PASS means "passes under this pricing model and its harsher variant". It
  earns 60 sessions of capturing real same-day quotes and a re-score against
  them. It does not earn money, paper or real.
* a FAIL under the base model is a fail.

## Data

* **Index path**: SPY 5-minute bars from the golden store (from January
  2016), used as the index at one-tenth scale — XSP trades at about SPY's
  price. Regular session only, 09:30–16:00 New York.
* **Volatility**: VIX and VIX1D daily closes (Yahoo, labelled). Neither is in
  the bar store today; the harness fetches and caches them and reports the
  date range it got.
* **Events**: FOMC and CPI dates from the market calendar.

## Windows

* **Primary: May 2022 → latest session.** Same-day expiries exist every
  weekday from then.
* **Secondary: January 2016 → April 2022, Monday, Wednesday and Friday
  only** (the expiries that existed). Reported, no gate.

## The trade

| | |
|---|---|
| Filter | the previous session's VIX close is below the median of the 20 closes before it. Variant: the same test on VIX1D (from its first date). Trailing data only |
| Entry | the 10:30 New York bar's close |
| Expected move | spot × (VIX1D ÷ 100) ÷ √252 × √(330 ÷ 390): the part of the day still to run. VIX in place of VIX1D before VIX1D exists |
| Short strikes | spot ± k × expected move, rounded to the nearest $1; k = 0.8, 1.0, 1.2 |
| Wings | $1.00, $1.50, $2.50 beyond each short strike (on SPX: $10, $15, $25) |
| Exit | the 15:45 bar's close; or the first 5-minute close at which the condor costs 2× the credit to buy back |
| Days skipped | half sessions; a day with fewer than 70 of its 78 bars |

**Primary cell — the only one the gates are read on: VIX filter, k = 1.0,
$1.50 wings.** All 9 strike × wing cells, both filters, and the unfiltered
version are reported.

## Pricing

* **Model**: Black-Scholes on each leg; time to expiry = minutes to 16:00 ÷
  (252 × 390) of a year; rate 4%.
* **Volatility at the money**: VIX1D ÷ 100 at the previous close (VIX before
  VIX1D exists), held through the session.
* **Skew**: put volatility = at-the-money × (1 + 0.06 × percent out of the
  money); call volatility = at-the-money × (1 − 0.02 × percent out of the
  money), floored at 0.8 × at-the-money.
* **Fills**: every leg at mid minus half the bid/ask spread on the way in,
  mid plus half on the way out; spread $0.05 a leg, or 10% of the leg's mid
  if larger.
* **Costs**: $1.00 a contract a leg, each way. A leg bought back for under
  $0.05 at 15:45 is left to expire and pays no exit cost.

**Harsh variant**, same trades:

* at-the-money volatility × 0.85 on entry (less credit collected);
* during the session, volatility rises 3 points for each 1% the index is
  below its 10:30 level (the short put gets dearer when it matters);
* bid/ask spread $0.10 a leg, or 20% of mid if larger.

## Gates

Primary cell, primary window, after costs. P&L per trade in dollars per
one-lot condor.

| # | Test | Pass |
|---|---|---|
| C0 | Trades | ≥ 300 |
| C1 | Mean per trade | > 0 |
| C2 | t-statistic of the monthly means | ≥ 2.5 |
| C3 | Mean positive in each half of the window, split by date | both |
| C4 | Worst single day no larger than 1.5 × the average monthly gain | true |
| C5 | No single month contributes more than 30% of the total | true |
| C6 | C1 and C3 still hold under the harsh variant | true |

C6 is added to the gates as proposed, because the prices are modelled. C4
and C6 carry the study: a short-premium trade wins most days under almost
any assumption, so C1 alone is not evidence.

## Reported, no gate

By VIX level (thirds); by weekday; FOMC and CPI days in vs out; the share of
days stopped at 2× credit and what those days cost; the worst 10 days with
dates; the largest loss as a multiple of the wing width (it must never exceed
the width less the credit — a check on the harness, not on the strategy);
the secondary window; the unfiltered version beside the filtered one.

## Limits

1. No real option prices (above).
2. The index path is 5-minute closes. A move through the stop inside a bar is
   exited at that bar's close, so the modelled stop is kinder than a resting
   order in a fast market and harsher than one that fills at its trigger.
3. Volatility is one number a day. The harsh variant is the only stand-in for
   an intraday volatility spike.
4. Cash-settled, European-style index options are assumed: no early
   assignment and no pin risk in shares.
5. The earlier strangle study found the low-volatility filter did not raise
   the average, it cut the tail. The same is expected here; the condor's
   wings already cap the tail, so the filter may add little. The unfiltered
   comparison is there to show it.

## Prediction, recorded before the run

C1 passes under the base model and C6 is the gate most likely to fail: at
one-day expiry a 15% cut in credit and a doubled bid/ask spread is most of
the margin on a $1.50-wide condor. C4 is the next most likely.

## What follows

* All gates pass → capture real same-day XSP quotes at 10:30 and 15:45 for 60
  sessions; pre-register the re-score against them before reading any.
* C1, C2 or C3 fails → closed.
* Only C6 fails → recorded as "an artefact of the pricing model until real
  quotes say otherwise"; the capture above may still be worth its cost, and
  that is the owner's decision.

Nothing in this file changes after the run. Corrections go in a result file.
