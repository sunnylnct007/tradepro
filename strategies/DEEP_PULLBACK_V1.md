# DEEP_PULLBACK_V1 — is a name far below its 50-day average a better day to buy it?

19 Dec 2026. The owner, on DESK_VERDICT_BACKTEST_V1 failing: "it cannot be
that u can pick stock on any random day". Gates written before the test below
produced a number.

## What was seen before writing this (exploration, stated)

On the 15 trend-lane names, every day 2007–2026 was sorted by how far the close
sat from its 50-day average, and the next 20 sessions compared with the name's
own average 20 sessions:

| Close vs 50-day | below −8% | −8 to −4 | −4 to −2 | −2 to 0 | 0 to 2 | 2 to 4 | 4 to 8 | above 8% |
|---|---|---|---|---|---|---|---|---|
| Points vs own average | +1.78 | +0.65 | +0.30 | +0.15 | −0.06 | −0.32 | −0.54 | −0.65 |

The order holds in both halves. So days do differ, by depth of the fall; the
desk-verdict rules did not use depth and refused falling names.

**Why that table is not evidence yet:** the 15 names are today's large
survivors. Buying a deep fall in a name already known to have recovered is
flattered by exactly that knowledge. The days overlap and no error bar was
computed. The test below uses different data: every S&P 500 member as it was
on the day, including names later removed.

## Rule tested

- **Names:** point-in-time S&P 500 members (the member list of the entry day),
  from 1 Jan 2008. Bars: the rotation_pit_v1 cache, closes adjusted for splits.
- **Entry:** the close of the first day a member's close is **8% or more below
  its 50-day average**. No new entry in that name for 20 sessions.
- **Hold:** 20 sessions, close to close, dividends included, less 10 basis
  points for the round trip.
- **A name whose bars end inside the 20 sessions** (taken over, removed,
  failed) is valued at its last stored close, and the count is reported.

## Comparisons

- **Same day, all members:** the equal-weight average 20-session return of
  every member priced on the entry day. This is the gate that matters: deep
  falls cluster in sell-offs, when everything bounces.
- **Same name, other days:** the name's average 20-session return over its
  member days.
- SPY over the same sessions, reported.

t-values use one observation per calendar month of entry, because entries
bunch and their 20-session windows overlap.

## Gates — all must hold

| Gate | Test |
|---|---|
| D1 | At least 1,000 entries |
| D2 | Mean excess over the same-day all-member average above 0, t at least 2.0 |
| D3 | Mean excess over the name's own average above 0, t at least 2.0 |
| D4 | D2's mean above 0 in both halves (before and from 1 Jan 2017) |
| D5 | No calendar year carries more than 40% of the summed D2 excess |

## Reported, not graded

- The same for a fall of 4% to 8% below the 50-day, and for 15% or more.
- Entries split by: close above or below the 200-day average; SPY above or
  below its 200-day average.
- The loss tail: share of entries down more than 20%, and the worst.
- Share of member-days with no price in the cache, by year (missing dead
  names flatter this rule), and entries whose bars ended inside the hold.
- 5- and 10-session holds.
