# SHADOW_BOOKS_V1: amendment, one trade log for every strategy

Date: 22 Dec 2026. Status: for build. Label set: EVALUATION_CONDITIONS_V2. Commit this file before the first labelled trade is stored.

## 1. What this adds, and why

TradePro already records several strategies every night without orders. Each one stores its trades differently, and only two daily books carry market labels. So nobody can ask the question the owner keeps asking: which strategy works in which market?

This amendment:

- Stores every strategy's trades in one table, in one format.
- Labels each trade with the same market, sector and stock conditions.
- Adds one bearish daily strategy, because almost everything recorded today profits when prices rise.

It sends no orders and changes no existing rule, start date or pass mark.

Owner decision, 22 Dec 2026: capture widely, place paper orders narrowly.

## 2. What is captured

| Book key | Direction | Already produced by | Work needed |
|---|---|---|---|
| swing | Long | shadow_books.daily_books | Labels |
| pullback | Long | shadow_books.daily_books | Labels |
| relative_drop | Long | relative_drop.run | Labels |
| sector_washout | Long | sector_washout_feed | Labels, one row per member |
| playbook_fast, playbook_trend | Long | swing_playbook_feed | Labels |
| desk_verdict | Long | desk_verdict.paper_lane | Labels |
| rotation, rotation_defensive | Long | momentum_rotation.backtest | Return closed trades. It counts them but does not list them |
| rule7_breakout | Both | intraday_shadow | Labels |
| rule2_gap_short | Short | intraday_shadow | Labels |
| downtrend_short (new) | Short | New, see §5 | Rule and labels |
| put_spread_* | Short premium | PAPER_SPREAD_BOOK_V1 (separate file) | Copies closed results in |

The four-asset core is an allocation, not a set of trades. It keeps its own ledger.

### Orders

| Lane | Change |
|---|---|
| Momentum rotation (IBKR paper) | Stop new orders, close holdings, keep recording |
| Relative drop, desk verdicts, playbook lanes | Finish open trades, then record only |
| Four-asset core | No change |
| Gated dip-buying | As its own amendment |

Stopping or closing a lane is the owner's action. This build does not do it.

## 3. The trade log

Table `strategy_trade` (next free migration), one row per trade:

- Identity: book, rule_version, symbol, side, kind, signal_date, entry_at, git_sha
- Result: status (open, closed, dropped), entry, exit, exit_at, exit_why, sessions, pct, excess_pct, mark, mark_date
- Labels: conditions_version, plus the columns in §4
- Record: forward (true or false), first_written_utc, updated_utc

Unique on (book, rule_version, symbol, entry_at).

### Rules for writing

- pct is after each book's existing costs, and is positive when the trade makes money, for shorts as well.
- excess_pct is the return minus the same stock's average over the same holding length. For shorts, compare with shorting that stock on an average day. Leave it empty where a fair comparison is not available.
- Entry price and labels never change once written. Books are replayed from their start each night, so a repaired price or a changed stock list could silently rewrite history. If a replay disagrees with a stored row, keep the stored row and log a line in strategy_trade_revision.
- A trade that vanishes from a later replay is kept and flagged missing_in_replay.
- forward is true only if the signal came after both the rule was frozen and this log started. Older trades load as history.
- One failing book must not stop the others. On 17 and 18 Dec a numpy integer broke the whole publish, and the relative-drop lane bought nothing. Write each book in its own transaction and name any failure.

## 4. Labels: EVALUATION_CONDITIONS_V2

V1 says a changed definition needs a V2 file and a new record. V2 keeps every V1 label as it is and adds to it. All labels use settled data from the signal session or earlier.

Intraday trades use the previous session, because that session's close is not known at entry.

| Label | Definition | Source |
|---|---|---|
| market_trend | SPY above or below its 200-day | V1 |
| volatility | SPY 20-day: calm, normal, stressed | V1 |
| day_type | QQQ up, flat or down on the day | V1 |
| sector_selloff | Own sector fund down 3% or more in 5 sessions | V1 |
| spy_state (new) | SPY range, neutral or trend | spy_regime.state_at |
| spy_vol_third (new) | SPY volatility: low, medium, high against two years | spy_regime.state_at |
| sector_trend (new) | Own sector fund above or below its 50-day | SECTOR_ETF map |
| atr_pct (new) | Stock's ATR(14) as % of close | indicators.atr |
| atr_third (new) | That figure against the stock's own past year: low, medium, high | same |
| stock_trend (new) | Stock above or below its 200-day | daily bars |
| earnings_near (new) | Report within 5 sessions: before, after, none, unknown | earnings store |

A missing input gives unknown, never a guess.

GATED_DIP_PAPER_V1 uses SPY's state from the session before the signal. Store that separately as gate_date and gate_on; do not reuse spy_state for it.

## 5. The new bearish book

downtrend_short, exactly as variant D3 in TECHNICAL_SHORTS_V1.md:

| Item | Rule |
|---|---|
| Entry | RSI(14) closes back below 70 after closing above it, while the stock is below its 200-day average |
| Exit | RSI below 50, or a close 8% above entry, or 10 sessions |
| Fill | Next session's open, both ways |
| Cost | 0.10% round trip, plus 1% a year borrow |

This rule failed its test: 565 trades, 49% won, −0.10% a trade. It is recorded because it was the least bad daily short, it beat shorting the same stocks at random by 0.76 points, and the test's stock list was biased against shorts. It is also close to the owner's idea of selling a downtrending name when it rallies.

Show "failed its backtest" beside it everywhere. It gets no orders.

Pass mark, set now: at least 100 closed forward trades from 25 signal dates, mean at or above +0.10% after costs, t ≥ 2 clustered by signal date, positive in both halves.

## 6. Reading the results without fooling ourselves

With 12 books and 11 labels, some combination will look excellent by chance.

- A cell with fewer than 30 closed trades shows a count only, no average.
- Trades from the same day are close to one event. Always show the number of signal dates beside the number of trades.
- Finding a pattern is not proof. A strong cell becomes a named idea at the monthly review, and is judged only on trades after that date.
- Existing pass marks do not move. A book that fails overall is not rescued by its best cell.
- Moving up to paper orders needs a pass mark set in advance and at least 100 closed forward trades.

Four ideas are named now, so they can be judged from the start:

| # | Idea | Compare |
|---|---|---|
| H1 | Dip-buying works when SPY is trending with medium or high volatility | swing, gate on against off |
| H2 | Momentum pullback works when SPY is trending and the stock's ATR is low for that stock | pullback, that cell against the rest |
| H3 | Dip-buying does better when the sector fund is below its 50-day | swing, below against above |
| H4 | Shorting works when SPY is below its 200-day | Short books, below against above |

H2 is the owner's question: can ATR and index conditions make momentum reliable?

## 7. What it shows

One desk card, "What works in which market":

- Rows are strategies. Columns are SPY trend, neutral and range, with a switch for the other labels.
- Each cell shows average result, win rate, trades and signal dates. Cells under the minimum are greyed.
- Today's labels appear at the top, with today's column marked.
- History and forward trades are never added together. Forward is the default.

MCP tool get_strategy_trades(book, from, to, label filters) returns rows and a summary. The monthly review reads from this.

## 8. Build order

1. Table, writer and V2 labels for swing, pullback and relative_drop. This also covers step 1 of the gated dip-buying amendment.
2. rule2_gap_short and rule7_breakout.
3. Desk card and MCP tool.
4. downtrend_short.
5. Rotation trades, then the playbook, washout and verdict books.
6. Put-spread results, once that book has closed trades.

Steps 1 to 3 are enough to be useful by the 29 January review.

## 9. Acceptance tests

1. Totals agree: closed count and average per book equal the existing scoreboard on the same night.
2. V1 unchanged: V1 label values equal those from daily_evaluation.conditions for the same session.
3. No look-ahead: changing any bar after the signal session changes no label. For intraday trades, changing the same session's daily bar changes none either.
4. History is fixed: changing a stored bar and replaying keeps the original entry and labels and writes one revision row.
5. Re-run: running twice adds no rows.
6. Short sign: short at 100, cover at 95 → positive pct.
7. One bad book: a book that raises leaves the others written, and is named.
8. Rotation: adding trade output leaves its return and drawdown unchanged.
9. Small cells: 29 trades show a count only; 30 show an average.
10. No orders: placed_orders is 0 and no broker module is imported.
