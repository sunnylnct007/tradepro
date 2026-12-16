# IV_RANK_NO_EARNINGS_V1 — pre-registered gates (16 Dec 2026, before any result)

Owner approved 16 Dec. A lead from RICH_IV_SPREADS_V1 (test 13): put spreads
sold when the IV rank is high did better when no earnings fell before
expiry. Harness: `backtests/studies/iv_rank_no_earnings_v1.py`. Test only.

**Not unseen data.** Test 13 reported two overlapping cuts on these same
quotes: rank of 50 or more alone (+2.41% of width, t 2.1) and the fully
filtered trades with no earnings inside (+5.87% on 254). This exact rule has
not been computed, but a pass here is weaker evidence than a fresh sample and
earns a paper forward test only.

## Rule

Everything as test 13 unless stated: 30–45 day put spread, short strike
nearest −0.25 delta, long about 5% of spot lower, entry at mid less a quarter
of the gap to bid/ask, fee 0.2% of width, held to expiry, free end-of-day
quotes 2019–2026.

- Enter only when the 30-day IV rank (one year, at least 100 readings) is 50
  or more. The IV ÷ realised condition is dropped.
- **Verified no earnings** between entry and expiry: the held dates must
  start before the entry, end on or after the expiry, and have no gap above
  110 days around the trade. Otherwise the trade is left out, not assumed
  clean. SPY has no earnings and is always verified.

Control: the same name's average over all its verified no-earnings trades at
any rank, so the result is the rank's contribution and not the earnings rule's.

## Gates (all must hold; at least 100 trades)

- G1: credit ÷ cost at expiry of at least 1.5, full sample and each half.
- G2: mean P&L above zero with a monthly-block t of at least 2, and above
  zero in each half.
- G3: beats the control with a delete-one-month t of at least 2, and is above
  zero in each half. (Test 13 asked for t of 2 in each half as well; with
  fewer trades that would fail almost anything, so it is eased here, before
  the result.)
- G4: no name or year gives more than 40% of the profit; still positive
  without the five best names.

Reported: no-earnings trades at any rank; the same at bid/ask and at mid; by
year and name; SPY below and above its 200-day average; chips and storage
against the rest; an account risking 1.5% a trade.
