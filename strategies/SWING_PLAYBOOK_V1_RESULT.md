# SWING_PLAYBOOK_V1 — result of the two backtests (19 Dec 2026)

Spec, gates and implementation notes: `SWING_PLAYBOOK_V1.md` (registered
6a67bdc0; notes and harness c2b1ceb6, both before any number was computed).
Harness: `backtests/studies/swing_playbook_v1.py`. Output:
`backtests/swing_playbook_v1_result.json`.

Period 2 Jan 2008 → 2 Dec 2026. Point-in-time S&P 500 members, daily closes
adjusted for splits only. Cost 0.05% a side.

## Verdict

**Both lanes fail on daily closes. Fast lane 1 of 5 gates; trend lane 2 of 5.**

- **Fast lane (setup A bought at the close, exits on closes):** 12,161 trades,
  mean −0.02% a trade, 47.6% won. Against the same names' ordinary 5-session
  return it is 0.14 points *worse* (t −2.74).
- **Trend lane:** 7,027 trades, mean +0.64% a trade, 57.5% won — and that is
  what the same names returned over the same holding lengths on any day
  (excess −0.11 points, t −0.97).
- This does not test the playbook as the owner trades it. The 5-minute VWAP
  entry, the intraday stop, the earnings-reaction setup, the news switch and
  the choice of name on the day are not in daily closes. What it shows is that
  the rules that *can* be written down mechanically carry no edge by
  themselves, so whatever the owner's quick trades earned came from the parts
  that are not written down, or from eight months of one sector rising.

Nothing here changes the forward log, which is the only test of the full
playbook.

## Fast lane gates

| # | Test | Result | Pass |
|---|---|---|---|
| FL1 | mean ≥ +0.5% and excess ≥ +0.3 pts, t ≥ 2.0 | mean −0.02%, excess −0.14 pts, t −2.74 | no |
| FL2 | both halves: excess > 0, t ≥ 1.5 | 2008–2016 −0.19 pts (t −1.29); 2017 on −0.09 pts (t −2.46) | no |
| FL3 | no year > 40% of total excess | total excess is negative | no |
| FL4 | either switch OFF has a lower mean than both ON | both ON −0.01% (11,991 trades); either OFF +0.05% (22,106) | no |
| FL5 | ≥ 300 trades | 12,161 | yes |

## Trend lane gates

| # | Test | Result | Pass |
|---|---|---|---|
| TL1 | excess ≥ +0.5 pts, t ≥ 2.0 | −0.11 pts, t −0.97 | no |
| TL2 | both halves: excess > 0, t ≥ 1.5 | 2008–2016 −0.14 pts (t −0.92); 2017 on −0.08 pts (t −0.43) | no |
| TL3 | no year > 40% of total excess | total excess is negative | no |
| TL4 | ≤ 10% of trades ever ≥ 20% below entry | 4.6%; worst trade −70.7% | yes |
| TL5 | ≥ 200 trades | 7,027 (190 names) | yes |

## Reported, not graded

**Fast lane, by how the trade ended**

| Exit | Trades | Mean | Won |
|---|---|---|---|
| Held to the close of day 5 | 5,733 | +1.45% | 74.1% |
| Target (+6%) | 537 | +7.21% | 100% |
| Trailed out under the 10-day after +4% | 96 | +2.61% | 100% |
| Switch turned OFF while below entry | 3,524 | −1.05% | 25.3% |
| Stop (close ≤ −2.5%) | 2,257 | −3.95% | 0.4% |

- The stop is checked on the close, so the average stopped trade lost 3.95%,
  not 2.5%.
- The "switch turned OFF" exit closed 29% of all trades at a loss. Without it
  the both-ON sample is about the same (−0.01%): the exit neither saved nor
  cost money on average.
- Trades that survive to day 5 won 74% — the same figure as the owner's
  quick trades — but that is selection: they are the ones no stop removed.

**The playbook's own review bars, on the backtest:** win rate 47.6% (bar
≥ 60%); average win ÷ average loss 1.09 (bar ≥ 1.5); mean −0.02% (bar > +1%).
None met.

**The watch list alone** (nine of the ten names had trades as S&P members):
417 trades, mean +0.35%, 48.4% won, average win +4.3%, average loss −3.4%.
Excess −0.47 points (t −1.97): these names rose more on ordinary days than
after this setup.

**Capped at 3 open and 2 a sector, with the losing-streak pause:** 1,652
trades, mean +0.05%, excess −0.11 points (t −0.85).

**Switches:** the market switch (SPY above its 200-day and a trending label)
was ON on 41.8% of sessions; SPY alone was above its 200-day on 76.9%. Each
sector switch was ON 45–58% of the time.

**Trend lane**

- Exits: 1,412 trades reached +9% (median 18 sessions); 5,587 left on a close
  below the 50-day at a mean −1.72% (46.9% won); 28 were open at the end.
- Holding length: median 14 sessions, 90% under 56, longest 200.
- The spec's flagged gap — a trade that never regains its 50-day has no exit
  — was rare: 22 trades, mean −5.9%, worst −20.9%, longest 57 sessions (all
  ended with the data). The −70.7% worst trade fell that far before it first
  closed back above its 50-day; the rule has no stop.
- **The playbook's entry table, redone on point-in-time members** (mean return
  over the next 30 sessions, low-beta top-100 names):

| Bought when | 2008–2014 | 2015–2020 | 2021–2026 |
|---|---|---|---|
| Below the 200-day | +0.31% | +1.42% | +1.49% |
| At or below the 50-day | +0.53% | +1.35% | +1.60% |
| More than 2% above the 50-day | +0.84% | +0.39% | +0.07% |

  The playbook's ordering (weakness beats strength) holds from 2015 on, at
  about half the size it showed on fifteen of today's winners, and is reversed
  in 2008–2014. As a trade with the playbook's exits it does not beat holding
  the same names.

## Limits

- No highs, lows or intraday bars: the entry timing, the "upper half of the
  range" close, the −3.5% intraday stop and setup B are untested. ATR is from
  close-to-close changes.
- Earnings dates were on file for only 17% of fast-lane trades; the other 83%
  were not screened for a report inside 5 sessions.
- One read of 2008–2026, no hold-out; 2019–2026 had been read by two earlier
  studies. A fail needs no hold-out; a pass would have.
- The $500m traded-value bar is deflated by SPY's price; a different deflator
  changes which names qualify in early years.
- Members without bars in the cache (38% in 2008, 2% in 2026) are missing.
- "Options listed", "no stock-specific bad news" and the news switch are not
  modelled.

## What stands

The forward log (§8) starts on the session of 21 Dec 2026 and is the test of
the playbook as traded. Review at 20 closed fast-lane rows against the
playbook's own bars.
