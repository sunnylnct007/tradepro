# INTRADAY_BEAR_GATE_V1 — RESULT (5 Dec 2026): both rules FAIL. Closed.

Gates: `INTRADAY_BEAR_GATE_GATES_V1.md` (3946f9a3, written before the backfill was read).
Data: the 5m bar store backfilled 2016-01 → 2024-07 on 4–5 Dec, plus the existing 2024-08 onwards.
SPY's prior close was below its 200-day on 456 sessions since 2016.

| | Rule 2 (gap-down short) | Rule 7 (opening-volume breakout) |
|---|---|---|
| gated trades | 168 | 507 (253 long / 254 short) |
| mean per trade | −0.01% | −0.04% |
| win rate | 51% | 44% |
| t (need ≥ 2.5) | −0.05 | −0.22 |
| halves | −0.01 / −0.00 | −0.52 / +0.44 |
| verdict | **FAIL** | **FAIL** |
| ungated, same years | n 415, +0.06%, t 0.84 | n 2445, −0.21%, t −3.78 |

The 18 Nov positives (29 and 28 trades, all from 2024–26) came from a small sample.
With 2016, 2018, 2020 and 2022 added, both rules are flat in bear tapes.
- Rule 7's gated record is −$8.9k in 2020 and +$7.7k in 2025, so one year dominates in each direction.
- Rule 7 ungated loses −0.21% a trade, t −3.8, over 2,445 trades.

## Harness correction (mechanics, not rules)

The first run tagged only 2025–26 trades. The gate read SPY through `shadow_books._adjusted`, which
loads only 720 days, so every trade before late 2024 was "untagged" and dropped from both
the gated and ungated sets. The harness now loads SPY over the whole window with the same
adjustment and the same prior-close-below-200d rule. Re-run: untagged = 0 for both rules.
The rules, universe, costs and pass marks are unchanged.

## Consequence

Per the gates, a fail closes both rules for paper placement. The forward record
(SHADOW_BOOKS_V1) keeps running, because it costs nothing.
