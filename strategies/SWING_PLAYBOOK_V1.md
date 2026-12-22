# SWING_PLAYBOOK_V1 — sector momentum swing playbook: forward log + pre-registered backtests

Version 1.0 · 19 Dec 2026 · Owner playbook.
Status: paper log from the session of 21 Dec 2026; two backtests. Committed
before any backtest number is computed and before the first row is logged.

The repository is public. The playbook as received rests on the owner's own
fills; the money results, position sizes in dollars, individual trades and the
state of the live book are not reproduced here. Sizes are written as a share
of the account. The rules are unchanged.

## 0. Where it comes from

The owner's stock round trips from May to December 2026 show one pattern that
paid: quick swings in the strongest names of a rising sector, closed within
five trading days (about three in four won; average win about +4.3%, average
loss about −2.3%). The same names held past five days, added to while falling,
or traded after the sector had turned produced almost all the losses (held
past five days: about two in five won). Steady large caps held with the trend
did well on a small sample. This agrees with the desk's tests: dip-buying pays
in a trending market and loses in a falling or choppy one
(SWING_MOMENTUM_REGIME_PIT_V1, SECTOR_WASHOUT_V1).

The fills are the owner's evidence. They are one person, eight months, one
sector cycle. §7 says what the desk tests on history and what only the forward
log can answer.

## 1. When the playbook is on (all on the prior daily close)

| Switch | ON when | OFF when |
|---|---|---|
| Market | SPY above its 200-day average; market state trending (not a high-volatility range) | SPY closes below its 200-day, or the state turns range-bound |
| Sector | sector fund above its 50-day average, and its 20-day average above its 50-day | fund closes below its 50-day, or the downtrend alarm fires for that sector (EARLY_WARNING_V1, if one passes) |
| News | no sector-wide negative catalyst in the last 2 sessions | a news-driven sector drop: wait for a new base |

OFF stops new entries. Open trades follow their exits; when a switch turns OFF
with a trade open and below its entry, it is exited at the next daily close.

## 2. What to trade (fast lane)

1. Stock above its 50-day and 200-day averages.
2. 20-day return at least its sector fund's.
3. Average daily traded value over $500m; options listed.
4. No earnings in the next 5 trading days (unless the trade is the earnings
   reaction, setup B).
5. At most 2 names from one sector open at once.

A fixed watch list of ten memory, semiconductor and software names, plus the
nightly `core_candidates` list outside those groups.

## 3. Entries

**Setup A — pullback in the uptrend.** The name has pulled back 1–3 sessions,
or had one red day of −2% or more, with no stock-specific bad news; price
within about 1 ATR of its 10- or 20-day average; entry on the 5-minute chart
after the first 30 minutes when price reclaims session VWAP and holds it for
two bars, or at the close if it closes in the upper half of its range; never
on a day the name is already up more than 3%.

**Setup B — earnings reaction.** After a report the name gaps and holds (the
first 30-minute low is not broken by 11:00 New York); entry on the reclaim of
VWAP or of the first-30-minute high; same exits and size.

## 4. Exits (fast lane)

| Exit | Rule |
|---|---|
| Target | sell half at +4%; trail the rest with the 10-day average, or +6%, whichever first |
| Stop | daily close 2.5% below entry; hard intraday stop at −3.5% |
| Time stop | close at the end of trading day 5 if neither has hit |
| Sector off | exit at the next close if the sector switch turns OFF and the trade is below entry |

A swing is never converted into a long-term hold.

## 5. Trend lane (steady large caps)

| Rule | Setting |
|---|---|
| Names | low-beta large caps outside semis and memory |
| Entry | on a daily close at or below the 50-day average, or below the 200-day after a selloff, with RSI(14) under 50; never more than 2% above the 50-day |
| Target | +8–10%, or trail with the 50-day |
| Exit | daily close below the 50-day |
| Time limit | none |
| Size | about a third to two thirds of a fast-lane trade; never averaged down |

The playbook's own check of this entry used 15 of today's large caps over
2015–2026 and says itself that history flatters them. §7 tests it on
point-in-time members.

## 6. Size and limits

About 5% of the account a trade (fixed); 3 open swings at most, 2 in one
sector; no adds once a trade is more than 5% below entry; leverage guide
(stocks + put obligations + spread maximum losses) ≤ 1.2× net liquidation and
any one sector ≤ 25%; after 3 stops in a row, no new swings for 5 trading
days. Options sit beside swings only where they have passed a test (covered
calls on long-term holdings into strength; put spreads at support with a
floor; the post-earnings cash-secured put). No call spreads against rising
names; no single-stock shorts.

## 7. What TradePro tests on history (fixed now)

Data: the `rotation_pit_v1` point-in-time S&P 500 cache (closes adjusted for
splits only; **no highs or lows**; ends 2 Dec 2026), sector funds as
SECTOR_WASHOUT_V1, SPY and its regime labels as SWING_MOMENTUM_REGIME_PIT_V1.
Period 2008 → 2 Dec 2026, read once. 2019–2026 has been read by two earlier
studies of nearby rules, so there is no untouched hold-out: a pass here is a
reason to keep logging, not a licence to size up. Cost 0.05% a side.

### 7.1 Fast lane, the part daily closes can test (FL)

What cannot be tested on this data, and is therefore left to the forward log:
the 5-minute VWAP entry, the "closes in the upper half of its range" entry,
the intraday −3.5% stop, setup B, "no stock-specific bad news", the news
switch, "options listed". The test is of the rule **without** those.

- Market switch: SPY close > its 200-day average and the regime label of the
  prior session is "trend" (any volatility bucket except a high-volatility
  range — a label that is trend is not a range).
- Sector switch: the name's fund (GICS map; the 19-name list for SMH takes
  precedence for those names) close > its 50-day average and its 20-day
  average > its 50-day average.
- Name: an S&P member that day; ≥ 210 bars; close > its 50-day and 200-day;
  20-day return ≥ its fund's; 20-session mean dollar volume > $500m in
  December-2026 dollars, deflated by SPY's price (a fixed dollar bar would
  admit almost nothing in 2008); no earnings in the next 5 sessions (the
  cache's earnings dates; where a name has none, it is not excluded and the
  count is reported).
- Setup A at the close: 1, 2 or 3 consecutive lower closes ending today, or
  today's close ≤ −2% on the day; |close − nearer of the 10- and 20-day
  averages| ≤ 1 ATR, ATR taken as the 14-session mean absolute close-to-close
  change (no highs or lows); today's change ≤ +3% (true by construction).
  Entry at today's close. One open trade per name.
- Exits on daily closes: stop at the first close ≤ entry × 0.975; half sold at
  the first close ≥ entry × 1.04, the rest at the first later close below the
  10-day average or ≥ entry × 1.06; everything left sold at the close of
  session 5; if the market or sector switch is OFF on a close and the trade is
  below entry, sold at the next close.
- All signals are taken (no 3-open cap) for the gates; the capped version
  (3 open, 2 a sector, largest 20-day return first; 5-session pause after 3
  stops in a row) is reported.

| # | Test | Pass |
|---|---|---|
| FL1 | Mean per trade after costs | ≥ +0.5%, and excess over the name's own control ≥ +0.3 pts with entry-date-clustered t ≥ 2.0 |
| FL2 | Both halves (2008–2016, 2017 → latest) | excess > 0 and t ≥ 1.5 in each |
| FL3 | Not one year | no year > 40% of total excess |
| FL4 | The switches earn their place | the same setup with either switch OFF has a lower mean than with both ON |
| FL5 | Count | ≥ 300 trades |

Control = the same name's mean 5-session return (after the same costs) over
days it was a member, above its 200-day, with ≥ 210 bars, in the same period,
entry days excluded.

Reported, not graded: the playbook's own review bars on the backtest (win rate
≥ 60%; average win ÷ average loss ≥ 1.5; mean > +1%); results on the fixed
watch list alone; exits by reason; the capped version; by year.

### 7.2 Trend lane (TL)

- Names, mechanically: S&P members that day among the 100 largest by
  60-session median dollar volume, 250-session beta to SPY ≤ 1.0, not in the
  SMH list and not one of the four memory/storage names.
- Entry at a daily close when RSI(14) < 50 and (close ≤ its 50-day average, or
  close < its 200-day average). One open trade per name.
- Exit, as the playbook reads once its two exit lines are reconciled (a trade
  entered at or below the 50-day cannot also be stopped by "a close below the
  50-day" on day one): sold at the first close ≥ entry × 1.09 (the middle of
  +8–10%); or, once the trade has closed above its 50-day average at least
  once, at the first later close below it. No time limit and no stop, as
  written. **Flagged to the owner:** as written, a trade that never regains
  its 50-day has no exit; the test reports how many such trades there are and
  how far they fell.
- Trades still open at the end of the data are marked at the last close and
  reported separately, not dropped silently.

| # | Test | Pass |
|---|---|---|
| TL1 | Mean excess over the name's own control (same holding length, days above or below the 200-day alike) | ≥ +0.5 pts with entry-date-clustered t ≥ 2.0 |
| TL2 | Both halves | excess > 0 and t ≥ 1.5 in each |
| TL3 | Not one year | no year > 40% of total excess |
| TL4 | Tail stated | worst trade and the share of trades that at some close were ≥ 20% below entry — reported; fails only if that share exceeds 10% |
| TL5 | Count | ≥ 200 trades |

Reported: the playbook's own table redone on point-in-time members — mean
30-session return after a close below the 200-day, at or below the 50-day,
and more than 2% above the 50-day, for 2015–2020 and 2021–2026.

## 8. Forward log (from the session of 21 Dec 2026)

Feed `swing_playbook`, nightly after the close, a list and a log — no orders:

- the three switches (market; each sector fund; news shown as "owner's
  judgement — not evaluated");
- fast-lane setup-A names at the close (the §7.1 rule on current members and
  the watch list), each stamped with the switch state, stop, target and the
  5-day date;
- trend-lane names at the close (§7.2), logged separately as
  `swing_playbook_trend`;
- every row appended to the candidate log
  (`get_candidate_log("swing_playbook")`), and graded each night from that log
  by the exits above.

These are paper entries at the official close, graded against the price
store. The owner's own trades are not read and not logged here. Entries timed
on the 5-minute chart, setup B and the leverage ratio after each trade are the
owner's to log.

Review at 20 closed fast-lane rows, against the playbook's bars: win rate
≥ 60%; average win ÷ average loss ≥ 1.5; mean per trade > +1%; none held past
5 sessions.

## 9. Outputs

`backtests/studies/swing_playbook_v1.py`, `backtests/swing_playbook_v1_result.json`,
`strategies/SWING_PLAYBOOK_V1_RESULT.md` (house format), a register entry, the
feed and its MCP tool `get_swing_playbook()`.

## 10. Implementation notes (fixed before any number was computed, 19 Dec 2026)

1. Averages, ATR, RSI and dollar volume are computed on each name's own bars;
   a name needs 210 of them. Fund and SPY values are those of the same date.
2. FL4 compares like with like: the both-ON sample and the either-OFF sample
   are both run **without** the "switch turns OFF" exit (in the OFF sample
   that exit would fire on day one). FL1–FL3 and FL5 use the rule with it.
3. Earnings dates are held for about 240 names and mostly from 2020; a trade
   with no earnings date on file for its name is kept, and the share of trades
   so covered is reported.
4. A trade whose name stops trading before its exit (index removal with the
   bars ending, a takeover) is closed at its last close and counted as
   "ended with the data"; such trades stay in every mean.
5. Trend lane: "after a selloff" is not given a number in the playbook and is
   not added; the entry is as §7.2 states. Beta is the 250-session slope of
   the name's daily return on SPY's. The 30-session table uses the same
   universe days, one observation per name per day.
6. Clustered t = the t statistic of the per-entry-date mean excess.

## 11. Paper order lanes (added 19 Dec 2026, after the result; owner asked)

The owner asked for the playbook to trade in the IBKR paper account. Two order
lanes read the nightly log (§8) and never recompute it:

| Lane | Strategy id | Size | Caps |
|---|---|---|---|
| Fast | `swing_playbook_ibkr` | $5,000 a trade | 3 open, 2 in one sector |
| Trend | `swing_playbook_trend_ibkr` | $2,000 a trade | 5 open |

- Buy: market order at the open after the log lists a name (to 11:00 New
  York). Fast lane: the log's order (strongest 20-session return first), and
  only names whose earnings date was checked. Trend lane: most traded first.
- Sell: market order at the open after the log closes the trade. The whole
  position; the log's half-sale at +4% is not copied. If the log cannot be
  read, the fast lane sells after 8 sessions held; the trend lane holds.
- Every order records the close it was decided on, sells included, so the
  board sets each round trip beside the log's booking of the same trade.

These lanes change no gate and no number above. The §8 log remains the test of
the rule; the lanes measure what orders get against it. The rule failed §7 on
daily closes, so this is execution practice, in the paper account only.

## Amendment, 22 Dec 2026: member set reduced

Owner: the nightly load of every S&P member is a waste of time. The forward log
reads only the members the desk harvests every night (about 225 of 503), plus
the watch names. "The 100 largest" is taken among those. Made the day after the
forward log started, before any entry was logged.
