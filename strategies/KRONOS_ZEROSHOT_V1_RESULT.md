# KRONOS_ZEROSHOT_V1 — result

**Verdict: FAIL. 0 of 5 gates pass.** Kronos-small, used as it comes, does not rank the owner's names:
its 20-session rank correlation with what happened next is −0.03 (t −0.48), the names it liked most did
worse than the names it liked least, and its volatility forecast is 55% worse than "the next 20 days look
like the last 20". Under the decision rule fixed before the run it is dropped. No re-tuning, no LightGBM
layer on top of it, and CONTEXT_MODEL_V2 stays closed.
Gates: `strategies/KRONOS_ZEROSHOT_V1.md` (commit 17487d84), written before any forecast was drawn.

Run 20 Dec 2026 on the owner's Mac. Kronos-small with Kronos-Tokenizer-base (code at 67b630e6), 400 daily
bars in, 20 sample paths of 20 sessions out, seed 20261220. The owner's two candidate lists as held in
TradePro: 58 names, 56 with enough bars to be forecast at least once, 54.8 ranked in a mean week.
Primary window: the last session of each week from 5 Sep 2025. 68 weeks forecast; 63 have 20 sessions
after them (to 13 Nov 2026) and are graded. Excess = the name's return less SPY's over the same days.
Gate t-values are Newey-West with 4 lags; the plain t is beside them.

## Gates (20 sessions, primary window, the owner's lists)

| Gate | Test | Result | Pass |
|---|---|---|---|
| G1 | mean weekly rank IC at least 0.03, t at least 2.5 | −0.029, t −0.48 (plain −0.78) | no |
| G2 | top minus bottom fifth after cost above 0, t at least 2.0 | −3.60 pts, t −1.22 (plain −2.12) | no |
| G3 | rank IC after removing momentum at least 0.02, t at least 2.0 | +0.030, t 0.59 (plain 0.96) | no |
| G4 | mean rank IC positive in both halves | −0.132 first half, +0.072 second half | no |
| G5 | volatility error at least 5% below naive | 54.7% above naive | no |

## What it was up against

| Ranking, same names and weeks | Rank IC | t | Top minus bottom fifth, after cost | t |
|---|---|---|---|---|
| Kronos median 20-session forecast | −0.029 | −0.48 | −3.60 pts | −1.22 |
| 63-session momentum | +0.080 | 1.85 | +4.94 pts | 2.15 |
| Random ranks, 200 draws | +0.001 | 0.58 | n/a | n/a |

- **Kronos ranks backwards, and plain momentum ranks forwards.** Kronos's top fifth made +1.18 pts over SPY in 20 sessions; its bottom fifth made +4.58 pts; every name together made +1.35 pts. The rank IC was positive in 36.5% of weeks.
- **What Kronos adds beyond momentum is not told apart from nothing.** With momentum taken out, the rank IC is +0.030 (t 0.59). The mean clears the 0.02 bar; the t does not come near 2.0.
- **The two halves disagree.** −0.132 in the first half of the weeks, +0.072 in the second. A signal that changes sign between halves is not a signal.
- **Five sessions is no better.** Rank IC −0.042 (t −1.69) over 67 weeks; top minus bottom fifth −1.61 pts after cost (t −2.57). Momentum at five sessions: +0.050 (t 1.67).

## Volatility

| Forecast of the next 20 sessions' daily volatility | Mean absolute error | Mean forecast |
|---|---|---|
| Naive: the last 20 sessions | 0.81 pts | 2.55% |
| Kronos: spread across its 20 paths | 1.26 pts | 1.59% |
| Kronos: within each path (second reading, not gated) | 2.15 pts | n/a |
| Realised | n/a | 2.64% |

3,454 name-weeks. Kronos forecasts about 40% too little volatility across paths. The naive number is the better one by a wide margin.

## What the model is doing (description, not graded)

These cuts were taken part-way through the run, at 31 of 68 weeks, when the owner asked to look. They are
description only and were not in the spec.

- **It is a reversion-to-the-range forecast.** Its forecast has a −0.84 rank correlation with where the name sits in its own 400-bar range, and −0.78 with 63-session momentum. It expects names near their highs to fall and names near their lows to rise, sometimes by −47% or +95% in 20 sessions.
- **It leans down.** The median forecast was about −8% over 20 sessions, and a quarter of names were forecast up. The lists are mostly names that have risen, so it marks most of them as due a fall.
- That is why it lost in the first half of the window, when the names that had risen kept rising.

## The owner's own entries since 1 July (reported, not graded)

66 stock and fund entries in the private trade report; 56 have a forecast at the close before the entry
(10 are in a name with fewer than 400 bars).

| Entries | Count | Mean Kronos 20-session forecast | Mean share of paths ending up | Forecast above 0 |
|---|---|---|---|---|
| Winners (close 20 sessions later above the entry price) | 11 | −29.2% | 14.1% | 18.2% |
| Losers | 41 | −34.4% | 10.0% | 4.9% |
| Fewer than 20 sessions since | 4 | +6.3% | 65.0% | 75.0% |

- Kronos was against nearly every one of these entries, winners and losers alike. It does not separate them: 5 points of mean forecast apart, on 11 winners.
- The forecasts themselves (−30% in 20 sessions on average) are not believable as numbers. They say "this name is high in its range" and no more.
- 41 losers in 52 is the owner's record from OWNER_HISTORY_V1 seen at a 20-session mark. It is not evidence for Kronos: a rule that said "no" to everything would score the same.

## Still running

The wider check (every name the harvest is switched on for) and the earlier window (2023 to Aug 2025, inside
the model's training period) are still being forecast and are reported, not gated. They cannot change the
verdict. Their numbers are added to this file and to the result JSON when the run ends; until then the JSON
marks those blocks "forecasts not complete".

## Limits

- 63 graded weeks with overlapping 20-session outcomes: the test can see a large edge, not a small one. The failure is not close on any gate.
- The lists are today's survivors, chosen with hindsight. That flatters momentum more than it hurts Kronos.
- 20 paths is a coarse estimate of a median. 23 sample paths were unusable and dropped.
- Kronos-small, zero-shot, daily bars only. A larger model, fine-tuning or intraday bars were not tried, and under the decision rule are not tried now.
- The first nine forecasts of an earlier start were dated a day early (the bar export read New York dates from 04:00 UTC stamps). They were discarded and the run restarted from zero before any grading.
