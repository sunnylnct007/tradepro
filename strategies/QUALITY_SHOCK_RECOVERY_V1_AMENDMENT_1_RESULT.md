# QUALITY_SHOCK_RECOVERY_V1 — Amendment 1: result (18 Dec 2026)

Gates: `QUALITY_SHOCK_RECOVERY_V1_AMENDMENT_1.md`, committed before the run (90bd96be).
Harnesses: `backtests/studies/quality_shock_context_v1.py`, `backtests/studies/regime_regrade_v1.py`.
Figures: `backtests/quality_shock_context_v1_result.json`, `backtests/regime_regrade_v1_result.json`.

## Verdicts

| | Verdict | +10 sessions, excess over the same stock's ordinary sessions |
|---|---|---|
| H1 stock-specific beats sector-wide | **UNDERPOWERED** | 120 events (+0.03%) vs 7 (+1.16%); 300 an arm needed |
| H2 no catalyst beats a catalyst | **NOT TESTABLE** | 97 vs 7; the feed starts 15 May 2026, 1,042 shocks fall before it |
| H3 trend beats range | **FAIL** | trend −0.30% (762) vs range +0.78% (325): −1.08 points, the wrong way; by date the difference is nil (t 0.05) |
| D medium vol + trending still leads on excess | **HOLDS** | +1.18% excess (raw +1.55%), 5,806 trades, date-clustered t 3.95; all four 27 Sep gates pass on excess |

All shocks together: 1,145 events, +1.09% raw, **+0.12% excess, t 0.26**, worst −62.6%.

## H1 — why it could not be read

An 8% fall almost never stays within 2 points of its sector fund: 7 such
events in nine years. The hypothesis cannot be tested on the base file's
shock. It is not re-cut here.

## The scouted 3% dip (reported, no verdict)

Stock above its 200-day, SPY above its 200-day, sector fund above its 50-day,
no earnings beside it.

| List | Stock-specific | Sector-wide | Difference | t |
|---|---|---|---|---|
| Tradeable universe (169 stocks) | −0.08% (2,754) | +0.34% (1,046) | −0.42 points | −1.57 |
| Point-in-time S&P 500 | −0.49% (2,067) | +0.78% (666) | −1.28 points | −2.43 |

The scouting's +2.0 points for stock-specific dips does not appear on either
list; the sign is the other way on both. Sector-wide dips are not a rule
either: +0.34% (t 0.97) and +0.78% (t 1.55) on their own.

## H3 and the regime table of shocks

No cell of the 3 × 3 table of shocks has an excess with a clustered t above
1.2. Shocks with SPY above its 200-day: +0.76% excess (t 0.52); below: −1.19%.

## D — the swing regime table on excess

27,311 swing trades on today's store (960 tracked names; the 27 Sep run had
22,254), 25,479 in labelled sessions. Pooled excess +0.50% a trade.

| SPY vol / trend | Trades | Raw | Excess | t (by date) |
|---|---|---|---|---|
| medium / trend | 5,806 | +1.55% | +1.18% | 3.95 |
| high / trend | 4,223 | +1.10% | +0.76% | 2.43 |
| low / trend | 6,063 | +0.76% | +0.35% | −0.59 |
| low / range | 4,434 | +0.70% | +0.29% | −0.58 |
| medium / range | 1,819 | +0.38% | −0.06% | −0.93 |
| high / range | 1,245 | −0.17% | −0.56% | 0.06 |

Drift took 0.37 points off the best cell, not most of it. The order holds in
both halves (+0.80% and +1.48%).

**Limits, which keep this a lead and not a rule:** the names are today's list,
so failed companies are missing; the cell was found on 27 Sep on largely the
same data, so this is a re-grade, not a fresh test; where the trade mean and
the by-date t disagree in sign (low vol cells, medium / neutral), the gain sits
on a few crowded dates. The live swing shadow book since 9 Sep is negative.

## Predictions against results

| Prediction | Result |
|---|---|
| H1 underpowered; dip gap +0.5 to +1.0, t under 2.5 | underpowered: right. Dip gap −0.42: wrong sign |
| H2 not testable | right |
| H3 fails, under 0.5 point | fails; −1.08 by event, nil by date |
| D: the lead shrinks by more than half | **wrong**: it kept 76% |

## Data notes

* 244 published names: 39 funds removed; 36 stocks excluded by the 35%
  one-day-move guard (listed in the result file; most are real moves such as
  NFLX, ORCL, UBER, HOOD, so the guard removes some of the falls in question);
  36 stocks with no sector fund left out of H1 only. 169 stocks ran.
* Window 2018-01-01 to 2026-11-18. 114 of the names end on 9–10 Nov in the
  local store; this does not move a nine-year result.
* Point-in-time column: 1,369 of 1,884 shocks are UNKNOWN for earnings, because
  the earnings history covers the 244 names only.
* The stop arm was computed for shocks only.

## What follows

* The catalyst hypothesis needs history the feed does not hold. SEC 8-K
  filings are free and go back decades; a backfill would make H2 testable. A
  new pre-registration, not this one.
* D is the one result worth a forward record: swing entries tagged by SPY
  regime at entry, medium vol + trending against the rest, judged on trades
  after 18 Dec 2026.
* The base file's own primary cells (120 and 250 sessions) are still not run.
