# RED_GREEN_TIMING_V1 — pre-registered gates (10 Dec 2026, before any result)

## Question

The owner's working rule: sell put credit spreads at the close of a red day,
sell call credit spreads at the close of a green day. The desk labels it "the
owner's stated condition, not a tested signal".

1. Does the rule beat entering on any day?
2. Does the answer depend on why the stock moved: its own move, or a move
   shared with its sector or the index?

Owner spec of 10 Dec 2026. Test only: nothing goes live from this result, and
any rule change needs owner approval.

Owner rulings, 10 Dec 2026, before any result: the graded measure is the cost
at expiry, not a credit (accepted); mined filters need a block t of 3, or 3.5
for a pair (accepted).

## Data

- Stocks: the spread-candidates universe on the run date. Index and sector
  funds, tested as underlyings in their own right and used as each stock's
  reference: SPY, QQQ, IWM, SMH, XLK, XLV, XLF, XLE, XLY, XLP, XLI.
- Each stock is paired with its sector fund from the one symbol→ETF map
  (`sector_rs`).
- Period: entries from 2014-01-02 to the last date with a full life ahead.
  Halves: 2014–2019 and 2020–latest. A name enters when it has 252 sessions
  of bars.
- Golden bar store, raw closes for the price path. Any name not yet in the
  one price convention on the run date is named in the result.

## Trades

- σ is the stock's 20-session daily volatility at the entry close, scaled to
  the trade's life (× √sessions).
- Put spread: short strike 0.85σ below the entry close, long strike a further
  0.5σ below. Call spread: the mirror above.
- Life: 20 sessions (inside the spec's 21–35 calendar days).
- Entry at the close of the signal day. Every feature uses data up to and
  including that close only.

## What is graded: the cost, not an invented credit

The store holds days of single-name option quotes, not years, so there is no
real credit to book for a 2014–2026 trade. A model credit priced off trailing
volatility would be the same number in every variant to within noise, and
would say nothing about the one thing a red day changes in the option market:
the price of the put.

So the graded measure is the **cost at expiry as a share of width** (0 = the
spread expired worthless, 1 = full width lost). It is the credit a trade
needs to break even, it needs no option price, and it is the measure
`spread_check` already uses. A variant is better when its cost is lower.

Reported beside it, never graded:

- a model credit (Black–Scholes at the 20-session volatility, no skew), at
  mid and with a quoted-spread haircut, less IBKR tiered commissions per leg;
- the "stop at 3× the credit" exit on that model credit, marked at daily
  closes;
- real credits from the chain store for entries since the capture began,
  as a count and a table, with no statistic.

## Entry variants

| Id | Entry condition |
|---|---|
| A | any day (baseline) |
| B | puts: the stock closed below its prior close. Calls: above it |
| C | B, and the stock's 1-day return differs from its sector fund's by at least 1σ (daily), with the sector fund's own move under 0.5σ |
| D | B, and the sector fund moved at least 1σ (daily) in the same direction |
| E | B, with the sector fund at least 8% below its 20-session high (the `selloff_playbook` S2 definition) |

The spec's "sector ETF itself flat" was cut off mid-sentence; 0.5σ is the
value fixed here.

## Features recorded on every trade

Market label and sector label (the desk's `trend_of`, six states: up,
pullback, neutral, mixed, bounce, down — from the close against its
20/50/200-day averages and their slopes; the spec's "range" is `neutral` and
`mixed` here); stock against sector over 5 and 20 sessions; 60-session correlation
and beta to the sector fund and to SPY; the stock's trend label, RSI(14) and
distance from its 50- and 200-day averages; 30-session volatility against its
own 252-session median; earnings inside the life where the store has the
date; cost at expiry; full-loss flag; short strike touched.

Not available, and recorded as missing rather than estimated: implied
volatility rank for single names; CPI, FOMC and jobs days before the events
calendar's first date.

## Grading

All statistics on the difference in cost against A **for the same name**
(B minus A within each stock, then pooled), so a name that always costs more
does not pass for a timing effect. t is a calendar-month block t: one
observation per month, the month's mean difference.

- **Rule B ADDS EDGE** on a side if its cost is lower than A's by at least
  2% of width, with a block t of 2 or more, and lower in both halves.
- **C, D, E** are each graded the same way against B (does the reason for the
  move matter), and against A.
- **A filter counts** if splitting B's trades on it lowers cost by at least
  2% of width with a block t of 3 or more for a single feature and 3.5 or
  more for a pair, in both halves. The owner's spec said t of 2. It is raised
  here because about 14 features and 90 pairs are tried, and at t of 2 several
  would pass by chance. The count passing at t of 2 is also reported, beside
  the number expected by chance.
- Any cell with fewer than 30 independent trades (non-overlapping per name)
  is shown and flagged, and cannot pass.
- Market label × sector label is reported as a grid over the six states,
  collapsed to up / not up where cells are thin.

What each outcome does:

- B ADDS EDGE: the desk's label for the timing condition may change from
  "stated, not tested" to the measured saving, after owner review.
- B does not add edge: the label says so, with the number. The owner may
  still use the rule; it is shown as a preference.
- A passing filter is proposed to the owner as a warning or a ranking input.
  Nothing blocks a trade on this test.

One verdict line per side: "Rule B adds / does not add edge; best condition
is …".

## Known limits, stated before the result

- **No option-price history.** A red day lifts put prices. This test can show
  whether the *risk* after a red close is lower; it cannot show whether the
  *credit* is richer. If cost is the same after red closes and any day, the
  rule may still pay through a larger credit, and only the forward capture can
  show that. The result says which of the two it measured.
- **Survivor list.** Today's names all survived. That lowers the cost of every
  put variant alike; only differences between variants are graded. Membership
  as it was at the time is not held.
- **Hold to expiry on daily bars.** The 3× stop is modelled on a model credit
  and daily closes, and is not graded.
- **Earlier results.** Puts sold into a sector sell-off were assigned more
  often (`selloff_playbook` S2, 10 Nov 2026), and none of 26 sector/index
  readings beat holding (`CORRELATED_WARNING_V1`, 5 Dec 2026). Variant E
  repeats the S2 condition on spreads; a different answer here would need
  explaining, not celebrating.

## Amendment 1 — 10 Dec 2026, before any result

The owner's repair-scanner and news-tag spec arrived after this file was
written and before anything was run. It adds three things to this test.

**Move label on every entry day** (the spec's B2; replaces nothing above, C
and D stay as defined). σ here is the name's 20-session ATR as a share of
price. β is the 60-session beta. Labels, first that applies:

1. `quiet`: the stock's move is under 0.5σ.
2. `idiosyncratic`: the stock's move less β × its sector fund's move, and less
   β × SPY's move, are both at least 1σ in size.
3. `sector`: the sector fund moved at least 1 of its own σ in the stock's
   direction.
4. `market`: the stock's move less β × SPY's move is within 0.5σ.
5. `unlabelled`: none of the above. Counted and shown.

**News status** (`one_off` / `unresolved` / `none_found`, the spec's B3
keyword set) is attached only where the news store has a headline history for
that name and day. The result states the coverage rate. Any split on news
status is graded only where coverage is 70% or more of the red-day entries in
the cell; below that it is shown as "coverage too thin" with the number.

**Added question:** do put spreads opened on `market` red days with
`none_found` beat those opened on `sector` red days with `unresolved`, by at
least 2% of width in cost, with a block t of 2 or more, in both halves? If
news coverage is too thin, the same question is graded on the move label
alone (`market` against `sector` + `idiosyncratic`) and the verdict says the
news half was not testable.

**Variant F** (red in, green out) is defined in
`CYCLE_AND_SHORT_HOLD_GATES_V1.md`.


## Amendment 2 — 10 Dec 2026, AFTER a first run, because the first run's grading was wrong

Stated plainly: this changes the grading after a result had been seen. The
reason is a placebo, not the result.

**What happened.** The first run compared a variant's trades with the any-day
trades of the same name **in the same month**. It reported that call spreads
after a green close add edge (t = −19) and showed a put-side saving at
t = −13. The same code on simulated random-walk prices, which hold no timing
effect by construction, reported the same saving (1.7% of width, t = −19).
Inside one month the red days are the lower closes, measured against a later
path the other days share; the comparison uses how the month turned out.
That result is discarded and is not quoted anywhere.

**The grading used instead.** Each trade's cost is taken against its own
name's all-day mean (so a dearer name still cannot pass for a timing effect).
The variant's mean and the baseline's mean are then taken over trades, never
inside a month. t is a delete-one-month jackknife: trades sharing a month are
one block. Thresholds are unchanged: 2% of width, t of 2 (rule), 3 (single
filter), 3.5 (pair), lower in both halves, 30 independent trades.

**Placebo, kept as a unit test.** On six random-walk universes the corrected
grading gives B, C and D differences within ±0.9% of width and t between −2.3
and +1.9.

**Two limits the placebo exposed, which the result must state:**

1. **Variant E and any market-wide state** (a sector sell-off, a market trend
   label) is a few episodes repeated across every name. The monthly t
   overstates the evidence: E reached t = −9 on placebo data. E and
   market-label cells are reported and marked unverified; they cannot pass.
2. **Strikes are set in units of the last 20 sessions' volatility.** A
   condition that selects a volatile stretch moves the strike away from the
   price and lowers cost by construction. A robustness run with strikes set
   from 252-session volatility is reported beside the registered run. A
   result that changes sign between the two is an artefact of the strike
   rule, and is called that.
