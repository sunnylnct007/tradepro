# CYCLE_AND_SHORT_HOLD_V1 — pre-registered gates (10 Dec 2026, before any result)

Owner spec addendum of 10 Dec 2026, extending `RED_GREEN_TIMING_GATES_V1.md`.
Two tests. Test only: nothing is placed, and no flag on the desk is called
"tested" on the strength of these results alone (see "What a pass allows").

Owner ruling, 10 Dec 2026, before any result: both tests run as model results
(accepted), since bid/ask history is not held.

## The limit that shapes both tests

Both ideas make their money from the option being repriced over a few days:
a spread bought back cheaply on a red day and resold dearer on a green one, or
a put spread sold on a red close and closed on the next green close. The
spec asks for results "at bid/ask".

The store holds days of single-name option quotes, not years. So for
2014–2026 there is no bid, no ask, and no record of how much implied
volatility rose on the red day or fell on the green one. That last part is
most of the claimed edge, and it cannot be measured from history we hold.

What follows therefore grades two things and labels each:

- **MODEL-FREE:** what the stock did between the entry and the exit day. No
  option price is involved.
- **MODEL:** the spread priced by Black–Scholes at the stock's 20-session
  volatility, the same volatility at entry and exit, less a cost haircut. This
  measures the part of the P&L that comes from the stock's move and from time
  passing. It leaves out any change in implied volatility.

The result states, in its first line, that it is a model result. Only quotes
captured going forward, or bought option history, can settle the rest.

## Cost haircut (fixed before the run)

For each name: the median of (mid − natural) ÷ mid for put spreads and call
spreads of the tested shape in the captured chain store, measured before the
run and written into the result. Each trade pays it once on the way in and
once on the way out, plus IBKR tiered commissions per leg. A name with fewer
than 5 captured sessions uses the median across the tested names, and is
flagged.

## Common settings

- Golden bar store, daily bars, raw closes. Entries from 2014-01-02; halves
  2014–2019 and 2020–latest. A name enters when it has 252 sessions of bars.
- Red day: close below the prior close. Green day: close above it.
- Every feature uses data up to and including the entry close only.
- Earnings dates from the store's earnings calendar. A trade is closed at the
  last close before an earnings date, and no trade is opened with fewer than 2
  sessions to one. Where the calendar has no date for a period, the trade is
  kept and flagged "earnings unknown".
- Reason for the move. News as it was read on the day is not held for the
  past. The split is therefore: **own move** (the stock's 1-day return differs
  from its sector fund's by at least 1σ daily), **shared move** (it does not),
  and **earnings window** (within 2 sessions after an earnings date). The
  spec's "news-free vs news-driven" maps to shared vs own + earnings window.
  This is a proxy, and the result says so.
- t is a calendar-month block t: one observation per month.
- Any cell with fewer than 30 independent trades is shown, flagged, and cannot
  pass.

## Test F — short-hold put spreads, red in / green out

Names fixed by the owner: MU, SNDK, STX, WDC, AMD, NVDA, with SPY and QQQ as
the control. A name with a short listed history is tested on what exists and
flagged.

**Trade.** At a red close with a shared move: sell a put spread expiring 21
sessions out. Short strike: the highest strike at or below the lower of
(close − 1 × ATR(14)) and the 20-session low. Width: 2 strike steps. Strike
step: $5 above $200, $2.50 from $50 to $200, $1 below $50; $5 for SPY and QQQ.

**Exit, first that applies.**
1. Stop: model value at a daily close reaches 2× the credit (3× for SPY, QQQ).
2. Last close before an earnings date.
3. First green close where model value ≤ credit − (round-trip haircut + $0.10).
4. Otherwise the next green close after that.
5. Expiry.

**Compared with, on the same names:**
- F0: the same spread sold at **any** close, same exits.
- FH: the same red-close entry, held to expiry (stop and earnings exit kept).

**Reported:** net model P&L per trade in dollars and as a share of width;
average hold in sessions; stop-hit rate; share with no green close within 5
sessions; each split by shared / own / earnings-window entry days and by
half. Model-free beside it: the stock's return from entry close to exit close.
Sensitivity, not graded: the same run with implied volatility 2 points higher
at a red entry and 2 points lower at a green exit.

**F ADDS EDGE (MODEL)** if net model P&L per trade as a share of width beats
F0 by at least 1% of width, with a block t of 2 or more, in both halves, on
the six single names pooled within name. SPY and QQQ are graded separately as
the control. It must also beat FH per day of capital at risk, or the verdict
reads "red entry helps; the early exit does not".

## Test D4 — cycling a mostly-captured call spread against holding it

Universe and call spread as in `RED_GREEN_TIMING_GATES_V1.md` (short strike
0.85σ above the entry close, long a further 0.5σ, 20-session life), opened on
a green close.

**Event:** the first red close on which the spread's model value is at or
below 25% of its opening credit (75% captured), with at least 5 sessions left.

- **HOLD:** do nothing; the spread runs to expiry.
- **CYCLE:** buy it back at that close. On the next green close before expiry
  where the close is within 2% under its 20-day or 50-day average, sell a new
  call spread of the same construction from that day's close and volatility,
  expiring on the original date, and hold it to expiry. If no such day comes,
  the position stays closed.

**Reported:** net model gain of CYCLE over HOLD per event, after two haircuts
and commissions; the share of events where no qualifying green day came
before expiry; the share where the resold spread finished in the money; each
split by shared / own / earnings-window red days and by half.

**CYCLE ADDS EDGE (MODEL)** if its net gain over HOLD is positive by at least
1% of width, with a block t of 2 or more, in both halves.

Not modelled, and named in the result: on a repair or covered position the
call spread exists to offset another leg, so the days spent with no call
spread carry risk this test does not price.

## What a pass allows

- A pass on either test moves the flag's label from "the owner's stated
  condition" to "passes on a price model without implied-volatility change;
  forward quotes being collected". It does not read "tested".
- A fail is shown with its number. The owner may still use the rule; it is
  shown as a preference.
- Either way the desk starts recording real quotes for every flagged cycle and
  every flagged red-in / green-out candidate, so a second verdict on real
  bid/ask can be given once 30 independent cases exist.

## Known limits, stated before the result

- No implied-volatility history for single names (above). This is the main
  limit, not a footnote.
- Daily closes only: the stop is checked once a day; a gap through it books
  the loss at the close.
- Survivor list: the six names all survived and rose over the period, which
  flatters every put variant alike. Only differences are graded.
- Six names from two closely related industries are one bet repeated, not six
  independent ones. The block t is by month for that reason, and the result
  gives the number of independent months alongside the trade count.
- Earlier result: puts sold into a sector sell-off were assigned more often
  (`selloff_playbook` S2, 10 Nov 2026). Test F holds for days, not to expiry;
  a different answer needs explaining.

## Amendment 1 — 10 Dec 2026, before any result

From the owner's repair-scanner and news-tag spec, received after this file
was written and before anything was run:

- **Reason for the move** uses the move label of
  `RED_GREEN_TIMING_GATES_V1.md` Amendment 1 (`market`, `sector`,
  `idiosyncratic`, `quiet`, `unlabelled`) in place of the own / shared split
  above. Test F enters on `market` and `sector` red days; the others are run
  and shown beside it. The earnings window stays as defined.
- **Control group** for Test F is SPY, QQQ and IWM.
- **Stop.** The earlier spec says 3× the credit for every name; the later
  addendum says 2× for single names and 3× for index funds. The later one is
  graded. The 3× stop on single names is run and reported beside it.
- **The owner's stated hypothesis**, recorded before the result: red in /
  green out works on index funds and not on single names, where the
  round-trip cost takes a typical one-day bounce. The result answers it in
  one line.
- Also reported: the share of trades that reached the stop without seeing a
  green close.


## Amendment 2 — 11 Dec 2026, before any result (the haircut has been measured; no test has been run)

**Grading.** Both tests are graded as `RED_GREEN_TIMING_GATES_V1.md`
Amendment 2: each trade against its own name's all-day mean, means over
trades (never inside a month), t from a delete-one-month jackknife. A
random-walk placebo is run through the grading before any real result is
read, and is kept as a unit test.

**Haircut, as measured.** Share of the mid credit lost by selling at the
bid/ask, per-name median over captured sessions, Test F shape: SPY 4%, IWM
5%, QQQ 10%, NVDA 12%, SNDK 52%, AMD 96%, MU 132%, STX 191%, WDC 190%. Test D4
shape: median 50% across the 99 names with 5 or more sessions.

Two things about these numbers, stated before they are used:

1. Every captured quote was taken after the close, most from Yahoo. Quotes
   are wider then. IBKR rows alone give the same picture but on 1–3 sessions
   a name. No in-session quote and no fill record is held.
2. A haircut over 100% means the bid/ask credit is negative: at that cost
   every trade in the name loses before the stock moves.

So each test is run at three cost levels: **mid** (no haircut), **half** the
measured haircut, and the **full** measured haircut. The full haircut is the
graded one, as registered. The other two are shown beside it and cannot
produce a pass.

**Haircut in dollars.** The measured share × the model credit of the spread
when it was opened, paid once on the way in and the same dollar amount again
on any exit before expiry. No haircut at expiry. In Test D4 the buy-back pays
the share × the original credit, and the resold spread pays the share × its
own credit.

**Exit 3 and 4 of Test F, made exact.** At the first green close the trade
exits if its model value is at or under credit − (2 × haircut + $0.10);
otherwise it exits at the second green close whatever its value.

**Earnings dates.** The earnings calendar joined with the stored earnings
history, which starts in September 2020. Before that every trade is
"earnings unknown" and the earnings exit is not applied; the result gives the
share.

**Independent trades** are counted as non-overlapping at the full life (21 or
20 sessions) per name.

## Amendment 3 — 11 Dec 2026, before any real result (from the placebo)

The placebo was run before any real price was read.

- **Test F:** on random-walk prices F against F0 came out within ±1% of
  width with |t| under 3 on four universes. The grading stands.
- **Test D4:** on random-walk prices, at mid, CYCLE "beat" HOLD by 0.7% of
  width on average over twelve universes (0.1% to 1.3%, t of 2.7 and above
  in several). Nothing
  is there to find. The cause is the model: the event picks spreads whose
  model value is small, which picks the cases where the trailing volatility
  understates the true one, so the model buys back for less than the spread
  is worth. The market would not sell at our stale estimate.

So for D4 the bar is raised before the run: **CYCLE ADDS EDGE (MODEL) needs a
net gain of at least 2% of width (1% plus the placebo's 1%), with a t of 3 or
more, in both halves.** The gain at mid is reported beside the placebo's 0.7%
so the reader can see how much of it is the model.
