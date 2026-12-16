# BREAKOUT_RETEST_V1 — result, 16 Dec 2026: FAIL on all four versions

Rules and marks: BREAKOUT_RETEST_GATES_V1.md. 5,605 name-sessions, 46 names,
1 Dec 2025 – 16 Dec 2026. Trend + lean days, after costs.

| Version | Trades | Mean R | Halves | Reached T1 | Against same names, same minutes | t |
|---|---|---|---|---|---|---|
| Long, limit at the base high (as written) | 32 | +0.15 | +0.02 / +0.29 | 19% | −0.05% | 0.6 |
| Long, limit at the breakout close (as in the example) | 40 | +0.03 | −0.04 / +0.07 | 13% | −0.05% | 0.2 |
| Short, as written | 17 | −0.74 | −0.80 / −0.70 | 6% | −0.08% | −4.7 |
| Short, at the breakdown close | 30 | −0.42 | −0.59 / −0.32 | 10% | −0.10% | −2.6 |

Marks: +0.25R in full and in each half, T1 at least 45%, 60 trades, t at least 2.
No version has 60 trades, so a small edge is not ruled out; what was seen is
far from the marks. On ALL days the longs made −0.19R (98 trades) and −0.15R (132).

**The classifier.** Longs did worse on trend days (−0.19R, 9 trades; −0.06R,
15) than on lean days (+0.28R, +0.08R). Range days were worst (−0.41R, −0.27R).

**Trim now, or wait for a close below EMA 20?** Trend-up days, names up 2% or
more, 883 cases on 136 days: waiting made −0.02% (t −0.3; halves +0.02, −0.05)
and was better 36% of the time. Holding to the close made −0.07%. Lean days
+0.01%, range days +0.08% (t 1.5). No case for a rule either way.

## The spec's own example

MU on 16 Dec, with its two volume sources put on one scale: the breakout is
found at 18:35 London. As written it never fills (limit 787.2, the low after it
792.5). At the breakout close it fills, but the next daily level (806.3) is
1.48R away, under the 1.5R minimum. The four testable checks read lean until
19:00 London, when they turned trend-up.

## Limits

- News, intraday VIX and the macro mode have no history and were not tested.
- 21 names hold under five months of bars, four group leaders among
  them, so their groups count from August or September.
- Names were chosen in December 2026, which flatters longs. They still failed.
- 210 sessions were dropped for mixed volume units (amendment in the gates
  file, after the first run had failed; longs and shorts failed both times).
