# RED_GREEN_TIMING_V1 — result (10 Dec 2026)

Gates: `RED_GREEN_TIMING_GATES_V1.md` with Amendments 1 and 2. Code:
`tradepro_strategies/red_green_timing.py`. Places nothing.

**Put spreads: selling after a red close does not add edge. No condition tested is better.**
**Call spreads: selling after a green close does not add edge by the 2% bar. It saves 0.6% of width, consistently.**

This measures the RISK of the spread (its cost at expiry as a share of width).
It cannot see whether the CREDIT is richer after a red close; only captured
option quotes can, going forward.

## What was run

117 names (106 stocks from the spread-candidates list, 11 index and sector
funds), entries 2 Jan 2014 to 10 Dec 2026, 359,626 any-day entries per side,
18,020 of them independent (non-overlapping within a name). 155 months.
Halves: 2014–2019 and 2020–2026. NTSK, S and ZS were skipped (bars since
November 2026 only). Eight single-day moves above 40% are in the data and
were left in.

A first run used a within-month comparison that a placebo showed to be biased.
It is discarded (Amendment 2). Everything below is the corrected grading.

## Rule B against any day

Cost at expiry as a share of width. "Difference" is against any-day entries,
each trade taken against its own name's mean.

| Side | Any day | Rule B | Difference | t | 2014–19 | 2020–26 | Verdict |
|---|---|---|---|---|---|---|---|
| Put, after a red close | 11.33% | 11.31% | −0.04% | −0.3 | −0.01% | −0.06% | does not add edge |
| Call, after a green close | 18.66% | 18.11% | −0.57% | −3.9 | −0.71% | −0.46% | does not add edge (bar is 2%) |

With strikes set from one-year volatility (robustness): put +0.00% (t 0.0),
call −0.61% (t −4.2). The same answer.

The call-side saving is real in the statistical sense and too small to
matter: 0.6% of width is $3 on a $5-wide spread.

## Does the reason for the move matter

Difference against rule B, registered run, then the robustness run.

| Variant | Put: vs B | t | robustness | Call: vs B | t | robustness |
|---|---|---|---|---|---|---|
| C — the stock moved alone, sector flat | +1.84% | 4.4 | −0.07% | +2.42% | 4.9 | +0.12% |
| D — the sector moved 1σ the same way | +0.77% | 1.7 | +0.99% (t 2.1) | +0.10% | 0.3 | −0.17% |
| E — sector 8% under its 20-session high | −1.48% | −1.1 | +1.77% | −3.70% | −2.0 | +6.68% |

- **C** looks worse in the registered run and is nil in the robustness run:
  an artefact of the strike rule, not a finding.
- **D** on puts is slightly worse both ways (about 1% of width) and does not
  reach the bar. It points the same way as the 10 Nov sell-off study.
- **E** changes sign between the two runs on both sides. It is an artefact of
  the strike rule, and E is unverified in any case (Amendment 2).

No variant passes.

**Move label (Amendment 1).** Put spreads on `market` red days against
`sector` and `idiosyncratic` red days: 1.2% of width cheaper, t −1.3, and the
wrong sign in 2014–2019. Fails. Calls: 0.6% cheaper, t −0.8. Fails.

**News status:** not tested. No headline history is stored.

## Mined filters

43 single states and 830 pairs were tried on rule B's trades, per side.

| | Pass (t ≥ 3 / 3.5) | Pass at t ≥ 2 | Expected by chance at t ≥ 2 | Pass under BOTH strike rules |
|---|---|---|---|---|
| Put, single | 1 | 4 | 1.0 | 0 |
| Put, pair | 33 | 114 | 18.9 | 3 |
| Call, single | 1 | 2 | 1.0 | 0 |
| Call, pair | 47 | 84 | 18.9 | 5 |

- The one single filter that passes each side is "30-session volatility above
  its one-year median". It disappears when strikes are set from one-year
  volatility. It is the strike rule again: wider strikes after a volatile
  month.
- **Puts:** the 3 pairs that pass both ways are all "market label = bounce"
  cells with 174–283 independent trades. A market label is a few episodes
  shared by every name; unverified under Amendment 2. No put filter stands.
- **Calls:** 5 pairs pass both ways. Two are market-label cells (unverified).
  Three are not:

| Call filter, on green closes | Independent trades | Saving | t | 2014–19 | 2020–26 | Saving, robustness |
|---|---|---|---|---|---|---|
| Beta to SPY high and RSI high | 7,087 | 2.2% of width | −4.3 | yes | yes | 2.3% (t −4.8) |
| Beta to SPY high and above the 50-day | 7,288 | 2.1% | −4.3 | yes | yes | 2.5% (t −5.1) |
| Beta to sector high and above the 50-day | 7,228 | 2.0% | −4.4 | yes | yes | 2.1% (t −4.7) |

"High" is against the name's own trailing one-year median. These are three
views of one condition, found among 830 tries, at a size that only just
reaches the bar. They are a lead for a ranking input on call spreads, not a
rule. Nothing blocks or flags a trade on them until the owner says so.

## Reported, not graded

| | Put, any day | Put, rule B | Call, any day | Call, rule B |
|---|---|---|---|---|
| Full width lost | 7.9% | 7.9% | 13.0% | 12.6% |
| Short strike touched | 35.4% | 35.7% | 44.6% | 43.5% |
| Model credit (share of width) | 13.6% | 13.6% | 13.9% | 13.9% |
| Model P&L at mid | +2.3% | +2.3% | −4.8% | −4.2% |
| Model P&L after a 15% haircut and commissions | −0.8% | −0.8% | −7.8% | −7.3% |
| Model P&L with the 3× credit stop | −0.2% | −0.4% | −3.2% | −2.7% |
| 3× stop reached | 24.9% | 25.2% | 31.5% | 30.5% |

The model credit is Black–Scholes at trailing volatility with no skew. It is
the same in every variant by construction, which is why it is not graded.

Real captured credits: none of the entries since the chain capture began has
a full 20-session life behind it yet, so there is no table.

## Limits

- No option-price history: risk only, not credit (above).
- Survivor list: today's names all survived and mostly rose. That makes puts
  look cheap (11%) and calls dear (19%) in absolute terms. Only differences
  are graded.
- Earnings dates were available for 34 of the 106 stocks. The "earnings
  inside the life" feature covers those only; it passed no test.
- Hold to expiry on daily bars.
