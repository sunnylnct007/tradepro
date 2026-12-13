# CALL_ENTRY_DAY_V1 — result (13 Dec 2026)

Gates: `CALL_ENTRY_DAY_GATES_V1.md` (registered 3b1dff5b, merged in #615;
Amendment 1 after the download, before any result). Harness:
`backtests/studies/call_entry_day_v1.py`. Full numbers:
`backtests/call_entry_day_v1_result.json`.

Owner test 10. Real end-of-day call bids, 38 names, Jan 2020 – Nov 2026.
The strike and expiry (30–45 days) are fixed at Monday's close; the same
contract is then sold on Monday, or on the first green day (up 1% or more)
among Monday, Wednesday, Friday, or else on Friday. All figures are a share
of Monday's stock price.

## Verdict: the registered gate passes, and the green day is not the reason

**Registered test, strike A (first strike at or above the 20-day high),
covered call:** waiting for a green day collected **+0.10% of spot** more
than selling on Monday (1.83% credit on Monday), monthly-block t 2.95,
first half +0.14%, second half +0.09%. 1,239 name-weeks. By the registered
thresholds that is a pass.

Three checks, **added after that result was seen**, say the gain is not
from the green day:

| Check (strike A) | Result |
|---|---|
| Sell on Wednesday whatever the colour, less Monday | +0.07%, t 2.09 |
| Sell on Friday whatever the colour, less Monday | +0.17%, t 2.33 |
| Wait for a green day, less Monday (registered) | +0.10%, t 2.95 |
| The same weeks priced by a fixed-volatility model on the stock's own path | +0.13% |
| Real bid less that model, on the green-day rule | −0.03%, t −2.50 |

- **Any wait gained.** Waiting until Friday regardless of colour collected
  more than waiting for a green day.
- **The stock's own path explains all of it.** These names rose 3.2% over
  the average 38-day trade (a survivor list in a rising period). A call
  sold a few days later on a rising stock sells for more. A model with no
  view on green days reproduces the gain. Priced by that model over every
  week (no missing quotes), waiting for a red day gains as much (+0.17%).
- **The green day itself was slightly worse.** At the same stock price and
  date the real bid was 0.03% of spot below the fixed-volatility price:
  implied volatility falls when the stock rises.

A rule that only works because the stocks went up is not a rule about entry
days. In the same sample, not selling the call at all did better still
(below).

## The other registered comparisons

| | Wait for green − Monday | t | Halves |
|---|---|---|---|
| Strike A, covered call | +0.101% | 2.95 | +0.138 / +0.088 |
| Strike A, bear call spread | +0.078% | 3.90 | +0.161 / +0.054 |
| Strike B (50-day EMA, names below it), covered call | +0.106% | 1.29 | +0.073 / +0.117 |
| Strike B, bear call spread | +0.088% | 1.35 | +0.118 / +0.079 |
| Strike A, wait for RED − Monday | 0.000% | 0.94 | +0.007 / −0.002 |

**Green days only (no sale in other weeks) against Monday, option P&L:**
+0.25% of spot, t 2.14 (strike A); +0.60%, t 2.29 (strike B). It wins by
selling fewer calls in a period when sold calls lost money. Selling none
would have beaten Monday by 1.6%.

## Reported, not graded

- **Breach rate.** For a fixed strike it is the same whichever day is
  chosen: 33.8% (A), 37.6% (B). It differs only for green-days-only, which
  trades the weeks where the stock has already moved up: 37.7% (A).
- **Credit ÷ distance to the strike:** Monday 0.25, wait-for-green 0.30,
  wait-for-red 0.18 (A). Green looks better on this measure because the
  stock is nearer the strike, not because the call is dearer for its risk.
- **The conditional view** (weeks whose first green day was Wednesday or
  Friday, that day against Monday): +0.62% of spot, t 6.3. Selected on the
  outcome. In the weeks with no green day, Friday's bid was 0.18% below
  Monday's. Nobody knows on Monday which week it is.
- **Covered call sold on Monday against holding the stock** (A): stock
  +3.20% a trade, covered call +1.60%. Credit 1.83%, upside given up 3.43%.
  The difference has a t of −3.0. On strike B: +4.01% against +1.59%.
- **Weeks:** 61% had a green snapshot day, 55% a red one, 15% neither.

## Amendment 1 side runs (no verdict)

- **46–50 days out** (5,299 name-weeks): the same picture, larger. Wait for
  green +0.19% (t 5.6); plain Friday +0.32%; model +0.21%; real less model
  −0.02%.
- **22–29 days out:** not usable. The source drops that expiry later in the
  week, so 2,702 of the 2,745 matched weeks are Mondays that were green
  themselves (difference zero by definition).

## Limits

- **Missing quotes.** The same contract is quoted on the later day in 53%
  of weeks (strike A). Reweighted to the true mix of weeks the registered
  figure is +0.12%. The match is poor enough that the real-quote figures
  for waiting for a red day (0.00%) and the model's over all weeks (+0.17%)
  disagree; the model figure has no missing weeks.
- Three snapshot days a week. Tuesday and Thursday cannot be entry days.
- Survivor list, one rising period. The registered gate had no control for
  plain delay; it should have. The three checks above were chosen after the
  result and are labelled so in the harness and the JSON.
- "Sell later in the week" is not tested here as a rule. On this list it
  is the same drift under another name. It would need names that did not
  survive, or a falling period, to mean anything.
