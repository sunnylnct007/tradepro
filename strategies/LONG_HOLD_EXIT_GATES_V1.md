# LONG_HOLD_EXIT_V1 — pre-registered gates (17 Dec 2026, before any result)

Owner request, 17 Dec: exit rules for long-term holdings, to be checked before
any sale. Six rules were given. This file says which make a claim about price
that history can test, and what would count as a pass. Harness:
`backtests/studies/long_hold_exit_v1.py`. Test only.

## The six rules

| # | Rule | Here |
|---|---|---|
| 1 | No selling on the first day of a rebound after a capitulation-volume day | graded, part A |
| 2 | Sell only at a named resistance level, after a daily close that shows rejection | graded, parts B and C |
| 3 | Act on the daily close, not intraday | not graded: it names no intraday signal to compare with |
| 4 | Sell at most a third per signal | not graded: a size limit, it makes no claim about price |
| 5 | Before a sector event trim at most a third, protect the rest with a floor | reported only: too few events, and no option history for the floor |
| 6 | No sale may uncover a short call | already live in `pre_trade_check` |

The rules were written after a sale that looked poor one day later. That one
case cannot count as evidence for them, and it is not used here.

## Definitions, fixed now

- Capitulation-volume day: close down 5% or more on at least 2 times the mean
  volume of the 20 sessions before it.
- First day of the rebound: the first higher close within the 5 sessions after
  it. One event per capitulation day; a later capitulation day restarts it.
- Resistance levels: the 50-day average, the 200-day average, and the highest
  high of the 60 sessions ending 5 sessions earlier.
- Rejection: the day's high reaches a level, the close is under that level and
  in the lower half of the day's range, and the previous close was under it.
- Decision price: the close of the decision day. No cost is charged, because
  the holder sells once under every choice.
- Control: the equal-weight mean return, over exactly the same sessions, of
  the names in the same third of 60-day volatility on the decision day. It
  removes the ordinary gain from simply holding a similar stock longer.
- t: delete-one-month jackknife.

## Data

- Part A: S&P 500 members as they stood on each date (`rotation_pit_v1`
  research cache, 2008 to November 2026; closes and volume, no highs or lows).
- Parts B and C: the golden daily store (open, high, low, close), today's
  names, from 2016. This list is made of survivors; the control is drawn from
  the same list, so the bias mostly cancels.

## Part A — is waiting past the rebound day better?

Excess return from the rebound day's close to the close 5 sessions later.
Rule 1 passes only if all hold on 2018–2026:

- A1 mean excess of at least +0.30%; A2 t of at least 2.0;
- A3 above zero in 2018–2021, in 2022–2026, and in 2008–2017;
- A4 no single year gives more than 40% of the total.

## Part B — does a rejection at resistance mark a good sale?

Excess return over the 10 sessions after a rejection close. A good sale is
followed by a fall, so rule 2 passes only if, on all years held:

- B1 mean excess of −0.30% or lower; B2 t of −2.0 or lower;
- B3 below zero in both halves (to the end of 2021, and from 2022).

## Part C — does "wait for the rejection" get a better price?

Decision days: the first session of every month, every name. The waiting
seller sells at the first rejection close in the next 21 sessions, otherwise
at the 21st close. Excess is the move from the decision close to that sale,
less the control over the same sessions. Passes only if:

- C1 mean excess of at least +0.30%; C2 t of at least 2.0; C3 above zero in both halves.

## Reported, not graded

Part A at 1, 2, 10 and 21 sessions and for the most volatile third alone; a
looser capitulation day (−3%, 1.5 times volume); Part B per level and at 5 and
21 sessions; Part C started on rebound days; raw returns and the share of
cases where waiting gave a better price; moves of chip names over the 1 and 5
sessions after MU and NVDA results.

## Limits known in advance

- Part A is not wholly unseen: the 33-setup scan covered 5% falls on heavy
  volume bought at the next open, and found reversals of 0.05–0.30%.
- A short wait only. These parts do not test whether to own the stock at all.
- A rule that fails is not shown as a signal or a block. Rules 4 and 6 limit
  risk and do not depend on this result.
