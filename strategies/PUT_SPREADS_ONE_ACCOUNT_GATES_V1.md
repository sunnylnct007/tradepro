# PUT_SPREADS_ONE_ACCOUNT_V1 — the 350 bid/ask-judged put spreads run as one account

25 Dec 2026. Asked for by the owner for the holiday gap. **Report only: no
pass mark, no verdict and no rule change.** Written before the script
produces a number.

## Trades

The 350 put spreads kept when the price rule is judged on the bid/ask credit
(`price_rule_on_real_chains_v1`, `keep_nat`), unchanged, in entry-date order.
One contract each: dollars = result as a share of width × width in dollars
× 100. Entry at the bid/ask credit. Fees as in the parent study (0.2% of
width a side).

## Account rules

- **At most one new spread a day.**
- **At most one open spread a sector.** Sector is the desk's sector fund for
  the name (`sector_rs.sector_etf_for`; semiconductors are their own group).
  A name with no sector fund is its own group.
- **Limit on spreads open at once:** 3, 5, 10, and no limit. The no-limit
  account still obeys the two rules above.
- **When several qualify on a day:** the highest bid/ask credit relative to
  the average past loss (the larger of the full record and its two halves,
  as the rule uses). A past loss of zero ranks first; ties go to the higher
  credit, then the name.
- A slot and a sector are free again on the day a spread expires or is
  closed.
- For reference only: all 350 taken with none of these rules.

## Two ways out, reported separately

- **Held to expiry.** As in the parent study.
- **Closed at half the credit.** On each later quote day before expiry
  (the quotes are Mondays, Wednesdays and Fridays) the spread is closed if
  the cost to buy it back at the bid/ask (short put's ask less long put's
  bid) is at or below half the entry credit. Result: entry credit less that
  cost, less fees on both sides. A day with either leg unquoted is skipped.
  Not closed by expiry: held to expiry as above. The count closed early and
  the count of skipped quote days are reported.

## Reported for each of the eight accounts

Trades taken, total profit in dollars, win rate, the worst fall from a peak
in dollars, the worst month in dollars, and the most spreads open at once.

Profit is booked on the day a spread ends. The fall from a peak and the
worst month are therefore on closed results: an open spread's loss shows
when it ends, not while it builds. Also reported: the largest sum of maximum
losses open at once (width less credit, a contract), as the measure of what
was at risk.

## Limits known before the run

Same 18 names (today's survivors), end-of-day quotes three days a week,
quotes now used seven times. Which trades an account takes depends on the
order of entry, so small changes in rules can move the totals.
