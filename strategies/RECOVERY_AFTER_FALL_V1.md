# RECOVERY_AFTER_FALL_V1 — do large names come back after a 20% fall, and does a big run-up before the fall slow the recovery?

19 Dec 2026. The owner's two views, written as tests before any number is produced:

1. "fundamentally good stocks will come back even after fallback"
2. "some stocks that have weirdly increased like SNDK might struggle a bit and will need more time for reversal"

He named TSLA, AAPL and GOOGL as names he holds to be safer.

## Seen before writing this

- DEEP_PULLBACK_V1: a member 8%+ below its 50-day beat its own average by +0.52 points over 20 sessions,
  but not the average member the same day (+0.12, t 1.01).
- MARKET_DIP_TIMING_V1: waiting in cash for a weak market lost to buying now.
- Nothing has been measured on 20% falls, on one-year holds, on recovery of the old high, or on run-up before a peak.

## Why not test it on the names he likes today

Any name he is comfortable with today has, by that fact, come back from its past falls. A test on today's list
can only say yes. So "good" has to be decided on the day of the fall, from what was known then.

**Reading of "fundamentally good" (mine, fixed here):** the 50 S&P 500 members with the largest dollar volume
(close × volume, mean of the prior 252 sessions) on the day of the fall. It is a size reading, not a quality
reading; FUNDAMENTAL_RANKS (18 Dec) found no usable point-in-time quality rank. The owner can replace it.

## Data

Point-in-time S&P 500 members, `rotation_pit_v1` cache, total return (adjusted close), 2008 to 2026.
Known gap: dead names have no price (33% of 2008 member-days, 5% of 2024), which flatters every recovery figure.

## Event

- **Fall:** the first close at which a member is 20% or more below its highest close of the prior 252 sessions.
- **Peak:** that highest close. **Run-up:** the name's return over the 252 sessions ending at the peak.
- One event at a time per name: no new event until the old high is regained or 252 sessions have passed.
- **Recovered:** a later close at or above the peak close, dividends included.
- Events need 252 sessions of calendar after them; a name whose prices stop inside the window is valued at its
  last close and counted as not recovered.
- Entry at the event day's close; 10 basis points a round trip.

## Gates — all must hold

| Gate | Test |
|---|---|
| R1 | At least 300 events in large names |
| R2 | Large names bought on the event day: mean 252-session return minus SPY's over the same sessions above 0, t at least 2.0 (one observation per calendar quarter of entry) |
| R3 | R2's mean above 0 in both halves (events before and from 1 Jan 2017) |
| R4 | Among all member events, the top third by run-up regains its old high within 252 sessions less often than the bottom third, by 10 points or more, and the sign holds in both halves |
| R5 | No calendar year carries more than 40% of R2's summed excess |

R2, R3 and R5 grade view 1 as a trade: coming back is only useful if buying the fall beats holding the index.
R4 grades view 2. Run-up thirds are cut within each calendar year of events.

## Reported, not graded

- Share regaining the old high within 126, 252, 504 and 756 sessions, and the median sessions taken: large names, the rest, each run-up third.
- 252-session return and excess over SPY for each run-up third, and for large names split by run-up.
- Share of events down a further 20% or more from the entry at the 252-session mark; the worst event.
- Falls of 30% and 40%.
- TSLA, AAPL and GOOGL: each one's own events while a member (date, run-up, sessions to regain the high, 252-session return). Three names chosen today; a description, not evidence.
