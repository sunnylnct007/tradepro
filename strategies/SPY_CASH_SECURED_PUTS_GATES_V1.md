# SPY_CASH_SECURED_PUTS_V1 — one-month cash-secured puts on SPY against holding SPY

25 Dec 2026. Asked for by the owner. The pass mark and every definition
below are committed before the script produces a number. No live rule, lane
or trade-list check changes whatever the result.

## Data

The SPY chains used by `real_chain_index_spreads_v1`: free DoltHub
end-of-day quotes, Mondays, Wednesdays and Fridays. One quote day exists in
2019 and the next is in 2020, so the test starts on the first quote day of
2020 and ends at the last expiry the bars cover. SPY closes from the golden
bar store. T-bill rate: FRED 3-month constant maturity (DGS3MO), carried
forward over days without a print.

## Rule

- **The put:** on a sale day, the expiry nearest 30 days out (21 to 45),
  and the put with delta nearest the target that has a bid above zero:
  **0.20** (accepted 0.15 to 0.25) and **0.30** (accepted 0.25 to 0.35).
  No such put that day: try the next quote day.
- **Sold at the bid.** $0.65 a contract commission.
- **Fully backed by cash:** the whole account sits in T-bills, and the
  number of puts sold is the account divided by strike × 100 (fractions
  allowed, so the account is always exactly backed). No borrowing.
- **Held to expiry.** At expiry the account pays the strike less SPY's close
  if SPY closed below the strike (as if assigned and the shares sold at
  that close). No early close, no roll.
- **One put at a time.** The next is sold on the first quote day on or
  after the expiry.
- **Cash earns the T-bill rate** every calendar day, sold put or not.

## The four versions and the comparison

| Version | When it sells |
|---|---|
| 0.20 delta, always | every cycle |
| 0.20 delta, SPY above its 200-day | only if SPY's close is above its 200-day average on the sale day; otherwise the account stays in T-bills and looks again the next quote day |
| 0.30 delta, always | as above |
| 0.30 delta, SPY above its 200-day | as above |

Against **holding SPY** with dividends over the same dates, and T-bills
alone shown for reference.

## How the account is valued

At each expiry the result is exact. For the worst fall and the worst month
the account is valued at every month-end, with an open put marked at what
it would cost if it expired that day (strike less SPY's close, if
positive). That leaves out the put's remaining time value, so falls inside
a cycle are understated a little; SPY is measured on the same month-ends.

## Pass mark — for each version separately

**Return for the risk** = (return a year less the T-bill return a year)
divided by the yearly volatility of monthly returns. A version passes only
if, **in both halves** (split at the midpoint of the dates):

1. its return for the risk is above SPY's, and
2. its return a year is above T-bills (so it is not ahead merely by being
   cash).

## Reported

For each version, SPY and T-bills: return a year, volatility, return for
the risk, worst fall from a peak, worst month, each calendar year, both
halves. Also: puts sold, share that expired below the strike, average
premium as a share of strike, days spent with no put open, and the return a
year divided by the worst fall (not graded).

## Limits known before the run

Seven years, one index, about 80 monthly cycles at most: a short record
with two large falls (2020, 2022). The sale day is whichever quote day
follows an expiry, a single path; other start days would give other
numbers. Four versions are graded, so one passing by chance is not rare.
