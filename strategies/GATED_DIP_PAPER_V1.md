# SWING_MOMENTUM_REGIME_PIT_V1: amendment 1, gated dip-buying on paper

Date: 29 Dec 2026. Status: for build. Registered name: GATED_DIP_PAPER_V1.

This replaces the draft of 22 Dec 2026. That draft is not on main (checked at 3102aea), although
SHADOW_BOOKS_V1_TRADE_LOG.md and EVALUATION_CONDITIONS_V2.md both refer to it by name. The rule and pass marks
in §3 and §6 are unchanged from that draft. New here: §5 (the panic score and the 5-session exit) and §8 (what
is and is not dropped).

Commit this file before the first forward trade. Nothing here places a live order.

## 1. Why

Dip-buying with no market filter has failed. The same rule in a trending, volatile market is the best stock
lead TradePro has, but it missed its test: 4 of 5 gates, t 1.94 against a bar of 2.0. This is a paper trial of
a near miss, not a pass.

Study (S&P 500 members on the day, 2016 to 2 Dec 2026):

| | Gate on | Gate off |
|---|---|---|
| Trades | 2,176 | 5,376 |
| Mean return | +1.22% | +0.48% |
| Excess over the same stock on other days | +0.92 pts | +0.15 pts |
| Win rate | 70.7% | 65.6% |

Shadow book since 9 Sep 2026 (91 trades, 9 still open and marked at the last close):

| SPY volatility at the signal | Trades | Signal dates | Mean | Won |
|---|---|---|---|---|
| Low | 51 | 23 | −2.60% | 43% |
| Medium | 15 | 6 | −3.92% | 33% |
| High | 25 | 7 | +1.26% | 76% |

Gate on in the shadow book: 27 trades, −0.81%, 59% won. Gate off: 64 trades, −2.16%, 47% won. The gate reduced
the loss and did not remove it. These trades were already known when the split was made, so this describes the
past and proves nothing. This split used the signal session's label; the rule in §3 uses the session before.

Weak points:

- From 2021 on the excess is +0.63 pts with t 0.26.
- The gain comes from days when many names dip together: +1.43 pts on dates with 10 or more trades, +0.31 on
  dates with 1 or 2.
- High volatility was better than medium in both the study (+1.46 against +0.55 pts, both trending) and the
  shadow book. The gate stays as tested. Do not narrow it now.

## 2. Changes from Part B of the study

| Part B | Here | Why |
|---|---|---|
| Build only if T1 passes | Built as a paper trial | Owner decision, 22 Dec |
| 3 open at most | 30 | A book of 3 took 331 of 2,176 signals and missed the days that carry the result |
| $15,000 a trade | $2,000 a trade | Matches the other paper lanes |
| Skip segments over the live book's cap | Removed | Paper only |
| Live after 15 trades | Replaced by §6 | 15 trades can come from two dates |
| Gate off publishes nothing | Gate-off signals recorded as the control | Shows whether the gate helps |

## 3. The rule (frozen)

Import from the live modules. Do not copy the numbers.

| Item | Rule | Source |
|---|---|---|
| Entry | Close more than 2.25σ below the 20-day mean, and above the 200-day average | `signals.mean_reversion.entry_signal` |
| Target | Close at or above the 20-day mean | `signals.mean_reversion.exit_decision` |
| Stop | Close 8% or more below the fill | same |
| Time limit | 20 sessions | same |
| Fill | Next session's open, in and out | `shadow_books` |
| Gate on | SPY trend (ADX 25 or more) with med or high volatility | `spy_regime.state_at` |
| Gate date | The session before the signal | study note 5 |
| Names | Tracked universe, single stocks only | `shadow_books.daily_books` |
| Priority over 30 | reward_risk | `signals.mean_reversion` |

- The gate controls entries only. Exits always run.
- Funds are recorded but not judged.
- No earnings filter. It was tested on 2,304 trades and rejected on 5 Sep.
- No limit on buys per day, other than the 30 open. Crowded days lost more in the last three months, but over
  ten years they carried the profit.

## 4. Build

**Step 1. Fill the gate columns.** `strategy_trade` already has `gate_date` and `gate_on`, and
`strategy_trades.rows_for` writes both as None. Fill them for the swing book from `spy_regime` at the session
before the signal. Add `gate_on` as a `by` option in `get_strategy_trades`.

**Step 2. Paper orders for gate-on signals.** Run `MeanReversionSwingStrategy` under a new id,
`gated_dip_ibkr`, so its record never mixes with the stopped lane. Change only the entry gate and the size. If
SPY's label is missing or its bar is stale: no entries, exits still run, reason shown.

**Step 3. Show it.** Desk headline with the gate state and reason. New signals with name, entry, target, stop
and exit deadline.

**Step 4. The two shadow measurements in §5.** Records only, no orders.

**Fix alongside:** two books disagree on SPY's 200-day. On the 29 Dec close, `sector_washout` reads SPY 736.27
as below its average of 737.77, while `relative_drop` reads SPY as above its own. `relative_drop.run` takes
dividend-adjusted closes; the washout figures look unadjusted. Confirm the cause, then have both state which
series they use. Do not change either frozen rule: if one was built on a different series from its study,
report it to the owner first.

## 5. Volume, oversold and index together

Owner, 29 Dec: "there got to be an indication based on volume, oversell, index etc."

CONTEXT_MODEL_V1 already tested this across 34,982 events and 53 features, including RSI(2), RSI(14), stock
volume against its 20-day average, VIX, breadth, and SPY and QQQ trend. It failed its gates. Its useful finding
was that nearly all the information was in market-wide readings: breadth, VIX and index trend. Stock-level RSI
and volume added little.

What has not been tested is volume at sector and index level, where selling pressure would show as a market
event. So the readings are combined once, as a simple count fixed in advance.

### 5a. Panic score, 0 to 5

One point each, all on the signal session's close:

| Point | Condition | Status |
|---|---|---|
| Index | SPY volatility third is high | Seen in earlier studies |
| Sector | Sector fund below its 50-day average | Seen in earlier studies |
| Breadth | At least 3 members of the sector meet the dip rule that day, with at least 5 priced | Seen in earlier studies |
| Oversold | Sector fund RSI(2) below 10 | New |
| Volume | Sector fund volume at least 1.5 times its 20-day average, that session or the one before | New |

Equal weights. No other thresholds are to be tried. A missing input makes the score unknown.

Test on history first. Same members-on-the-day dips as the 19 Dec study, 2016 to date, gate on and off
together. Primary comparison: score 4 or 5 against score 0 to 2.

| # | Test | Pass |
|---|---|---|
| P1 | Mean excess, score 4 or 5 | ≥ +1.0 pts, t ≥ 2.5 clustered by signal date |
| P2 | Score 4 or 5 minus score 0 to 2 | ≥ +1.0 pts, t ≥ 2.5 |
| P3 | Halves (2016–2020, 2021 on) | P1 excess above zero in both |
| P4 | Concentration | No year over 40% of the total excess |
| P5 | Do the new readings add anything? | Among trades with all three "seen" points, those with at least one new point beat those with none |

The bar is 2.5 because three of the five points were chosen after seeing this same history. For that reason a
pass earns forward recording as a named idea, not orders. If P5 fails, volume and oversold add nothing and the
gate stands alone.

Report beside it, without grading: the result for each score from 0 to 5, trades and signal dates per year,
and overlap with `sector_washout`.

Whatever the result, store the score and its five parts on every new swing, pullback and washout trade.

### 5b. Five-session exit

In the shadow book since September, holding 5 sessions averaged about 0% against −2.9% for holding 20. That is
a simple hold with no target or stop, on trades already seen.

Record a second exit on each new swing trade: the live exits, or the close of session 5, whichever comes
first, sold at the next open. Compare in pairs on the same trades. The live rule keeps its 20 sessions until
the verdict.

The study's median hold was 9 sessions with the gate on, so a 5-session limit would cut many trades before
they reach the target. Expect this may fail.

## 6. Readouts

**First read:** 30 closed gate-on trades from at least 8 signal dates, at the next monthly review. It checks
that signals, fills and exits work. It cannot fund the strategy or change the rule.

**Verdict:** at least 100 closed gate-on forward trades from at least 25 signal dates, single stocks only,
from the shadow book:

| # | Test | Pass |
|---|---|---|
| D1 | Mean excess over the same stock on other days above its 200-day, same hold | ≥ +0.50 pts, t ≥ 2 clustered by signal date |
| D2 | Mean return after costs | Above zero |
| D3 | Win rate | ≥ 60% |
| D4 | Gate on minus gate off, same period | Above zero |
| D5 | Concentration | No name or month over 40% of the profit |

- Show open trades beside closed ones, because losers close first.
- Report the paper lane's fills against the shadow book's opens.
- A fail closes dip-buying. No re-tuned version runs on the same data.

## 7. What to expect

It starts switched off. SPY read high volatility and range on the 28 Dec close. The gate was on for 43% of
sessions in 2026, 38% in 2025 and 2% in 2017.

When on, expect uneven flow: 15 signals in the median month, many arriving together. Losing runs will also
cluster. Worst months in the study: March 2020 (−7.1% a trade), February 2025 (−6.9%), January 2018 (−6.6%).

## 8. Pullback and rotation: keep recording

Neither is dropped from the record. Recording places no orders and shows whether a strategy works in a market
not seen yet.

| Strategy | Record nightly | Paper orders | What would bring it back |
|---|---|---|---|
| Momentum pullback | Yes, unchanged | None | H2 in the trade log: SPY trending and the stock's ATR low for that stock. At least 100 closed forward trades and a pass mark set beforehand |
| Monthly rotation, control and defensive | Yes, unchanged | No new orders in `momentum_rotation_ibkr` | At least 6 monthly decisions, then judged against SPY and an equal-weight hold of the same names |
| Weekly rotation (`momentum_rotation_weekly_t212`) | Yes | Owner to decide: it opened 10 positions on 28 Dec | Same marks as monthly |

The start dates, rules and pass marks of the recorded books do not change. A book that fails overall is not
rescued by its best cell.

The pullback lane is described as exits-only, but its last confirmed fill was on 22 Dec. Confirm that fill was
a sell.

## 9. Acceptance tests

1. Gate off (SPY high volatility, range): no entries, open positions still exit, headline names the reason.
2. Gate on, replay: entries on a past date match the study's trades for names in both universes.
3. No look-ahead: changing the signal day's SPY bar does not change that day's gate. Changing any later bar
   changes no panic score.
4. Stale SPY bar: no entries; exits run.
5. Rule parity: entry and exit functions are the same objects as `signals.mean_reversion`.
6. History excluded: trades with `forward = false` never enter the §6 counts.
7. Fund signal: recorded, absent from the judged record.
8. Cap: with 30 open and 5 new signals, no order is sent and all 5 stay in the shadow book.
9. Paper only: the lane refuses to start on a non-paper account.
10. Records unchanged: closed counts and averages for pullback and rotation are the same before and after this
    build, on the same bars.

## 10. Order of work

1. Step 1 (gate columns), and the SPY 200-day check.
2. Panic score history test. Report the result before building anything on it.
3. Panic score and 5-session exit recorded on new trades.
4. Paper orders for gate-on signals.

## Build record

- 29 Dec 2026: this file committed as received. Nothing built yet.
- 30 Dec 2026, step 1: the swing book's rows carry `gate_date` (the session before the signal) and `gate_on`
  (`spy_regime.gate_on`, the one definition). Rows stored before this are filled once; a stored gate is never
  changed, and a later replay that disagrees is logged as a revision. `get_strategy_trades(by="gate_on")` reads
  the record as on / off / not set. Other books' gate columns stay empty.
- 30 Dec 2026, SPY 200-day check: cause confirmed. `relative_drop` reads closes adjusted for splits and
  dividends; `sector_washout` (and the swing playbook) read closes adjusted for splits only. On the 29 Dec
  close SPY was 736.27: below the split-only average 737.77, above the dividend-adjusted one 735.96. Each book
  uses the series its own study used (TECHNICAL_SCAN_V1: adjusted close; SECTOR_WASHOUT_V1: the bar store's
  close), so neither frozen rule was built on the wrong series and neither is changed. Both now state their
  series (`spy_series`), and relative drop also shows its SPY close and average.
- 30 Dec 2026, panic score history test (§10 item 2): **FAIL, 3 of 5 marks.** P1 +1.16 pts with t 1.83
  against 2.5; P5 −0.16 pts (oversold and volume add nothing). P2, P3 and P4 pass. Record:
  `PANIC_SCORE_V1_RESULT.md`. Owner, 30 Dec: "If it fails, record it and drop the score. Don't build anything
  on it." So the line in §5a "Whatever the result, store the score and its five parts on every new swing,
  pullback and washout trade" is not carried out, and step 3 of §10 is the 5-session exit only.
- 30 Dec 2026, owner: panic score result accepted, the override of §5a confirmed, "Keep it closed: no
  variations or re-weighting."
- 30 Dec 2026, step 3 (the 5-session exit record only, no orders): every swing trade is also written to the
  trade log as book `swing_5_session` with the same entry and a second exit, the live exits or the close of the
  fifth session held, whichever comes first, sold at the next open (`shadow_books.capped_exit`). The fill
  session counts as session 1, so a timed exit shows 5 sessions in the log. Forward from signals of 30 Dec
  2026; earlier trades are history. The book carries the gate columns. `get_swing_exit_pairs` compares the two
  exits on trades closed under both. The swing book itself is unchanged.
- Not built: step 4 of §10 (paper orders). It waits for the check of the 91 stored rows after the nightly run.

## Panic score history test: implementation notes

Written 30 Dec 2026 and committed before any score or result was computed. They fix the choices §5a leaves
open. No threshold in §5a is changed.

1. **Trades.** The 19 Dec study's own trades, produced by calling its harness
   (`swing_momentum_regime_pit_v1.run_universe` on members on the day): entry and exit at the close, 0.05% a
   side, excess over the same stock on other days above its 200-day for the same hold. Gate on and gate off
   together. The run must reproduce 2,176 gate-on and 5,376 gate-off trades or it stops.
2. **Sector.** The name's GICS sector fund (`sector_rs.GICS_SECTOR_ETF`), the 11 sector funds. SMH is not
   used. A name with no sector fund has an unknown score.
3. **Fund series.** Close and volume for the 11 funds come from one Yahoo download (split-adjusted, not
   dividend-adjusted), as in SECTOR_WASHOUT_V1. Reason, found before any result: the bar store's fund volume
   mixes Yahoo and IBKR rows, and the 20-session median steps by 0.5 to 2 times where the source changes in
   2025 and 2026, which would create or hide volume readings. Reported beside the result, not graded: how
   many trades change score when the bar store's fund series is used instead.
4. **Index point.** SPY's volatility third is "high" in `regime_conditioning_v1.build_regimes` on the signal
   session itself (the gate reads the session before; the score reads the signal session, as §5a says).
5. **Sector point.** Fund close below the mean of its last 50 closes (`sector_washout.FUND_MA`), signal
   session included.
6. **Breadth point.** In the name's sector on the signal session: at least 3 (`sector_washout.MIN_BREADTH`)
   members on the day for which `mean_reversion.entry_signal` is true, and at least 5
   (`sector_washout.MIN_PRICED`) members on the day with `mean_reversion.MIN_BARS` bars. The traded name
   counts. A name already in a trade still counts if it meets the dip rule. Fewer than 5 priced: the point is
   not earned (the score is still known).
7. **Oversold point.** Wilder RSI(2) of the fund's closes below 10: `core_candidates.rsi` and
   `core_candidates.DIP_RSI`.
8. **Volume point.** Fund volume divided by the mean of its last 20 sessions' volume, the session included
   (as CONTEXT_MODEL_V1's `vol_ratio`), at least 1.5 on the signal session or the session before.
9. **Unknown.** Any input missing (no sector fund, fewer than 50 fund closes or 20 fund volumes, no SPY label
   on the signal session) makes the score unknown. Those trades are left out and counted. Communication
   Services names before XLC has 50 sessions (it listed in June 2018) are unknown for that reason.
10. **Statistics.** The 19 Dec study's own functions: the mean is over trades, t is clustered by signal date
    (`stat`), and a difference between two groups uses the clustered standard errors of both (`diff`).
11. **P3.** Halves split at 1 Jan 2021 on the signal date. **P4.** Each year's share of the summed excess of
    score 4 or 5 trades; a total at or below zero fails. **P5.** Among trades with the index, sector and
    breadth points all earned: mean excess with at least one of oversold or volume, minus mean excess with
    neither, above zero passes. Its t is reported and is not part of the pass mark.
12. **Overlap with sector washout.** The share of trades at each score whose sector and signal date meet the
    live washout rule's conditions (`signals.sector_washout`: fund below its 50-day, fund 10-session return
    at or below −5%, the breadth test, SPY above its 200-day), ignoring its one-basket-a-sector cool-down.
13. **No look-ahead.** Every reading uses bars up to the signal session only. A test changes a later bar and
    checks that no earlier score changes.
