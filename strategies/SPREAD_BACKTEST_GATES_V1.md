# SPREAD_BACKTEST_V1 — support-range put credit spread (pre-registered 4 Dec 2026)

Written BEFORE any result was computed. Nothing below may change after the
first run; a changed rule is a V2 with its own file.

## Question

Does selling a put credit spread below a trend name's support range, on a red
day that holds the top half of that range, make money on average with a
margin — and does the trigger beat the same spread opened on random days?

## Data

- Daily bars from the golden bar store (`daily_bars.load_bars`), dividend-
  adjusted (`close × adj_factor`, high/low/open scaled the same). All history
  the store holds (2006 onwards for most names).
- Option prices before Nov 2026 do not exist in the store, so credits and daily
  marks are MODELLED (Black–Scholes, below). Stored chain captures (Aug/Oct 2026
  onwards) are used only to calibrate the IV/HV ratio.
- FOMC decision and CPI release dates 2014–2026, read from federalreserve.gov
  and bls.gov (`strategies/events/macro_history.json`, source URLs inside).
  October 2025 CPI is missing from the BLS schedule (never published) and is
  left out.

## Universe

Default: the income engine's single-name seed (settings-kv `income_engine`)
plus the momentum rotation's current picks, semiconductors excluded. Results
are reported for each group separately. The tool takes any symbol list.

**Known bias, stated up front:** both groups are TODAY's lists. The momentum
picks were chosen because they went up, which flatters every long-side test in
absolute terms. The trigger-vs-random comparison runs on the same names and
the same days, so it is less exposed, but not immune.

## Entry trigger (on the daily close, all must hold)

1. close > SMA50 and close > SMA200, and SMA20 > SMA50;
2. relative strength vs SPY > 0 over 21 OR 63 sessions
   (stock return − SPY return, adjusted closes);
3. red day: close < previous close;
4. support range: top = SMA20, bottom = min(SMA50, lowest low of the last 20
   sessions). The close is in the top half: (top+bottom)/2 ≤ close ≤ top.

One open spread per symbol: a trigger while a spread on that name is open is
ignored.

## Spread

- Strike grid by price: <$50 → $1, <$100 → $2.50, <$500 → $5, <$1000 → $10,
  else $20.
- Short strike = the highest grid strike strictly below the range bottom.
- Width = 4.44% of price (20 at $450), rounded to the grid, at least one step.
  Long strike = short − width.
- Expiry = the monthly (third Friday) 30–45 calendar days out; the last session
  on or before it is expiry day. Time in the model = sessions left / 252.

## Credit model

Black–Scholes put, rate 4%, no dividends. σ = 30-session realised vol on the
day × the name's IV/HV ratio. Two ratios per name from the stored chains: puts
with 20–60 DTE, short band |Δ| 0.15–0.35 and long band |Δ| 0.05–0.15; per
capture day IV / HV30, then the median across days. A name with fewer than 5
capture days uses the universe median, and is flagged. Re-marked each day with
that day's σ.

- **Primary:** with the IV/HV ratios. **Also reported:** σ = HV (ratio 1).
- Costs: $0.03 a share slippage plus $0.0065 a share commission, per leg per
  transaction (entry always; exit unless held to expiry).

## Exits (checked on each close after entry, first that fires)

1. stop: close below the ENTRY-day range bottom → buy back at the model value;
2. take profit: model value ≤ 50% of the entry model credit;
3. time: 5 sessions or fewer left to expiry → buy back at the model value;
4. expiry: pay intrinsic, min(max(K_short − S, 0), width).

## Baseline (random days)

For each trigger trade: the same geometry — short distance, width and range
bottom as shares of spot, same sessions to expiry — opened on EVERY session of
the same name in the same half of history, with the same exits and costs. The
trade's baseline = the mean over those days.

## Output

n trades; n independent (distinct entry weeks across names); win rate; mean
credit and mean exit debit as shares of width; break-even (= mean debit share);
edge per trade (mean P&L share of width, and dollars per spread); how often each
exit fired; worst trade; all of it per half (split at the calendar midpoint of
the tested range), by group, and with/without an FOMC/CPI date inside the
holding window. Sensitivity: excluding trades with a one-day move > 35% inside
(a suspected bad bar).

## PASS (all must hold, primary model)

1. n ≥ 30 in each half (otherwise INCONCLUSIVE, not FAIL);
2. mean credit ≥ 1.5 × break-even in BOTH halves;
3. mean edge per trade > 0 in both halves;
4. the trigger's mean edge beats its random-day baseline over the full history
   AND in each half.

Anything else is FAIL. A FAIL is reported as a FAIL, with the numbers.

## Limits (cannot be fixed with this data)

- Modelled option prices, not traded ones: no skew beyond the two-band ratio,
  no event premium, and an IV/HV ratio calibrated on autumn 2026 applied to
  twenty years.
- Exits on daily closes only; an intraday take-profit or stop is not seen.
- Earnings are NOT excluded (the owner's live rule excludes them), so earnings
  gaps are inside the result. That is conservative for the live rule.
- Early assignment and dividends are ignored.

## Dated note — 4 Dec 2026, after a 2-name smoke run (HD, JPM), before the full run

The smoke run showed that early-history spreads on low-priced names come out
$1–2 wide with credits near 10c, where the fixed per-leg costs swamp the trade.
The owner would never take those: their live ticket rule (settings-kv
`spread_rule`, set 4 Dec, before this study) needs credit ≥ 10% of width and
≥ $1.00 a share. The output therefore ALSO reports `owner_ticket_rule_view`:
the same trades filtered by that rule, with the verdict it would give. That
view is SECONDARY and was added after seeing the smoke run. The verdict above
is unchanged and remains the rule as pre-registered.
