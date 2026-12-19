# SWING_MOMENTUM_REGIME_PIT_V1 — result (19 Dec 2026)

Gates: `SWING_MOMENTUM_REGIME_PIT_V1.md` (registered 2e1d58a1, before any
number was computed). Harness:
`backtests/studies/swing_momentum_regime_pit_v1.py`. Full numbers:
`backtests/swing_momentum_regime_pit_v1_result.json`.

Universe: S&P 500 members on the day, 601 priced names, entries 2016-01-01 to
2 Dec 2026. Unpriced members: 23% in 2016 falling to 2% in 2026. Rules are the
live functions, called. Entry and exit at the close, 0.05% a side.

## Verdicts

| Test | Verdict | Why |
|---|---|---|
| T1: swing, regime gate on | **FAIL** (4 of 5 gates) | T1a: mean excess +0.92 pts passes the level, clustered t 1.94 against a bar of 2.0 |
| T2: momentum pullback, trend sessions | **FAIL** (0 of 3 gates) | Excess −0.29 pts: it does worse than holding the same names on any day above the 200-day |

**Part B is not built. Swing stays parked. Momentum pullback stays parked.**
The gates were fixed before the run and are not moved for a near miss.

## T1 — swing with the gate on

Gate on = SPY trending (ADX ≥ 25) with medium or high volatility, read at the
prior close. 2,176 trades with the gate on, 5,376 with it off.

| # | Test | Bar | Result | |
|---|---|---|---|---|
| T1a | mean excess, gate on | ≥ +0.50 pts, t ≥ 2.0 | +0.92 pts, t 1.94 | **FAIL** |
| T1b | each half | > 0 in both | +1.29 (2016–2020), +0.63 (2021 on) | pass |
| T1c | gate on − gate off | ≥ +0.50 pts, t ≥ 2.0 | +0.77 pts, t 2.06 | pass |
| T1d | concentration | no year > 40%; > 0 without the five best names | largest year 27.5% (2021); +0.84 without them | pass |
| T1e | win rate | ≥ 60% | 70.7% | pass |

Raw return with the gate on: +1.22% a trade, worst −25.9%, median hold 9
sessions. With it off: +0.48%, excess +0.15 pts, 65.6% won, worst −38.2%.

What sits behind the t of 1.94:

- **The second half carries no weight on its own.** 2021 on: mean excess
  +0.63 pts, clustered t 0.26. 2016–2020: +1.29 pts, t 3.1.
- **The excess comes from days when many names dip together.** 464 entry
  dates; the median date has 2 trades. Dates with 10 or more trades hold
  1,069 of the 2,176 trades and average +1.43 pts. Dates with 1 or 2 trades
  (246 dates) average +0.31. The mean across dates is +0.44.
- A book capped at 3 positions takes 331 of the 2,176 signals, so it mostly
  cannot hold the days that carry the result.

## T2 — momentum pullback

| # | Test | Bar | Result | |
|---|---|---|---|---|
| T2a | mean excess, trend sessions | ≥ +0.50 pts, t ≥ 2.0, > 0 in both halves | −0.29 pts, t −0.87; −0.15 and −0.40 | **FAIL** |
| T2b | trend − range | ≥ +0.50 pts, t ≥ 2.0 | +0.30 pts, t 0.90 | **FAIL** |
| T2c | tail, trend sessions | worst ≥ −25% | worst −39.5% | **FAIL** |

- 7,220 trades in trend sessions: raw +0.98% a trade, 43.8% won, median hold
  36 sessions. The control (same names, any day above the 200-day, same hold)
  earns more. All 11,754 trades: raw +0.86%, excess −0.39 pts.
- No regime cell passes. Best cell: medium volatility / neutral, +0.71 pts
  (354 trades, t −0.23).
- T2c as written is also met by reporting a cap. For the record: a −40% gap
  costs 1% of the account at 2.5% a position; 20 slots at that size return
  3.4% a year (worst drawdown −9.8%). At 5% a position: 6.0% a year, worst
  drawdown −18.3%.

## Reported, not graded

**Survivorship gap (today's live list, 179 names, against members on the day).**

| | Members on the day | Today's list | Gap |
|---|---|---|---|
| Swing, gate on, excess | +0.92 pts (t 1.94) | +1.05 pts (t 0.90) | +0.13 |
| Swing, gate off, excess | +0.15 pts | +0.26 pts | +0.11 |
| Swing, gate on, raw | +1.22% | +1.58% | +0.36 |
| Momentum, all trades, raw | +0.86% | +1.82% | +0.96 |
| Momentum, all trades, excess | −0.39 pts | −0.36 pts | +0.03 |

- Swing: the regime lead is not a survivor effect. The level is about the
  same on both lists. On today's list it is also short of the bar (t 0.90).
- Momentum: the raw return doubles on today's list (+1.82% against +0.86%).
  That is the survivor effect. The excess is negative on both.
- 142 of today's names are priced from the point-in-time cache, 37 from the
  golden bar store, 1 has no bars.

**Swing by regime, members on the day (excess, pts).**

| Volatility | Range | Neutral | Trend |
|---|---|---|---|
| Low | +0.05 (1,519) | −0.23 (383) | +0.32 (1,952) |
| Medium | +1.09 (621) | −1.69 (214) | +0.55 (1,296) |
| High | −0.24 (553) | −0.05 (134) | +1.46 (880, t 2.28) |

High volatility / trend is the one cell with a t above 2. Medium / trend, the
strongest cell on the survivor list in September (+1.18, t 3.95), is +0.55
here (t 0.45). The September table used the high and the low inside the day
for exits, a longer history and a discard of 35% one-day moves; this run uses
closes only, from 2016.

**Sector fund at entry (swing, gate on).** Fund below its 50-day average:
1,436 trades, +1.43 pts, t 2.62, 75.1% won. Fund above: 717 trades,
−0.14 pts, 61.9% won. 23 trades have no sector fund. This is description. It
agrees with the many-names-dip-together finding and is not a tested rule.

**Gap losses.** Swing gate on: 15 trades worse than −15% (0.69%), 2 worse than
−25%. Gate off: 23 (0.43%), 2 worse than −25%. Momentum, all trades: 53 worse
than −15%, 6 worse than −25%, worst −81.7%.

**Calendar.** Gate on for this share of sessions: 2016 28%, 2017 2%, 2018 45%,
2019 54%, 2020 44%, 2021 25%, 2022 61%, 2023 20%, 2024 25%, 2025 38%, 2026 43%.

**Capacity.** 2,176 gate-on signals over 101 months with a gate-on session:
21.5 a month on average, 15 in the median month with any. Capped at 3, the
book holds 1.26 positions on average.

**Account, swing gate on, 3 slots, a third of the account each.** 6.0% a year,
worst drawdown −34.0%, worst month −19.5%. Worst signal months: March 2020
(15 trades, −7.1% a trade), February 2025 (7, −6.9%), January 2018 (13,
−6.6%).

**Exits, swing gate on.** Target 77.2%, stop 16.5%, timeout 6.3%.

**With the 35% one-day discard.** It removes 1 swing trade and 3 momentum
trades. No verdict changes (swing gate on unchanged; gate on − gate off
+0.76 pts, t 2.04).

## Checks on the harness

- The pre-filter loses no signal: the live entry function, run on every bar of
  25 names for both rules, fires nowhere the pre-filter rejects.
- One trade traced by hand (entry below the band and above the 200-day,
  member on the day, label from the prior session, return to the cent).
- All 2,757 sessions from 2016 carry a regime label; no trade was dropped as
  unlabelled or for lack of a control. Dropped as unfinished at the last bar:
  15 swing, 169 momentum.

## Limits

- Members with no price history are missing (23% of 2016 members). They are
  mostly names that were later delisted, so the result still flatters the
  rules.
- Prices are adjusted for splits and not for dividends; exits are on daily
  closes.
- The control pays no costs and the trades do, so excess is understated by
  0.10 pts.
- The 3-slot account takes trades from the one-position-per-name list. A
  capped book that skips a signal could take a later one on the same name;
  this is not modelled.
- The sector split and the many-names days were seen after the run. Any rule
  built on them needs its own gates, registered first.

## What it means

- The regime gate does improve swing (+0.77 pts over gate off, t 2.06), and
  that holds on members on the day. The gated rule on its own does not clear
  the bar for a forward test, and since 2021 its excess is not
  distinguishable from zero.
- Momentum pullback has no edge over holding the same names. Its headline
  +1.42% a trade was the survivor list.
- One lead for a separate test, if the owner wants it: swing entries on days
  when many names dip together (or when the name's sector fund is below its
  50-day average). It would need new pre-registered gates and a way to hold
  more than 3 positions on those days.
