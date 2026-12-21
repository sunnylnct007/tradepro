# DESK_VERDICT_V1 — one verdict per candidate

Owner's spec of 19 Dec 2026, written down before the code.

**Status: judgement rules, not a tested edge.** Every verdict is labelled
"not proven" until the forward record below says otherwise. The desk places
no orders from this list. The owner reads a row, double-checks it and places
any order himself.

## What it produces

One row per candidate: **BUY**, **WAIT**, **NO** or **CANNOT TELL**, with a
level, a stop, a target and a one-line reason.

## Candidates

From 19 Dec 2026 (evening): the owner's two candidate lists.

- The lists are **held in TradePro**, in settings under `desk_verdict_lists`,
  and edited on the desk (Candidates, "Edit lists"). They were copied once
  from the owner's IBKR watchlists "TradePro-Screen" (lane Trend) and "HiVol
  Swing Universe" (lane HiVol). The desk does not read IBKR for them: the
  watchlists sit under the owner's live login, the desk logs in as the paper
  user and sees only "Favorites", and the owner's ruling is "recreate the
  list in tradepro. less we connect to prod better it is". The names are data
  and are not written in this public repository.
- A name added on the desk is harvested and judged from the next nightly run
  (`universe.harvest_symbols` reads the same setting).
- The owner's open positions are **not** added: the list does not read the
  live book (amendment 1).
- When no lists are stored, the list is what it was before: the nightly
  `core_candidates` names plus the trend-lane names of SWING_PLAYBOOK_V1
  (AAPL, XOM, PG, ACN, MSFT, JNJ, KO, WMT, COST, JPM, CVX, HD, V, MA, MRK).
- **Outliers list: not built.**

### Semis switch (a fact on the row, not a step)

For a name whose sector fund is SMH or SOXX, the row shows the playbook's
switch: **ON** when the name's own trend label is Up (higher highs and higher
lows) and SMH's latest daily swing high is above the one before; otherwise
OFF. **Half size** while SMH closes below its 50-day average. The builder's
reading: the owner listed the switch under what to build on, not among the
verdict steps, so it is shown beside the verdict and changes none.

## Inputs

The last daily close from the golden bar store, 5-minute bars of the last 5
sessions built into 30-minute bars, the unchanged `pre_trade_check`, and the
news read with its sentiment scorer.

## Steps — fixed order, first match wins

| # | Verdict | Condition | Reason shown |
|---|---|---|---|
| 1 | NO | Daily downtrend: over the last 63 sessions the latest swing high is below the one before it and the latest swing low is below the one before it | "daily downtrend: highs A → B, lows C → D" |
| 2 | NO | Book: `pre_trade_check` answers STOP on a check other than earnings, or the trade takes the name's group above the owner's group line (30%) | the check's own sentence |
| 3 | NO | Earnings within 2 sessions (the pre-trade check's earnings row) | the check's own sentence |
| 4 | WAIT | Short-term lower highs: on 30-minute bars over 5 sessions the last three swing highs are each lower than the one before | "buy on a daily close above X", X = the most recent of those swing highs |
| 5 | WAIT | News-driven move: a material headline on the name or its sector fund in the last 2 sessions | the headline |
| 6 | WAIT | Too extended: close more than 2% above the 50-day average | the numbers |
| 7 | BUY | Uptrend pullback (close above the 200-day and at or below the 50-day), or bottom of a range (close within 3% of the 3-month low) | which of the two, with the numbers |
| – | WAIT | None of the above | "no setup" with the numbers |

For a BUY:

- **Level** (a limit): the breakout level just reclaimed when there is one, otherwise the close.
- **Stop**: a daily close below the latest swing low.
- **Target 1**: the 50-day average. **Target 2**: the 3-month high or +10%, whichever is lower.

**CANNOT TELL**: when a step cannot be computed (missing bars, an earnings
date that could not be confirmed), the row stops there and names the missing
item. A BUY is never given on missing
data. When the news scorer is down the row says "news not scored" and is a WAIT.

## Readings fixed here, where the spec left a choice

These are the builder's readings, fixed before any verdict was produced.

- **Swing point**: a bar whose high (low) is the highest (lowest) of the 3 bars
  on each side on daily bars, and of the 2 bars on each side on 30-minute bars.
  The newest bars cannot be swing points until the bars after them exist.
- **3 months** = 63 sessions. Range high and low use daily highs and lows.
- **Step 1 with fewer than two swing highs or two swing lows** in the window:
  no downtrend is established, and the row moves on.
- **Step 2 trade size**: the check is run on a purchase of about 5% of the
  account at the last close, the size the playbook uses.
- **Step 3** uses the pre-trade check unchanged, so a group leader reporting
  within 2 sessions also gives NO, and the row says whose report it is.
- **Step 5 "last 2 sessions"**: headlines dated on or after the previous
  session's date.
- **Breakout level just reclaimed**: the latest daily swing high, when the
  close is above it and the close before was not.
- **Stop**: the latest daily swing low below the close; when there is none,
  the 3-month low, and the row says so.
- **Target 1** is left out when the 50-day average is not above the close.
- **A daily bar older than SPY's last bar** is missing data.

## Columns for the owner's own check (19 Dec 2026, later the same day)

The owner checks the trend and the news before he orders, and may export the
rows. Each row therefore also carries these facts, in the block `verify`. None
of them changes a verdict.

| Column | What it holds |
|---|---|
| Lane | the lane of the list the name is on (Trend, HiVol, or both), or Asked for; with the semis switch where it applies |
| Last 2 daily swing highs, last 2 daily swing lows | the same swing points the steps use (63 sessions, 3 bars each side) |
| Trend | Up when the last swing high and the last swing low are both above the ones before; Down when both are below; otherwise Mixed |
| Close vs 50-day and 200-day | per cent |
| RSI(14) | Wilder's, on daily closes |
| 5-day move vs its sector fund | the name's 5-session change beside its sector fund's |
| Stop | the row's stop when it has one; otherwise the latest daily swing low below the close, shown as a reference |
| Earnings | last and next report from the central earnings store. "EARNINGS NOT HELD" when the store has no report for the name; "NOT READ" when the store could not be reached. When the store has no upcoming date, the next date is 13 weeks after the last report and is marked as an estimate |
| News | number of headlines since the previous session's date and the newest one with its link. The read stops at 25 headlines, shown as "25+". A failed read says "NEWS NOT READ", never 0 |

The desk has an **Export CSV** button with every column, and
`desk_verdicts` returns the same `verify` block on each row.

Not built yet from the owner's revised spec of the same day: the outliers list.
The "Already held" column was removed with amendment 1.

## Forward record

- Every BUY and every WAIT that carries a trigger level is logged each day with
  the close, under the candidate-log strategy `desk_verdict`.
- Each logged row is graded 5 and 20 sessions later: the stock's return from
  the logged close, minus SPY's over the same sessions, and minus the same
  stock's average return over every 5- or 20-session window of the two years
  before the logged date.
- **Review after 30 BUY verdicts graded at 20 sessions.** Until then no
  conclusion is drawn and the label stays "not proven".
- The record starts with the session of 21 Dec 2026.

## Known gaps at the time of writing

- The live book record stopped at 15 Dec 2026 while the Flex token was
  expired. Until a statement newer than the last close is read, step 2 answers
  CANNOT TELL.
- The news scorer has been answering "provider unavailable". While it does,
  rows that reach step 5 are WAIT with "news not scored".
- The desk has no futures feed. Nothing here uses one.

## Surfaces

- Desk: one table sorted BUY, WAIT, NO, CANNOT TELL. Columns: Name, Lane,
  Verdict, Level, Stop, Target, Reason, the check columns above, As of. A row opens to its evidence (swing
  points, sector fund against SPY and QQQ, headlines, book checks).
- MCP: `desk_verdicts(symbols?)` returns the same rows. An assistant must not
  give a BUY that this list shows as WAIT or NO without saying why.

## Amendment 1 — 19 Dec 2026: a signal does not wait on the live book

Owner's ruling after the first production list (18 of 24 rows stopped at
step 2 because the Flex statement was three sessions old): "this is for new
trade signals". The list is a signal list; it must not depend on the live
book being readable.

- **Step 2 is removed from the verdict.** The owner: "i will do book check
  manually for now", "u concentrate on strategy and signal generation", "I
  will decide if i book trade in live or not". The list does not read the
  live book at all. No row is NO or CANNOT TELL because of it.
- Every row carries the note "book not checked: your holdings and group
  exposure are yours to check".
- Putting a book step back is an owner decision, recorded as a further
  amendment.
- Step 3 (earnings) does not need the book and is unchanged.
- No verdict had been logged to the forward record before this amendment;
  the record starts with the 21 Dec session under the amended rules.

## Amendment 2 — 19 Dec 2026: an unscored news step does not decide

With the book step gone, every remaining row stopped at step 5 as WAIT "news
not scored": the scorer has never been available where the list is built (it
needs a local model or an API key, and neither is configured). The owner:
"verdict cannot tell on all candidates wont help me". A WAIT on every
candidate for the same reason is the same failure.

- **When the headlines were scored, step 5 works as written.**
- **When they could not be scored or read, step 5 is skipped.** The row goes
  on to steps 6 and 7 and carries the note "news not scored: N headline(s)
  since DATE, read them yourself". A BUY can be given with that note.
- The note is on every row it applies to, in the desk table and the MCP rows.
- No verdict had been logged to the forward record before this amendment.

## Amendment 3 — 19 Dec 2026: BUY verdicts are booked in the paper account

The owner: "you book in paper trading", "I will decide if i book trade in
live or not". Every BUY on the nightly list is bought in the IBKR **paper**
account, so the rules are judged on real paper fills as well as on the
forward record. Nothing is prepared for the live account.

**The paper book (kept on the nightly list, `paper_lane`):**

- **Opened:** every BUY on the night's list that is not already open, at that
  night's close, with the row's stop and its first target. A BUY without a
  stop or a first target is not booked, and the row says so.
- **Closed**, checked on each later daily close, first match wins:
  1. the close is at or below the stop;
  2. the close is at or above the first target;
  3. the 20th session after the entry (the forward record's long horizon).
- A name still open is not opened again while it is open.
- A night's list that could not be built changes nothing: open trades stay
  open and are checked on the next list against every close since.

**The orders (strategy id `desk_verdict_ibkr`, the swing playbook's chassis):**

- BUY at the next open (market order, open to 11:00 New York) every name the
  book opened on last night's close; SELL at the next open every name the book
  has closed. Each order carries the close it was decided on.
- $2,000 a trade, 5 open at most, most recent list order first. With the book
  unreadable nothing is bought, and a held name is sold after 25 sessions.
- The board `desk-verdict-orders` sets each round trip beside the book's.

**Readings fixed here (mine):** the stop and target are judged on the daily
close, not intraday; the whole position is sold at the first target (the
second target is not used); 20 sessions is taken from the forward record.

**Status:** execution practice on judgement rules that FAILED their backtest
(DESK_VERDICT_BACKTEST_V1, 2 of 5; the rule's own exit ended at the stop on
63% of entries). Paper account only.

## Amendment 4 — 19 Dec 2026: a swing point already broken counts before it is confirmed

Found by the owner's reviewing agent on the first list, and checked against the
bars. A swing point needs 3 later bars to be confirmed, so the last 3 sessions
could never be swing points. On the 18 Dec list that gave:

- a stop 0.6% under the close on one BUY, at an old swing low the price had
  already traded 2% through two sessions earlier;
- a stop on another BUY that was above the previous session's close;
- a NO for a daily downtrend on a name that had just rallied 20% through its
  last swing high.

**The reading, fixed here:** after the last confirmed swing low, if any later
bar's low is below it, the lowest such low is the latest swing low. After the
last confirmed swing high, if any later bar's high is above it, the highest
such high is the latest swing high. A break of a prior low or high is a fact
on the day it happens; it does not need later bars. An unconfirmed extreme
that has NOT broken the last confirmed point is still not a swing point.

- Step 1 (daily downtrend), the stop (the latest swing low below the close)
  and the "level just reclaimed" all use the swing points read this way.
- The evidence lists mark such a point `unconfirmed`.
- 30-minute swing highs (step 4) are unchanged.

No verdict had been logged to the forward record before this amendment.
DESK_VERDICT_BACKTEST_V1 graded the rules before it and is not re-run here;
its result stands for the old reading only.

## Amendment 5 — 19 Dec 2026: the NO side is graded too, and the paper book sells at the last target

From a review of the 18 Dec list by the owner's reviewing agents, checked
against the list itself.

**1. Every NO is logged and graded.** The forward record logged only BUY and
WAIT-with-a-trigger, so the rule that refuses most names (25 of 58 on 18 Dec)
could never be shown right or wrong. DESK_VERDICT_BACKTEST_V1 reported, as a
lead only, that days refused for a daily downtrend did better than the name's
average. From the 21 Dec session every NO is logged with its step and graded
exactly as a BUY is (5 and 20 sessions, against SPY and the name's own
average). The record reports NO as a whole and NO for a daily downtrend on its
own. The review after 30 graded BUYs is unchanged.

**2. The paper book sells at the last target, not the first.** The first
target is the 50-day average when it is above the close, and an uptrend
pullback sits just under it by definition. On the 18 Dec list that gave a
first target 1.4% above the entry against a stop 11% below it on one BUY. The
book (amendment 3) now closes on a close at or above the **last** target on
the row; the stop and session 20 are unchanged. A BUY whose last target is not
above the close is not booked, as before.

**3. Reward against risk is a fact on every BUY row.** For each target:
(target − close) ÷ (close − stop). It decides nothing.

**4. A second run on the same close rebuilds that night's entries** from the
rows as they now stand, so a correction made before the open reaches the
orders. Entries from earlier nights are never rebuilt.

**5. The name's 5-session move against its sector fund's** is a fact in the
verify columns, so a name that fell while its sector rose is seen as such.

Not changed, and why:

- **Unconfirmed swing points are already used one way everywhere** (amendment
  4): for the downtrend call and for the stop alike.
- **Step 1 still comes before the setups.** A name that would be an "uptrend
  pullback" at step 7 is NO when its daily highs and lows are both falling.
  Whether that order is right is what item 1 will now measure.
- **The live book is still not read** (amendment 1, the owner's ruling).

## Amendment 6 — 21 Dec 2026: a report in the last 5 sessions is said on the row

Owner's December lessons (docs/LIVE_BOOK_LESSONS_2026_12.md, step 2, approved
21 Dec): a stock was called a dip-buy the day after its earnings. A
post-earnings move is not a dip.

- The earnings row now looks back 5 sessions as well as ahead. A report inside
  that window adds "CAUTION: reported on <date>: the move since is the earnings
  reaction, not a dip" to a BUY row's reason.
- **It decides nothing.** No verdict changes, so the forward record and its
  grading are unchanged. The first verdicts were logged on 21 Dec 2026, the
  day of this amendment.
