# RICH_IV_SPREADS_V1 — pre-registered gates (14 Dec 2026, before any result)

Owner work list, "test 13": sell a 30–45 day, 20–30 delta credit spread
only when options are rich: 30-day implied volatility at least 1.2 times
20-day realised volatility, and IV rank at least 50. Compared with the same
spreads sold with no filter. Harness:
`backtests/studies/rich_iv_spreads_v1.py`. Test only.

Written while the extra quote history was downloading. No trade had been
computed.

Already on the register and relevant: single-stock put spreads at real
bid/ask lose on any day (credit ÷ cost 0.78, t −2.71, 13 Dec); IV ÷ HV of
1.15 or more failed as a filter on index spreads at model prices (5 Dec);
puts sold into a sell-off were assigned 3.5 times more often (10 Nov). A
high IV rank and a sell-off usually arrive together, so the filter is
expected to select sell-off days.

## Data

- IBKR serves no history for expired options, and TradePro's own capture
  starts in August 2026. The test uses the free end-of-day history already
  used on 13 Dec (DoltHub `post-no-preference/options`): Monday, Wednesday
  and Friday snapshots with bid, ask, IV and delta, 2019 to 11 Dec 2026.
- Names. Owner's list where the source has quotes: MU, AMD, NVDA, GOOGL,
  AVGO, ORCL, STX, WDC, DELL, META, MRVL, PLTR, SNDK, HOOD (SNOW and CRDO
  if the download finds them). Index: SPY. For breadth outside
  semiconductors: the 34 other stocks already held from the 13 Dec study
  (banks, health care, staples, energy, industrials, software).
- **Not testable at real prices: QQQ, IWM, GLD, TLT, SMH.** The source
  has no rows for them. They are left out, not modelled.
- Prices: golden daily bars; entry spot checked against the chain as on
  13 Dec. Earnings dates: research history, from late 2020.

## The trade (puts are graded)

- Expiry 30–45 days out, nearest 37.
- Short put: delta nearest −0.25, between −0.20 and −0.30. Long put: the
  listed strike nearest 5% of spot below (2.5–8%).
- Entry: mid less an allowance of a quarter of the gap between mid and
  the bid/ask credit. Bid/ask and plain mid are reported beside it.
- Held to expiry. Costs 0.2% of width to open and 0.2% more if it expires
  in the money. One trade per name per snapshot.

## The filter

- IV: the implied volatility of the put nearest −0.50 delta in the
  traded expiry, on the entry day.
- Realised: 20-session close-to-close volatility, annualised, at entry.
- IV rank: where today's IV sits between its lowest and highest reading
  over the prior 365 days of snapshots for that name; needs 100 readings.
- RICH = IV ÷ realised ≥ 1.2 and IV rank ≥ 50. Reported beside it: each
  condition alone, and NOT RICH.

Trades with no IV rank yet (a name's first year) are in neither group.
"No filter" means every trade that has a rank.

## Pass, all names pooled

| # | Test | Pass |
|---|---|---|
| R1 | Price rule | RICH credit ÷ cost at expiry ≥ 1.5, full sample and each half |
| R2 | Pays after costs | RICH mean P&L > 0 with a monthly-block t of 2 or more, > 0 in each half |
| R3 | The filter is the edge | each RICH trade's P&L less its own name's no-filter mean is above zero with a delete-one-month t of 2 or more, in both halves |
| R4 | Not one name or one year | no single name and no single year gives more than 40% of the RICH profit; still positive with the five best names removed |

RICH needs 100 trades. PASS needs all four.

Reported with no verdict: the owner's names, SPY and the other stocks
separately; each year; each name; RICH split by whether earnings fall
inside the trade and by whether SPY is below its 200-day average; a side
run with expiries 21–50 days (the source lists 30–45 day expiries on a
minority of days); 10% wide spreads.

## Call spreads (reported)

The same trade mirrored with calls (short +0.25 delta, long 5% above),
same filter, for the names with call quotes held from 13 Dec. Not graded.

## Size (reported)

An account that risks 1.5% of its value as the maximum loss on each
trade, one open trade per name, new trades skipped while open maximum
loss is 30% of the account or more. Yearly return and worst fall, RICH
against no filter.

## Limits known in advance

- A survivor list: names liquid and listed today.
- One free source, three entry days a week, hold to expiry only. No early
  close, no roll.
- The fill between mid and bid/ask is an assumption; both ends are shown.
- Seven and a half years, less each name's first year for the rank.
- Entries overlap and names move together; every t uses calendar months.

## Amendment 1 (14 Dec 2026, before any trade was computed)

The 13 Dec work showed this source lists a 30–45 day expiry on a minority
of snapshots, so an IV taken from the traded expiry would leave most days
with no reading and the one-year rank could never collect 100. The IV
reading is therefore the implied volatility of the put nearest −0.50 delta
in the expiry nearest 30 days out (18–50 days), on every snapshot. That is
also the owner's wording ("30-day implied volatility"). The ratio and the
rank both use this reading. The traded expiry is unchanged (30–45 days).
Call spreads use the same reading, so both sides are filtered on the same
days.
