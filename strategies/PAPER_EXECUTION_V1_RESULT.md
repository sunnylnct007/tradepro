# PAPER_EXECUTION_V1 — what our own paper fills say

19 Dec 2026. Owner's question: we have months of orders on the paper accounts;
judge rules on what those orders really got, not only on a backtest.

This is a measurement, not a gated test. Nothing was registered and nothing
passes or fails. Harness: `backtests/studies/paper_execution_v1.py`; numbers:
`backtests/paper_execution_v1_result.json`. Paper accounts only (IBKR paper,
T212 demo), 10 Jul to 17 Dec 2026.

## What it shows

1. **A market order at the open gets the official open, give or take half a
   percent.** Buys: 0.09% worse than the open on average (31 fills; half were
   within 0.50% either way). Sells: 0.04% better on average (58 fills; half
   within 0.23%). The 0.05% a side our backtests charge is about right for
   this, on paper.
2. **A limit buy filled in the last half hour gets the close.** 0.02% from the
   official close on average (14 fills; half within 0.04%).
3. **Waiting for the next open has not cost the dip-buying lanes.** After a buy
   signal the name opened 0.14% (swing, 31 buys) and 0.30% (pullback on IBKR,
   26) *below* the close the signal saw. One night's relative-drop names (4
   buys, one date) opened 1.85% above it. All of these are small samples of a
   noisy number: half the swing buys opened more than 0.82% away from the
   signal close, in one direction or the other.
4. **No lane has made money on its real round trips.** Too few trades to grade
   any rule, and all from one stretch of market (SPY fell below its 200-day
   average on 20 Nov):

| Lane | Round trips | Mean | Median | Won | Realised |
|---|---|---|---|---|---|
| Swing dip (IBKR paper) | 14 | −0.64% | +2.25% | 64% | −$669 |
| Momentum pullback (IBKR paper) | 11 | −4.75% | −6.24% | 27% | −$1,313 |
| Momentum pullback (T212 demo) | 30 | −8.06% | −4.77% | 37% | −$2,164 |
| Momentum rotation (IBKR paper) | 10 | −7.12% | −8.40% | 20% | −$2,639 |

   The realised dollars match the paper ledger lane by lane.
5. **The fills were not what lost the money.** Each round trip against the
   same trade booked at the two sessions' official closes: between −1.81 and
   −0.02 points; against the two opens: between −0.93 and +0.61 points. The
   three momentum lanes lost 5 to 8% a trade because the names fell.

## What the order record could not answer

- **Exit cost.** None of the 111 sell fills carries the price the exit was
  decided on; only buys recorded it. The swing-playbook lanes now stamp it on
  sells as well.
- **How many orders failed to fill.** 255 of 595 orders were cancelled, 225 of
  them "superseded by newer order": the lane re-sending the same intent, not a
  missed trade. The record does not separate the two.
- **75 fills were written by a reconciler** to make our books agree with the
  broker, not reported by it. They are excluded here.
- 25 of 261 confirmed fills have no stored bar for their session, and 5 sit
  outside the stored day's range (bar or timestamp fault, not examined).

## For the swing playbook

The playbook's backtest bought and sold at the official close with 0.05% a
side, and its fast lane averaged −0.02% a trade. Our fills say an order at the
next open costs about that 0.05% and that the overnight gap has not run
against dip buys. So trading cost does not explain the backtest's result, in
either direction. What a daily-close test cannot see is the playbook as the
owner trades it (5-minute entries, intraday stop); only a forward record can,
which is why the paper lanes start with the 21 Dec session.

## Limits

IBKR paper and T212 demo simulate fills from quotes; there is no market impact
and a real fill can be worse. Share counts are small. 5 months, one market
stretch, 65 round trips across four lanes.
