# CORRELATED_WARNING_V1 — result (5 Dec 2026)

Gates: `CORRELATED_WARNING_GATES_V1.md`, committed e13a9822 before this run.

## Verdict

**No reading earns an exit-and-rebuy rule, and none carries information about the stock's next 20 sessions.** One variant (sector lagging the index, confirmed) passes the softer drawdown grade.

- 97 stocks, 2007-01-03 to 2026-12-04, 1679 drops of 15% or more.
- Holding: 18.5% a year, worst loss -48.3% (survivor list — the level is flattered; only differences are graded).
- ACT: 0 of 26. INFORMS: 0 of 26. WARNS: 9 of 26. SOFTENS: 1 of 26.
- Every one of the 26 sell-and-rebuy variants returned less than holding; 21 of them with t at or below −2.
- The buy-back was cheaper than the sale in 21–44% of round trips. The other 56–79% were bought back higher.
- Raw readings were on early for 44–80% of drops, but 55–69% of the times a reading turned on, no drop was under way.
- After a reading turned on, the stock's next 20 sessions were no worse than that stock's average (no t at or below −2.5; most are positive).

## Table

| Reading | Mode | Grade | On % of days | Drops warned early % | False alarms % | Next-20 vs usual % (t) | Rule % a year | Rule worst loss % | vs hold t | Bought back cheaper % |
|---|---|---|---|---|---|---|---|---|---|---|
| SEC50 | raw | FAIL | 32.6 | 63.8 | 66.2 | -0.05 (1.15) | 9.84 | -22.7 | -3.73 | 31.0 |
| SEC50 | confirmed | FAIL | 32.2 | 56.4 | 62.5 | 0.24 (0.88) | 10.8 | -24.9 | -3.32 | 29.9 |
| SEC20 | raw | FAIL | 36.2 | 80.2 | 68.9 | -0.31 (0.3) | 7.37 | -33.3 | -5.01 | 34.4 |
| SEC20 | confirmed | FAIL | 35.5 | 71.6 | 66.3 | -0.05 (1.6) | 9.78 | -30.0 | -4.12 | 33.6 |
| SECREL | raw | FAIL | 12.8 | 44.3 | 60.3 | -0.23 (-0.74) | 15.05 | -36.8 | -3.7 | 42.7 |
| SECREL | confirmed | SHOW | 12.2 | 33.7 | 58.3 | -0.39 (-0.32) | 16.56 | -35.2 | -2.4 | 40.7 |
| IDX50 | raw | FAIL | 29.9 | 64.3 | 64.2 | -0.78 (-0.13) | 9.1 | -26.1 | -3.6 | 32.3 |
| IDX50 | confirmed | FAIL | 29.5 | 56.6 | 64.2 | 0.05 (0.58) | 9.86 | -28.3 | -3.03 | 31.2 |
| BREADTH | raw | FAIL | 29.9 | 66.8 | 67.3 | -0.21 (0.27) | 9.3 | -24.6 | -3.58 | 33.7 |
| BREADTH | confirmed | FAIL | 29.1 | 56.5 | 64.5 | 0.28 (0.79) | 11.01 | -30.1 | -2.79 | 32.6 |
| TERM | raw | FAIL | 10.6 | 49.4 | 57.2 | 0.27 (0.82) | 14.61 | -33.9 | -1.94 | 41.4 |
| TERM | confirmed | FAIL | 8.9 | 29.7 | 52.3 | 1.09 (1.14) | 15.29 | -38.9 | -1.53 | 35.7 |
| VOLUP | raw | FAIL | 13.9 | 56.5 | 62.4 | 0.69 (0.73) | 14.65 | -40.9 | -1.91 | 39.6 |
| VOLUP | confirmed | FAIL | 12.1 | 39.4 | 61.1 | 0.72 (0.91) | 15.93 | -34.8 | -1.46 | 37.2 |
| VOLJUMP | raw | FAIL | 9.6 | 72.8 | 61.7 | 0.15 (1.61) | 9.81 | -64.9 | -5.18 | 40.2 |
| VOLJUMP | confirmed | FAIL | 5.8 | 45.6 | 59.0 | -0.15 (-0.07) | 15.55 | -49.7 | -2.08 | 39.0 |
| GAP | raw | FAIL | 14.2 | 61.3 | 59.5 | -0.29 (0.28) | 14.11 | -32.1 | -1.84 | 43.9 |
| GAP | confirmed | FAIL | 15.0 | 58.4 | 62.8 | 0.47 (1.19) | 11.04 | -38.3 | -3.19 | 38.5 |
| OWN50 | raw | FAIL | 39.5 | 67.7 | 68.1 | -0.05 (0.76) | 8.06 | -26.8 | -4.9 | 21.4 |
| OWN50 | confirmed | FAIL | 39.3 | 57.4 | 61.8 | 0.22 (2.19) | 9.2 | -23.3 | -4.48 | 21.2 |
| ANY2 | raw | FAIL | 28.1 | 67.8 | 64.6 | -0.46 (0.74) | 10.4 | -20.9 | -3.35 | 34.9 |
| ANY2 | confirmed | FAIL | 27.2 | 57.1 | 62.2 | 0.01 (0.27) | 10.83 | -26.7 | -3.0 | 33.0 |
| ANY3 | raw | FAIL | 15.7 | 53.8 | 56.4 | 0.31 (1.15) | 13.22 | -32.6 | -2.48 | 39.0 |
| ANY3 | confirmed | FAIL | 14.7 | 41.1 | 54.3 | 1.04 (1.21) | 13.71 | -38.5 | -2.31 | 37.2 |
| ANY2+OWN | raw | FAIL | 19.4 | 54.3 | 55.0 | -0.23 (2.08) | 11.79 | -30.5 | -3.7 | 31.7 |
| ANY2+OWN | confirmed | FAIL | 18.6 | 41.4 | 50.6 | 0.29 (2.16) | 12.52 | -30.6 | -3.19 | 29.6 |

## Reading it

- The readings do see trouble: selling on them cut the worst loss from −48% to between −21% and −41% in 24 of 26 variants (the two VIX-jump variants were worse than holding). The cost was the return, because most alarms were followed by a recovery the rule sat out.
- Combining families (ANY2, ANY3) did not beat the single readings. Waiting 3 sessions cut the number of signals by more than half and did not change the verdict.
- SECREL confirmed (sector 3 points behind SPY over 20 sessions, held 3 sessions) is the one SOFTENS: worst loss −35.2% against −48.3%, giving up 1.9 points a year. It passes by a small margin on a survivor list.

## Limits

- Survivor list: every name here recovered from every drop, which favours holding. A point-in-time list would be less kind to holding; this test cannot say by how much.
- Option pricing is index-level (VIX, 3-month VIX; source {'^VIX': 'yahoo', '^VIX3M': 'yahoo'}). No stock-level option history exists in the store.
- 12 names have no sector ETF in the map and used SPY as their sector.
- 12 single-day moves above 40% are in the panel and were not removed.
- Daily bars, next-open execution, 0.10% a side.
