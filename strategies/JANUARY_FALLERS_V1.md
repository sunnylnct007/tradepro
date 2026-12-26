# JANUARY_FALLERS_V1 — do S&P 500 members 20% or more below their high at the end of December beat the rest in January?

26 Dec 2026. The owner's request, written as a test before any number is produced:

> S&P 500 members on the day, 20%+ below the 52-week high at the last close of December. Buy equally, sell at
> the last close of January, 0.1% cost. Compare with all members and SPY over the same month, and with the same
> rule in the other 11 months. Include delisted names. Pass mark: at least +1.5 points over all members, t of at
> least 2, both halves positive.

## Seen before writing this

- RECOVERY_AFTER_FALL_V1 (19 Dec): large names bought on the day of a 20% fall and held a year did not beat SPY.
- DEEP_PULLBACK_V1: a member 8%+ below its 50-day did not beat the average member the same day.
- Nothing here has been measured by calendar month, or on a one-month hold from a month-end.

## Data

Point-in-time S&P 500 members and daily bars from the `rotation_pit_v1` cache, as it stands (not refreshed):
bars 1 June 2006 to 3 December 2026.

**Delisted names.** The member lists include every name that was in the index on the day, dead or alive. Prices
are the limit: the cache holds no price for most names that have since stopped trading (33% of 2008 member-days,
21% of 2016, 5% of 2024). A name without a price cannot be judged or bought, so it is missing from the fallers
and from the all-members basket alike. The missing names are mostly failures and takeovers. Each year's share of
members without a price on the December day is reported beside its result, and the second half (far smaller gap)
is read on its own. This run does not buy data.

## Rule

- **Decision day:** the last session of December, each year from 2007 to 2025 (19 Januaries, 2008 to 2026).
- **Members:** the index list in force on that day.
- **Faller:** a member whose close that day is 20% or more below its highest close of the 252 sessions ending
  that day (split-adjusted closes, dividends not added back; at least 200 sessions of history needed).
- **Buy** every faller in equal amounts at that close. **Sell** at the close of the last session of January.
- **Return:** total return (dividends included) less 0.1% for the round trip.
- A name whose prices stop inside the month is valued at its last close.
- **All members:** every member with a price on the decision day, equal amounts, same dates, same treatment of a
  name whose prices stop, no cost charged. **SPY:** total return over the same dates, no cost charged.

## Pass mark — all three must hold

One observation per year: the fallers' January return (after cost) minus the all-members return.

| Gate | Test |
|---|---|
| J1 | Mean of the yearly differences is +1.5 points or more |
| J2 | t of at least 2.0 on those yearly differences (mean ÷ (standard deviation ÷ √years)) |
| J3 | The mean difference is above zero in both halves: Januaries 2008 to 2016, and 2017 to 2026 |

A year with no faller gives no observation. Nothing else is graded, and the gates are not moved after the run.

## Reported, not graded

- Each year: number of fallers, their return, all members, SPY, the difference, and the share of members with no
  price on the decision day.
- Share of years the fallers beat all members; the best and worst year; the mean with the best year removed.
- The fallers against SPY: mean difference and t, the same way.
- **The other 11 months:** the same rule at the last close of every other month, sold at the last close of the
  month after (entries from the end of 2007 to the end of October 2026). For each of the 12 months: years, mean
  faller count, mean difference over all members, t, and where January ranks among the twelve. With twelve
  months tried, the best one will look good by chance, so January is read against the other eleven.
- One example year in full.
