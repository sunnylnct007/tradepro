# Evaluation conditions V2 (fixed 22 Dec 2026, before any labelled trade is stored)

V1 (`EVALUATION_CONDITIONS_V1.md`) says a changed definition needs a V2 file and a
new record. V2 keeps every V1 label exactly as it is and adds seven. The V1 record
is kept as it is. The definitions are §4 of `SHADOW_BOOKS_V1_TRADE_LOG.md`, which
is the governing text; this file is the label set's name and its fixed list.

All labels use settled data from the signal session or earlier. Intraday trades
use the previous session, because that session's close is not known at entry.
A missing input gives `unknown`, never a guess.

| Label | Definition | Source |
|---|---|---|
| market_trend | SPY above or below its 200-day | V1 |
| volatility | SPY 20-day: calm, normal, stressed | V1 |
| day_type | QQQ up, flat or down on the day | V1 |
| sector_selloff | Own sector fund down 3% or more in 5 sessions | V1 |
| spy_state | SPY range, neutral or trend | `spy_regime.state_at` |
| spy_vol_third | SPY volatility: low, medium, high against two years | `spy_regime.state_at` |
| sector_trend | Own sector fund above or below its 50-day | `SECTOR_ETF` map |
| atr_pct | Stock's ATR(14) as % of close | `indicators.atr` |
| atr_third | That figure against the stock's own past year: low, medium, high | same |
| stock_trend | Stock above or below its 200-day | daily bars |
| earnings_near | Report within 5 sessions: before, after, none, unknown | earnings store |

`gate_date` and `gate_on` (GATED_DIP_PAPER_V1: SPY's state from the session before
the signal) are stored separately and are not `spy_state`.

Changing a definition means a V3 file and a new record from that date.
