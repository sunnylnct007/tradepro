# REAL_CHAIN_INDEX_SPREADS_V1 — pre-registered gates (12 Dec 2026, before any result)

## Question

The owner's test of 11 Dec 2026: "my put-spread price rule at real historical
bid/ask prices against holding the index, after costs, with both halves of
the history reported separately." And work list A1 of 12 Dec: iron condor
against put spread only, on SPY and QQQ.

Until today no real option-price history was held, and the owner ruled on
12 Dec that none is bought before free or held data has been tried. This
test uses a free source. Harness: `backtests/studies/real_chain_index_spreads_v1.py`.
Test only. Nothing goes live from it.

## Data

- **Option quotes:** the public DoltHub database `post-no-preference/options`
  (free, no account). End-of-day snapshots on Mondays, Wednesdays and
  Fridays with bid, ask, implied volatility and delta, for three or four
  expiries (about 2, 4 and 6–9 weeks out) and a limited set of strikes.
  Downloaded for SPY and QQQ, deltas 0.02–0.55, from the first snapshot the
  source holds to 11 Dec 2026. The first date found is reported; it is
  expected to be in 2019. Research cache, not the golden store.
- **Not checked by us:** the source's own collection method. Its quotes are
  compared with the chains TradePro captured itself on the overlapping days
  of November–December 2026, and the gap is reported. If the two differ by
  more than 15% of credit at mid on the median day, no verdict is given.
- **Underlying:** golden daily bars. The raw close settles the spread at
  expiry; the adjusted close gives the index's own return.
- **Entered before the download finished:** this file was written while the
  download was running. No quote had been read by any analysis code.

## Trades

On every snapshot date, for the expiry 21–45 days out nearest 30 days:

- **Put spread:** short the listed put with delta nearest −0.20 (must be
  between −0.13 and −0.28). Long the listed put nearest 2.5% of spot below
  it (must be 1.5–4% of spot below). Width is the real strike difference.
- **Call spread:** short the listed call with delta nearest +0.15 (0.09 to
  0.22), long the listed call nearest 2.5% of spot above it.
- **Iron condor:** both, on the same date and expiry. Risk is one width (the
  wider side).
- **Entry price, graded:** short leg at the bid, long leg at the ask. The
  mid is reported beside it. A leg with no bid, or a spread whose bid/ask
  credit is zero or negative, is not traded and is counted.
- **Exit:** held to expiry and settled on the raw close of the expiry date
  (the last trading day on or before it). The source does not follow a
  contract day by day, so "close at 3× credit" and take-profit exits cannot
  be tested and are not.
- **Costs:** 0.2% of width to open; a further 0.2% when the spread expires
  in the money. (IBKR commissions on a $10–17 wide index spread.)

## Measures

- P&L per trade as a share of width; win rate; worst calendar year.
- **The owner's price rule:** mean credit ÷ mean cost at expiry, at bid/ask.
- **Against holding the index:** one trade per expiry cycle (the first
  snapshot after the previous trade expired), with the account fully
  backing the width, so the account's return for the cycle is the P&L as a
  share of width. No interest on the cash is added. Compounded, against
  the index's total return over the same dates, with the worst drawdown of
  each.
- Halves: split at the midpoint date of the sample.

## Pass, SPY and QQQ each, put spread

| # | Test | Pass |
|---|---|---|
| P1 | Price rule at bid/ask | credit ÷ cost ≥ 1.5 over the full sample and in each half |
| P2 | Pays after costs | mean P&L > 0 with a monthly-block t of 2 or more, and > 0 in each half |
| P3 | Against holding | fully backed account's yearly return ≥ the index's over the same dates |

The verdict is PASS only with all three on both funds. P1 and P2 without P3
is reported as "pays, but less than holding the index", with both
drawdowns, for the owner to weigh.

## Iron condor against put spread (reported with its own verdict)

The condor is better only if its mean P&L per trade (on its width) exceeds
the put spread's on the same dates by a monthly-block t of 2 or more, in
both halves, on both funds. The call side alone is reported, to check the
other agent's "QQQ call side loses about 4% a trade".

## Model check (reported)

For every trade, the real credit at mid against the model credit of
INDEX_SPREAD_YIELD_AND_EARLY_CLOSE_V1 (VIX/VXN, with skew), by year. This
says how far the 20-year model results can be trusted.

## Limits stated before the result

- About seven years, with one 2020 and one 2022. It cannot speak for 2008.
- Three snapshots a week, limited strikes: the 0.20-delta strike is the
  nearest listed, not exact. The realised delta is reported.
- Entries overlap; every t uses calendar-month blocks, and the account
  series uses one trade per cycle.
- A single free source. A pass here is the proof the owner asked for before
  buying data, not a replacement for it.

Nothing in this file changes after the run. Corrections go in a result file.

## Amendment 1 — 12 Dec 2026, after the download, before any result

The source holds no QQQ quotes (nor IWM or SMH): all 1,244 QQQ requests came
back empty. It holds SPY from 10 May 2019 (1,050 snapshot dates with quotes),
DIA, XLK and single stocks. No analysis code had read a quote when this was
written; only row counts per date were looked at.

- **The verdict is on SPY alone.** P1–P3 and the condor comparison are
  unchanged and apply to SPY.
- **XLK and DIA are run as reported side cases, with no verdict weight**:
  XLK as the nearest listed fund to the Nasdaq side, DIA as a second broad
  index. They have no volatility index in the model, so they carry no model
  check. If either disagrees in sign with SPY on P1 or P2, the result says so.
- QQQ at real prices remains untested.

## Amendment 2 — 12 Dec 2026, AFTER the SPY result for P1–P3 was seen

Stated plainly: this is added after a result. P1 as registered grades the
average of every entry. The owner's price rule is a filter: take the trade
only when the credit is at least 1.5 times the historical break-even. P1
does not test that, and the unconditional result (which stands as run) does
not answer it. The rule is the owner's and its 1.5 threshold is not tuned
here.

**Rule as tested (R1).** For each snapshot date, the historical break-even
is the mean cost at expiry of the same structure (0.20-delta put spread,
2.5% wide, 21–30 days) over every entry from 2007 whose expiry was at least
45 days before the snapshot date, taken from daily closes (the REAL cost
series of INDEX_SPREAD_YIELD_AND_EARLY_CLOSE_V1). The trade is taken when
the bid/ask credit is at least 1.5 times that figure.

**R1 passes** if the trades it takes have a mean P&L above zero after costs
with a monthly-block t of 2 or more, positive in each half, on at least 100
trades. Also reported: the trades the rule rejects, and the same split at
1.25 times, as a shape check with no verdict.
