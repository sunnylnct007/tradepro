# ORB_VWAP_SECTOR_V1 — pre-registered gates (13 Dec 2026, before any result)

Owner work list, "test 11": opening range, VWAP and sector confluence,
intraday. Harness: `backtests/studies/orb_vwap_sector_v1.py`. Test only.

Written while the missing 5-minute history was downloading. No trade had
been computed.

Already on the register and relevant: the opening-range half of
INTRADAY_VWAP_ORB_V1 failed (payoff 0.90, 28 Sep); rule 7 (opening-range
breakout on stocks in play) made +0.11% a trade with t about 1.0 (14 Nov);
breakout-bar volume added nothing (16 Nov).

## Data

- 5-minute bars, IBKR, regular session only (09:30–16:00 New York),
  1 Aug 2024 to 11 Dec 2026. Names: MU, SNDK, AMD, NVDA, MRVL, DELL, AVGO.
  Sector reference: SMH.
- The golden store holds that window for AMD, MRVL, DELL, AVGO and SNDK.
  It holds 15 sessions of SMH, 93 of NVDA and has gaps in MU. Those three
  are downloaded from IBKR for the same window into a research cache
  (`~/.cache/tradepro/intraday_5m/`), not into the golden store.
- SNDK was listed in February 2025, so it has under two years.
- A session needs at least 70 bars for the stock and for SMH to be used.
- Daily bars (golden store) give the previous close and the daily averages.
- These seven names were chosen because the owner trades them. They are
  among the strongest stocks of the period. That flatters the long side
  and penalises the short side; the result says which.

## Definitions (all known at the bar where they are used)

- **Opening range (OR):** high and low of 09:30–10:00. Range = high − low.
  A 15-minute version (09:30–09:45) is reported for sensitivity only.
- **VWAP:** from 09:30, typical price × volume, cumulative to the bar.
- **SMH up on the day:** SMH's close at that bar above SMH's previous daily
  close. **Flat or red:** SMH at or below +0.10% on the day.
- **Opening volume:** the stock's volume in the opening range, against the
  mean of the same figure over the previous 20 sessions.
- **Signal bars:** 5-minute bars closing from the end of the opening range
  to 15:00. Entry at the OPEN of the next bar. One trade per setup, per
  name, per day: the first signal.

## Setups

1. **Breakout long.** A bar closes above the OR high, and above VWAP, with
   SMH up on the day, and opening volume above its 20-day average.
   Stop: OR low. Target: entry + 2 × range.
2. **Breakdown short.** A bar closes below the OR low, below VWAP, SMH down
   on the day, opening volume above its 20-day average. Stop: OR high.
   Target: entry − 2 × range.
3. **Failed-breakout fade (short).** A bar's high goes above the OR high;
   then, within 60 minutes of that first break, a bar closes below VWAP
   with SMH flat or red. Daily filter: the entry-day's previous close is
   within 2% of the highest high of the previous 20 sessions, or within 2%
   of the 200-day average. Target: entry − 2 × range.
   **Stop, my reading:** the spec says "the other side of the opening
   range", which for this short has no plain meaning. Registered as the
   highest high made since the break (the failed breakout's high).

**Exits.** Stop and target are checked on each bar's high and low. A bar
that holds both counts as the stop. A bar that opens through the stop
exits at its open. Otherwise exit at the close of the 15:55 bar. Nothing
is held overnight.

**Costs.** 2bp of price a side, plus 1 cent a share a side.

**R.** Profit after costs ÷ (entry − stop), per share.

## The plain setup and the filters

"Plain" is the price trigger alone: a close beyond the range (setups 1, 2),
or the break-then-close-below-VWAP (setup 3) with no SMH and no daily
filter. Each filter's contribution is the mean R of the trades it keeps
less the mean R of the plain setup's trades on the same sample, with a
day-block t. Reported for VWAP, SMH, volume, and all three together.

Reported separately, no verdict: news days (overnight gap over 3% either
way, or opening volume above 1.5 × its 20-day average) against other days;
earnings weeks against other weeks (research earnings history; coverage
stated); previous close above or below the 50-day average.

## Graded: the three setups exactly as written above

Each setup, all seven names pooled, the whole window.

| # | Pass |
|---|---|
| T1 | mean R per trade ≥ +0.15 after costs |
| T2 | day-block t ≥ 2 (one observation per session: that day's mean R) |
| T3 | mean R above zero in each half of the window |
| T4 | mean R above zero in at least 4 of the 7 names |
| T5 | at $25,000 a position, the median winning trade is worth more than £200 after costs ($254 at 1.27) |
| T6 | at least 100 trades |

A setup passes with all six. T5's position size is mine: the spec says
"sized so a normal winner is worth more than £200" and gives no size.
$25,000 is the size the earlier intraday proposal used.

Also reported: trades, win rate, mean move in %, worst losing streak, each
half, each name.

## Variations (owner, 13 Dec: "we can modify the version and see if any combination works")

Trying combinations until one works always finds one. With the grid below
(240 versions) several would clear t = 2 on luck alone. So the search and
the grading use different days.

- **Search period:** sessions before 1 Jan 2026. **Holdout:** 2026.
  No variation's 2026 result is looked at during the search.
- **Grid, breakout long and breakdown short (96 each):** opening range 15
  or 30 minutes × target 1 × range, 2 × range, or none (hold to close) ×
  stop at the far side or at the middle of the range × each of VWAP, SMH
  and volume filters on or off.
- **Grid, fade (48):** opening range 15 or 30 × target 1 ×, 2 × or none ×
  failure window 60 or 120 minutes × SMH condition on or off × daily
  filter on or off.
- **Selection:** for each setup, the version with the highest day-block t
  of mean R in the search period, among versions with at least 100 trades
  there. One version per setup. No second pick.
- **Graded once on the holdout:** T1, T2, T4 and T5 as above on 2026 alone;
  T3 as each half of 2026; T6 as at least 50 trades.
- **Reported so the search can be judged:** how many of the versions were
  positive in the search period; the rank correlation between a version's
  mean R in the search period and in the holdout; and the holdout result
  of the registered base version beside the chosen one.

A version that wins the search and fails the holdout is a FAIL. A holdout
pass on names picked in hindsight is a candidate for a forward paper
record, not a strategy.

## Limits stated before the result

- Seven hand-picked winners, 28 months, one strongly rising period for
  semiconductors with one sharp fall late in 2026.
- 5-minute bars: a stop and target inside one bar are resolved against the
  trade. Entries at the next bar's open ignore queue position; the 1 cent
  is the allowance for it.
- Trades in seven semiconductor names on the same day are close to one
  bet. The day-block t allows for that; the trade count overstates the
  evidence.
- Short sales assume the shares can be borrowed at no cost intraday.

Nothing in this file changes after the run. Corrections go in a result file.

## Amendment 1 — 13 Dec 2026, while writing the harness, before any result

- A trade whose risk (entry to stop) is under 0.1% of the entry price is
  not taken, and is counted. With a risk of a few cents the costs alone are
  several R and one such trade would swamp the mean. This matters mostly
  for the fade, whose stop can sit close to the entry.
- A trade whose entry would already be beyond its stop is not taken.
- Missing 5-minute bars inside a used session are filled with the previous
  close and zero volume.
