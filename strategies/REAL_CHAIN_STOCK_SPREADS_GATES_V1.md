# REAL_CHAIN_STOCK_SPREADS_V1 — pre-registered gates (12 Dec 2026, before any result)

Owner spec of 12 Dec 2026, after REAL_CHAIN_INDEX_SPREADS_V1 failed on SPY:
the same test on single stocks, split three ways by entry. Harness:
`backtests/studies/real_chain_stock_spreads_v1.py`. Test only.

Written while the download was running. No stock quote had been read.

## Data

- **Option quotes:** DoltHub `post-no-preference/options` (free), put
  snapshots on Mondays, Wednesdays and Fridays, 10 May 2019 to 11 Dec 2026,
  deltas −0.03 to −0.60, expiries 18–50 days out.
- **Names:** the option scan's stock list as it stood on 12 Dec 2026 (index
  funds excluded), plus the five names in the owner's spec. A name with no
  quotes in the source is listed and dropped.
- **Survivor list.** These are names that are liquid and listed today. That
  flatters every put-selling result. A failure here is strong evidence; a
  pass is weak and says so.
- **Prices:** golden daily bars. The entry spot is the store's close when it
  is within 5% of the spot implied by the chain (the strike at −0.50 delta),
  otherwise the chain's own figure, which keeps strikes and spot on the same
  footing across stock splits. The price at expiry is the entry spot moved
  by the adjusted-close return. Adjusted closes include dividends, which
  understates a put's cost slightly (a fraction of a percent of spot).
- **Earnings dates:** the research earnings history (about 244 names from
  2020). Coverage is stated; split (b) uses only names and dates it covers.

## Trade

- Expiry 21–45 days out, nearest 30.
- Short put: listed strike with delta nearest −0.25 (between −0.18 and −0.33).
- Long put: listed strike nearest 5% of spot below the short (2.5–8% below).
  A second width, nearest 10% of spot, is reported with no gate.
- Entry graded at bid/ask (sell the bid, buy the ask). Mid-way fill
  reported. No trade when the bid/ask credit is zero or negative.
- Held to expiry. Costs 0.2% of width to open, 0.2% more if it expires in
  the money. Early assignment ignored.

## Entry splits

| Split | Entry |
|---|---|
| (a) any day | every snapshot |
| (b) after earnings | snapshot 1–3 sessions after an earnings report |
| (c) pullback in an uptrend | at the entry close: 20-day EMA above 50-day EMA, close at or below 50-day EMA × 1.02, RSI(14) below 45 |

Recorded before the run: the stock-only version of (c) was tested today
(SWING_RULE_TESTS_V1, test 6) and failed: +0.62% a trade against a +1.5%
bar, no better than any uptrend day. The owner's spec asks for test 6 to
be run in parallel; it has been run and is not repeated.

## Pass, each split, all names pooled

| # | Test | Pass |
|---|---|---|
| S1 | Price rule at bid/ask | credit ÷ cost at expiry ≥ 1.5 in the full sample and each half |
| S2 | Pays after costs | mean P&L > 0 with a monthly-block t of 2 or more (one observation a calendar month, all names together), > 0 in each half |
| S3 | Against holding the stock | mean P&L as a share of width ≥ the stock's mean return over the same dates |
| S4 | (b) and (c) only: the entry adds something | each trade's P&L less its own name's any-day mean is above zero with a delete-one-month t of 2 or more, in both halves |

A split needs 100 trades to be graded. PASS needs every row that applies.

Reported with no verdict: every name separately (about 40 names: some will
pass by chance), the share of names positive, the result with the five
best names removed, each year, and split (a) by whether an earnings report
falls inside the trade's life.

## Model check (reported)

Real credit at mid ÷ the model credit used for single names so far
(Black–Scholes at 20-session realised volatility, no skew), pooled and by
name.

## Limits stated before the result

- One free source, checked against TradePro's own capture only on SPY
  (identical on 23 quotes over three days).
- Seven and a half years, hold to expiry only, three entry days a week.
- Entries overlap and names move together; every t uses calendar-month
  blocks across all names.

Nothing in this file changes after the run. Corrections go in a result file.
