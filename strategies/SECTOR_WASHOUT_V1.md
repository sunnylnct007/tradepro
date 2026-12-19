# SECTOR_WASHOUT_V1 — spec and pre-registered gates (discovery grid + hold-out confirmation)

Version 1.0 · 19 Dec 2026 · Owner request ("explore all the combinations").
Status: test only. This file is committed before any number is computed.
Nothing below may be changed after the discovery run is seen, except where §6
says so.

Two owner figures in the spec as received are left out here because this
repository is public: the profit figure in §0 and the account size in §5–§7.
Limits that depended on the account size are written as a share of the
account; the arithmetic is unchanged.

## 0. Why this, and why a grid with a hold-out

Three independent findings point the same way:

| Finding | Source |
|---|---|
| Swing excess is concentrated on dates with many simultaneous entries: ≥ 10 entries/date +1.43 pts, 1–2 entries +0.31 | `SWING_MOMENTUM_REGIME_PIT_V1_RESULT.md` (PR #634) |
| Swing entries with the name's sector fund below its 50-day: +1.43 pts (t 2.62); above: −0.14 | same, reported-not-graded (seen after the run) |
| Owner's live short puts May–Dec 2026: those sold after a sector pullback were the best group; the blow-ups were sold into strength | owner's trade tally, 18 Dec |

Hypothesis H0: the edge is a sector-wide washout that mean-reverts — not a
single stock's dip. If true, it is better traded through the sector fund (one
position, no capacity problem: PIT_V1's 3-slot book took 331 of 2,176 signals
and returned 6%/yr with −34% drawdown).

The owner asked to explore all combinations. A grid this size will find
something by chance, so the design is: discover on one period, confirm on a
later one it never saw, with the number of configurations carried forward
fixed in advance.

## 1. Data (reuse; do not re-implement)

| Need | Source |
|---|---|
| Sector funds, daily OHLC, 2006 → latest | golden bar store: XLK, XLF, XLE, XLV, XLI, XLY, XLP, XLU, XLB, XLRE (from 2015), XLC (from 2018), SMH, plus SPY, QQQ (see note 1) |
| Member breadth (how many names in a sector dip on a day) | `rotation_pit_v1` point-in-time S&P 500 membership + bars + `sectors.json`; sector → fund via `sector_rs.GICS_SECTOR_ETF` |
| Regime labels | `regime_conditioning_v1.build_regimes(spy)` (trailing terciles, ADX 20/25), prior close only |
| Option prices, real | DoltHub cache `~/.cache/tradepro/dolthub_options/` — only for funds it holds; list them |
| Option prices, modelled | Black-Scholes with the fund's 20-day realised vol × 1.10 as implied vol, a fixed put skew (+2 vol pts per 10% OTM) — labelled MODELLED wherever used |
| Swing condition per member | live swing constants imported from the signal module (strict `close < mean20 − 2.25σ`, as PR #634 used) |

Known limits, to state in the result: the point-in-time cache ends 2 Dec 2026;
unpriced members (23% in 2016 → ~2% in 2026); sector funds with short
histories enter late.

## 2. Periods

| Period | Dates | Use |
|---|---|---|
| Discovery | 2008-01-01 → 2018-12-31 | run the whole grid, rank, select |
| Hold-out | 2019-01-01 → latest bar | confirm the selected configurations only |

Options variants: a real chain exists only from 2019, which is all hold-out.
So options configurations are discovered on modelled prices (2008–2018) and
confirmed on real bid/ask where the fund has it, modelled otherwise (each
reported separately).

## 3. The grid

### 3.1 Trigger (all evaluated at the close of day t, data to t only)

| Dimension | Values |
|---|---|
| A. Sector fund trend | (a0) any; (a1) fund close < its 50-day; (a2) fund close < 50-day and > 200-day (pullback in uptrend); (a3) fund close < 200-day |
| B. Sector fund drawdown | (b0) none; (b1) 10-day return ≤ −3%; (b2) ≤ −5%; (b3) ≤ −8% |
| C. Breadth inside the sector | (c0) none; (c1) ≥ 10% of priced members meet the swing condition; (c2) ≥ 20%; (c3) ≥ 3 members meet it |
| D. Market regime | (d0) any; (d1) SPY gate ON (trend & vol med/high); (d2) SPY < 200-day; (d3) SPY > 200-day |

A trigger is a combination (A, B, C, D) with at least one of A, B, C not at 0.
Cool-down: after a trigger in a sector, no new trigger in that sector until
the position from the previous one has exited.

### 3.2 Instrument

| ID | Trade | Exit |
|---|---|---|
| I1 | Buy the sector fund at the close of t | (e1) close ≥ fund's 20-day mean; (e2) 10 sessions; (e3) 20 sessions; stop on close ≤ entry × 0.92 in all three |
| I2 | Buy the members that met the swing condition that day, equal weight, max 5 (largest by market cap) | live swing exit (mean20 / −8% / 20 sessions) |
| I3 | Sell a cash-secured put on the sector fund: nearest −0.25 delta, first monthly expiry 25–50 days | (x1) hold to expiry; (x2) close at 50% of credit; (x3) close at 3× credit |
| I4 | Sell a put spread on the sector fund: short −0.25 delta, long ≈ 5% of spot lower, same expiry window | x1 / x2 / x3 |

Fills: I1/I2 at the close plus each harness's cost model. I3/I4 at mid less a
quarter of the quoted bid/ask on real chains (report full bid/ask too);
modelled prices less 3% of width (spreads) or 2% of premium (puts) to enter,
half that to exit early.

Grid size (for the record): triggers 4×4×4×4 − 4 = 252, × instrument/exit
variants (I1: 3, I2: 1, I3: 3, I4: 3) = 2,520 configurations in discovery.

### 3.3 Measures

- I1, I2: excess = trade return − the same fund's (I1) or same names' (I2)
  mean return over random days with the same hold length and the same trend
  state (fund > 200-day if the trigger requires it, any otherwise). Clustered
  t by entry date.
- I3, I4: P&L as % of capital at risk (strike × 100 for I3; width × 100 −
  credit for I4), against the same fund's any-day put sold with the same rules
  (the "null"). Monthly-block t.
- For every configuration: trades, mean, excess, t, win rate, worst trade,
  share of profit from the largest year.

## 4. Selection on discovery (fixed rule)

1. Drop configurations with fewer than 60 trades in discovery.
2. Rank the rest by clustered t of excess (I1/I2) or monthly-block t vs the
   null (I3/I4), within each instrument family (I1, I2, I3, I4).
3. Carry forward the top 3 per family (≤ 12 configurations). Record their full
   definitions in the result JSON before the hold-out is read (hash the list;
   print the hash).
4. Also carry forward the pre-named prior **P\***, regardless of rank: I1,
   trigger (a1, b0, c1, d0), exit e1 — the direct translation of the PIT_V1
   lead.

## 5. Gates on the hold-out (each carried configuration graded alone)

| # | Test | Pass |
|---|---|---|
| W1 | Hold-out mean excess (I1/I2) or mean vs null (I3/I4) | ≥ +0.50 pts and t ≥ 2.0 |
| W2 | 2021 → latest alone (the period where swing failed) | > 0 and t ≥ 1.5 |
| W3 | Discovery and hold-out agree in sign and are within a factor of 3 of each other | yes |
| W4 | Concentration: no year > 40% of profit; positive without its best sector | yes |
| W5 | Tail: worst trade ≥ −20% (I1), ≥ −25% (I2); worst single trade loss ≤ 1.5% of the account at the sizing in §7 (I3/I4) | yes |
| W6 | Multiple testing: hold-out p-value (one-sided) ≤ 0.05 / 13 (Bonferroni over the ≤ 13 carried configurations) | yes |

PASS = a configuration clears W1–W6. Any PASS is reported as a candidate for a
forward test; none is wired live by this study.

## 6. Reported, not graded

- The full discovery table (all 2,520), sorted, with the count expected to
  look "significant" by chance at t ≥ 2 (≈ 2.3% of tested configs).
- Heat maps: excess by (A × B) and (A × C), I1/e1, discovery and hold-out side
  by side.
- Sector by sector for the selected configurations (which sectors carry it;
  SMH separately).
- Real-chain vs modelled option results where both exist (calibration of the
  model).
- Account simulation for each PASS: the owner's account, risk per trade per
  §7, max 4 open, cash otherwise — CAGR, worst drawdown, worst month, time
  invested.
- Overlap with the owner's live book: how often a trigger fires in a sector
  that is already over cap in `book_risk` (semis/memory).

## 7. Sizing used for W5 and the account simulation

- I1/I2: 10% of account per sector position, max 4 open.
- I3: contracts such that assignment notional ≤ 15% of account; max 2 open
  (owner's 28 Nov cash-secured put limit).
- I4: max loss per spread ≤ the income-engine cap (1.25% of the account); max
  4 open, one per sector.

## 8. Outputs

`backtests/sector_washout_v1_discovery.json`,
`backtests/sector_washout_v1_holdout.json`,
`strategies/SECTOR_WASHOUT_V1_RESULT.md` (house format: verdict first, carried
list with hash, gate table per configuration, reported-not-graded, limits).

## 9. What happens next (owner decision)

- A PASS goes to a paper forward test: a daily `sector_washout` feed
  publishing triggers and the priced trade, graded by `simulate_signals`
  against the golden store; live only after ≥ 15 closed paper trades within
  the backtest's range.
- No PASS: the many-names-dip finding is recorded as description, and the
  owner's "sell after a sector pullback" rule stays a judgement rule, not a
  tested one.

---

# Implementation notes — fixed by the building agent before the run

These settle points the spec leaves open. They were written before any
discovery or hold-out number was computed and are part of the
pre-registration. What was looked at beforehand: which symbols each cache
holds and their date ranges, and whether the stored fund prices are clean
(note 1). No return, trigger count or trade was computed.

## Data

1. **Fund prices come from Yahoo, not the golden bar store.** The store's
   copy of the sector funds on this machine mixes dividend-adjusted and raw
   rows: XLU shows false one-day moves of up to 2.8% at the joins in 2025, and
   40 of its 10-day "≤ −3%" days disagree with Yahoo's. The twelve funds are
   downloaded once (open, high, low, close; adjusted for splits, not for
   dividends, the same convention as the member bars) into
   `~/.cache/tradepro/sector_washout_v1/funds.parquet`. SPY for the regime
   labels and the 200-day test (D) stays on the golden bar store, as in
   PR #634.
2. **Sectors traded:** XLK, XLF, XLE, XLV, XLI, XLY, XLP, XLU, XLB, XLRE, XLC,
   SMH (twelve). SPY and QQQ are not sectors and are never traded; they appear
   only in the option-model calibration. A fund needs 210 bars before it can
   trigger.
3. **Members of a sector on day t:** S&P 500 members on t with ≥ 210 bars,
   mapped by today's GICS sector in `sectors.json` through
   `GICS_SECTOR_ETF`. **SMH** has no GICS sector; its members are the S&P
   members on t from this fixed list: NVDA, AMD, INTC, MU, AVGO, QCOM, TXN,
   ADI, MCHP, NXPI, ON, AMAT, LRCX, KLAC, TER, SWKS, QRVO, MPWR, MRVL. Those
   names also count in XLK. Breadth needs at least 5 priced members that day.
4. **Swing condition** = the live `mean_reversion.entry_signal` on the
   member's close. c1/c2 = share of that day's priced members meeting it;
   c3 = at least 3 members.
5. **D.** d1 = the `build_regimes` label of the session before t is trend with
   medium or high volatility. d2/d3 = SPY close on t below/above its 200-day
   simple average. Labels start 1 Aug 2008, so d1 cannot fire before then.
6. **Periods** are assigned by entry date. The walk with its cool-down runs
   once over the whole history.

## Trades

7. **Cool-down** is per configuration and sector. A new entry is allowed from
   the session after the exit. A trade with no exit by the last bar is dropped
   and counted.
8. **I1.** Entry at the close of t. From t+1, on each close: stop
   (close ≤ entry × 0.92) first; then e1 close ≥ the fund's 20-day simple
   average (no time limit), e2 after 10 sessions, e3 after 20 sessions. Cost
   0.05% a side.
9. **I2.** The basket is the sector's members meeting the swing condition on
   t, at most 5. Market value on the day is not held before 2012, so "largest"
   is by median dollar volume (close × volume) over the 60 sessions to t. Each
   member exits by the live `exit_decision`; cost 0.05% a side; the trade's
   return is the equal-weight mean; the position ends when the last member
   exits. No member meeting the condition = no trade and no cool-down.
10. **Control for I1/I2 excess.** Same fund (I1) or same name (I2); every
    session in the same period in the same trend state; close-to-close return
    over the trade's own hold length; no cost. Trend state for I1: fund above
    its 200-day for a2, below it for a3, any day otherwise. For I2: the name
    above its 200-day and a member. The trade's own entry days are left out
    (I2: every day the name meets the swing condition). Every qualifying day
    is used, which is the mean a random draw estimates.
11. **Modelled options (I3, I4).** Implied vol at the money = 1.10 × the
    fund's 20-day realised vol (population standard deviation of daily
    returns × √252). Vol at strike K = that + 0.20 × max(1 − K/S, 0). Rate =
    the repo constant `ivhv_index_spreads.R`. Expiry = the first third Friday
    25–50 calendar days after t, settled at the close of the last session on
    or before it. Short strike = the strike whose Black-Scholes put delta is
    −0.25 (continuous: fund prices are split-adjusted, so listed strikes
    cannot be reproduced). I4 long strike = short strike − 5% of spot.
    Repriced at each close with that day's vol.
12. **Modelled fills.** I3: receive model price × 0.98; closing early costs
    model price × 1.01. I4: receive model spread − 3% of width; closing early
    costs model spread + 1.5% of width. At expiry: intrinsic value, no cost.
13. **Exits.** x1 = hold to expiry. x2 = close at the first close where the
    cost to close is ≤ 50% of the credit received, otherwise expiry. x3 =
    close at the first close where the cost to close is ≥ 3 × the credit,
    otherwise expiry.
14. **P&L** = (credit − cost to close or settle) ÷ capital at risk, in
    percent. Capital at risk: short strike (I3); width − credit (I4).
15. **Null for I3/I4.** The same instrument and exit sold on every session of
    the same fund in the same period (no cool-down). "Vs null" = the trade's
    P&L − that mean. t = t of the monthly means of that difference, by entry
    month (`real_chain_index_spreads_v1.month_t`).
16. **Real chains.** The cache holds SPY, QQQ and XLK (Monday, Wednesday and
    Friday snapshots from 2019, puts between −0.55 and −0.02 delta) and a
    partial DIA. Of the traded funds only XLK has real quotes. For a carried
    I3/I4 configuration the XLK hold-out entries that fall on a snapshot day
    are also priced on the real chain: third-Friday expiry 25–50 days out
    (a listed expiry within one day of it), short = bid > 0 put nearest −0.25
    delta within 0.18–0.32, long = strike nearest 5% of spot lower within
    3–7%; sold at mid − a quarter of the bid/ask, bought at mid + a quarter;
    full bid/ask reported beside it. x2/x3 are checked on snapshot days on
    which the contract is quoted. Spot for the chain = the close with later
    splits undone. **The gates are read on the modelled hold-out**, the only
    one that covers every sector; the XLK real-chain figures are reported
    beside it. A pass by an I3/I4 configuration is therefore a MODELLED pass.

## Selection and gates

17. **Two stages.** `--stage discovery` computes only entries before
    2019-01-01, writes the discovery JSON with the carried list and its
    SHA-256, and is committed. `--stage holdout` reads the carried list from
    that file, checks the hash and grades it.
18. **Selection.** Configurations whose discovery trade lists are identical
    (same sectors and entry dates, same instrument and exit) count once; the
    first in grid order is kept. Rank is by t, highest first, whatever its
    sign. P\* is carried in addition; if it is already in the top 3 the
    carried list has 12 or fewer.
19. **Statistics.** I1/I2: mean over trades; t = `regime_regrade_v1.clustered_t`
    (cluster = entry date). I3/I4: mean over trades; t = monthly-block t.
    One-sided p = 1 − Φ(t).
20. **W2** uses hold-out trades entered from 2021-01-01, with the hold-out
    control or null.
21. **W3.** Same sign, and hold-out mean ÷ discovery mean between 1/3 and 3.
22. **W4.** Profit = summed excess (I1/I2) or summed P&L vs null (I3/I4) over
    hold-out trades. Year share = a calendar year's sum ÷ the total; a total
    at or below zero fails. "Without its best sector" = the mean after
    removing the sector with the largest sum, which must be above zero.
23. **W5.** I1: lowest trade return. I2: lowest single member return. I3: the
    position's assignment notional is 15% of the account, so a loss of 1.5%
    of the account is a P&L of −10% of the strike; pass = worst P&L ≥ −10%.
    I4: the maximum loss of a spread is sized at 1.25% of the account, so it
    passes by construction; the worst P&L is reported. Hold-out trades.
24. **W6.** p ≤ 0.05 / 13, whatever the number carried.
25. **Reported.** Heat maps hold C = c0, D = d0 (A × B) and B = b0, D = d0
    (A × C). The account simulation is run only for a PASS. Live-book overlap
    is reported as the share of each carried configuration's hold-out
    triggers that fall in SMH or XLK, with no account figure.
