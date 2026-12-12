# INDEX_SPREAD_YIELD_AND_EARLY_CLOSE_V1 — pre-registered gates (12 Dec 2026, before any result)

Owner work list of 12 Dec 2026, section A, items 2 and 3, with the owner's
ruling of the same day: run on the data held, label every model figure as a
model, and leave item 1 (iron condor against put spread) until real option
prices exist. Harness: `backtests/studies/index_spread_yield_early_close_v1.py`.
Test only. Nothing goes live from it.

## What is real and what is modelled

- **Real:** SPY and QQQ daily closes (golden bar store); VIX and VXN daily
  closes; the 10-year and 3-month Treasury yields (FRED DGS10, DGS3MO).
- **Modelled:** every option price. Black–Scholes from the VIX/VXN level on
  the day, run twice: flat, and with the put skew of IVHV_INDEX_SPREADS_V1.
  Call prices use no skew, which overstates call credits.
- A figure built only on real data is marked REAL. Anything using an option
  price is marked MODEL.

## Trades (the work list's shape)

- Entry at every daily close, 2007 to the latest bar with a full life ahead.
- Expiry: the week's last trading day 21–30 days out, nearest 25.
- Put spread: short strike at 0.20 delta, long strike 2.5% of spot below.
- Call spread: short strike at 0.15 delta, long strike 2.5% of spot above.
- Strikes come from the VIX/VXN level on the entry day (flat), so they are
  the same in both pricing runs.
- Costs for MODEL P&L: 3% of width to enter, 2% for any exit before expiry.

## Item 2 — yield filter (REAL: graded on cost at expiry)

Conditions known at the entry close:

- `rising`: 10-year yield up more than 25 basis points over 20 sessions.
- `falling`: down more than 25 basis points.
- `inverted`: 10-year minus 3-month below zero.

Measure: **cost at expiry as a share of width** (0 = expired worthless),
which needs no option price. Each condition is compared with all other days,
for the put spread and the call spread, on SPY and on QQQ.

A condition **counts** on a side only if all of these hold on SPY and QQQ:

1. the cost differs from other days by at least 2 points of width;
2. delete-one-year jackknife |t| of 2.5 or more (three conditions and two
   sides are tried; a yield state is a few long episodes, so the block is the
   calendar year, not the month);
3. the same sign in each half (to 2016, from 2017);
4. the same sign and at least 1 point with 2022 removed.

Also reported: the correlation of the 20-session yield change with cost; the
MODEL P&L in each state.

The other agent's rough check found no predictive power (correlation +0.10).
The prediction recorded here is the same: no condition counts.

## Item 3 — early-close rule (MODEL)

Rule: close the spread at the first daily close where the profit left
(the spread's current value) is less than 15% of the risk left (width minus
current value). Compared with holding the same trades to expiry.

The rule **passes** only if, on SPY and QQQ, in both pricing runs:

1. its mean P&L per trade is higher than holding, with a monthly-block t of
   2.5 or more;
2. it is higher in each half;
3. its worst calendar year is no deeper than holding's.

The owner's price rule is reported for both: mean credit ÷ mean cost paid
(1.5 or more wanted), full history and each half.

Also reported: share of trades closed early, mean day of exit, and the same
comparison per day at risk (capital is freed earlier).

A placebo on random-walk prices at constant volatility is run first. Holding
and the rule must differ by less than 0.5% of width before costs there.

## Model check (reported, not graded)

The captured SPY and QQQ chains (late November 2026 on) are compared with the
model on the same day, strikes and expiry: real credit at mid and at
bid/ask against the model credit, flat and skew. The count of days is stated.
A few weeks in one market cannot validate a 20-year model; it can only show
a gross error.

## Limits stated before the result

- Item 3 and every P&L are model results. A clear failure is believable; a
  narrow pass is not, and would be reported as a lead.
- Daily closes only; early assignment ignored; index funds only.
- Entries overlap heavily. Blocks (year, month) are used for every t.

Nothing in this file changes after the run. Corrections go in a result file.

## Amendment 1 — 12 Dec 2026, after the placebo, before any real data

The placebo did not meet its registered limit. On 16 random-walk paths priced
at their true volatility, closing early showed +0.87% of width over holding
before costs on put spreads (standard error 0.22) and +0.54% on call spreads
(0.31), where the true difference is zero. One 20-year path alone varies by
about ±0.9 (puts) and ±1.2 (calls).

Cause: the model counts calendar days to expiry while prices move on trading
days, so close to expiry the model prices the spread a little too cheaply and
the rule buys it back at that price. The pricing is left as it is, because it
is the pricing of every earlier index study, and the bar is raised instead:

- item 3 passes only if the early-close rule beats holding by **at least 2%
  of width per trade after costs**, on top of the three registered checks.
  A difference under 2% is reported as "inside the model's own error".

Item 2 is unaffected: it is graded on real closes only.
