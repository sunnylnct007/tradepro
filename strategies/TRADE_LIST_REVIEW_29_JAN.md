# Trade list: review list for 29 Jan 2027

TRADE_LIST_V2's checks are frozen until this review. Ideas wait here with their evidence. Nothing on this list
is in the checks.

| # | Added | Item | Evidence |
|---|---|---|---|
| 1 | 23 Dec 2026 | The three put chart checks together (rising swing lows, above the 50-day, 5% or more below the 12-month high) lost 1.0 point of width less over 2007 to 2026, and nothing less in 2022 to 2026. Not tested with option prices. | `CHART_CHECKS_SPREAD_LOSS_V1_RESULT.md` |
| 2 | 23 Dec 2026 | 30-day volatility over 1.5 times its one-year median: 1.8 points of width less loss over 2007 to 2026, in both halves. The assistant found it on its data and TradePro's bars confirm it. Not tested with option prices. | `CHART_CHECKS_SPREAD_LOSS_V1_RESULT.md` |
| 3 | 23 Dec 2026 | Builder's reading to confirm: when several pairs pass the price rule, check 4 is put to the best-ranked 25 and the row shows the pair with the most credit per unit of similar-mover loss. | `TRADE_LIST_V2.md` |
| 4 | 23 Dec 2026 | The earnings check misses early results. It reads the next earnings date only; a company that issues preliminary results ahead of that date is not seen. | From the owner's assistant (LIVE_QUOTES_FAST_READ_V1 section 9): one name marked READY on 23 Dec issued preliminary results on 14 Jan last year, ahead of its earnings date; the same this year would fall before the spread expires. Not tested by TradePro. |
| 5 | 23 Dec 2026 | The pair shown can be one that fails the price rule while another pair of the same name is close to passing it. | Builder's observation, 23 Dec: one owner name's put row was one cent short of READY at the 15:15 UTC run (a 20-wide pair) and at 18:48 UTC showed a 50-wide pair that failed the price rule by a wide margin. Not checked whether the first pair was still close at 18:48. |
