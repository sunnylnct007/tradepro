# ORB_VWAP_SECTOR_V1 — result (13 Dec 2026)

Gates: `ORB_VWAP_SECTOR_GATES_V1.md` (registered e3085fcb; Amendment 1 with
the harness, dca010d4, before any result). Harness:
`backtests/studies/orb_vwap_sector_v1.py`. Full numbers:
`backtests/orb_vwap_sector_v1_result.json`.

Owner test 11. 5-minute IBKR bars, 29 Aug 2024 to 11 Dec 2026 (the first 20
sessions of August are the volume warm-up). MU, SNDK, AMD, NVDA, MRVL, DELL,
AVGO with SMH as the sector reference: 566–588 sessions a name, SNDK 339.
R is profit after costs divided by the risk taken.

## Verdict: FAIL on all three setups, as written and after the search

### The three setups as written (whole window)

| | Breakout long | Breakdown short | Failed-breakout fade |
|---|---|---|---|
| Trades (days) | 514 (252) | 467 (210) | 63 (50) |
| Mean R (bar +0.15) | +0.008 | +0.010 | −0.083 |
| Day-block t (bar 2) | −0.56 | −1.36 | −0.22 |
| Win rate | 51.2% | 49.3% | 44.4% |
| Mean move after costs | +0.11% | +0.19% | −0.03% |
| First half / second half, R | −0.006 / +0.021 | −0.057 / +0.074 | −0.222 / +0.128 |
| Names positive (bar 4 of 7) | 4 | 3 | 4 |
| Median winner at $25,000 (bar $254) | $272 | $371 | $242 |
| Worst losing streak | 9 | 14 | 8 |
| Trades (bar 100) | yes | yes | no |

The mean R is slightly above zero and the t is below zero on the two
breakout setups because the t gives each day one vote: the busy days did a
little better than the average day.

By name, mean R (trades): 

| | AMD | AVGO | DELL | MRVL | MU | NVDA | SNDK |
|---|---|---|---|---|---|---|---|
| Breakout long | +0.02 (92) | −0.05 (71) | −0.04 (55) | −0.04 (74) | +0.04 (88) | +0.03 (85) | +0.11 (49) |
| Breakdown short | +0.11 (62) | −0.05 (71) | −0.03 (66) | −0.02 (73) | 0.00 (79) | +0.01 (83) | +0.11 (33) |
| Fade | +0.07 (8) | −0.50 (9) | −0.21 (11) | −0.14 (8) | +0.12 (10) | +0.01 (10) | +0.13 (7) |

15-minute opening range, sensitivity only: long +0.010 R (t −0.91), short
+0.020 (t −1.07), fade +0.159 on 116 trades (t 1.14).

### What the confluence filters add

The plain setup (price trigger alone) loses on both sides:
long −0.044 R on 1,867 trades (t −5.7), short −0.037 on 1,836 (t −5.0).

| Filter kept | Long: mean R (change vs plain, t) | Short: mean R (change vs plain, t) |
|---|---|---|
| VWAP | −0.044 (0.000) | −0.037 (0.000) |
| SMH direction | −0.038 (+0.006, t 1.2) | −0.010 (+0.027, t 0.6) |
| Opening volume above its 20-day average | +0.005 (+0.049, t 2.4) | −0.002 (+0.036, t 0.8) |
| All three | +0.008 (+0.052, t 2.8) | +0.010 (+0.047, t 1.5) |

- **VWAP adds nothing.** A bar that closes beyond the 30-minute range was
  on the right side of VWAP every time; the filter removed no trade.
- **Opening volume is the only filter that does anything**, and only on
  the long side. It takes the setup from losing to break-even.
- **SMH direction** is not distinguishable from nothing.
- **Fade** (plain: −0.050 R on 715 trades): the SMH condition changes it by
  −0.007, the daily filter by −0.148. Neither helps.

### Reported splits (registered setups; no verdict)

| | Long | Short |
|---|---|---|
| News day / other | −0.04 (254) / +0.06 (260) | +0.02 (233) / 0.00 (234) |
| Earnings week / other | −0.03 (62) / 0.00 (403) | −0.01 (73) / 0.00 (361) |
| Above 50-day / below | −0.02 (298) / +0.05 (213) | −0.03 (255) / +0.05 (208) |

No split has a day-block t above 1. Earnings dates cover six names (not
SNDK). The fade has too few trades to split (11 on news days).

### Variations: search before 2026, graded once on 2026

| | Breakout long | Breakdown short | Fade |
|---|---|---|---|
| Versions tried | 96 | 96 | 48 (33 with 100 trades) |
| Positive in the search period | 14 | 2 | 0 |
| With t ≥ 2 in the search period | 0 | 0 | 0 |
| Chosen (best t in search) | 15-min range, no target, stop at mid-range, SMH + volume | 30-min range, 2× target, stop at mid-range, SMH + volume | 15-min range, no target, 60-min window, SMH condition, no daily filter |
| Chosen, search period | +0.004 R, t −0.15 | −0.027 R, t −1.25 | −0.046 R, t 0.18 |
| Chosen, 2026 | +0.019 R, t −1.02, 249 trades | +0.220 R, t 0.47, 183 trades | +0.137 R, t 0.33, 249 trades |
| 2026 verdict | FAIL (T1, T2) | FAIL (T2) | FAIL (T1, T2) |

- **Nothing worked in the search.** Not one of 240 versions reached a t of
  2 before 2026, and the "best" of each setup was at or below zero.
- **The short side looked better in 2026** (+0.22 R), all of it from the
  second half of the year (+0.38 against +0.04 in the first), when these
  names fell. Its day-block t is 0.47: a few large days. It was negative
  for the 16 months before.
- A version's rank in the search period carried over to 2026 moderately
  (rank correlation 0.37–0.53): versions differ mostly through shared
  ingredients, the volume filter above all, not through a tradeable edge.

## Limits

- Seven hand-picked names, 28 months, one sector.
- The fade's stop is my reading of the spec (the failed breakout's high).
- $25,000 a position is my figure for "sized so a winner is worth £200".
- 5-minute bars: stop and target in one bar count as the stop.
- SMH, NVDA and MU 5-minute history was downloaded from IBKR into a
  research cache for this test; the golden store still lacks it.
- No trade was dropped by the minimum-risk rule of Amendment 1.
