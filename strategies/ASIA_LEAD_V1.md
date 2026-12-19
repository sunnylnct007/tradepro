# ASIA_LEAD_V1 — does the Asian session tell us the US opening direction, and when does it reverse?

Version 1.0 · 19 Dec 2026 · Owner request.
Status: data harvest + study. Committed before any number is computed.

Owner, 19 Dec 2026: the Korean market (and the rest of Asia) gives a trend
indication for the US opening, "although in some cases it will be reversal".
Builds on `ASIAN_SEMIS_DATA_REQUEST.md` (23 Aug 2026), which verified the data
and set out the key point: the Asian move is largely priced into the US
opening gap, so the tradeable question is what happens after the open.

## 1. Data harvest (into the golden store, with a committed harvester)

| Market | Instruments | Closes (UTC) | Source |
|---|---|---|---|
| Korea | SK Hynix (KRX 17382246), Samsung Electronics, KOSPI | ~06:30 | IBKR (verified for SK Hynix); filter zero-close rows |
| Taiwan | TSMC (TWSE), TAIEX | ~05:30 | IBKR — retry once; else labelled external source |
| Japan | Tokyo Electron, Advantest, Nikkei 225 | ~06:00 | IBKR or labelled external |
| Europe | ASML, STOXX 600 | trades during the US pre-market | IBKR |
| US | MU, SNDK, WDC, STX, NVDA, AMD, MRVL, AVGO, SMH, QQQ (daily + 5-minute) | — | golden store |

Daily OHLCV from 2016 where available; state coverage per name. FX: convert to
USD returns. Holidays: a US date with no Asian session gets no Asian signal.

**Asian semis basket** = equal-weight daily return of SK Hynix, Samsung, TSMC,
Tokyo Electron, Advantest (whichever are available that day).

## 2. Questions (fixed)

| Q | Question | Role |
|---|---|---|
| Q1 | Asian basket move on day D → US name's opening gap on D (beta and R²) | descriptive: how much is already priced at the open |
| Q2 | Implied gap = Q1 beta × Asian move. Residual = actual US gap − implied gap. Does the residual predict the US name's open → close move on D? | graded: over-reaction at the open → reversal; under-reaction → continuation |
| Q3 | Asian basket move → US open → 10:30 and 10:30 → close separately (does the first hour reverse and the rest continue?) | graded |
| Q4 | Same, split by whether there was company or sector news on D (news feed, May 2026 on) | reported only (too short) |

Betas for Q2 are estimated on a trailing 250-session window only (no
look-ahead).

## 3. Trades graded (paper, after costs 0.04% round trip, entries on 5-minute bars)

| ID | Rule |
|---|---|
| A1 | Fade the over-reaction: if the US gap exceeds the implied gap by ≥ 1 σ of the residual, trade against the excess from the 09:35 bar to the close |
| A2 | Follow the under-reaction: if the US gap is smaller than implied by ≥ 1 σ, trade in the Asian direction from 09:35 to the close |
| A3 | First-hour reversal: after an Asian move of ≥ 2% and a same-direction gap, trade against it from 09:35 to 10:30 |

## 4. Gates (each trade ID separately; MU, SNDK, WDC, STX, NVDA, AMD, MRVL, AVGO pooled; also SMH alone)

| # | Test | Pass |
|---|---|---|
| L1 | Mean per trade after costs | ≥ +0.25% with day-block t ≥ 2.5 |
| L2 | Both halves (2016–2020, 2021 → latest) | > 0 and t ≥ 1.5 in each |
| L3 | Not one name or one year | no name > 40% and no year > 35% of profit |
| L4 | Placebo | the same rules on a shuffled Asian series (dates permuted within month) give *(the handover text ends here; see the note below)* |
| L5 | Count | ≥ 150 trades in total and ≥ 30 a year on average |

**Note on L4, fixed by the building agent before any number was computed.**
The pass condition for L4 was cut off in the handover as received. Until the
owner supplies the wording it is read as: the placebo must not itself pass L1
(its mean is below +0.25% or its day-block t is below 2.5), and the real
rule's mean must exceed the placebo's mean. This reading is flagged to the
owner.

## 5. Reported, not graded

- Q1 table: beta and R² per US name; share of the Asian move priced into the
  gap.
- How often the US session reversed the Asian direction (close vs open
  opposite sign), by size of the Asian move and by SPY regime.
- The owner's examples: days in Nov–Dec 2026 when Korea fell sharply (memory
  crash, MU earnings week) and what MU/SNDK did from open to close.

## 6. Outputs and decision

`backtests/asia_lead_v1_result.json`, `strategies/ASIA_LEAD_V1_RESULT.md`. A
passing rule becomes a pre-market line in the daily brief ("Korea memory −4%;
implied MU gap −3.1%; actual −5.0%: over-reaction, fade candidate"), paper
first. Regardless of the verdict, the Asian basket becomes a pre-market
context line in the brief, and its features flow into EARLY_WARNING_V1 and
CONTEXT_MODEL_V1.
