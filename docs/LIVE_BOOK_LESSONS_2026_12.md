# Live-book lessons, December 2026, and the gates they become

Builds on [LIVE_BOOK_LESSONS_2026_11.md](LIVE_BOOK_LESSONS_2026_11.md). No
account figures, positions or P&L in this file (public repo); the owner keeps
those privately.

## The main finding

Most December mistakes broke rules that were already written in the November
lessons, for example:

- "a short call in a hedge is a second bet";
- "decide on green days";
- "earnings-in-expiry".

The rules existed but nothing enforced them at the moment of the trade. So this
amendment turns them into checks that block, not notes.

## Lessons

| What happened | Lesson | Rule for TradePro |
|---|---|---|
| Call credit spreads sold against short puts on names in daily uptrends | They capped the upside and hedged nothing; the short call was a second bet | Short call (or call credit spread) on a name in a daily uptrend: STOP, unless the name is at resistance AND the call is covered by shares |
| Buy calls given before the 3-month daily structure was checked; reversed once the owner pointed at the chart | The daily structure must come first | Any long-stock check runs desk-verdict step 1 first: daily downtrend = STOP |
| A stock was called a dip-buy the day after its earnings | A post-earnings move is not a dip | The earnings row looks back 5 sessions as well as ahead; a report inside that window = CAUTION "move is the earnings reaction" |
| The only index hedge expires mid-January and nothing replaces it; earlier hedges were bought after falls | Hedges lapse silently and get bought in panics | Hedge calendar: flag every hedge 21 days before expiry; propose a replacement only on a green close (no new hedge after a −2% index day) |
| Two strategies on one name conflicted (short put + bear call spread) | Each leg looked fine alone; together they capped the upside | When a check adds a leg to a name already held, show the combined payoff at expiry at −20/−10/0/+10/+20% and flag any range where the new leg loses while the old one already wins |
| ~40 option legs across ~20 names | Too many positions to hold a view on each | Position gauge: count active non-core positions; CAUTION above 10, STOP above 14 unless the check closes or reduces one |
| Trades opened because the owner wanted "a trade today" | Nothing passing is a valid answer | The desk prints "NO TRADE TODAY: nothing passes" as an explicit line, not an empty list |
| Every option trade mixed hedge and bet thinking | Purpose decides the rules | `pre_trade_check` takes purpose = hedge \| bet (required). Hedge = long protection only (put or put spread, no short call leg), green-day entry, sized to the exposure it covers. Bet = must PASS `spread_check` or be a desk BUY |
| Size was not tied to the market | The market state matters more than the pick (CONTEXT_MODEL_V1 finding) | Market light (already requested) sets size: RED = no full-size new bets, no new cash-secured puts |

## Enforcement

- `pre_trade_check` verdicts become STOP / CAUTION / CLEAR, and STOP is final
  for that trade.
- An override is logged with a one-line reason and counted on the desk
  ("overrides this month: N").
- It still places nothing. Owner basics 1 is unchanged.

## Order of build

1. `purpose` field plus the short-call-in-uptrend STOP and the daily-downtrend
   STOP (the two most expensive mistakes).
2. Earnings look-back of 5 sessions.
3. Combined payoff per name.
4. Hedge calendar.
5. Position gauge and the "NO TRADE TODAY" line.

## Note on the live-book rule

The 19 Dec ruling stands: signal lists do not read the live book. These checks
live in `pre_trade_check`, which the owner runs himself before placing a trade.

- Rows 1 to 3 need no book.
- Combined payoff, the hedge calendar and the position gauge need positions.
  Until Flex is unlocked, they use the IBKR Web API positions read, and say
  which source they used.

## Build status (21 Dec 2026)

**Built: steps 1 and 2** (step 2 approved by the owner on 21 Dec), in `strategies/tradepro_strategies/pre_trade.py`.
These are the owner's rules, not tested edges; the answer says so.

How each rule was read where the text left a choice:

- **Daily uptrend / downtrend**: the desk verdict's own 3-month reading. Up =
  the last swing high and the last swing low are both above the ones before;
  down = both below; anything else is mixed and stops nothing.
- **At resistance**: the price is within 2% below a daily swing high or the
  3-month high. Above the 3-month high is a breakout, not resistance
  (settings `pre_trade.resistance_pct`).
- **Covered by shares**: 100 shares per short call after the trade. A bought
  call (the long leg of a call credit spread) does not count as cover for this
  rule. If the book is older than the last close, the answer is CANNOT TELL.
- **Daily-downtrend STOP** applies to stock purchases. It does not yet apply to
  short puts or bought calls on the same name.
- **Hedge**: a bought put, or a put spread with the higher strike bought.
  Anything else given as a hedge is a STOP. The index is SPY: −2% or worse on
  the day is a STOP, any other red day a CAUTION, and before the US open the
  rule cannot be checked. Size against the exposure covered is not checked yet.
- **Bet**: shares or bought calls need a desk BUY on the name. A credit spread
  (put or call) must PASS `spread_check`. Other structures (a single bought put,
  a single sold option) are a CAUTION: neither test covers them.
- **Purpose** is required only for a trade that opens or adds. Left out, the
  answer is CANNOT TELL.
- **CANNOT TELL stays** as a fourth answer: an input that could not be read is
  never shown as CLEAR.
- **Earnings look-back** also shows on the desk verdict list: a BUY row carries
  the CAUTION in its reason. It changes no verdict (DESK_VERDICT_V1 amendment 6).
- **Override**: `override_reason` on `pre_trade_check`. Only a STOP can be
  overridden; the verdict stays STOP. The log is in settings
  `pre_trade_overrides`; every answer carries `overrides_this_month`. The count
  is not on the desk screen yet.

**Not built: steps 3 to 5, and the market-light sizing row.** Steps 3 to 5 need
the live positions. The IBKR Web API login TradePro holds is the PAPER account;
it has no live login (ruling of 28 Nov). The live book TradePro can read is the
end-of-day Flex statement, and that route is failing. The owner decides the
source.
