# SPREAD_BACKTEST_V2 — result (4 Dec 2026): FAIL, all 15 cells

Rules: `SPREAD_BACKTEST_GATES_V2.md` (committed before the run). Same data and
names as V1: 23 names, Oct 2006 – 3 Dec 2026.

## Primary model (IV/HV adjusted)

| cell (strike / stop) | n | win | credit | break-even | credit ÷ BE | edge / trade | t | trigger − random |
|---|---|---|---|---|---|---|---|---|
| d20 / support | 1128 | 50% | 8.0% | 12.8% | 0.62 | −4.8% | −12.8 | +0.0% |
| d20 / strike | 1122 | 53% | 8.0% | 12.6% | 0.63 | −4.7% | −11.6 | +0.1% |
| d20 / none | 1115 | 57% | 8.0% | 12.8% | 0.62 | −4.8% | −8.3 | −0.2% |
| d30 / support | 1121 | 58% | 14.4% | 19.5% | 0.74 | −5.1% | −9.8 | +0.1% |
| d30 / strike | 1143 | 53% | 14.4% | 19.0% | 0.76 | −4.7% | −11.1 | +0.5% |
| d30 / none | 1106 | 66% | 14.4% | 19.5% | 0.74 | −5.1% | −7.1 | −0.1% |
| support / support | 1135 | 52% | 10.8% | 16.0% | 0.68 | −5.1% | −12.0 | −0.0% |
| support / strike | 1138 | 51% | 10.9% | 15.9% | 0.68 | −5.0% | −12.2 | +0.1% |
| support / none | 1120 | 60% | 10.9% | 16.0% | 0.68 | −5.2% | −8.0 | −0.3% |
| cr15 / support | 909 | 63% | 17.4% | 22.1% | 0.78 | −4.8% | −7.6 | +0.5% |
| cr15 / strike | 950 | 52% | 17.5% | 21.9% | 0.80 | −4.5% | −9.5 | +0.7% |
| cr15 / none | 899 | 72% | 17.4% | 21.7% | 0.80 | −4.4% | −5.2 | +0.7% |
| cr20 / support | 697 | 64% | 21.8% | 25.8% | 0.85 | −3.9% | −4.9 | +1.1% |
| cr20 / strike | 740 | 48% | 21.9% | 25.6% | 0.86 | −3.6% | −6.8 | +1.5% |
| cr20 / none | 691 | 73% | 21.8% | 25.2% | 0.87 | −3.4% | −3.3 | +1.4% |

Every cell loses money in both halves. The best (cr20 / none) earns 0.87× its
break-even; PASS needs 1.5×.

HV-only model: also 15 of 15 FAIL. Best cr20 / none: credit 23.0% vs
break-even 24.3% (0.95×), edge −1.2% of width, t −1.4; its second half is
+0.8% (1.03×). That is break-even, nowhere near the 1.5× margin.

## What it shows

1. **Moving the strike closer raises the credit, and the losses rise with it.**
   From d20 to cr20, credit goes from 8% to 22% of width, but break-even goes
   from 13% to 25%. Credit ÷ break-even never gets above 0.87 (0.95 HV-only).
2. **The stop is not the cause.** For each placement, no stop, a stop at the
   strike and a stop at support finish within about 0.5% of width of each
   other. Without a stop, more trades win (73% vs 48–64%), but the ones that
   go wrong cost more.
3. **The entry signal adds nothing.** Every cell is within 1.5% of width of
   the same spread opened on a random day. This finding does not depend on the
   option-price model, because both sides are priced the same way.

## The limit that matters most

The credits are Black–Scholes prices on realised volatility × the name's
IV/HV ratio (median about 1.1, calibrated on autumn 2026 chains). A model like
that prices a spread near its fair value, so it can only show an edge as large
as the IV premium it is given. Real chains carry skew and event premium that
this model does not. The absolute numbers are therefore only as good as that
ratio. The trigger-vs-random result (3) is not affected by it.

Settling the absolute question needs traded option prices: our own chain
captures (since Aug–Oct 2026, too short so far) or a purchased history.
