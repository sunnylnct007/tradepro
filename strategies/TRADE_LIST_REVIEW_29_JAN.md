# Trade list: review list for 29 Jan 2027

TRADE_LIST_V2's checks are frozen until this review. Ideas wait here with their evidence. Nothing on this list
is in the checks.

**First to be reviewed (owner, 25 Dec 2026): item 6, the price rule judged on the bid/ask credit.** The live rule stays as it is until the review.

| # | Added | Item | Evidence |
|---|---|---|---|
| 1 | 23 Dec 2026 | The three put chart checks together (rising swing lows, above the 50-day, 5% or more below the 12-month high) lost 1.0 point of width less over 2007 to 2026, and nothing less in 2022 to 2026. Not tested with option prices. | `CHART_CHECKS_SPREAD_LOSS_V1_RESULT.md` |
| 2 | 23 Dec 2026 | 30-day volatility over 1.5 times its one-year median: 1.8 points of width less loss over 2007 to 2026, in both halves. The assistant found it on its data and TradePro's bars confirm it. Not tested with option prices. | `CHART_CHECKS_SPREAD_LOSS_V1_RESULT.md` |
| 3 | 23 Dec 2026 | Builder's reading to confirm: when several pairs pass the price rule, check 4 is put to the best-ranked 25 and the row shows the pair with the most credit per unit of similar-mover loss. | `TRADE_LIST_V2.md` |
| 4 | 23 Dec 2026 | The earnings check misses early results. It reads the next earnings date only; a company that issues preliminary results ahead of that date is not seen. | From the owner's assistant (LIVE_QUOTES_FAST_READ_V1 section 9): one name marked READY on 23 Dec issued preliminary results on 14 Jan last year, ahead of its earnings date; the same this year would fall before the spread expires. Not tested by TradePro. |
| 5 | 23 Dec 2026 | The pair shown can be one that fails the price rule while another pair of the same name is close to passing it. | Builder's observation, 23 Dec: one owner name's put row was one cent short of READY at the 15:15 UTC run (a 20-wide pair) and at 18:48 UTC showed a 50-wide pair that failed the price rule by a wide margin. Not checked whether the first pair was still close at 18:48. |
| 6 | 25 Dec 2026 | **Judge the price rule on the bid/ask credit, not the midpoint.** On real end-of-day quotes 2019 to 2026 the rule as it stands (midpoint) kept 1,213 put spreads that made +1.11% of width at the bid/ask, t 1.77: a fail. Judged on the bid/ask credit it kept 350 at +8.52, t 4.61, positive in both halves and every year. A cut named before the run with no verdict; fourth test on those quotes; surviving names. From Mon 28 Dec every pair that passes at the bid/ask credit is recorded on paper with its similar-movers reading (`BID_CREDIT_RECORD_V1.md`, settings `bid_credit_record`). | `PRICE_RULE_ON_REAL_CHAINS_V1_RESULT.md` |
| 7 | 25 Dec 2026 | Ask for 2 times the average past loss, not 1.5. Same trades after a quote check against the legs' deltas: credit 2 times or more, 452 trades, +4.96% of width at the bid/ask, t 4.72, both halves positive; credit 1.5 to 2 times, 753 trades, −1.17, negative in both halves. Chosen after the first result was seen; overlaps item 6. | `PRICE_RULE_ON_REAL_CHAINS_V1_RESULT.md`, addendum 1 |
