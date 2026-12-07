"""tradepro-options-screen — the wheel CANDIDATE SCREEN job.

For each approved underlying it computes, on the gateway's connection:
  • IV-Rank   — 52w OPTION_IMPLIED_VOLATILITY (the vega-edge gate)
  • regime    — Ichimoku-cloud position on daily bars (constructive vs breaking)
  • falling-knife — recent sharp breakdown
  • chain     — near-month put at ~0.27 delta (OI / spread / premium) [LIVE only]
then runs it ALL through the options risk engine and POSTs the screen to
/api/options/candidates for the Options tab.

NO FALSE POSITIVES: anything that can't be computed (chain unavailable outside
market hours, no IV history, …) flows to the risk engine as None → BLOCK with a
visible reason → eligible=False. A weekend run therefore shows IV-Rank + regime
but "pending market open" on the live-chain gates — honest, not a fake green.

Run:  TRADEPRO_IBKR_PORT=7500 uv run tradepro-options-screen
"""
from __future__ import annotations

import logging
import json
import os
import pathlib
import time
import time as _time_mod

import requests
from datetime import datetime, timezone

from ..quant_engine.options.iv_rank import fetch_iv_rank
from ..quant_engine.options.bucket import degrade_for_context
from ..quant_engine.options.economics import (
    bounds_violation, bull_put_spread, cash_secured_put)
from ..quant_engine.options.risk import (
    MarketContext, OptionsRiskConfig, PERMITTED_BY_REGIME, PortfolioState,
    Regime, Structure, TradeCandidate, evaluate,
)

# The wheel's screen verdict, in one place. A name can clear every gate the
# screen applies TODAY while the strategy those gates belong to failed its
# pre-registered backtest (WHEEL_BACKTEST_GATES_V3.md, gates committed in
# f296405 before the run). Saying only the first half is how a "failed" badge
# ends up looking like a recommendation.
WHEEL_SCREEN_PASS_BUT_FAILED = (
    "passes today's screen · wheel BACKTEST FAILED "
    "(CAGR 7.61% vs 8% bar; worst name -71.4% vs 40% bar)"
)

log = logging.getLogger("tradepro.options_screen")

# THE WHEEL FAILED ITS BACKTEST. Say so everywhere this screen speaks.
#
# Recorded verdict, backtests/studies.json id=wheel_v3, 15 Aug 2026:
#     "Wheel CSP — 200-SMA primary-trend floor"  ->  FAIL — DO NOT FUND
#
# The v3 run added a 200-SMA trend floor specifically to rescue the strategy
# and did not: G3 came out at 7.61% against v2's 8.25%, and G4 on the full
# sample was META at -71.4%. Worse, v2's headline "8/9 gates pass" was
# FLATTERED — the harness never graded G4 on the full sample at all, so the
# one gate that fails was the one nobody had run.
#
# Until 25 Aug 2026 the nightly email carried the v2 label — "8/9 gates pass,
# G4 open" — ten days after v3 failed. The owner received a mail listing NKE
# and others with strikes, premiums and annualised yields, under an evidence
# line that was both out of date AND known to have been wrong when it was
# current. That is precisely the confident-positive-we-cannot-stand-behind the
# standing rule forbids.
#
# The screen still runs because the DATA is useful — eligibility, chains,
# liquidity, IV. What it must never again do is read as a recommendation.
WHEEL_VERDICT = "FAIL — DO NOT FUND"
WHEEL_EVIDENCE = (
    "FAILED its backtest (studies.json wheel_v3, 15 Aug 2026: FAIL — DO NOT "
    "FUND. The 200-SMA trend floor did not rescue it; G4 on the full sample is "
    "META at -71.4%, and v2's '8/9 pass' was flattered because G4 was never "
    "graded on the full sample). These rows are ELIGIBILITY, not advice."
)

# Wheel universe — EVIDENCE-SELECTED from a 2023→2026 wheel backtest (return on
# capital-at-risk vs the ~4.5%/yr bank rate). The winners are mid-vol QUALITY
# names (energy / utility / healthcare / staples): they beat the bank ~2× with
# low drawdown. Dropped vs the old BRD list: KO/T/JPM (under the bank — too
# low-vol, premiums too thin), INTC/PFE (beat bank but −50%+ drawdown). Add
# DUK/D for defensive yield. Re-run tradepro-wheel-backtest to revisit.
#   CVX 12.2%/-7%  ABBV 11.7%/-16%  XOM 11.1%/-8%  VZ 10.3%/-11%
#   DUK 8.8%/-8%   JNJ 6.3%/-10%    MO 5.7%/-10%   PG 5.0%/-13%
# Wheel universe — liquid option chains, quality underlyings you'd accept
# assignment on, weighted toward strikes that FIT the configurable pot
# (TRADEPRO_WHEEL_PER_POSITION_GBP; a $315 JPM strike needs a raised cap).
# Expanded 10 → 30 (user: "only 14 symbols — we should evaluate more").
# The wheel sleeve now lives in `universe.py` — see WHEEL_SLEEVE there for why.
# Imported, never copied: a second list is how four definitions of "what we
# screen" came to exist.
from ..universe import WHEEL_SLEEVE as _WHEEL_SLEEVE

DEFAULT_UNIVERSE = list(_WHEEL_SLEEVE)

# ETFs have no earnings — the blackout gate gets a structural False, not a
# "calendar unavailable" block. Keep in sync with the ETF rows above.
_ETF_UNDERLYINGS = frozenset({
    "XLE", "XLF", "XLI", "XLU", "GDX", "SLV", "TLT", "IWM", "KRE",
    "SPY", "QQQ", "GLD", "EEM", "HYG", "DIA",
})

_FX_GBPUSD = 1.27  # BRD display rate; USD strike×100 → GBP notional


def _next_confirmed_earnings(symbol: str) -> "tuple[datetime.date | None, bool]":
    """(next_upcoming_date, store_answered) from the central store.

    CONFIRMED means eventCount ≥ 1 from the bulk-harvested calendar (SPEC
    §1.1: 'not merely no event found'). (None, True) = an AUTHORITATIVE
    store verified there is no upcoming report in the horizon — a real
    answer. (None, False) = the store couldn't answer (empty/stale/down);
    the caller falls back or blocks. Either None means the short tier is
    NOT admissible — its premise is a confirmed date."""
    import datetime as _d
    try:
        from ..earnings import _calendar_store_events, _store_is_authoritative
        from .push_to_api import load_credentials
        base, _tok = load_credentials()
        data = _calendar_store_events(symbol, base)
        if not data or not _store_is_authoritative(data.get("store")):
            return None, False
        today = _d.date.today()
        # `>= today`, NOT `> today` (26 Aug 2026). A report dated TODAY is the
        # single most dangerous day in the window, and the strict comparison
        # dropped it from `future` — so the function returned (None, True),
        # which the caller reads as an AUTHORITATIVE "no earnings upcoming".
        # Caught live: NVDA's store held exactly one event, 2026-08-26, and the
        # screen offered a 37-DTE cash-secured put across it while reporting no
        # earnings in the window. US large-caps overwhelmingly report after the
        # close, so today's event is still entirely ahead of the position.
        # Including a name that already reported this morning merely costs one
        # skipped trade; excluding one that reports tonight sells premium
        # straight into the event this gate exists to avoid.
        future = sorted(
            _d.date.fromisoformat(str(ev["report_date"])[:10])
            for ev in data.get("events") or []
            if ev.get("report_date")
            and _d.date.fromisoformat(str(ev["report_date"])[:10]) >= today)
        return (future[0] if future else None), True
    except Exception:  # noqa: BLE001 — no store answer = no confirmed date
        return None, False


def _earnings_in_window(symbol: str, dte: int) -> bool | None:
    """Is an earnings date within the option's expiry window (today..+dte)?
    STORE-FIRST (13 Aug 2026): the bulk-harvested calendar is the confirmed
    source — a verified absence answers False, a confirmed date answers the
    comparison; yfinance stays as fallback only when the store can't answer.
    Returns None when neither can → the risk engine BLOCKs (no false
    positive — never sell premium we can't clear for earnings)."""
    import datetime as _d
    nxt, store_answered = _next_confirmed_earnings(symbol)
    if store_answered:
        if nxt is None:
            return False   # verified absence in the store's horizon
        return nxt <= _d.date.today() + _d.timedelta(days=dte)
    try:
        import datetime as _d
        import yfinance as yf
        cal = yf.Ticker(symbol).calendar
        dates = []
        if isinstance(cal, dict):
            ed = cal.get("Earnings Date")
            if ed:
                dates = ed if isinstance(ed, list) else [ed]
        if not dates:
            return None
        today = _d.date.today()
        end = today + _d.timedelta(days=dte)
        for d in dates:
            dd = d if isinstance(d, _d.date) else getattr(d, "date", lambda: None)()
            if dd and today <= dd <= end:
                return True
        return False
    except Exception:  # noqa: BLE001
        return None


def sane_csp_pick(abs_delta: float | None, strike: float | None, spot: float | None) -> bool:
    """Sanity assertion on a suggested CSP strike (external review 9 Aug 2026,
    owner-approved: WMB rendered a Δ0.92 put 13% ITM as a 'suggestion' — a
    synthetic long, not a CSP). Sparse/stale chains can make nearest-to-0.27
    selection land on garbage; a pick is only render-worthy when it is OTM
    (strike < spot) with |delta| in 0.15–0.40. Anything else = NO suggestion
    (the row then blocks honestly on 'delta unavailable / no usable strike')."""
    if abs_delta is None or strike is None or spot is None or spot <= 0:
        return False
    return (0.15 <= abs_delta <= 0.40) and strike < spot


def _mid(vals: list[float], i: int, n: int) -> float | None:
    if i + 1 < n:
        return None
    w = vals[i - n + 1: i + 1]
    return (max(w) + min(w)) / 2.0


def empirical_assignment_risk(closes: list[float], *, otm_pct: float,
                              dte: int) -> dict | None:
    """How often has THIS underlying actually fallen further than the strike
    is out-of-the-money, over a window this long? (owner, 13 Aug 2026: "drill
    on convincing numbers — how we decided that one".)

    Model deltas give a risk-neutral probability; this gives the FACT: every
    overlapping `dte`-calendar-day window in the cached history, counted.
    Also reports how deep the breaches went, because assignment frequency
    without assignment depth is only half the risk. None when history is too
    thin to say anything honest. Pure; unit-tested."""
    c = [x for x in closes if x and x > 0]
    span = max(int(round(dte * 252 / 365)), 1)      # calendar days → sessions
    if len(c) < span + 120:
        return None
    rets = [(c[i + span] / c[i] - 1.0) for i in range(len(c) - span)]
    if not rets:
        return None
    threshold = -abs(otm_pct)
    breaches = [r for r in rets if r <= threshold]
    depths = sorted(abs(r - threshold) * 100 for r in breaches)
    worst = min(rets)
    return {
        "windows_tested": len(rets),
        "window_sessions": span,
        "breach_pct": round(len(breaches) / len(rets) * 100, 1),
        "median_breach_depth_pct": (round(depths[len(depths) // 2], 1) if depths else None),
        "worst_window_pct": round(worst * 100, 1),
        "formula": (f"count of {span}-session windows with return ≤ {threshold * 100:.1f}% "
                    f"÷ {len(rets)} windows = {len(breaches)}/{len(rets)} = "
                    f"{len(breaches) / len(rets) * 100:.1f}%"),
        "why": ("historical frequency of assignment at this distance — the empirical "
                "counterpart to delta. Depth matters too: when it breached, it went a "
                "median " + (f"{depths[len(depths) // 2]:.1f}% further" if depths else "n/a")
                + " past the strike."),
    }


#: Measured median put bid-ask on this desk, as a FRACTION of mid
#: (THETA_EARLY_CLOSE_GATES_V1). Crossing it was the single largest cost in
#: that study, and it is paid on every round trip.
SPREAD_FRAC = 0.089


def expectancy_pct(*, annualized_yield_pct: float | None, dte: int | None,
                   breach_pct: float | None,
                   median_breach_depth_pct: float | None) -> dict | None:
    """What this put is WORTH, not how safe it looks.

    THE REASON THIS EXISTS (24 Sep 2026). Ranking the board by delta — or by
    the keep-probability delta implies — put ORCL on top at 80.1%, and ORCL was
    the ONLY negative-expectancy row on that board. When it breaches it goes a
    median 10% past the strike. Rare-but-deep beats frequent-but-shallow, and
    no probability-of-assignment number can see that, because depth is not in
    it.

    The arithmetic is the put-overlay study's own:

        EV = premium collected − P(breach) × depth when breached − spread

    P(breach) and depth are this NAME'S OWN HISTORY over a window this long,
    not a model. The model's N(−d2) is still published beside it and they
    often disagree — on 24 Sep GM's history said assignment was half what the
    model priced, and ORCL's said it was worse. Where they disagree is exactly
    where the ranking changes, so both travel and neither is hidden.

    Returns None when any input is missing. An expectancy computed from a
    missing term is a number that means nothing, and this desk does not publish
    those.
    """
    if annualized_yield_pct is None or not dte:
        return None
    if breach_pct is None or median_breach_depth_pct is None:
        return None
    premium = annualized_yield_pct * dte / 365.0      # collected this cycle, %
    assignment_cost = (breach_pct / 100.0) * median_breach_depth_pct
    spread_cost = premium * SPREAD_FRAC
    ev = premium - assignment_cost - spread_cost
    return {
        "expectancy_pct": round(ev, 3),
        "premium_pct": round(premium, 3),
        "assignment_cost_pct": round(assignment_cost, 3),
        "spread_cost_pct": round(spread_cost, 3),
        "clears_the_spread": ev > 0,
        "formula": (f"{premium:.2f}% premium − {breach_pct:.1f}% × "
                    f"{median_breach_depth_pct:.1f}% assignment − "
                    f"{spread_cost:.2f}% spread = {ev:+.2f}%"),
        "why": ("what the trade is worth per cycle on the collateral it ties "
                "up, using this name's OWN breach history rather than a model. "
                "Ranking by delta or by yield puts the worst trade on top."),
    }


def empirical_spread_ev(closes: list[float], *, spot: float | None, short_strike: float | None,
                        long_strike: float | None, credit_per_share: float | None, dte: int | None,
                        short_abs_delta: float | None = None, long_abs_delta: float | None = None) -> dict | None:
    """What a PUT SPREAD is worth over this name's own history — every
    overlapping window as long as the option's life, each settled at the
    spread's real, CAPPED payoff.

    THE REASON THIS EXISTS (29 Nov 2026, agent review item 15). The board's EV
    was expectancy_pct — the NAKED put's arithmetic, P(breach) × median depth —
    applied to spreads. DIA 490/462 risked $2,452 for $348: it needs ~88% to
    break even, yet the board showed "65% expires worthless" and EV +0.64%.
    A spread's loss stops at width − credit and its partial outcomes sit
    between; one median depth can say neither.

        payoff per window = credit − min(max(short − S_T, 0), width) − round-trip cost
        S_T = spot × (1 + that window's return)

    The model's view (1 − |Δshort| worthless, |Δlong| max loss) travels beside
    it, and the break-even win rate the payoff needs is printed with both.
    None when history or any leg is missing — no number from a missing term."""
    if not (closes and spot and short_strike and long_strike and credit_per_share and dte) or long_strike >= short_strike:
        return None
    c = [x for x in closes if x and x > 0]
    span = max(int(round(dte * 252 / 365)), 1)
    if len(c) < span + 120:
        return None
    rets = [(c[i + span] / c[i] - 1.0) for i in range(len(c) - span)]
    width = short_strike - long_strike
    cost = credit_per_share * SPREAD_FRAC
    pays, n_worthless, n_max, = [], 0, 0
    for r in rets:
        st = spot * (1.0 + r)
        loss = min(max(short_strike - st, 0.0), width)
        n_worthless += st >= short_strike
        n_max += st <= long_strike
        pays.append(credit_per_share - loss - cost)
    n = len(pays)
    ev_sh = sum(pays) / n
    max_loss_sh = width - credit_per_share
    be = max_loss_sh / width * 100 if width > 0 else None          # risk ÷ (risk + credit)
    p_w = n_worthless / n * 100
    return {
        "windows_tested": n, "window_sessions": span,
        "ev_usd": round(ev_sh * 100, 2),
        "ev_pct_of_risk": round(ev_sh / max_loss_sh * 100, 2) if max_loss_sh > 0 else None,
        "p_worthless_hist_pct": round(p_w, 1),
        "p_max_loss_hist_pct": round(n_max / n * 100, 1),
        "p_partial_hist_pct": round(100 - p_w - n_max / n * 100, 1),
        "p_worthless_model_pct": None if short_abs_delta is None else round((1 - short_abs_delta) * 100, 1),
        "p_max_loss_model_pct": None if long_abs_delta is None else round(long_abs_delta * 100, 1),
        "breakeven_win_pct": None if be is None else round(be, 1),
        # WORST-CASE gap: the win rate vs the break-even if every loss were the
        # full max loss. Negative with a positive EV is normal — most losses are
        # partial (DIA 490/462, 29 Nov: 84.6% worthless vs 87.6%, 1% max loss,
        # EV +$162 a contract over 1,355 windows).
        "edge_vs_worst_case_pts": None if be is None else round(p_w - be, 1),
        "formula": (f"mean over {n} {span}-session windows of credit {credit_per_share:.2f} − "
                    f"min(max({short_strike:g} − S_T, 0), {width:g}) − cost {cost:.2f}; S_T = {spot:.2f} × (1 + return)"),
        "why": ("the spread's own capped payoff over this name's history; a credit-rule or break-even "
                "shortfall shows here as a negative EV, never as a high 'expires worthless' chance"),
    }


def decision_trace(*, eligible: bool, blocks: list[str], warnings: list[str],
                   cfg, delta: float | None, dte: int, oi: int | None,
                   premium: float | None, strike: float | None,
                   spread: float | None, iv_rank: float | None,
                   iv_hv: float | None, regime: str | None,
                   notional_gbp: float | None) -> list[dict]:
    """Gate-by-gate ledger: threshold, actual, verdict — so "why is this not
    a candidate" is answerable without reading prose. Mirrors the equity
    decision-trace pattern. A gate whose input is missing reads UNKNOWN, which
    is a BLOCK for the wheel (never sell premium on an input we can't see)."""
    def _row(name, actual, threshold, ok, unit=""):
        return {"gate": name, "actual": actual, "threshold": threshold, "unit": unit,
                "verdict": ("pass" if ok else "fail") if actual is not None else "unknown"}
    ann = ((premium / strike) * (365.0 / dte) * 100
           if (premium and strike and dte > 0) else None)
    spread_pct = (spread / premium * 100) if (spread is not None and premium) else None
    return [
        _row("delta band", None if delta is None else round(delta, 3),
             f"{cfg.delta_min}–{cfg.delta_max}",
             delta is not None and cfg.delta_min <= delta <= cfg.delta_max),
        _row("DTE band", dte, f"{cfg.dte_min}–{cfg.dte_max}",
             cfg.dte_min <= dte <= cfg.dte_max, "days"),
        _row("vega edge (IV-Rank)", iv_rank, f"≥ {cfg.iv_rank_min}",
             iv_rank is not None and iv_rank >= cfg.iv_rank_min),
        _row("vega edge (IV/HV bridge)", iv_hv, f"≥ {cfg.iv_hv_min}",
             iv_hv is not None and iv_hv >= cfg.iv_hv_min),
        _row("premium floor", premium, f"≥ ${cfg.min_premium_usd}",
             premium is not None and premium >= cfg.min_premium_usd, "$/share"),
        _row("annualised yield", None if ann is None else round(ann, 1),
             f"≥ {cfg.min_ann_yield_pct}", ann is not None and ann >= cfg.min_ann_yield_pct, "%/yr"),
        _row("open interest", oi, f"≥ {cfg.oi_min}", oi is not None and oi >= cfg.oi_min),
        _row("spread vs mid", None if spread_pct is None else round(spread_pct, 1),
             f"≤ {cfg.spread_max_pct_of_mid * 100:.0f}",
             spread_pct is not None and spread_pct <= cfg.spread_max_pct_of_mid * 100, "%"),
        _row("regime", regime, "GREEN or YELLOW",
             regime in ("GREEN", "YELLOW")),
        _row("position size", notional_gbp, f"≤ £{cfg.per_position_gbp:,.0f}",
             notional_gbp is not None and notional_gbp <= cfg.per_position_gbp, "£"),
    ]


def explain_calcs(*, symbol: str, spot: float | None, strike: float | None,
                  premium: float | None, dte: int, contracts: int = 1,
                  bid: float | None = None, ask: float | None = None,
                  spread: float | None = None, iv: float | None = None,
                  hv30: float | None = None, delta: float | None = None,
                  nav_gbp: float | None = None, fx: float = _FX_GBPUSD,
                  rate: float | None = None, div_yield: float | None = None) -> dict:
    """Every derived figure on a row, with the ARITHMETIC that produced it
    (owner, 13 Aug 2026: "options is all about parameters and calculations —
    mostly factual, unlike equity. The usability of that screen is key, with
    all figures explained and backed by calculations").

    Each entry is {value, formula, why}: `formula` substitutes the ACTUAL
    inputs so a reader can redo the sum by hand and catch us if it's wrong.
    Figures whose inputs are missing are omitted entirely — never rendered
    with a guessed input. Pure function; unit-tested."""
    import math as _m
    out: dict[str, dict] = {}
    mult = 100 * max(1, contracts)
    r = rate if rate is not None else float(os.environ.get("TRADEPRO_RISK_FREE_RATE", "0.04"))

    if premium is not None and strike and strike > 0 and dte > 0:
        ann = (premium / strike) * (365.0 / dte) * 100
        out["annualised_yield_pct"] = {
            "value": round(ann, 1),
            "formula": (f"premium ÷ strike × 365 ÷ DTE × 100 = "
                        f"{premium:.2f} ÷ {strike:g} × 365 ÷ {dte} × 100 = {ann:.1f}%"),
            "why": "income per unit of collateral, annualised — compare against the ~4% "
                   "the same cash earns idle.",
        }
    if premium is not None:
        out["max_profit_usd"] = {
            "value": round(premium * mult, 2),
            "formula": f"premium × 100 × contracts = {premium:.2f} × 100 × {contracts} = ${premium * mult:,.2f}",
            "why": "kept in full if the put expires out-of-the-money.",
        }
    if premium is not None and strike:
        be = strike - premium
        out["breakeven_and_basis"] = {
            "value": round(be, 2),
            "formula": f"strike − premium = {strike:g} − {premium:.2f} = {be:.2f}",
            "why": "if assigned, this is your effective cost per share — the price you "
                   "are agreeing to own it at.",
        }
        out["max_loss_usd"] = {
            "value": round(be * mult, 2),
            "formula": f"(strike − premium) × 100 × contracts = {be:.2f} × 100 × {contracts} = ${be * mult:,.2f}",
            "why": "worst case, if the underlying went to zero before expiry.",
        }
    if strike and spot and spot > 0:
        otm = (spot - strike) / spot * 100
        out["otm_distance_pct"] = {
            "value": round(otm, 1),
            "formula": f"(spot − strike) ÷ spot × 100 = ({spot:.2f} − {strike:g}) ÷ {spot:.2f} × 100 = {otm:.1f}%",
            "why": "how far the underlying must fall before assignment matters.",
        }
    if strike:
        coll = strike * mult
        out["collateral"] = {
            "value": round(coll / fx, 0),
            "formula": (f"strike × 100 × contracts ÷ FX = {strike:g} × 100 × {contracts} "
                        f"÷ {fx} = £{coll / fx:,.0f}  (${coll:,.0f})"),
            "why": "cash locked up for the whole holding period — the real cost of the trade.",
        }
        if nav_gbp and nav_gbp > 0:
            pct = coll / fx / nav_gbp * 100
            out["size_vs_nav_pct"] = {
                "value": round(pct, 1),
                "formula": f"collateral ÷ NAV × 100 = £{coll / fx:,.0f} ÷ £{nav_gbp:,.0f} × 100 = {pct:.1f}%",
                "why": "concentration: how much of the account one position ties up.",
            }
    if spread is not None and premium:
        sp = spread / premium * 100
        out["spread_pct_of_premium"] = {
            "value": round(sp, 1),
            "formula": (f"(ask − bid) ÷ mid × 100 = ({ask:.2f} − {bid:.2f}) ÷ {premium:.2f} × 100 = {sp:.1f}%"
                        if (bid is not None and ask is not None)
                        else f"spread ÷ mid × 100 = {spread:.2f} ÷ {premium:.2f} × 100 = {sp:.1f}%"),
            "why": "round-trip friction as a share of the credit — work the limit, don't "
                   "cross the whole spread.",
        }
    if iv and hv30 and hv30 > 0:
        ratio = iv / hv30
        out["iv_hv_ratio"] = {
            "value": round(ratio, 3),
            "formula": f"IV ÷ HV30 = {iv:.1%} ÷ {hv30:.1%} = {ratio:.3f}",
            "why": "the vega edge: >1 means options are pricing MORE movement than the "
                   "stock has actually delivered — that gap is what selling premium harvests.",
        }
    if spot and dte > 0:
        q = div_yield or 0.0
        fwd = spot * _m.exp((r - q) * dte / 365.0)
        out["forward_price"] = {
            "value": round(fwd, 2),
            "formula": (f"S × e^((r − q) × DTE ÷ 365) = {spot:.2f} × e^(({r:.3f} − {q:.3f}) "
                        f"× {dte} ÷ 365) = {fwd:.2f}"),
            "why": "where the market prices the underlying AT expiry — the honest anchor "
                   "for how far OTM a strike really is."
                   + ("" if div_yield is not None else " (no dividend yield served → q=0, "
                      "so this is slightly overstated for payers)"),
        }
    if delta is not None:
        out["delta"] = {
            "value": round(delta, 3),
            "formula": f"|Δ| = {abs(delta):.3f} (broker-served greek)",
            "why": "rough odds of finishing in-the-money — 0.27Δ ≈ a ~27% chance of assignment.",
        }
    return out


def fetch_portfolio_state(nav_gbp: float | None = None) -> tuple["PortfolioState", dict]:
    """The REAL book → PortfolioState (13 Aug 2026).

    Until now both evaluate() call sites passed `PortfolioState()` — all
    zeros — so three live gates were INERT: the deploy ceiling, the
    max-positions cap, and the drawdown brakes. Every candidate was judged as
    if the desk were empty, which is also why the screen could not answer the
    owner's "do I want 7% of NAV in one metal" / "28% in one theme"
    questions.

    Returns (state, summary). On any failure the state is EMPTY and the
    summary says so — the caller surfaces that loudly rather than silently
    reverting to the old always-empty behaviour."""
    from ..quant_engine.options.risk import PortfolioState
    summary = {"available": False, "reason": None, "open_symbols": [],
               "deployed_gbp": 0.0, "open_positions": 0,
               "realised_loss_gbp": 0.0, "deployed_pct_of_nav": None}
    try:
        import requests
        from .push_to_api import load_credentials
        base, tok = load_credentials()
        r = requests.get(f"{base.rstrip('/')}/api/options/positions", timeout=20,
                         headers={"Authorization": f"Bearer {tok}"} if tok else {})
        r.raise_for_status()
        rows = (r.json() or {}).get("positions") or []
    except Exception as e:  # noqa: BLE001
        summary["reason"] = f"book unreachable ({e}) — capital gates cannot be enforced this run"
        return PortfolioState(), summary

    open_rows = [p for p in rows if (p.get("state") or "").upper() not in ("CLOSED", "EXPIRED")]
    deployed = sum(float(p.get("cash_secured_gbp") or 0.0) for p in open_rows)
    # Banked LOSSES only (positive number = total loss), per the brake contract.
    losses = -sum(min(float(p.get("realised_pnl_gbp") or 0.0), 0.0) for p in rows)
    summary.update({
        "available": True,
        "open_symbols": sorted({(p.get("symbol") or "").upper() for p in open_rows}),
        "deployed_gbp": round(deployed, 0),
        "open_positions": len(open_rows),
        "realised_loss_gbp": round(losses, 0),
        "deployed_pct_of_nav": (round(deployed / nav_gbp * 100, 1)
                                if (nav_gbp and nav_gbp > 0) else None),
    })
    return PortfolioState(deployed_gbp=deployed, open_positions=len(open_rows),
                          cumulative_realised_loss_gbp=losses), summary


def hv_gap_diagnostics(closes: list[float], *, window: int = 30) -> dict | None:
    """Is the trailing-HV window contaminated by ONE gap day — and when does
    it roll off? (owner, 13 Aug 2026, the IBM case: HV read 85.7% purely
    because a −25% print on 14 July sat at the very edge of the 30-day
    window; a day later HV collapses toward ~30-35% and IV/HV leaps 0.40 →
    ~1.0 with nothing having changed.)

    This is the MIRROR of the wheel-backtest flaw where the same proxy
    SPIKED after META's gap and overstated premium — post-gap, trailing
    realised vol misleads in both directions for about a month.

    Returns None when the window is clean or too short. Otherwise: the raw
    HV, the HV with that single observation removed, the gap's size/date,
    and how many sessions until it leaves the window. Pure — no gating
    decision here; the caller surfaces it and the human decides."""
    import math as _m
    c = [x for x in closes if x and x > 0]
    if len(c) < window + 2:
        return None
    rets = [_m.log(c[k] / c[k - 1]) for k in range(len(c) - window, len(c))]
    if len(rets) < window:
        return None

    def _ann(vals: list[float]) -> float | None:
        if len(vals) < 5:
            return None
        mean = sum(vals) / len(vals)
        var = sum((r - mean) ** 2 for r in vals) / (len(vals) - 1)
        return _m.sqrt(var) * _m.sqrt(252.0)

    j = max(range(len(rets)), key=lambda k: abs(rets[k]))
    biggest = rets[j]
    others = sorted(abs(r) for k, r in enumerate(rets) if k != j)
    median_abs = others[len(others) // 2] if others else 0.0
    # A GAP, not just the window's largest wiggle: ≥8% in a day, and ≥4×
    # the window's typical move. Both, so a quietly trending name never
    # trips it.
    if not (abs(biggest) >= 0.08 and median_abs > 0 and abs(biggest) >= 4 * median_abs):
        return None
    hv_raw = _ann(rets)
    hv_ex = _ann([r for k, r in enumerate(rets) if k != j])
    if hv_raw is None or hv_ex is None:
        return None
    # Sessions until the gap leaves the trailing window (1 = tomorrow).
    sessions_until_rolloff = j + 1
    return {
        "contaminated": True,
        "gap_return_pct": round(biggest * 100, 1),
        "gap_sessions_ago": len(rets) - j,
        "sessions_until_rolloff": sessions_until_rolloff,
        "hv_raw": round(hv_raw, 4),
        "hv_ex_gap": round(hv_ex, 4),
        "note": (f"HV {hv_raw:.0%} is inflated by a single {biggest * 100:+.0f}% session "
                 f"{len(rets) - j} sessions ago; excluding it HV is {hv_ex:.0%}. "
                 f"It rolls out of the 30d window in {sessions_until_rolloff} session(s), "
                 f"so this vega read will move mechanically — re-check then."),
    }


def _pct_off_52w_high(closes: list[float], sessions: int = 252) -> float | None:
    """How far below its own 52-week high the underlying trades, in percent.

    Owner rule, 26 Aug 2026: "there is no point selling a put in stock which is
    high already as it will do mean reversion." Verified against the API the
    same day — the store and the API agree exactly (SLV 41.8% off, QCOM 35.5%,
    XLF 0.2%, SPY 1.8%, IWM 2.2%), so this is not an artefact of the
    raw/adjusted close seam.

    Returns None rather than a guess when there is too little history to know —
    the risk engine blocks on that, because "I cannot tell how extended this is"
    must not read as "not extended".
    """
    if not closes:
        return None
    window = [c for c in closes[-sessions:] if c and c > 0]
    # A 52-week measure needs most of a year. A name with two months of history
    # has a "high" that means nothing, and would pass a distance test trivially.
    if len(window) < 120:
        return None
    high = max(window)
    last = window[-1]
    if high <= 0:
        return None
    return (high - last) / high * 100.0


def _hv30_from_closes(closes: list[float], window: int = 30) -> float | None:
    """Annualised 30d realised vol from OUR OWN cached closes — the honest
    denominator for the IV/HV bridge when the broker serves no HV."""
    import math as _m
    c = [x for x in closes if x and x > 0]
    if len(c) < window + 1:
        return None
    rets = [_m.log(c[i] / c[i - 1]) for i in range(len(c) - window, len(c))]
    if len(rets) < 5:
        return None
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    return round(_m.sqrt(var) * _m.sqrt(252.0), 5)


def solve_iv_and_crosscheck(*, premium: float | None, spot: float | None,
                            strike: float | None, dte: int,
                            broker_iv: float | None, pricer,
                            kind: str = "put",
                            tolerance: float = 0.15) -> dict:
    """Derive implied vol from the option's OWN mid price, and cross-check it
    against the broker's IV when both exist.

    Owner, 15 Aug 2026: *"options are mostly mathematical calcs so better to
    calculate."* Correct — and it is also the fix for the biggest single
    blocker on this board. IBKR's IV field (7283) went dark for 47-82 of 82
    symbols on 14 Aug while bid/ask were fine (`no_premium=0`), and every one
    of those rows blocked on "IV-Rank unavailable". IV is not a fact that must
    be fetched: given mid, spot, strike, time and rate it is a solve. Only
    the PRICE is irreducibly a market fact.

    Returns {iv, source, agreement} where source is:
      broker_only   — no premium to solve from; broker's figure, unverified
      solved_only   — broker dark; ours, from the mid (this is the unlock)
      cross_checked — both present and within tolerance; highest confidence
      DISAGREEMENT  — both present and materially apart: a detectable data
                      fault. We keep the SOLVED value (it is derived from the
                      tradeable price) and say so rather than silently
                      preferring one.
    Pure; unit-tested."""
    solved = None
    if premium and premium > 0 and spot and strike and dte > 0:
        try:
            solved = pricer.implied_vol(premium, spot, strike, max(dte, 1) / 365.0, kind)
        except Exception:  # noqa: BLE001 — a failed solve is "unknown", never a guess
            solved = None

    if solved is None and broker_iv is None:
        return {"iv": None, "source": "unavailable", "agreement": None,
                "detail": "no premium to solve from and no broker IV — vega edge unknowable"}
    if solved is None:
        return {"iv": broker_iv, "source": "broker_only", "agreement": None,
                "detail": f"broker IV {broker_iv:.1%} (no mid to verify it against)"}
    if broker_iv is None:
        return {"iv": solved, "source": "solved_only", "agreement": None,
                "detail": (f"IV {solved:.1%} SOLVED from the mid {premium:.2f} "
                           f"(broker IV field dark — solving keeps the row usable)")}

    rel = abs(solved - broker_iv) / broker_iv if broker_iv else 0.0
    agree = rel <= tolerance
    return {
        "iv": solved if not agree else broker_iv,
        "source": "cross_checked" if agree else "DISAGREEMENT",
        "agreement": round(1 - rel, 3),
        "detail": (f"solved {solved:.1%} vs broker {broker_iv:.1%} — "
                   + ("agree within "
                      f"{tolerance:.0%} ({rel:.1%} apart)" if agree
                      else f"DISAGREE by {rel:.0%}; using the SOLVED value because it "
                           f"derives from the tradeable price, and flagging the gap")),
    }


def _events_for(sym: str, dte: int, expiry: str | None) -> dict:
    """Known events between today and this contract's expiry, NAMED.

    OWNER BASICS 3 (9 Nov 2026): the earnings gate above was the only event
    this screen knew about; the US election sat inside every expiry on the
    board that week and no row said so. `events.py` is the one place the
    question is answered (earnings store + catalysts + the MARKET calendar),
    so this screen, the puts board, the live lane and the MCP tool name the
    same events. A failure to check is returned AS a failure — never as an
    empty list that reads as clear."""
    from ..events import window_for_contract, window_for_dte
    try:
        from .push_to_api import load_credentials
        base, _tok = load_credentials()
        w = (window_for_contract(sym, expiry, api_base=base) if expiry
             else window_for_dte(sym, dte, api_base=base))
        return w.to_dict()
    except Exception as exc:  # noqa: BLE001 — the gap is carried, not raised
        return {"events": [], "count": 0, "high": 0, "verified": False,
                "gaps": [f"events check failed: {str(exc)[:120]}"],
                "names": f"could not check events: {str(exc)[:120]}"}


def row_provenance(*, bars_prov: dict | None, spot_basis: str | None,
                   chain_source: str | None, premium_source: str | None,
                   oi_source: str | None = None,
                   premium_as_of_utc: str | None, premium: float | None,
                   iv_solved: dict | None, open_interest: int | None,
                   div_yield: float | None, div_yield_source: str | None, is_etf: bool,
                   earnings_in_window: bool | None,
                   events: dict | None = None,
                   now: "datetime | None" = None) -> dict:
    """Every input behind ONE wheel row, in ONE shape.

    Owner, 15 Aug 2026: *"we shouldn't hit issues where we don't know if data
    is coming from cache, yahoo or ibkr."* Each of these facts was already
    known somewhere in `_screen_symbol` — in five differently-named locals,
    none of which reached the payload. This assembles them so the desk can
    answer the question per row instead of per codebase-read.

    Pure; unit-tested. Every branch here is reachable from a real run."""
    from ..provenance import ProvenanceBlock, describe

    b = ProvenanceBlock()
    bp = bars_prov or {}

    # 1) Daily bars — the regime, HV, and (usually) the spot all stand on these.
    bar_src = bp.get("source")
    bar_trust = None   # None → graded from the source token
    if bar_src:
        detail = f"{bp.get('rows') or 0} daily bars"
        if bp.get("mixed"):
            # A mixed tail must NOT inherit the last bar's grade. XOM's
            # us_equity partition on 15 Aug 2026: 10 of the last 20 closes
            # from yfinance, 10 from ibkr_web — and HV30, the Ichimoku
            # regime and the 52w range are all computed across that whole
            # window, not off the final bar. Calling that "golden" because
            # bar 20 was golden is the silent default we keep being bitten by.
            from ..provenance import grade as _g
            counts = bp.get("tail_counts") or {}
            n = bp.get("tail_n") or 0
            weak = {s: c for s, c in counts.items() if _g(s) not in ("golden", "derived")}
            detail += (" — MIXED providers across the last "
                       + f"{n} bars ("
                       + ", ".join(f"{s}×{c}" for s, c in sorted(counts.items()))
                       + ")")
            if weak:
                _w = sum(weak.values())
                detail += (f"; {_w} of those {n} are NOT from the "
                           f"golden source, and the regime/HV/52w-range windows "
                           f"all read across them")
                # MATERIALITY, NOT THE RAW FLAG — the same rule this function
                # already applies to missing bars a few lines below.
                #
                # "Any weak bar at all" downgraded 73 of 82 rows on the live
                # board, and 77 of 82 ended up worst=fallback, almost always on
                # ONE yfinance close in twenty. A badge that fires on 94% of the
                # board discriminates nothing — the exact failure the comment in
                # ProvenanceCell records for 17 Aug, when all 82 rows read
                # "MISSING" and the column cost a table width to say so.
                #
                # And the contamination was not distorting anything. Checked
                # against the series: GDX 27 Aug closed 103.69 from yfinance,
                # sitting smoothly between 102.76 and 99.65; PLTR's yfinance
                # bars are its two quietest days while the +8.4% jump beside
                # them is an ibkr_web bar. One agreeing close does not move
                # HV30 or the Ichimoku regime.
                #
                # The XOM case that motivated the strict rule — 10 of 20 from
                # yfinance — still grades fallback, which is the point: the
                # threshold keeps the signal and drops the noise. The count
                # stays in the detail either way, so nothing is hidden; only
                # the row's TRUST GRADE stops moving on an immaterial mix.
                if _w > 2 and _w > 0.10 * n:
                    bar_trust = "fallback"
                else:
                    detail += " — immaterial to the windows, grade unchanged"
        # Materiality, not the raw flag: BarStore grades coverage against a
        # CALENDAR estimate, so one market holiday makes `coverage_complete`
        # False on a perfectly healthy 275-bar history. Saying "INCOMPLETE"
        # there would put a scare label on every row and teach the owner to
        # ignore the one that matters. Only a real hole gets called a hole.
        _missing = bp.get("missing_bars")
        _expected = bp.get("rows_expected") or 0
        if _missing and _expected and (_missing > 3 and _missing > 0.02 * _expected):
            detail += (f"; GAPPY — {_missing} of {_expected} expected bars missing")
        elif _missing:
            detail += f" ({_missing} short of a {_expected}-session estimate — immaterial)"
        b.entries.append(describe(
            input="bars", label="Daily bars", source=bar_src,
            detail=detail, as_of=bp.get("as_of"), now=now, trust=bar_trust))
    else:
        b.entries.append(describe(
            input="bars", label="Daily bars", source=None,
            detail=("no daily bars from any provider"
                    + (f" — {bp['error']}" if bp.get("error") else "")), now=now))

    # 2) Spot — WHICH number the row calls "spot". A settled daily close and a
    # chain feed's live spot are different quantities; conflating them is how a
    # strike looks further OTM than it is.
    if spot_basis == "daily_close":
        b.entries.append(describe(
            input="spot", label="Spot", source=bar_src,
            detail="last settled daily close from the bar store",
            as_of=bp.get("as_of"), now=now))
    elif spot_basis == "chain_spot":
        b.entries.append(describe(
            input="spot", label="Spot", source=chain_source,
            detail=("the chain feed's own spot — no daily bars were available, "
                    "so this is a live/last-trade price, NOT a settled close"),
            now=now))
    else:
        b.entries.append(describe(
            input="spot", label="Spot", source=None,
            detail="no spot established — every strike-relative figure is unknowable",
            now=now))

    # 3) Premium — the one irreducibly-market fact on the row.
    if premium is None:
        b.entries.append(describe(
            input="premium", label="Premium (mid)", source=None,
            detail="no premium quote from any provider", now=now))
    elif premium_source == "carried_last_live":
        b.entries.append(describe(
            input="premium", label="Premium (mid)", source="carried_last_live",
            detail=("carried wholesale from the last priced screen — indicative, "
                    "hard-blocked from eligibility"),
            as_of=premium_as_of_utc, now=now))
    else:
        _how = {"live_mid": "live bid/ask mid",
                "prev_close_indicative": "PRIOR SESSION's close (no live quote) — indicative"}
        b.entries.append(describe(
            input="premium", label="Premium (mid)", source=chain_source,
            detail=_how.get(premium_source or "", premium_source or "unlabelled"),
            as_of=premium_as_of_utc, now=now))

    # 4) IV — already provenance-aware since 15 Aug; folded into the same shape.
    ivp = iv_solved or {}
    _iv_src = ivp.get("source")
    b.entries.append(describe(
        input="iv", label="Implied vol",
        source=None if _iv_src in (None, "unavailable") else _iv_src,
        detail=ivp.get("detail") or "no IV established", now=now))

    # 5) Open interest — liquidity gate input; only ever from the chain.
    # OI is published ONCE A DAY, so a value from our own capture is the same
    # number, not a stale one — but it must still SAY where it came from.
    _oi_detail = "not served — the liquidity gate cannot be evaluated"
    if open_interest is not None:
        _oi_detail = (f"{open_interest:,} contracts from the chain feed"
                      if oi_source in (None, "g3", "ibkr", "yfinance") else
                      f"{open_interest:,} contracts from TradePro's own capture — "
                      f"OI is published once daily, so this is the current figure, "
                      f"not a stale one")
    b.entries.append(describe(
        input="open_interest", label="Open interest",
        source=((oi_source or chain_source) if open_interest is not None else None),
        detail=_oi_detail, now=now))

    # 6) Dividend yield — feeds the forward and the pricer's q.
    # The SOURCE matters here: IBKR's field is dark across this universe, so a
    # figure that IS present has usually come from our own fundamentals. Saying
    # "from the broker snapshot" regardless would be a lie of exactly the kind
    # this block exists to prevent.
    _dy_detail = {
        "ibkr_web": (f"{div_yield:.2%} from the broker snapshot"
                     if div_yield is not None else ""),
        "finnhub": (f"{div_yield:.2%} from Finnhub metrics — IBKR's snapshot "
                    f"dividend field is dark for this universe"
                    if div_yield is not None else ""),
        "fundamentals": (f"{div_yield:.2%} from TradePro fundamentals — IBKR's "
                         f"snapshot field 7286 is dark for this universe"
                         if div_yield is not None else ""),
    }.get(div_yield_source or "", "")
    b.entries.append(describe(
        input="div_yield", label="Dividend yield",
        source=(div_yield_source if div_yield is not None else None),
        detail=(_dy_detail or "not served — the forward is rates-only and slightly "
                              "overstated for a payer"),
        now=now))

    # 7) Earnings — a vendor calendar for single names, structural for ETFs.
    if is_etf:
        b.entries.append(describe(
            input="earnings", label="Earnings", source="structural",
            detail="ETF — no earnings event exists for this security type", now=now))
    elif earnings_in_window is None:
        b.entries.append(describe(
            input="earnings", label="Earnings", source=None,
            detail="could not verify a confirmed earnings date — the gate blocks",
            now=now))
    else:
        b.entries.append(describe(
            input="earnings", label="Earnings", source="earnings_calendar",
            detail=("a confirmed print falls inside the expiry window"
                    if earnings_in_window else
                    "no confirmed print inside the expiry window"),
            now=now))

    # 8) Known events through expiry — FOMC, CPI, elections, the name's own
    #    dated catalysts. NAMED, per OWNER BASICS 3; "could not check" is a
    #    distinct state from "none", and it grades as missing.
    if events is not None:
        b.entries.append(describe(
            input="events", label="Events through expiry",
            source=("events_calendar" if events.get("verified") else None),
            detail=str(events.get("names") or ""), now=now))

    return b.to_dict()


_DIV_YIELD_CACHE: dict[str, tuple[float | None, str]] = {}


def resolve_div_yield(symbol: str, broker_div_yield: float | None) -> tuple[float | None, str]:
    """Dividend yield with a real fallback — returns (yield_fraction, source).

    IBKR's snapshot field 7286 is DARK for this whole universe. Verified live
    16 Aug 2026: the quote endpoint returns HTTP 200 with `7283: "N/A"` and
    omits 7286 entirely. That is an IBKR market-data availability problem, not
    a bug we can fix on our side — and it left dividend yield unavailable on
    82 of 82 rows, so every forward price fell back to `r_only` (overstated for
    a payer, which is most of this universe) and the pricer priced with q=0.

    But a dividend yield is a FUNDAMENTAL, not a broker quote. We already
    compute one in `fundamentals.py`, guarded by `_MAX_PLAUSIBLE_YIELD_PCT`
    precisely because Yahoo sometimes serves dividend-per-share as a yield.
    Using it is strictly better than silently pricing a dividend payer at q=0
    — and the source is REPORTED, so a broker figure and a vendor figure are
    never mistaken for one another.

    Cached per process: this is a slow-moving fundamental and the screen walks
    the same universe every run.
    """
    if broker_div_yield is not None:
        return broker_div_yield, "ibkr_web"
    key = symbol.upper()
    if key in _DIV_YIELD_CACHE:
        return _DIV_YIELD_CACHE[key]
    out: tuple[float | None, str] = (None, "unavailable")
    # Finnhub BEFORE the Yahoo-based fundamentals: the old chain was
    # ibkr (dark, IBKR-side) → Yahoo (rate-limited whenever the rest of the
    # screen has already fallen back to it), which is how the yield gate ran
    # 100% dark and eligible=0. Finnhub is a separate quota the catalyst
    # lanes already use; the source is reported per-row either way.
    try:
        from ..catalysts_finnhub import fetch_dividend_yield_pct
        pct = fetch_dividend_yield_pct(symbol)
        if pct is not None and 0.0 <= float(pct) <= 25.0:
            out = (float(pct) / 100.0, "finnhub")
    except Exception as exc:  # noqa: BLE001 — a missing fundamental is not fatal
        log.debug("%s: finnhub dividend-yield failed: %s", symbol, exc)
    if out[0] is None:
        try:
            from ..fundamentals import fetch_fundamentals
            f = fetch_fundamentals(symbol)
            pct = getattr(f, "dividend_yield_pct", None)
            if pct is None:
                pct = getattr(f, "distribution_yield_pct", None)
            if pct is not None and 0.0 <= float(pct) <= 25.0:
                out = (float(pct) / 100.0, "fundamentals")
        except Exception as exc:  # noqa: BLE001 — a missing fundamental is not fatal
            log.debug("%s: dividend-yield fallback failed: %s", symbol, exc)
    _DIV_YIELD_CACHE[key] = out
    return out




def resolve_open_interest(symbol: str, *, expiry: str | None, strike: float | None,
                          right: str, chain_oi: int | None) -> tuple[int | None, str]:
    """Open interest, from the chain or not at all.

    THE YAHOO FALLBACK IS GONE (21 Oct 2026). This used to fall back to
    `option_quote_daily` — our own nightly Yahoo capture — whenever the chain
    served no OI, on the reasoning that OCC publishes OI once a day so
    yesterday's close IS today's value. That reasoning is sound for ONE day and
    was quietly false for sixteen: the capture lane had refused every run since
    5 Oct (its installed schedule sat outside Yahoo's post-close window), and
    the screen went on serving fortnight-old OI as current on 9 of 82 rows.
    Nothing said so, because a fallback that works is indistinguishable from a
    fallback that is stale.

    It is also no longer needed. The fallback existed because the chain served
    OI only patchily — the docstring's own example was KO returning 0 of 7 puts
    on 16 Aug 2026. With OPRA enabled, measured 21 Oct with the market SHUT,
    so these are floor numbers rather than best case:

        MSFT  37/40 legs    KO  34/40 legs    NVDA  10/40 legs

    KO is the exact case the fallback was built for.

    So OI now comes from the chain or is reported UNAVAILABLE, and unavailable
    fails the liquidity gate closed, which is the honest answer. A row that
    blocks saying "we cannot tell whether this is liquid" is worth more than a
    row that passes on a number from a fortnight ago.
    """
    if chain_oi is not None:
        return chain_oi, "g3"
    return None, "unavailable"


def _short_tier_cfg(cfg: "OptionsRiskConfig") -> "OptionsRiskConfig":
    """TIER_SHORT gate overrides (SPEC §1.2) — stricter to pay for gamma.
    Env-tunable like every other knob; defaults are the spec's, calibrated so
    the MRVL Aug21'26 200P @ $2.90 (0.28Δ, 58.6%/yr, 9 DTE) is admissible."""
    from dataclasses import replace as _rep
    def _f(k: str, d: float) -> float:
        try: return float(os.environ.get(k, d))
        except (TypeError, ValueError): return d
    # dte_max defaults to (standard dte_min - 1) so the two tiers ABUT with no
    # gap. The spec wrote 7-21 against a 25-50 band, leaving 22-24 DTE
    # unreachable: the ORCL Sep04 case (22 DTE, clears the 7-Sep print by 3
    # days) fell in that hole — while a 9-DTE MRVL trade, which carries MORE
    # gamma, was admissible. The dead zone was an artefact of two independently
    # chosen numbers, not a risk judgement. Revert with
    # TRADEPRO_WHEEL_SHORT_DTE_MAX=21.
    return _rep(
        cfg,
        dte_min=int(_f("TRADEPRO_WHEEL_SHORT_DTE_MIN", 7)),
        dte_max=int(_f("TRADEPRO_WHEEL_SHORT_DTE_MAX", max(cfg.dte_min - 1, 7))),
        delta_max=_f("TRADEPRO_WHEEL_SHORT_DELTA_MAX", 0.30),
        min_ann_yield_pct=_f("TRADEPRO_WHEEL_SHORT_MIN_ANN_YIELD_PCT", 25.0),
        min_premium_usd=_f("TRADEPRO_WHEEL_SHORT_MIN_PREMIUM_USD", 0.50),
        oi_min=int(_f("TRADEPRO_WHEEL_SHORT_OI_MIN", 500)),
        spread_max_pct_of_mid=_f("TRADEPRO_WHEEL_SHORT_SPREAD_MAX_PCT", 0.12),
    )


def _evaluate_short_tier(sym: str, cfg, ivr, regime, falling_knife, ref_close,
                         earnings_date, nav_gbp, iv_vol_pctile, portfolio=None,
                         closes: list[float] | None = None) -> dict:
    """TIER_SHORT candidate (SPEC §1) — earnings-avoidance only, never
    yield-chasing. Called ONLY when the standard band conflicts with a
    CONFIRMED earnings date. Picks the latest weekly expiry inside
    [7, 21] DTE that clears the print by ≥ 3 XNYS sessions, then evaluates
    with the stricter short-tier gates. Every outcome returns a dict with an
    explicit `status` — the why-not column must distinguish data conditions
    from market ones (SPEC §1.3)."""
    import datetime as _d
    from ..gates.earnings_proximity import sessions_between
    from ..quant_engine.options.black_scholes import BlackScholesPricer
    from ..quant_engine.options.chains import select_by_abs_delta, delta_of
    from ..quant_engine.options.chains_g3 import fetch_chain_g3

    clear_sessions = int(float(os.environ.get("TRADEPRO_WHEEL_SHORT_EARNINGS_CLEAR_SESSIONS", 3)))
    scfg = _short_tier_cfg(cfg)
    today = _d.date.today()

    # Probe the month around the short window for its listed weeklies.
    probe = fetch_chain_g3(sym, target_dte=(scfg.dte_min + scfg.dte_max) // 2, right="P")
    if probe is None or not probe.available_expiries:
        return {"status": "no_chain_for_short_window",
                "detail": "G3 served no chain/expiries for the 7-21 DTE month"}
    ok_expiries = []
    for e in probe.available_expiries:
        ed = _d.date.fromisoformat(e)
        dte = (ed - today).days
        if not (scfg.dte_min <= dte <= scfg.dte_max):
            continue
        gap = sessions_between(ed, earnings_date)
        if gap is not None and gap >= clear_sessions:
            ok_expiries.append((dte, e, gap))
    if not ok_expiries:
        return {"status": "no_clearing_expiry",
                "detail": (f"no listed expiry in {scfg.dte_min}-{scfg.dte_max} DTE clears "
                           f"earnings {earnings_date} by ≥{clear_sessions} trading days")}
    dte_pick, expiry_pick, gap = max(ok_expiries)

    chain = (probe if probe.expiry == expiry_pick
             else fetch_chain_g3(sym, expiry=expiry_pick, right="P"))
    if chain is None or not chain.puts or chain.spot <= 0:
        return {"status": "no_chain_for_short_window",
                "detail": f"chain fetch failed for expiry {expiry_pick}"}
    _r = float(os.environ.get("TRADEPRO_RISK_FREE_RATE", "0.04"))
    pricer = BlackScholesPricer(risk_free_rate=_r,
                                dividend_yield=(ivr.div_yield or 0.0) if ivr.available else 0.0)
    t = max(dte_pick, 1) / 365.0
    q = select_by_abs_delta(chain.puts, 0.27, chain.spot, t, pricer)
    if q is None:
        return {"status": "no_suitable_strike", "detail": "no put near the delta band"}
    strike = q.strike
    delta = abs(delta_of(q, chain.spot, t, pricer))
    premium = q.mid if q.mid > 0 else None
    if premium is None:
        return {"status": "no_live_premium", "detail": "short-tier legs quoteless right now"}
    spread = q.spread if (q.bid > 0 and q.ask > 0) else None
    notional_gbp = round(strike * 100 / _FX_GBPUSD, 0)
    ann_yield = round((premium / strike) * (365.0 / dte_pick) * 100, 1) if strike > 0 else None
    # THE HEADLINE YIELD ASSUMES A MID FILL — say so, and price the other side.
    # `premium` is q.mid, but a seller hitting the book is filled at the BID.
    # Measured 16 Sep on 7,809 of our own captured contract-pairs
    # (THETA_EARLY_CLOSE_GATES_V1.md): the median put spread is 8.9% of mid and
    # the mean 28.2%, and crossing it is the single largest cost in this trade —
    # larger than any parameter on the lane. Advertising only the mid number is
    # how a screen promises a yield the owner cannot actually be filled at.
    ann_yield_at_bid = (round((q.bid / strike) * (365.0 / dte_pick) * 100, 1)
                        if (strike > 0 and q.bid and q.bid > 0) else None)
    if not sane_csp_pick(delta, strike, ref_close or chain.spot):
        return {"status": "no_suitable_strike", "detail": "insane pick rejected (sparse chain)"}

    ctx = MarketContext(
        regime=Regime(regime) if regime else None,
        falling_knife=falling_knife,
        pct_off_52w_high=_pct_off_52w_high(closes or []),
        iv_rank=ivr.iv_rank if ivr.available else None,
        iv_hv_ratio=ivr.iv_hv_ratio if ivr.available else None,
        iv_rank_window_days=ivr.days if ivr.available else None,
        open_interest=q.open_interest, bid_ask_spread_usd=spread,
        premium_mid_usd=premium,
        # The tier's whole point: expiry CLEARS the print (by ≥3 sessions).
        earnings_in_expiry_window=False,
        data_fresh=True, quotes_delayed=False,
    )
    # Same degradation as the main screen — see the long note at the other
    # call site. BOTH sites or neither: a structure decision that applies on
    # one of two paths is how this desk has repeatedly shipped a fix that
    # reads as correct in the file and does nothing on the path that runs.
    _resolved = degrade_for_context(
        Structure.CASH_SECURED_PUT,
        regime=ctx.regime,
        permitted=PERMITTED_BY_REGIME.get(ctx.regime) if ctx.regime else None,
        earnings_in_expiry_window=ctx.earnings_in_expiry_window,
    )
    cand = TradeCandidate(symbol=sym,
                          structure=_resolved.structure or Structure.CASH_SECURED_PUT,
                          abs_delta=delta, dte=dte_pick, strike=strike,
                          notional_gbp=notional_gbp)
    decision = evaluate(cand, ctx, portfolio or PortfolioState(), scfg)
    if _resolved.notes:
        from dataclasses import replace as _dc_res2
        decision = _dc_res2(decision,
                            warnings=list(decision.warnings) + list(_resolved.notes))
    # The vol-regime floor applies to short-tier bridge passes too.
    if (os.environ.get("TRADEPRO_WHEEL_VOL_REGIME_GATE", "0").strip().lower() in ("1", "true", "yes", "on")
            and ivr.available and ivr.iv_rank is None and ivr.iv_hv_ratio is not None
            and iv_vol_pctile is not None
            and iv_vol_pctile < float(os.environ.get("TRADEPRO_WHEEL_MIN_VOL_REGIME_PCTILE", "15"))):
        from dataclasses import replace as _rep
        decision = _rep(decision, allowed=False,
                        blocks=list(decision.blocks) + [
                            f"IV at the {iv_vol_pctile:.0f}th pctile of this name's 1y vol range "
                            f"— thin absolute premium (short tier inherits the floor)."])
    return {
        "status": "eligible" if decision.allowed else "blocked",
        "badge": "SHORT-DATED",
        "reason": (f"{dte_pick} DTE — clears {sym} earnings {earnings_date.isoformat()} "
                   f"by {gap} trading days"),
        "expiry": expiry_pick, "dte": dte_pick,
        "suggested_strike": strike, "suggested_delta": round(delta, 3),
        "suggested_premium": premium, "open_interest": q.open_interest,
        "spread_usd": spread, "annualized_yield_pct": ann_yield,
        "annualized_yield_at_bid_pct": ann_yield_at_bid,
        "yield_assumes_mid_fill": True,
        "notional_gbp": notional_gbp,
        "eligible": decision.allowed,
        # blocks = market verdicts. data_blocks = "we could not verify this".
        # Rendered identically, 44 of 82 rows on 28 Aug looked like the market
        # rejecting them when the chain was simply dark. See
        # tests/test_dark_data_is_not_a_market_verdict.py.
        "blocks": decision.blocks, "data_blocks": decision.data_blocks,
        "merit_ok": decision.merit_ok,
        "warnings": decision.warnings,
    }


def vol_regime_percentile(closes: list[float], iv: float, *, hv_window: int = 30) -> float | None:
    """Percentile of the CURRENT IV within the symbol's own trailing-year
    distribution of rolling 30d REALISED vol.

    ⚠ WRONG REFERENCE CLASS for a vol-percentile gate: implied vol ranked
    against realised-vol history is not an IV percentile, and this did not
    reproduce IBKR's KRE reading (2.4 vs this 53.9). Retained as labelled
    CONTEXT only — see R4 for the correct source. Originally built as the
    ABSOLUTE-premium sanity companion the IV/HV bridge lacks (the KRE contradiction, 12 Aug 2026:
    bridge 1.35 — strongest vega read yet — while IV sat at the 2.4th
    percentile of its year, because realised vol collapsed FASTER than
    implied; the ratio certifies edge on the year's thinnest premium).
    Computed from cached daily closes — no new feed. None when history is
    too thin (<120 rolling points) — unknown, never fabricated. Pure."""
    import math as _m
    c = [x for x in closes if x and x > 0]
    if iv is None or iv <= 0 or len(c) < hv_window + 120:
        return None
    rets = [_m.log(c[i] / c[i - 1]) for i in range(1, len(c))]
    vols: list[float] = []
    for i in range(hv_window, len(rets) + 1):
        w = rets[i - hv_window:i]
        mean = sum(w) / hv_window
        var = sum((r - mean) ** 2 for r in w) / (hv_window - 1)
        vols.append(_m.sqrt(var) * _m.sqrt(252.0))
    vols = vols[-252:]
    if len(vols) < 120:
        return None
    below = sum(1 for v in vols if v <= iv)
    return round(below / len(vols) * 100.0, 1)


def regime_from_closes(closes: list[float]) -> tuple[str | None, bool | None]:
    """Ichimoku-cloud regime from daily closes (newest last). Constructive =
    price above the cloud (GREEN), in the cloud (YELLOW); breaking = below cloud
    (ORANGE); sharp recent breakdown = RED. Returns (regime, falling_knife);
    (None, None) when there isn't enough history to decide (→ risk BLOCKs)."""
    c = [x for x in closes if x and x > 0]
    if len(c) < 60:
        return None, None
    i = len(c) - 1
    tenkan = _mid(c, i, 9)
    kijun = _mid(c, i, 26)
    span_a = (tenkan + kijun) / 2 if (tenkan and kijun) else None
    span_b = _mid(c, i, 52)
    if span_a is None or span_b is None:
        return None, None
    cloud_top, cloud_bot = max(span_a, span_b), min(span_a, span_b)
    price = c[-1]
    # Falling knife: a sharp recent drop (≥10% over ~5 sessions) AND below cloud.
    ret_5d = (c[-1] / c[-6] - 1.0) if len(c) >= 6 else 0.0
    falling_knife = (ret_5d <= -0.10) and (price < cloud_bot)
    if falling_knife:
        return Regime.RED.value, True
    if price > cloud_top:
        return Regime.GREEN.value, False
    if price >= cloud_bot:
        return Regime.YELLOW.value, False
    return Regime.ORANGE.value, False


def _fetch_nav_gbp() -> float | None:
    """Account NAV in GBP, best-effort, for the size-fit annotation (v1
    §F0.3-4: "contract notional vs NAV vs target allocation" — INFORMATIONAL
    only; per project_wheel_signal_vs_paper_capital_split candidates are
    NEVER capital-gated here, the risk engine's own notional cap already
    handles hard sizing). Reads the unified cross-broker account-state table
    (backend/TradePro.Api IntegrationsEndpoints, /integrations/account-state)
    and sums netLiquidation across accounts. IBKR reports in its account base
    currency (USD for the paper account this screen targets); converted to
    GBP with the same _FX_GBPUSD rate the rest of this file already uses for
    strike notional, so the two numbers are comparable. None on ANY failure
    — size-fit just doesn't render rather than showing a wrong number."""
    try:
        from . import push_to_api as _pta
        import requests
        base, tok = _pta.load_credentials()
        r = requests.get(f"{base}/api/integrations/account-state",
                          headers={"Authorization": f"Bearer {tok}"}, timeout=15)
        r.raise_for_status()
        accounts = (r.json() or {}).get("accounts") or []
        total_usd = sum(a.get("netLiquidation") or 0 for a in accounts)
        return round(total_usd / _FX_GBPUSD, 0) if total_usd else None
    except Exception as e:  # noqa: BLE001
        log.warning("NAV fetch failed (size-fit will be omitted): %s", e)
        return None


def build_carry_map(stored_payload: dict | None, *, now=None, max_age_h: float | None = None) -> dict:
    """Symbol → last-priced row from the PREVIOUS screen push, for the
    carry-forward pricing tier (owner, 10 Aug 2026: a dark-MD run must not
    collapse the board to 'premium unavailable' when we priced it hours ago).

    A row qualifies when it carries a premium from a real source (live_mid /
    prev_close_indicative) or is itself a still-fresh carry — carries CHAIN
    across runs because each push overwrites the stored payload, so the
    original pricing timestamp travels in `premium_as_of_utc` and the age
    cap is enforced against THAT, never against the latest push time.
    Pure function; unit-tested."""
    from datetime import datetime as _dt, timezone as _tz
    if not stored_payload:
        return {}
    cap_h = max_age_h if max_age_h is not None else float(
        os.environ.get("TRADEPRO_WHEEL_CARRY_MAX_AGE_H", "96"))
    now = now or _dt.now(_tz.utc)
    fallback_asof = stored_payload.get("generated_at_utc")
    carry: dict = {}
    for row in stored_payload.get("candidates") or []:
        sym = row.get("symbol")
        src = row.get("premium_source")
        if not sym or row.get("suggested_premium") is None or row.get("suggested_strike") is None:
            continue
        if src not in ("live_mid", "prev_close_indicative", "carried_last_live"):
            continue
        asof = row.get("premium_as_of_utc") or fallback_asof
        if not asof:
            continue
        try:
            asof_dt = _dt.fromisoformat(str(asof).replace("Z", "+00:00"))
        except ValueError:
            continue
        age_h = (now - asof_dt.astimezone(_tz.utc)).total_seconds() / 3600.0
        if age_h < 0 or age_h > cap_h:
            continue
        carry[sym] = {**row, "premium_as_of_utc": asof_dt.isoformat(), "_carry_age_h": age_h}
    return carry


def _fill_caveat(c: dict) -> str:
    """State the yield the owner can actually be FILLED at, not just the mid one.

    The headline %/yr is computed from the mid price. A seller hitting the book
    is filled at the bid, and on 16 Sep the measured median put spread was 8.9%
    of mid (mean 28.2%) across 7,809 of our own captured contract-pairs. A
    screen that advertises only the mid number is promising a yield that
    depends entirely on a fill it never mentions — and fill quality turned out
    to be the largest single factor in the whole trade
    (THETA_EARLY_CLOSE_GATES_V1.md).

    Empty when the two numbers round to the same thing: a caveat that fires on
    every row teaches the reader to skip it.
    """
    mid = c.get("annualized_yield_pct")
    bid = c.get("annualized_yield_at_bid_pct")
    if mid is None or bid is None:
        return ""
    if abs(mid - bid) < 0.5:
        return ""
    return (f" · {mid:.1f}%/yr assumes a MID fill; at the bid it is "
            f"{bid:.1f}%/yr — use a limit order, never a market order")


def _screen_symbol(ib, ib_insync, sym: str, cfg: OptionsRiskConfig, market_open: bool, nav_gbp: float | None = None,
                   carry_row: dict | None = None, portfolio: "PortfolioState | None" = None,
                   book: dict | None = None) -> dict:
    """Build one candidate row: IV-Rank + regime + (live) chain → risk engine.

    `ib` may be None (Gateway unreachable) — IV-Rank then fails closed
    (available=False, visible reason) rather than attempting its own
    connection per symbol; regime and chain don't need it at all any more
    (bar-cache and G3 respectively), so the screen still produces real,
    honest candidates in that mode — just always BLOCKed on the IV-rank
    gate, which is the correct behaviour when that gate's input is
    genuinely unavailable, not a crash.
    """
    # IV metrics — OAuth Web API FIRST (owner decision 2026-08-09: no local
    # Gateway; code must be runnable off-Mac). fetch_iv_rank_web snapshots
    # current IV + HV30, grows the options_iv_daily dataset, and serves
    # IV-Rank from OUR history once the window matures (IV/HV bridge until
    # then). The Gateway path survives only as a fallback when a connected
    # `ib` happens to exist (it serves a true 52w rank immediately).
    from ..quant_engine.options.iv_rank import fetch_iv_rank_web
    ivr = fetch_iv_rank_web(sym)
    if not ivr.available and ib is not None:
        ivr = fetch_iv_rank(sym, ib=ib)

    # Daily closes for the regime (Ichimoku on the bar cache — yfinance-
    # backed, the same source get_market_state/the digest already use.
    # No Gateway needed: this used to require an ib_insync TRADES bars
    # request, which is exactly the session-contention dependency G3 was
    # built to remove from the chain fetch — removing it here too so
    # regime works even when no Gateway is reachable at all.
    regime = falling_knife = ref_close = None
    closes: list[float] = []
    bars_prov: dict = {"source": None, "as_of": None, "error": "not attempted"}
    spot_basis = None   # 'daily_close' | 'chain_spot' — WHICH number `ref_close` is
    try:
        from datetime import timedelta
        from ..ibkr_bars import fetch_daily_bars_with_provenance
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=400)
        # GOLDEN SOURCE (15 Aug 2026): ibkr_web -> ibkr -> ig -> yfinance, with
        # the legacy yahoo cache as a VISIBLE fallback inside fetch_daily_bars.
        # This screen used to read the yahoo cache directly, which is refreshed
        # only opportunistically — so the regime gate was computing Ichimoku on
        # closes up to FOUR DAYS old (XOM: last bar 11 Aug while the harvested
        # IBKR store held 14 Aug) while fresh bars sat unread. Standing rule:
        # "IBKR = golden source, Yahoo = fallback only, never a silent default."
        # Single canonical tree (22 Aug 2026): us_etf only — the us_equity
        # retry kept the duplicate store alive.
        prices, bars_prov = fetch_daily_bars_with_provenance(
            sym, start, end, asset_class="us_etf", fetched_by="options-screen")
        if prices is None or prices.empty:
            raise ValueError(f"no daily bars for {sym} from any source")
        close_col = "adj_close" if "adj_close" in prices.columns else "close"
        closes = prices[close_col].dropna().tolist()
        regime, falling_knife = regime_from_closes(closes)
        if closes and closes[-1] > 0:
            ref_close = closes[-1]
            spot_basis = "daily_close"
    except Exception as e:  # noqa: BLE001 — None → risk BLOCKs (no false positive)
        log.warning("%s regime fetch failed: %s", sym, e)
        bars_prov = dict(bars_prov or {}, error=str(e)[:200])

    # HV fallback from our own cached closes: IBKR's snapshot HV (field 7284)
    # is dark for ETFs, which killed the IV/HV bridge for exactly the names
    # with no earnings risk. 30d realised vol from the SAME daily closes the
    # regime just used is honest, real math on GOOD data — labeled as the
    # computed variant so nobody mistakes it for the broker-served figure.
    if (ivr.available and ivr.iv and ivr.iv_hv_ratio is None and len(closes) >= 31):
        import math as _math
        rets = [_math.log(closes[i] / closes[i - 1])
                for i in range(len(closes) - 30, len(closes)) if closes[i - 1] > 0]
        if len(rets) >= 20:
            mean = sum(rets) / len(rets)
            var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
            hv = _math.sqrt(var) * _math.sqrt(252.0)
            if hv > 0:
                from dataclasses import replace as _dc_replace
                ivr = _dc_replace(ivr, hv30=round(hv, 5),
                                  iv_hv_ratio=round(ivr.iv / hv, 3),
                                  reason=ivr.reason + " (HV computed from cached closes)")

    # Options chain — G3 FIRST (TradePro's own API-hosted chain feed, real
    # broker delta/greeks/OI, OAuth REST session — no local Gateway needed),
    # then ib_insync/TWS IBKR (real model greeks too, but needs a reachable
    # local Gateway — the session-contention path G3 exists to avoid), then
    # yfinance as last resort (delayed/patchy; its IV is often missing → BS
    # delta ≈ 0 → nothing clears the band). Select the put nearest 0.27 delta
    # (BRD strike rule).
    oi = strike = delta = premium = notional_gbp = None
    premium_source = None   # 'live_mid' | 'prev_close_indicative'
    spread = bid = ask = None
    dte = 35
    chain_ok = False
    chain_source = None
    # THE PUTS THE PICK CAME FROM. A spread needs a SECOND strike priced off
    # the same chain, and until now nothing survived the selection except the
    # single short leg — each of the three sources selected from its own local
    # variable (gc / ic / chain) and let it fall out of scope. Captured at all
    # three success sites, because a spread that can only be priced when the
    # chain happened to come from one source is the half-applied fix this desk
    # keeps shipping.
    sel_puts = None
    sel_spot = None
    chain_expiry = None   # selected expiry — needed to match captured OI exactly
    chain_iv = None         # the selected quote's own IV — feeds the model cross-check
    spot_divergence = None  # |yf spot / IBKR close − 1| when both known
    from ..quant_engine.options.black_scholes import BlackScholesPricer
    from ..quant_engine.options.chains import (
        fetch_chain, select_by_abs_delta, select_long_leg, delta_of)
    from ..quant_engine.options.chains_g3 import fetch_chain_g3
    from ..quant_engine.options.chains_ibkr import fetch_chain_ibkr
    # Forward-aware BSM: r from env (bank/risk-free proxy), q = the name's own
    # dividend yield when the snapshot served one (field 7286; None → 0, never
    # guessed). On this dividend-heavy universe pricing off spot instead of
    # the forward skews the fallback put deltas — the Google OTM→ITM lesson.
    _r = float(os.environ.get("TRADEPRO_RISK_FREE_RATE", "0.04"))
    # IBKR's 7286 is dark across this whole universe (verified 16 Aug: HTTP 200,
    # `7283: "N/A"`, 7286 absent), so fall back to our own fundamentals rather
    # than price every dividend payer at q=0. Source is carried onto the row.
    _div_y, _div_src = resolve_div_yield(
        sym, ivr.div_yield if ivr.available else None)
    pricer = BlackScholesPricer(risk_free_rate=_r, dividend_yield=_div_y or 0.0)

    # 0) G3 — TradePro's own chain feed (backend/TradePro.Api ChainEndpoints).
    try:
        gc = fetch_chain_g3(sym, target_dte=35, right="P",
                            dte_min=cfg.dte_min, dte_max=cfg.dte_max)
        if gc and gc.puts and gc.spot > 0:
            t = max(gc.dte, 1) / 365.0
            q = select_by_abs_delta(gc.puts, 0.27, gc.spot, t, pricer)
            if q is not None:
                dte = gc.dte
                strike = q.strike
                delta = abs(delta_of(q, gc.spot, t, pricer))
                oi = q.open_interest
                spread = q.spread if (q.bid > 0 and q.ask > 0) else None
                premium = q.mid if q.mid > 0 else None
                premium_source = 'live_mid' if premium else None
                # Between sessions options have NO live quote (no pre-market)
                # — fall back to the PRIOR-SESSION close (G3 field 7741),
                # LABELED indicative. Owner rule: run with last available data.
                if premium is None and q.prior_close and q.prior_close > 0:
                    premium = q.prior_close
                    premium_source = 'prev_close_indicative'
                bid = q.bid if q.bid > 0 else None
                ask = q.ask if q.ask > 0 else None
                chain_iv = q.iv if q.iv and q.iv > 0 else None
                notional_gbp = round(strike * 100 / _FX_GBPUSD, 0)
                chain_ok = True
                chain_source = "g3"
                sel_puts, sel_spot = gc.puts, gc.spot
                chain_expiry = getattr(gc, "expiry", None)
                if ref_close is None:
                    # No daily bars → the chain feed's own spot stands in. A
                    # DIFFERENT number from a settled daily close (live/last
                    # trade vs official close) — labeled so, never conflated.
                    ref_close = gc.spot
                    spot_basis = "chain_spot"
    except Exception as e:  # noqa: BLE001 — fall through to ib_insync/yfinance
        log.warning("%s G3 chain failed, trying ib_insync: %s", sym, e)

    # 1) IBKR via ib_insync/TWS (authoritative, needs local Gateway). Reuse the
    # screen's connection + IBKR close as spot. Skipped when G3 already worked.
    # ONLY when the screen holds a live Gateway connection — fetch_chain_ibkr
    # self-connects when ib is None, and with the Gateway retired (owner 9 Aug:
    # OAuth-only) that's a guaranteed ConnectionRefused + timeout per symbol.
    if not chain_ok and ib is not None:
        try:
            ic = fetch_chain_ibkr(sym, target_dte=35, ib=ib, pricer=pricer, spot=ref_close)
            if ic and ic.puts and ic.spot > 0:
                t = max(ic.dte, 1) / 365.0
                q = select_by_abs_delta(ic.puts, 0.27, ic.spot, t, pricer)
                if q is not None:
                    dte = ic.dte
                    strike = q.strike
                    delta = abs(delta_of(q, ic.spot, t, pricer))
                    oi = q.open_interest
                    spread = q.spread if (q.bid > 0 and q.ask > 0) else None
                    premium = q.mid if q.mid > 0 else None
                    premium_source = 'live_mid' if premium else None
                    bid = q.bid if q.bid > 0 else None
                    ask = q.ask if q.ask > 0 else None
                    chain_iv = q.iv if q.iv and q.iv > 0 else None
                    notional_gbp = round(strike * 100 / _FX_GBPUSD, 0)
                    chain_ok = True
                    chain_source = "ibkr"
                    sel_puts, sel_spot = ic.puts, ic.spot
                    chain_expiry = getattr(ic, "expiry", None)
        except Exception as e:  # noqa: BLE001 — fall through to yfinance
            log.warning("%s IBKR chain failed, trying yfinance: %s", sym, e)

    # 2) yfinance fallback (only if IBKR gave nothing usable).
    if not chain_ok:
        try:
            chain = fetch_chain(sym, target_dte=35, pricer=pricer)
            # Spot-sanity guard: reject a chain whose spot disagrees with the
            # authoritative IBKR close by >15% (e.g. yfinance "$134" for INTC).
            spot_ok = True
            if chain and chain.spot > 0 and ref_close:
                spot_divergence = abs(chain.spot / ref_close - 1.0)
                if spot_divergence > 0.15:
                    spot_ok = False
                    log.warning("%s yf spot %.2f diverges %.0f%% from IBKR close %.2f — rejecting",
                                sym, chain.spot, spot_divergence * 100, ref_close)
            if chain and chain.puts and chain.spot > 0 and spot_ok:
                dte = chain.dte
                t = max(dte, 1) / 365.0
                q = select_by_abs_delta(chain.puts, 0.27, chain.spot, t, pricer)
                if q is not None:
                    strike = q.strike
                    delta = abs(delta_of(q, chain.spot, t, pricer))
                    oi = q.open_interest
                    spread = q.spread if (q.bid > 0 and q.ask > 0) else None
                    premium = q.mid if q.mid > 0 else None
                    premium_source = 'live_mid' if premium else None
                    bid = q.bid if q.bid > 0 else None
                    ask = q.ask if q.ask > 0 else None
                    chain_iv = q.iv if q.iv and q.iv > 0 else None
                    notional_gbp = round(strike * 100 / _FX_GBPUSD, 0)
                    chain_ok = True
                    chain_source = "yfinance"
                    sel_puts, sel_spot = chain.puts, chain.spot
                    chain_expiry = getattr(chain, "expiry", None)
        except Exception as e:  # noqa: BLE001 — None → risk BLOCKs (fail-visible)
            log.warning("%s yfinance chain fetch failed: %s", sym, e)

    # Sanity assertion on the pick (applies to ALL three chain sources): an
    # ITM or out-of-band "suggestion" is worse than none — null the pick so
    # the row blocks honestly instead of rendering a synthetic long as a CSP.
    if strike is not None and not sane_csp_pick(delta, strike, ref_close):
        log.warning(
            "%s: rejecting insane CSP pick (strike %s, |delta| %s, spot %s) — "
            "sparse/stale chain; no suggestion rendered", sym, strike, delta, ref_close)
        strike = delta = premium = oi = spread = bid = ask = chain_iv = None
        notional_gbp = None

    # Open interest — the G3 chain serves it only patchily (16 Aug: KO 0 of 7
    # puts, SPY 9 of 19), which left the liquidity gate unevaluable on 59 of 82
    # rows. Those BLOCK, correctly — a missing feed fails closed — so the board
    # showed nothing because nobody could say whether the names were liquid,
    # not because they weren't. OI is published ONCE A DAY, so our own captured
    # value for the same contract is the same number, not a stale one.
    oi, oi_source = resolve_open_interest(
        sym, expiry=chain_expiry, strike=strike,
        right="P", chain_oi=oi)

    # ── Carry-forward pricing tier (owner priority, 10 Aug 2026) ─────────
    # When live mid AND the option's prior close are BOTH dark (post-close /
    # the one-MD-session contention), adopt the last PRICED pick for this
    # symbol wholesale — strike+premium+OI+spread belong to one snapshot, so
    # we never graft an old premium onto a new strike (the 54→55.5 drift).
    # Labeled with its age and hard-BLOCKed from eligibility below: the
    # board stays informative, the numbers stay non-actionable.
    premium_as_of_utc = (datetime.now(timezone.utc).isoformat()
                         if premium is not None else None)
    carry_age_h = None
    if premium is None and carry_row:
        c_strike = carry_row.get("suggested_strike")
        c_delta = carry_row.get("suggested_delta")
        if sane_csp_pick(c_delta, c_strike, ref_close or carry_row.get("ref_close")):
            strike = c_strike
            delta = c_delta
            premium = carry_row.get("suggested_premium")
            oi = carry_row.get("open_interest")
            spread = carry_row.get("spread_usd")
            bid = carry_row.get("bid")
            ask = carry_row.get("ask")
            chain_iv = None   # not re-verifiable — model cross-check stays off
            dte = carry_row.get("dte") or dte
            notional_gbp = round(strike * 100 / _FX_GBPUSD, 0) if strike else None
            premium_source = "carried_last_live"
            premium_as_of_utc = carry_row.get("premium_as_of_utc")
            carry_age_h = round(float(carry_row.get("_carry_age_h") or 0.0), 1)
            if not chain_source:
                chain_source = carry_row.get("chain_source")
            log.info("%s: live+prior-close premium dark — carried last priced pick "
                     "(%.1fh old, source %s)", sym, carry_age_h,
                     carry_row.get("premium_source"))

    # ETFs have no earnings event — structural False (a fact of the security
    # type), NOT a skipped check. Single names still go through the calendar
    # lookup and BLOCK when it can't be verified.
    earnings_in_window = False if sym in _ETF_UNDERLYINGS else _earnings_in_window(sym, dte)

    # ── IV: SOLVE it, don't just fetch it (15 Aug 2026) ────────────────
    # The vega gate used to depend entirely on IBKR's IV field, so a dark
    # field blocked the row outright — 47-82 of 82 symbols on 14 Aug, while
    # bid/ask were fine. IV is a solve from the mid; only the price is
    # irreducibly a market fact. Cross-checked against the broker when both
    # exist, so agreement raises confidence and disagreement is DETECTED.
    #
    # THIS MUST STAY ABOVE `ctx`. It used to sit ~40 lines BELOW, after
    # `evaluate()` had already run (26 Aug 2026). The solve worked, so the row
    # displayed a real "Vega edge 1.21 IV/HV" — while MarketContext had been
    # frozen earlier with iv_hv_ratio=None, sending the gate down its
    # both-are-None branch and blocking with "IV-Rank unavailable — cannot
    # confirm the vega edge". The screen was computing the number, printing
    # it, and then declaring it unknowable: 67 of 82 rows, every row on the
    # desk, for as long as the solve has existed. Two orderings of the same
    # value, and the gate read the stale one.
    iv_solved = solve_iv_and_crosscheck(
        premium=premium, spot=ref_close, strike=strike, dte=dte,
        broker_iv=(ivr.iv if ivr.available else None), pricer=pricer, kind="put")
    if iv_solved["iv"] and (not ivr.available or ivr.iv is None):
        # Rebuild the vega read on the solved IV + our own realised vol, so a
        # dark broker field no longer means "unknowable".
        from dataclasses import replace as _dc_iv
        _hv = ivr.hv30 if (ivr.available and ivr.hv30) else _hv30_from_closes(closes)
        ivr = _dc_iv(
            ivr, available=True, iv=iv_solved["iv"], hv30=_hv,
            iv_hv_ratio=(round(iv_solved["iv"] / _hv, 3) if (_hv and _hv > 0) else None),
            reason=f"IV solved from the mid ({iv_solved['source']})")

    ctx = MarketContext(
        regime=Regime(regime) if regime else None,
        falling_knife=falling_knife,
        pct_off_52w_high=_pct_off_52w_high(closes),
        iv_rank=ivr.iv_rank if ivr.available else None,
        iv_hv_ratio=ivr.iv_hv_ratio if ivr.available else None,
        iv_rank_window_days=ivr.days if ivr.available else None,
        open_interest=oi,
        # DECLARE THE PROVENANCE so the risk engine can decide whether this
        # number is allowed to reject a name. Ours is not: IBKR serves OI on the
        # live account (XOM 155P = 868) but not on the paper cpapi session we
        # screen with, so every value here comes from our own capture — measured
        # 58 against that same 868. It was the largest rejection reason on the
        # board, 53 of 82 rows.
        open_interest_source=oi_source,
        bid_ask_spread_usd=spread,
        premium_mid_usd=premium,   # scales the spread cap (relative, not $0.10 flat)
        earnings_in_expiry_window=earnings_in_window,
        # Screen on best-available data: a usable chain is enough to ASSESS
        # eligibility (execution still needs live quotes at the open).
        data_fresh=chain_ok,
        # IBKR chains are DELAYED until OPRA is enabled → the spread gate becomes
        # an advisory warning (candidates surface for paper, marked indicative)
        # instead of blocking on a stale wide spread. Flip to False once OPRA is
        # on (then real-time spreads hard-block again).
        quotes_delayed=(chain_source == "ibkr"
                        or premium_source in ("prev_close_indicative", "carried_last_live")),
    )
    # ── STRUCTURE IS NOT A CONSTANT ──────────────────────────────────────
    #
    # This line said `Structure.CASH_SECURED_PUT` since the screen was written,
    # and that single hardcoded word was the largest source of refusals on the
    # board. Measured 20 Oct 2026, 82 names screened, 2 eligible:
    #
    #     40 x "CASH_SECURED_PUT not permitted in ORANGE regime"
    #     50 x "Earnings fall within the expiry window"
    #
    # Neither is a statement that the TRADE is bad. Both are statements that an
    # UNBOUNDED short put is wrong here — and we were throwing the name away
    # instead of trading the version of it that is right. A bull put spread
    # expresses the identical view with the loss capped.
    #
    # `degrade_for_context` is the one place that decision lives (both call
    # sites in this file now ask it). It can only ever turn a refusal into a
    # floored trade, never the reverse. When it refuses outright — RED regime,
    # an unknown earnings calendar — we keep the cash-secured put so the risk
    # engine produces its own, fuller explanation rather than a bare "no".
    _resolved = degrade_for_context(
        Structure.CASH_SECURED_PUT,
        regime=ctx.regime,
        permitted=PERMITTED_BY_REGIME.get(ctx.regime) if ctx.regime else None,
        earnings_in_expiry_window=ctx.earnings_in_expiry_window,
    )
    structure = _resolved.structure or Structure.CASH_SECURED_PUT
    cand = TradeCandidate(symbol=sym, structure=structure,
                          abs_delta=delta, dte=dte, strike=strike, notional_gbp=notional_gbp)
    # capital_gates=False — the SCREEN answers "is this a good trade?", not
    # "does it fit today's balance?" (owner ruling; see risk.py). The capital
    # checks still run and still surface, as warnings carrying the numbers
    # needed to size or fund it. The autonomous paper-wheel keeps the default.
    decision = evaluate(cand, ctx, portfolio or PortfolioState(), cfg,
                        capital_gates=False)
    # Same-underlying duplicate: the book already carries this name. Not a
    # hard block (rolling/adding is a legitimate choice) but the screen must
    # SAY it — the owner's concentration question starts here.
    # WHY it is a spread travels with it. A structure that changed silently
    # would be the worst outcome here — the owner has to see that we did not
    # trade what they would have expected, and on what grounds.
    if _resolved.notes:
        from dataclasses import replace as _dc_res
        decision = _dc_res(decision,
                           warnings=list(decision.warnings) + list(_resolved.notes))

    # ── WHAT IT CAN MAKE AND WHAT IT CAN LOSE, IN DOLLARS ────────────────
    #
    # Owner, 20 Oct 2026: "options we shd eb able to determine as welll on
    # spread the max loss and gain ... so we have a deterministic possible loss
    # and profut". A premium number alone cannot answer "should I do this" —
    # $5.10 of credit was an excellent trade on one name this month and a
    # -$1,998 one on SKHY, and the row looked the same both times.
    #
    # Computed for EVERY structure, not just spreads. A cash-secured put's
    # worst case is also a number (the strike, less the credit, down to zero)
    # and showing it beside a spread's capped one is how the floor becomes
    # visible as a choice rather than jargon.
    #
    # NO NUMBER IS INVENTED. A spread needs its long leg PRICED — we pay the
    # ask for it — and when the chain cannot price one, this says why and
    # leaves the figures empty. A guessed max loss on a structure whose entire
    # purpose is a known max loss would be the worst row this screen could
    # print.
    spread_econ = None
    econ_note = None
    if premium and premium > 0 and strike and strike > 0:
        try:
            if structure == Structure.BULL_PUT_SPREAD:
                _spot_for_leg = sel_spot or ref_close
                _long = (select_long_leg(
                            sel_puts, short_strike=strike, spot=_spot_for_leg,
                            t_years=max(dte, 1) / 365.0, pricer=pricer)
                         if (sel_puts and _spot_for_leg) else None)
                if _long is None:
                    econ_note = (
                        "Traded as a spread, but no protective strike below "
                        f"${strike:,.2f} could be priced from this chain — so the "
                        "max loss is NOT shown rather than guessed at.")
                else:
                    _e = bull_put_spread(
                        short_strike=strike, long_strike=_long.strike,
                        short_credit_per_share=premium,
                        long_debit_per_share=_long.ask)
                    spread_econ = {
                        "structure": structure.value,
                        "short_strike": strike,
                        "long_strike": _long.strike,
                        "long_debit": round(_long.ask, 2),
                        "long_abs_delta": round(abs(delta_of(
                            _long, _spot_for_leg,
                            max(dte, 1) / 365.0, pricer)), 3),
                        "width_usd": round((strike - _long.strike) * 100, 2),
                        "max_gain_usd": round(_e.max_gain, 2),
                        "max_loss_usd": round(_e.max_loss, 2),
                        "breakeven": round(_e.breakeven, 2),
                        "capital_usd": round(_e.capital, 2),
                        "return_on_risk_pct": round(_e.return_on_risk * 100, 1),
                        "unbounded": _e.unbounded,
                        # NET of the long leg — see _net_theta_per_day. The
                        # row's own theta_per_day is the short leg alone and
                        # overstates this on every spread.
                        "net_theta_per_day": (_nt := _net_theta_per_day(
                            pricer, _spot_for_leg, dte,
                            short_strike=strike, short_iv=(chain_iv or ivr.iv),
                            long_strike=_long.strike, long_iv=_long.iv)),
                        "daily_income_usd": (None if _nt is None
                                             else round(_nt * 100, 2)),
                        "why": (
                            f"Sell the ${strike:,.2f} put, buy the "
                            f"${_long.strike:,.2f}. Worst case ${_e.max_loss:,.0f} "
                            f"is fixed the day it is opened and cannot grow. The "
                            f"protective strike is chosen at ~0.10 delta, so its "
                            f"distance is set by THIS name's own volatility, not "
                            f"a fixed width."),
                    }
            else:
                _e = cash_secured_put(strike=strike, credit_per_share=premium)
                spread_econ = {
                    "structure": structure.value,
                    "short_strike": strike,
                    "long_strike": None,
                    "max_gain_usd": round(_e.max_gain, 2),
                    "max_loss_usd": round(_e.max_loss, 2),
                    "breakeven": round(_e.breakeven, 2),
                    "capital_usd": round(_e.capital, 2),
                    "return_on_risk_pct": round(_e.return_on_risk * 100, 1),
                    "unbounded": _e.unbounded,
                    # Naked short: no long leg bleeding against it, so the
                    # seller keeps the whole decay.
                    "net_theta_per_day": (_nt := _net_theta_per_day(
                        pricer, ref_close, dte,
                        short_strike=strike, short_iv=(chain_iv or ivr.iv))),
                    "daily_income_usd": (None if _nt is None
                                         else round(_nt * 100, 2)),
                    "why": (
                        f"Sell the ${strike:,.2f} put naked and secure it with "
                        f"cash. Keep ${_e.max_gain:,.0f} if it expires above "
                        f"${_e.breakeven:,.2f}. There is NO floor: the loss runs "
                        f"with the stock all the way down, worst case "
                        f"${_e.max_loss:,.0f} at zero."),
                }
            # THE SCREEN CHECKS ITS OWN ARITHMETIC. A structure whose
            # economics are IMPOSSIBLE is more dangerous than one that is
            # merely unattractive — impossible numbers read as authoritative,
            # and these feed sizing and a CLOSE verdict. Refuse the figures
            # rather than publish them.
            if spread_econ is not None:
                _v = bounds_violation(
                    _e, short_strike=strike,
                    long_strike=spread_econ.get("long_strike"))
                if _v:
                    log.error("%s: IMPOSSIBLE economics — %s", sym, _v)
                    econ_note = (f"economics withheld — {_v}. This is a pricing "
                                 f"fault, not an opportunity.")
                    spread_econ = None
        except Exception as _ee:  # noqa: BLE001 — a missing number, never a wrong one
            econ_note = f"Max loss/gain could not be computed: {_ee}"
            log.warning("%s economics failed: %s", sym, _ee)

    _already = bool(book and sym in (book.get("open_symbols") or []))
    if _already:
        from dataclasses import replace as _dc_dup
        decision = _dc_dup(decision, warnings=list(decision.warnings) + [
            f"Book already holds an open {sym} position — this would ADD to that "
            f"exposure, not diversify it."])
    # Vol-regime floor for BRIDGE passes (the KRE contradiction): a ratio
    # pass with the absolute vol level in the bottom of the name's own
    # yearly range is positive edge on very little money — and typically
    # exactly when the name sits near its highs. Rank-based passes are
    # exempt (a real 52w IV-rank already IS the absolute measure).
    # (The IV solve that used to sit here now runs ABOVE `ctx` — it has to,
    # or the gate evaluates before the value it needs exists. See the note
    # there. `ivr` and `iv_solved` are already rebuilt by this point.)

    iv_vol_pctile = (vol_regime_percentile(closes, ivr.iv)
                     if (ivr.available and ivr.iv) else None)
    # Gap-contaminated HV check (the IBM case) — the bridge ratio can be
    # mechanically wrong in EITHER direction for ~30 days after a gap.
    hv_gap = hv_gap_diagnostics(closes) if closes else None
    if hv_gap and ivr.available and ivr.iv:
        _hv_ex = hv_gap.get("hv_ex_gap")
        hv_gap["iv_hv_ratio_ex_gap"] = (round(ivr.iv / _hv_ex, 3)
                                        if (_hv_ex and _hv_ex > 0) else None)
    _vega_gate_val = ("rank" if (ivr.available and ivr.iv_rank is not None)
                      else "bridge" if (ivr.available and ivr.iv_hv_ratio is not None)
                      else None)
    # DISABLED 14 Aug 2026 — WRONG REFERENCE CLASS, and it failed its own
    # test case. vol_regime_percentile ranks IMPLIED vol (option-derived)
    # inside the stock's REALISED-vol distribution. An IV percentile must be
    # IV against its OWN history; mixing the two answers a question nobody
    # asked. Ground truth on KRE: IBKR 2.4th percentile, this gate 53.9 — so
    # it did not block the exact case it was built for, and it could block
    # sound trades for a meaningless reason. Kept as LABELLED CONTEXT on the
    # row (iv_vol_regime_pctile), never as a gate. The real gate is R4:
    # IBKR's implied_volatility_percentile, or our own options_iv_daily
    # window once it matures. Re-enable only with a correct construction:
    # TRADEPRO_WHEEL_VOL_REGIME_GATE=1.
    _vol_gate_on = os.environ.get("TRADEPRO_WHEEL_VOL_REGIME_GATE", "0").strip().lower() in ("1", "true", "yes", "on")
    _vol_floor = float(os.environ.get("TRADEPRO_WHEEL_MIN_VOL_REGIME_PCTILE", "15"))
    if (_vol_gate_on and _vega_gate_val == "bridge" and iv_vol_pctile is not None
            and iv_vol_pctile < _vol_floor):
        from dataclasses import replace as _dc_rep2
        decision = _dc_rep2(
            decision, allowed=False,
            blocks=list(decision.blocks) + [
                f"IV at the {iv_vol_pctile:.0f}th percentile of this name's own "
                f"1y vol range (< {_vol_floor:.0f} floor) — the IV/HV bridge "
                f"passes only because realised vol collapsed faster; selling "
                f"the year's thinnest premium is edge on very little money."],
        )
    # ── Quote invariants (14 Aug 2026) — the platform checking its own
    # numbers. These are IDENTITIES, not opinions: a violation means the
    # quote CANNOT be true (crossed book, sub-intrinsic mid, impossible IV,
    # parity breach from mixed-moment sampling). Such a row is a DATA
    # DEFECT, so it blocks — a bad number must never be rankable, and the
    # violated identity is named with its arithmetic.
    from ..quant_engine.options.quote_sanity import sanity_report as _sanity
    _sane = _sanity(
        kind="put", strike=strike, spot=ref_close, bid=bid, ask=ask,
        mid=premium, iv=chain_iv, dte=dte,
        div_yield=_div_y or 0.0)
    if _sane.violations:
        from dataclasses import replace as _dc_sane
        _hard = [v for v in _sane.violations if v.severity == "block"]
        _soft = [v for v in _sane.violations if v.severity != "block"]
        if _hard:
            decision = _dc_sane(
                decision, allowed=False,
                blocks=list(decision.blocks) + [
                    f"QUOTE FAILS AN INVARIANT ({v.check}): {v.detail}" for v in _hard])
        if _soft:
            decision = _dc_sane(
                decision, warnings=list(decision.warnings) + [v.detail for v in _soft])

    # Gap-contaminated HV: WARN, never silently re-gate. The gate keeps using
    # the raw HV (no false positives from a judgement call about trimming an
    # observation), but the row now says the read is about to move on its own
    # — and by how much — so "look again in N sessions" is printed, not
    # guessed. Mirrors the backtest's declared IV-proxy caveat.
    if hv_gap:
        from dataclasses import replace as _dc_rep_hv
        _extra = hv_gap["note"]
        _ex_ratio = hv_gap.get("iv_hv_ratio_ex_gap")
        if _ex_ratio is not None:
            _extra += f" IV/HV excluding the gap ≈ {_ex_ratio}."
        decision = _dc_rep_hv(decision, warnings=list(decision.warnings) + [_extra])

    # Carried pricing is informative, never actionable: hard-block eligibility
    # so a stale number can't be crowned best / starred / auto-recorded
    # (NO FALSE POSITIVES). The economics stay visible on the row.
    if premium_source == "carried_last_live":
        from dataclasses import replace as _dc_rep
        decision = _dc_rep(
            decision, allowed=False,
            blocks=list(decision.blocks) + [
                f"Pricing carried from the last priced screen ({carry_age_h}h old) — "
                f"indicative only; not actionable until live quotes return."],
        )

    # Annualised premium yield — the income metric that ranks "best to trade".
    # premium ÷ strike (capital per share) scaled to a year by DTE. Only
    # meaningful with a real premium + strike (None pre-market → unranked).
    ann_yield_pct = None
    if premium and strike and strike > 0 and dte > 0:
        ann_yield_pct = round((premium / strike) * (365.0 / dte) * 100, 1)

    # Put-vs-buy side-by-side (v1 §F0.3-4) — the two ways to get long this
    # name. Selling the CSP: collect premium now; if assigned, effective cost
    # basis = strike - premium. If not assigned, the premium is pure income.
    # Only rendered with a real spot AND a real premium+strike — never a
    # fabricated comparison from a partial chain.
    put_vs_buy = None
    if ref_close and premium and strike:
        effective_cost = strike - premium
        put_vs_buy = {
            "buy_now_price": round(ref_close, 2),
            "sell_put_strike": strike,
            "sell_put_premium": round(premium, 2),
            "sell_put_effective_cost_if_assigned": round(effective_cost, 2),
            "discount_vs_buy_now_pct": round((ref_close - effective_cost) / ref_close * 100, 1),
        }

    # Size-fit — contract notional as a share of account NAV. Informational
    # only (see _fetch_nav_gbp docstring); None when NAV wasn't reachable.
    size_fit_pct = None
    if notional_gbp and nav_gbp:
        size_fit_pct = round(notional_gbp / nav_gbp * 100, 1)

    # Model cross-check (the pricer's documented job (b): sanity-check the
    # quoted mid vs BSM fair value so a stale/fat-fingered chain can't drive
    # the signal). Priced at the QUOTE's own IV with the forward-aware pricer
    # (r from env, q = dividend yield) — only when every input is real.
    model_price = model_vs_mid_pct = None
    if premium and strike and chain_iv and ref_close and dte > 0:
        try:
            model_price = round(pricer.price(ref_close, strike, max(dte, 1) / 365.0,
                                             chain_iv, "put"), 3)
            if model_price > 0:
                model_vs_mid_pct = round((premium - model_price) / model_price * 100, 1)
        except Exception:  # noqa: BLE001 — a failed model check renders as n/a, never a guess
            model_price = model_vs_mid_pct = None

    spread_pct_of_mid = (round(spread / premium * 100, 1)
                         if (spread is not None and premium and premium > 0) else None)

    # Forward price at expiry — F = S·e^((r−q)T). THE honest anchor for "how
    # far OTM is this strike really": dividend payers' forwards sit below
    # spot, so a strike that looks 5% OTM vs spot is closer at expiry. Basis
    # is labeled: without a served dividend yield the forward is rates-only
    # (slightly overstated for payers) — shown, never silently wrong.
    forward_price = forward_basis = None
    if ref_close and dte > 0:
        import math as _m
        _q = _div_y
        forward_price = round(ref_close * _m.exp((_r - (_q or 0.0)) * dte / 365.0), 2)
        forward_basis = "r_and_div_yield" if _q is not None else "r_only_div_yield_unavailable"

    # ── HOW FAR OUT IS THIS STRIKE, REALLY? (owner, 13 Sep) ───────────────
    #
    # The wheel picks strikes by DELTA, and delta flatters the distance. Our
    # own HOOD row — 0.298 delta, strike 105 against a 113.77 spot at 60.1%
    # IV and 35 DTE — sits just 0.41 SIGMA below spot, with roughly a 1-in-3
    # chance of finishing below it. "0.30 delta" sounds comfortably out of
    # the money; "0.4 sigma" does not, and the second is the honest one.
    #
    # Owner's aim: "some options we can sell where we are sure we can avoid
    # assignment". You cannot be sure — but you can price it, and this is the
    # arithmetic that does: 1 sigma to expiry = S x IV x sqrt(DTE/365), then
    # the assignment odds from the lognormal (N(-d2)), not a normal eyeball.
    #
    # Also published: the TRUE 1-sigma move beside the straddle-derived
    # "implied move" we already show, because they are not the same number.
    # A straddle is ~0.7979 of a sigma, so reading our implied move as one
    # standard deviation understates the range by a fifth.
    # Prefer the selected quote's own IV; fall back to the row's solved IV,
    # which is what carries the number when the broker's IV field is dark
    # (HOOD's 60.1% was solved from the mid, not served).
    _sig_iv = chain_iv if (chain_iv and chain_iv > 0) else (
        ivr.iv if (ivr.available and ivr.iv and ivr.iv > 0) else None)
    sigma_ctx = None
    if ref_close and dte > 0 and _sig_iv and strike:
        import math as _m2
        from statistics import NormalDist as _ND
        _T = dte / 365.0
        _one = ref_close * _sig_iv * _m2.sqrt(_T)
        _sig_dist = (ref_close - strike) / _one if _one > 0 else None
        _d2 = ((_m2.log(ref_close / strike)
                + ((_r - (_div_y or 0.0)) - 0.5 * _sig_iv ** 2) * _T)
               / (_sig_iv * _m2.sqrt(_T)))
        _p_assign = _ND().cdf(-_d2)
        sigma_ctx = {
            "one_sigma_move": round(_one, 2),
            "one_sigma_move_pct": round(100 * _one / ref_close, 1),
            "strike_sigma_distance": round(_sig_dist, 2) if _sig_dist is not None else None,
            "assignment_prob_pct": round(100 * _p_assign, 1),
            # Touching is roughly twice as likely as finishing below, by the
            # reflection principle. Stated as approximate because it is.
            "touch_prob_pct_approx": round(min(99.0, 200 * _p_assign), 0),
            "strike_at_1_sigma": round(ref_close - _one, 2),
            "strike_at_1_5_sigma": round(ref_close - 1.5 * _one, 2),
            "formula": (f"1σ = spot × IV × √(DTE/365) = {ref_close:.2f} × "
                        f"{_sig_iv:.4f} × √({dte}/365) = {_one:.2f}; "
                        f"strike {strike:g} is {_sig_dist:.2f}σ below spot"),
        }
        # THE LADDER (owner, 16 Sep). The screen picked ONE strike by delta and
        # showed it. That hides the only decision that matters here: how much
        # yield you give up to be genuinely safe. Today's board offered 44% on
        # MRVL with a 40% chance of assignment — the fat yield IS the risk. At
        # 1.5σ the same name pays 1%. Both facts belong on the row so the
        # choice is the reader's rather than the delta target's.
        _ladder = []
        for _lbl, _mult in (("desk pick", None), ("1σ out", 1.0), ("1.5σ out", 1.5)):
            _k = strike if _mult is None else round((ref_close - _mult * _one) / 5) * 5
            if not _k or _k <= 0:
                continue
            try:
                # OptionType is a Literal["call","put"] alias, not an enum —
                # the kind is the bare string.
                _p = pricer.price(ref_close, _k, _T, _sig_iv, "put")
                _d2 = ((_m2.log(ref_close / _k)
                        + ((_r - (_div_y or 0.0)) - 0.5 * _sig_iv ** 2) * _T)
                       / (_sig_iv * _m2.sqrt(_T)))
                _ladder.append({
                    "label": _lbl,
                    "strike": round(_k, 2),
                    "premium": round(_p, 2),
                    "annual_yield_pct": round(100 * (_p / _k) * (365.0 / dte), 1),
                    "assignment_prob_pct": round(100 * _ND().cdf(-_d2), 0),
                    "sigma_out": round((ref_close - _k) / _one, 2),
                })
            except Exception:  # noqa: BLE001 — a missing rung is not a broken row
                continue
        sigma_ctx["ladder"] = _ladder

    # ── TIER_SHORT (SPEC §1) — earnings-avoidance only ───────────────────
    # Attempted ONLY when the standard band conflicts with earnings (the
    # MRVL case: Sep04 holds through the 27-Aug print, Aug21 clears it).
    # The two unavailability states are deliberately distinct (§1.3): a
    # missing confirmed date is a DATA condition, not a market one.
    short_tier = None
    if earnings_in_window is True and sym not in _ETF_UNDERLYINGS:
        _e_date, _store_ok = _next_confirmed_earnings(sym)
        if _e_date is None:
            short_tier = {"status": "unavailable_no_confirmed_earnings",
                          "detail": ("standard band conflicts with earnings but the store has "
                                     "no CONFIRMED date"
                                     + ("" if _store_ok else " (store couldn't answer)"))}
        else:
            try:
                short_tier = _evaluate_short_tier(
                    sym, cfg, ivr, regime, falling_knife, ref_close,
                    _e_date, nav_gbp, iv_vol_pctile, portfolio, closes)
            except Exception as e:  # noqa: BLE001 — short tier must never kill the row
                log.warning("%s: short-tier evaluation failed: %s", sym, e)
                short_tier = {"status": "error", "detail": str(e)[:200]}

    # ── Known events through expiry (OWNER BASICS 3) ────────────────────
    # Earnings stays a GATE (above). Every other dated event is NAMED and
    # carried as a warning: "weighed, not auto-rejected ... the owner decides".
    _events = _events_for(sym, dte, chain_expiry)
    _row_warnings = list(decision.warnings or [])
    _named = [e for e in (_events.get("events") or [])
              if e.get("kind") != "earnings" and e.get("severity") == "high"]
    if _named:
        _row_warnings.append(
            "EVENT inside the expiry window: "
            + "; ".join(e["short"] for e in _named)
            + " — default is an expiry that clears it; proposing across it needs "
              "a stated reason (OWNER BASICS 3)")
    if not _events.get("verified"):
        _row_warnings.append("events calendar could not be fully checked: "
                             + "; ".join(_events.get("gaps") or []))

    return {
        "symbol": sym,
        "tier": "standard",
        "already_in_book": bool(book and sym in (book.get("open_symbols") or [])),
        "events": _events,
        "short_tier": short_tier,
        "regime": regime,
        "iv_rank": round(ivr.iv_rank, 1) if (ivr.available and ivr.iv_rank is not None) else None,
        "iv": round(ivr.iv, 4) if (ivr.available and ivr.iv is not None) else None,
        "iv_hv_ratio": ivr.iv_hv_ratio if ivr.available else None,
        # Distance-to-strike in standard deviations + the assignment odds.
        "sigma_context": sigma_ctx,
        "iv_rank_days": ivr.days if ivr.available else None,
        "vega_gate": _vega_gate_val,
        # Current IV's percentile within the name's own 1y realised-vol
        # distribution — the absolute-level context next to the ratio.
        "iv_vol_regime_pctile": iv_vol_pctile,
        # Where this row's IV came from: solved / broker / cross-checked.
        "iv_provenance": iv_solved,
        # Gap-contamination diagnostics for the bridge ratio (None = clean).
        "hv_gap": hv_gap,
        # Self-check: which no-arbitrage identities this quote satisfies.
        "quote_sanity": _sane.to_dict(),
        "open_interest": oi,
        "open_interest_source": oi_source,
        # Concrete quote parameters (owner 2026-08-09: "quote a few technical
        # parameters and price needs to be checked to make it concrete") —
        # the raw buy/sell numbers behind every suggested trade.
        "bid": bid,
        "ask": ask,
        "spread_usd": spread,
        "spread_pct_of_mid": spread_pct_of_mid,
        "model_price": model_price,
        "model_vs_mid_pct": model_vs_mid_pct,
        "div_yield": _div_y,
        "div_yield_source": _div_src,
        "forward_price": forward_price,
        "forward_basis": forward_basis,
        "eligible": decision.allowed,
        "blocks": decision.blocks,
        "data_blocks": decision.data_blocks,
        "merit_ok": decision.merit_ok,
        "warnings": _row_warnings,
        "suggested_strike": strike,
        "suggested_delta": delta,
        # THE STRUCTURE, AND WHAT IT COSTS TO BE WRONG. Until today every row
        # was implicitly a cash-secured put and the screen never said so, which
        # is why a capped trade and an uncapped one were indistinguishable on
        # it. `economics` is None with `economics_note` set when a figure could
        # not be derived — never a placeholder number.
        "structure": structure.value,
        "structure_notes": list(_resolved.notes),
        "economics": spread_econ,
        "economics_note": econ_note,
        # ── THE REST OF THE GREEKS (1 Sep 2026) ──────────────────────────
        #
        # Owner: "we need more analysis paraneters on analysis screen. it
        # doesnt display as pro". The Analyze modal seeded a payoff chart with
        # seven fields and threw the rest away — and the row itself only ever
        # carried DELTA. For a premium SELLER theta is the headline number: it
        # is the daily income rate, the entire reason the position exists. An
        # options analysis screen without theta is not an analysis screen.
        #
        # DERIVED, NOT FETCHED, and labelled as such. `OptionQuote` carries a
        # broker delta when IBKR serves tick greeks but has no field for theta,
        # gamma or vega, so these come from the same Black-Scholes pricer, at
        # the same IV this row already displays, on the same strike/spot/DTE.
        # That makes every number here reproducible by hand from the row — the
        # "computed" provenance grade, never presented as a broker quote.
        # chain_iv FIRST: these are THIS contract's greeks, so the leg's own
        # implied vol is the right input. ivr.iv (the solved/underlying read)
        # only stands in when the leg served no IV of its own.
        **_derived_greeks(pricer, ref_close, strike, dte,
                          chain_iv or (ivr.iv if ivr.available else None)),
        "suggested_premium": premium,
        "premium_source": premium_source,
        # When the pricing was carried, WHEN it was actually priced (the
        # T-1/T-2 label the desk renders) + how old it is in hours.
        "premium_as_of_utc": premium_as_of_utc,
        "premium_age_h": carry_age_h,
        "dte": dte,
        # WHICH CONTRACT TO ACTUALLY PLACE (31 Aug 2026).
        #
        # Owner: "the option screen shd be telling me which period option i have
        # to place ... as there are diff periods". The board carried `dte` and
        # nothing else, so a reader had to count 46 days forward and then guess
        # which LISTED expiry that lands on — and several are listed in any
        # given week. A screen that names a strike and a premium but not the
        # expiry has not named a tradeable contract.
        #
        # `chain_expiry` was already in scope: it is the expiry the premium,
        # delta and open interest were all read from, and it is used a few lines
        # up to match captured OI exactly. It simply never reached the payload.
        # The short tier has emitted "expiry" all along, so the two halves of
        # the same screen disagreed about whether this matters.
        "expiry": chain_expiry,
        # Weekly vs monthly, because they are different instruments in practice:
        # standard monthlies (3rd Friday) carry the deep open interest and the
        # tightest spreads; weeklies decay faster and are thinner. The owner
        # asked for this split explicitly ("u shd be able to split them in
        # mnthly and weekly DTE").
        "expiry_kind": _expiry_kind(chain_expiry),
        "annualized_yield_pct": ann_yield_pct,
        "chain_source": chain_source,
        # ── Uniform provenance (15 Aug 2026) ─────────────────────────────
        # One entry per INPUT — bars, spot, premium, IV, OI, dividend yield,
        # earnings — each with its source, as-of and age, plus the row's
        # worst grade. Answers "cache vs yahoo vs IBKR" per row, once.
        "provenance": row_provenance(
            bars_prov=bars_prov, spot_basis=spot_basis,
            chain_source=chain_source, premium_source=premium_source,
            premium_as_of_utc=premium_as_of_utc, premium=premium,
            iv_solved=iv_solved, open_interest=oi, oi_source=oi_source,
            div_yield=_div_y, div_yield_source=_div_src,
            is_etf=(sym in _ETF_UNDERLYINGS),
            earnings_in_window=earnings_in_window,
            events=_events),
        "ref_close": round(ref_close, 2) if ref_close else None,
        "spot_basis": spot_basis,
        "spot_divergence_pct": round(spot_divergence * 100, 1) if spot_divergence is not None else None,
        "put_vs_buy": put_vs_buy,
        # Drill-down: gate ledger + this name's OWN history of breaching a
        # strike this far away — the empirical counterpart to delta.
        "decision_trace": decision_trace(
            eligible=decision.allowed, blocks=decision.blocks, warnings=decision.warnings,
            cfg=cfg, delta=delta, dte=dte, oi=oi, premium=premium, strike=strike,
            spread=spread, iv_rank=(ivr.iv_rank if ivr.available else None),
            iv_hv=(ivr.iv_hv_ratio if ivr.available else None), regime=regime,
            notional_gbp=notional_gbp),
        "history_check": (_hist := (empirical_assignment_risk(
            closes, otm_pct=((ref_close - strike) / ref_close if (ref_close and strike) else 0.05),
            dte=dte) if closes else None)),
        # THE RANKING NUMBER. See expectancy_pct — delta and yield both put the
        # worst trade on top, because neither can see how FAR a breach goes.
        "expectancy": expectancy_pct(
            annualized_yield_pct=ann_yield_pct, dte=dte,
            breach_pct=(_hist or {}).get("breach_pct"),
            median_breach_depth_pct=(_hist or {}).get("median_breach_depth_pct")),
        # A SPREAD is valued at its own capped payoff (item 15, 29 Nov).
        "spread_expectancy": (empirical_spread_ev(
            closes, spot=ref_close, short_strike=(spread_econ or {}).get("short_strike"),
            long_strike=(spread_econ or {}).get("long_strike"),
            credit_per_share=((spread_econ or {}).get("max_gain_usd") or 0) / 100.0 or None, dte=dte,
            short_abs_delta=(abs(delta) if delta is not None else None),
            long_abs_delta=(spread_econ or {}).get("long_abs_delta")) if (spread_econ and closes) else None),
        # Show-your-working: every derived figure with its arithmetic.
        "calcs": explain_calcs(
            symbol=sym, spot=ref_close, strike=strike, premium=premium, dte=dte,
            bid=bid, ask=ask, spread=spread,
            iv=(ivr.iv if ivr.available else None),
            hv30=(ivr.hv30 if ivr.available else None),
            delta=delta, nav_gbp=nav_gbp,
            div_yield=_div_y),
        "size_fit_pct": size_fit_pct,
    }


def screen_data_health(rows: list[dict], market_open: bool) -> dict:
    """Grade the RUN itself (owner rule 2026-08-09: 'if it's missing some
    dataset we should make it loud and clear'). A data problem must never be
    distinguishable from a market verdict only by reading 66 rows — this
    rolls the run's data gaps into one loud, honest summary the UI banners.
    Pure function, unit-tested."""
    n = len(rows) or 1
    iv_dark = sum(1 for r in rows if r.get("vega_gate") is None)
    no_chain = sum(1 for r in rows if not r.get("chain_source"))
    no_premium = sum(1 for r in rows if r.get("suggested_premium") is None)
    # IMPORTANT (owner 2026-08-09): "even today we should have a good Friday
    # snapshot from IBKR" — correct, and today's runs proved it (real Friday-
    # close premiums/OI on many names). So MARKET CLOSED IS NOT AN EXCUSE for
    # dark fields: off-hours, IBKR still serves the last session's snapshot.
    # Gaps are graded as DATA problems to chase, never waved off as "closed".
    degraded = (iv_dark > n * 0.2) or (no_premium > n * 0.3) or (no_chain > n * 0.2)

    reasons = []
    # NAME THE LIKELY CAUSE WHEN THE MARKET-DATA SESSION IS GONE.
    #
    # IBKR grants ONE market-data session per account. When the owner opens the
    # IBKR portal or TWS — or another client does, including an MCP connector on
    # the same account — the desk keeps its AUTH but silently loses live quotes:
    # contracts still resolve, prices do not. The board then falls back to
    # carried premiums and, until 18 Aug 2026, said nothing about why.
    #
    # The signature is unambiguous and worth stating rather than leaving the
    # reader to infer it: chains RESOLVE (so auth and reference data are fine)
    # while almost nothing carries a live price.
    carried = sum(1 for r in rows if r.get("premium_source") == "carried_last_live")
    chains_ok = sum(1 for r in rows if r.get("chain_source"))
    md_session_lost = (n >= 10 and chains_ok > n * 0.5 and carried > n * 0.7)
    if md_session_lost:
        degraded = True
        reasons.append(
            f"MARKET-DATA SESSION UNAVAILABLE — {chains_ok}/{len(rows)} chains RESOLVED "
            f"(so IBKR auth and contract data are fine) but {carried}/{len(rows)} rows have "
            f"no live price and fell back to carried quotes. IBKR allows ONE market-data "
            f"session per account: the usual cause is the IBKR portal, TWS, or another "
            f"client (including an MCP connector) holding it. Close those and re-run, or "
            f"give the desk its own IBKR user. Prices below are NOT live")
    if iv_dark:
        reasons.append(f"{iv_dark}/{len(rows)} symbols have NO vega-edge data (IV snapshot dark)")
    if no_chain:
        reasons.append(f"{no_chain}/{len(rows)} symbols returned no usable chain from any provider")
    if no_premium:
        reasons.append(f"{no_premium}/{len(rows)} symbols have no premium quote")
    # Provenance roll-up (15 Aug 2026): a silent yahoo fallback is invisible
    # row-by-row across 82 symbols — it has to be COUNTED at the run level or
    # nobody will ever notice it. Bars specifically, because that is the input
    # the owner has flagged every session.
    bar_sources: dict[str, int] = {}
    fallback_bars = 0
    for r in rows:
        for e in ((r.get("provenance") or {}).get("inputs") or []):
            if e.get("input") != "bars":
                continue
            bar_sources[e.get("source") or "none"] = (
                bar_sources.get(e.get("source") or "none", 0) + 1)
            # Count on the GRADE, not the source token: a row whose tail mixes
            # yfinance into ibkr_web reports source `ibkr_web` (its last bar)
            # but is graded `fallback`. Counting tokens would let exactly the
            # rows worth chasing slip through as golden.
            if e.get("trust") in ("fallback", "carried", "unavailable"):
                fallback_bars += 1
    if fallback_bars:
        reasons.append(
            f"{fallback_bars}/{len(rows)} symbols are NOT priced off clean IBKR bars "
            f"({', '.join(f'{s}×{n}' for s, n in sorted(bar_sources.items()))} "
            f"by last-bar source; the count includes mixed-provider histories)")
        degraded = True

    ctx_note = ("market CLOSED — screened on the LAST-AVAILABLE session's data; "
                "IBKR still serves that snapshot, so the gaps listed are DATA "
                "issues to fix, not market absence" if not market_open else "market OPEN")
    return {
        "degraded": degraded,
        "iv_dark_count": iv_dark,
        "no_chain_count": no_chain,
        "no_premium_count": no_premium,
        "bar_sources": bar_sources,
        "fallback_bar_count": fallback_bars,
        "symbols": len(rows),
        # Framing matters (owner): the screen DID run on last-available data
        # and the verdicts below stand on what was verifiable — the banner
        # names what's missing, it does not mean "nothing ran".
        "summary": (f"Screened on last-available data with GAPS ({ctx_note}): "
                    + "; ".join(reasons)
                    + ". Rows using verified data stand; the listed gaps block only their own gates "
                    + "and re-check on the next run.")
                   if degraded and reasons else
                   f"Data healthy: {len(rows)} symbols screened ({ctx_note}).",
    }


def _maybe_send_wheel_email(payload: dict, prev_payload: dict | None) -> bool:
    """Email the wheel board when the ELIGIBLE set CHANGED vs the previous
    push — a new ⭐ appearing (or one dying) is the actionable moment the
    owner asked to hear about (11 Aug 2026: "why no email for the option
    wheeler"). At most one mail per screen run (3-4 runs/day), reusing the
    nightly digest's SMTP creds (~/.tradepro/email-creds.json). Disable with
    TRADEPRO_WHEEL_EMAIL=0. Fail-soft: an email problem must never fail the
    screen — it logs to run_log and moves on. Returns True when a mail went."""
    # PHASE 5: DEFAULT OFF. `tradepro-candidates-digest` now sends ONE email
    # across every strategy, reading the common record. Owner: "not 2 diff
    # emails". This sender stays behind the flag rather than being deleted — the
    # change-detection logic below (alert when the ELIGIBLE SET changes, not
    # daily) is good and the digest should grow it, so the code is worth keeping
    # readable. Set TRADEPRO_WHEEL_EMAIL=1 to restore it.
    if os.environ.get("TRADEPRO_WHEEL_EMAIL", "0").strip().lower() in ("0", "false", "no", "off"):
        return False
    now_elig = {c["symbol"] for c in payload.get("candidates") or [] if c.get("eligible")}
    prev_elig = {c["symbol"] for c in (prev_payload or {}).get("candidates") or [] if c.get("eligible")}
    # SHORT-DATED eligibles participate in change detection with a distinct
    # key so a new short-tier trade (the MRVL class) alerts even when the
    # standard set is unchanged.
    now_short = {f"{c['symbol']}·SHORT" for c in payload.get("candidates") or []
                 if (c.get("short_tier") or {}).get("eligible")}
    prev_short = {f"{c['symbol']}·SHORT" for c in (prev_payload or {}).get("candidates") or []
                  if (c.get("short_tier") or {}).get("eligible")}
    now_elig |= now_short
    prev_elig |= prev_short
    if now_elig == prev_elig:
        return False
    try:
        from types import SimpleNamespace
        from .email_digest import CRED_PATH, send_email
        import json as _json
        data = _json.loads(CRED_PATH.read_text()) if CRED_PATH.is_file() else {}
        cfg = {
            "smtp_host": data.get("smtp_host") or os.environ.get("TRADEPRO_SMTP_HOST"),
            "smtp_port": int(data.get("smtp_port") or os.environ.get("TRADEPRO_SMTP_PORT") or 465),
            "smtp_user": data.get("smtp_user") or os.environ.get("TRADEPRO_SMTP_USER"),
            "smtp_password": data.get("smtp_password") or os.environ.get("TRADEPRO_SMTP_PASSWORD"),
            "from": data.get("from") or os.environ.get("TRADEPRO_EMAIL_FROM"),
            "to": [t for t in (data.get("to") or [os.environ.get("TRADEPRO_EMAIL_TO")]) if t],
        }
        gained = sorted(now_elig - prev_elig)
        lost = sorted(prev_elig - now_elig)
        best = payload.get("best_symbol")
        # Round for humans. These come off the payload as raw floats, and the
        # email went out reading "$1.4649999999999999 premium · Δ0.27276537288931413"
        # (26 Aug 2026) — binary-float noise printed to a person deciding
        # whether to sell a put. `_n` formats to `places` and leaves anything
        # non-numeric (None, "n/a") exactly as it was, so a missing value still
        # reads as missing rather than as 0.00.
        def _n(v, places=2):
            try:
                return f"{float(v):.{places}f}"
            except (TypeError, ValueError):
                return v

        lines = []
        for c in payload.get("candidates") or []:
            if c["symbol"] in now_elig:
                star = "⭐ " if c["symbol"] == best else "   "
                lines.append(
                    f"{star}{c['symbol']}: ${_n(c.get('suggested_strike'))} put · "
                    f"${_n(c.get('suggested_premium'))} premium ({c.get('premium_source')}) · "
                    f"{_n(c.get('annualized_yield_pct'), 1)}%/yr · Δ{_n(c.get('suggested_delta'))} · "
                    f"OI {c.get('open_interest')} · {c.get('dte')}d · regime {c.get('regime')}")
            st = c.get("short_tier") or {}
            if st.get("eligible"):
                lines.append(
                    f"   {c['symbol']} [SHORT-DATED]: ${_n(st.get('suggested_strike'))} put "
                    f"{st.get('expiry')} · ${_n(st.get('suggested_premium'))} premium · "
                    f"{_n(st.get('annualized_yield_pct'), 1)}%/yr · Δ{_n(st.get('suggested_delta'))} · "
                    f"OI {st.get('open_interest')} · {st.get('reason')}")
        dh = payload.get("data_health") or {}
        change = []
        if gained:
            change.append(f"NEW eligible: {', '.join(gained)}")
        if lost:
            change.append(f"no longer eligible: {', '.join(lost)}")
        # The verdict leads. A subject line reading "3 eligible · best NKE"
        # is indistinguishable from a trade alert, and was being read as one.
        subject = (f"[NOT FUNDED] TradePro Wheel — {len(now_elig)} eligible"
                   + (f" · best {best}" if best else "")
                   + (f" · {change[0]}" if change else ""))
        text = "\n".join([
            f"⚠ THE WHEEL {WHEEL_VERDICT}. This is an ELIGIBILITY screen, not a",
            "  trade list, and nothing below is a recommendation.",
            f"  {WHEEL_EVIDENCE}",
            "",
            "Wheel screen update — the eligible set changed.",
            "; ".join(change),
            "",
            *(lines or ["(no eligible candidates on this run)"]),
            "",
            f"Data health: {dh.get('summary', 'n/a')}",
            f"Run: {payload.get('generated_at_utc')} · market_open={payload.get('market_open')}",
            "",
            "Board: http://16.60.201.137/ → Options tab",
        ])
        html = "<pre style=\"font-family:monospace\">" + text.replace("<", "&lt;") + "</pre>"
        send_email(SimpleNamespace(subject=subject, text_body=text, html_body=html,
                                   pdf_bytes=None), cfg)
        log.info("wheel email sent: %s", subject)
        try:
            from ..run_log import log_run
            log_run("options-screen", "email", "ok", summary=subject)
        except Exception:  # noqa: BLE001
            pass
        return True
    except Exception as e:  # noqa: BLE001 — email must never fail the screen
        log.warning("wheel email failed (non-fatal): %s", e)
        try:
            from ..run_log import log_run
            log_run("options-screen", "email", "fail", error=str(e))
        except Exception:  # noqa: BLE001
            pass
        return False


def _closes_for(sym: str) -> list[float]:
    try:
        from .. import income_spreads as I
        df = I._bars(sym)
        return [] if df is None else [float(x) for x in df["close"].astype(float)]
    except Exception:  # noqa: BLE001
        return []


def _restate_as_spread(r: dict, v: dict, *, closes_for=_closes_for) -> bool:
    """THE ROW MUST DESCRIBE THE STRUCTURE THAT PASSED. When the cash-secured
    put is not offered and the spread is, a row still labelled
    CASH_SECURED_PUT with "NO floor" economics tells the owner to sell the one
    structure the rules refused (7 Dec 2026: two such rows on the board). The
    row is restated from the income engine's own spread figures: its long
    strike and its mid credit. False = the figures were not there to restate."""
    econ = r.get("economics") or {}
    if not econ.get("unbounded"):
        return True                                   # already a spread row
    st = (v.get("structures") or {}).get("spread") or {}
    short = econ.get("short_strike") or r.get("suggested_strike")
    long_k = st.get("long_strike") or (v.get("spread_alternative") or {}).get("long_strike")
    credit = v.get("credit_mid") if v.get("credit_mid") is not None else st.get("credit_mid")
    if not (short and long_k and credit) or float(long_k) >= float(short):
        return False
    short, long_k, credit = float(short), float(long_k), float(credit)
    width = short - long_k
    max_gain, max_loss = credit * 100, (width - credit) * 100
    why_c = ((v.get("structures") or {}).get("csp") or {}).get("why")
    r["structure"] = "BULL_PUT_SPREAD"
    r["economics"] = {
        "structure": "BULL_PUT_SPREAD", "short_strike": short, "long_strike": long_k,
        "width_usd": round(width * 100, 2), "max_gain_usd": round(max_gain, 2), "max_loss_usd": round(max_loss, 2),
        "breakeven": round(short - credit, 2), "capital_usd": round(width * 100, 2),
        "return_on_risk_pct": round(max_gain / max_loss * 100, 1) if max_loss > 0 else None,
        "unbounded": False, "net_theta_per_day": None, "daily_income_usd": None,
        "credit_basis": "income engine, mid of both legs",
        "why": (f"Sell the ${short:,.2f} put, buy the ${long_k:,.2f}. Worst case ${max_loss:,.0f} is fixed the day "
                "it is opened and cannot grow. Priced at the mid of both legs."),
    }
    r.setdefault("structure_notes", []).append(
        f"Only the put spread passes — the cash-secured put is not offered ({why_c})." if why_c
        else "Only the put spread passes — the cash-secured put is not offered.")
    closes = closes_for(r["symbol"])
    r["spread_expectancy"] = (empirical_spread_ev(
        closes, spot=r.get("ref_close"), short_strike=short, long_strike=long_k, credit_per_share=credit,
        dte=r.get("dte"), short_abs_delta=r.get("suggested_delta")) if closes else None)
    return True


def _apply_income_gates(rows: list[dict], *, judge=None, ctx=None, closes_for=_closes_for) -> dict:
    """ONE DEFINITION OF A PUT SPREAD WORTH TAKING (owner ruling 29 Nov 2026:
    "route it through the income engine"). The board chose strikes under its
    own rules and showed a naked IWM put, 13–20% credits against the owner's
    20%/⅓ rule, names past the sector cap and on the no-more list, and spreads
    across the 9 Dec FOMC without naming it (agent feedback items 13–19).
    Every eligible row now passes `income_spreads.judge_spread` — the same
    gates the income scan applies — or stops being eligible, with the engine's
    reason on the row. Rows whose max loss is not priced are not candidates."""
    from .. import income_spreads as I
    if judge is None or ctx is None:
        from .push_to_api import load_credentials
        base, tok = load_credentials()
        ctx = ctx or I.scan_context(base, tok or "")
        judge = judge or (lambda sym, exp, k, lk: I.judge_spread(base, tok or "", sym, exp, k, lk, ctx))
    seen = {"judged": 0, "passed": 0, "rejected": 0, "unpriced": 0}
    for r in rows:
        if not r.get("eligible"):
            continue
        econ = r.get("economics") or {}
        exp = str(r.get("expiry") or "")[:10]
        if not econ:
            r["eligible"] = False
            r.setdefault("blocks", []).append("income_rules: max loss not priced — not a candidate until it is")
            seen["unpriced"] += 1
            continue
        k, lk = econ.get("short_strike") or r.get("suggested_strike"), econ.get("long_strike")
        try:
            v = judge(r["symbol"], exp, float(k), float(lk) if lk is not None else None)
        except Exception as exc:  # noqa: BLE001 — a judge failure is not a pass
            v = {"rejected": [f"income engine could not judge it: {str(exc)[:120]}"], "warnings": []}
        seen["judged"] += 1
        r["income_gate"] = {k_: v.get(k_) for k_ in ("rejected", "warnings", "credit_mid", "credit_natural", "credit_to_width",
                                                     "credit_rule_owner", "p_full_profit_iv", "p_max_loss_iv", "contracts",
                                                     "max_loss_gbp", "score", "events", "instruction_hint",
                                                     "structures", "asked", "spread_alternative", "csp")}
        # BOTH STRUCTURES, SIDE BY SIDE (owner, 4 Dec 2026). The row stays a
        # candidate if EITHER the spread (income rules) or the cash-secured put
        # (cash caps, CSP floor, earnings) passes; each verdict is on the row.
        st = v.get("structures") or {}
        spread_ok = not v.get("rejected")
        csp_ok = bool((st.get("csp") or {}).get("eligible"))
        r["structures_ok"] = {"spread": spread_ok, "csp": csp_ok}
        if spread_ok or csp_ok:
            seen["passed"] += 1
            if not spread_ok:
                r.setdefault("warnings", []).append(
                    "spread fails the income rules (" + "; ".join(v.get("rejected") or [])[:160]
                    + ") — the cash-secured put passes")
            elif not csp_ok:
                r.setdefault("warnings", []).append(
                    f"cash-secured put not offered: {(st.get('csp') or {}).get('why')} — the spread passes")
                if not _restate_as_spread(r, v, closes_for=closes_for):
                    r["eligible"] = False
                    r.setdefault("blocks", []).append(
                        "income_rules: only the spread passes, and its strikes or credit were not returned to restate the row")
                    seen["passed"] -= 1
                    seen["rejected"] += 1
        else:
            r["eligible"] = False
            r.setdefault("blocks", []).extend(f"income_rules (spread): {x}" for x in v["rejected"])
            why_c = (st.get("csp") or {}).get("why")
            if why_c and not str(why_c).startswith("not judged"):
                r["blocks"].append(f"income_rules (cash-secured): {why_c}")
            seen["rejected"] += 1
        for w in v.get("warnings") or []:
            if str(w).startswith(("macro_event_inside_expiry", "below_owner_credit_rule", "segment_not_checked")):
                r.setdefault("warnings", []).append(w)
    return dict(seen, live_book_read=bool((ctx or {}).get("live_book_read")))


def _strategy_board(rows: list[dict]) -> dict:
    """One board, several option strategies, each with its evidence status.

    SELL-PREMIUM (wheel standard + short-dated) is gated and backtested;
    BUY-VOL (earnings straddle) is scanned live but NOT backtested, so it is
    labelled and can never be presented as an equal-confidence candidate.
    Directional structures are declared as absent rather than silently
    missing."""
    import requests as _rq
    sell_std = [r["symbol"] for r in rows if r.get("eligible")]
    sell_short = [r["symbol"] for r in rows if (r.get("short_tier") or {}).get("eligible")]
    buy_vol: list[dict] = []
    straddle_note = None
    try:
        from .push_to_api import load_credentials
        _b, _t = load_credentials()
        d = _rq.get(f"{_b.rstrip('/')}/api/options/straddle-scan/latest", timeout=15).json()
        for row in (d.get("rows") or [])[:10]:
            buy_vol.append({
                "symbol": row.get("symbol"), "reportDate": str(row.get("report_date"))[:10],
                "impliedMovePct": row.get("implied_move_pct"),
                "realizedMedianPct": row.get("realized_median_pct"),
                "edgeRatio": row.get("edge_ratio"), "nPrints": row.get("n_prints"),
                "candidate": row.get("candidate"),
            })
        if not buy_vol:
            straddle_note = "no scan rows yet today (scanner runs 15:15 London)"
    except Exception as e:  # noqa: BLE001 — the wheel board must not depend on it
        straddle_note = f"straddle scan unavailable ({e})"
    return {
        "sell_premium": {
            "evidence": WHEEL_EVIDENCE,
            "standard_eligible": sell_std,
            "short_dated_eligible": sell_short,
        },
        "buy_volatility": {
            "evidence": "OBSERVATIONAL — pre-registered gates NOT yet run; never a trade recommendation",
            "note": straddle_note,
            "rows": buy_vol,
        },
        "directional": {
            "evidence": "NOT BUILT — needs a directional view input + its own gates file",
            "rows": [],
        },
    }


def _expiry_kind(expiry: str | None) -> str | None:
    """"monthly" for a standard third-Friday expiry, else "weekly".

    Not cosmetic. A standard monthly and a weekly on adjacent dates are
    different instruments to trade: monthlies hold the deep open interest and
    the tightest spreads, weeklies decay faster and are thinner. Telling the
    two apart is the difference between "sell the 46-day put" and knowing which
    of the four listed expiries that week to actually place.
    """
    if not expiry:
        return None
    import datetime as _d
    raw = str(expiry).replace("-", "")[:8]
    try:
        d = _d.date(int(raw[:4]), int(raw[4:6]), int(raw[6:8]))
    except (ValueError, IndexError):
        return None
    if d.weekday() != 4:            # not a Friday at all
        return "weekly"
    # Third Friday: the first Friday is day 1-7, so the third falls on 15-21.
    return "monthly" if 15 <= d.day <= 21 else "weekly"


def _net_theta_per_day(pricer, spot, dte, *, short_strike, short_iv,
                       long_strike=None, long_iv=None) -> float | None:
    """What the POSITION actually earns per calendar day, per share.

    THE ROW'S `theta_per_day` IS THE SHORT LEG ALONE, and for a spread that
    overstates the income — on the 21 Oct board, 62 of 82 rows. The long leg
    you BOUGHT decays too, and its decay works against you:

        short put   we are short it, so we GAIN its decay    -theta_short
        long put    we are long it, so we LOSE its decay     +theta_long
        net                                                   theta_long - theta_short

    Both thetas are negative, so the subtraction is what makes the net smaller
    than the short leg: with theta_short -0.17 and theta_long -0.05 the honest
    figure is 0.12/share/day, not 0.17.

    Returns None rather than a zero when anything is missing. A zero reads as
    "this trade earns nothing", which is a claim about the trade; absent means
    we could not compute it. The screen must not conflate the two.
    """
    try:
        if not spot or not dte or dte <= 0 or not short_strike or not short_iv:
            return None
        t = max(int(dte), 1) / 365.0
        th_s = pricer.greeks(float(spot), float(short_strike), t,
                             float(short_iv), "put").theta_per_year / 365.0
        if long_strike is None:
            return round(-th_s, 4)          # naked short: we keep all of it
        if not long_iv or long_iv <= 0:
            return None                      # a spread we cannot price honestly
        th_l = pricer.greeks(float(spot), float(long_strike), t,
                             float(long_iv), "put").theta_per_year / 365.0
        return round(th_l - th_s, 4)
    except Exception:  # noqa: BLE001 — a missing number, never a wrong one
        return None


def _derived_greeks(pricer, spot, strike, dte, iv) -> dict:
    """Theta/gamma/vega for the selected leg, from the row's own inputs.

    Returns {} when any input is missing rather than emitting zeros: a zero
    theta reads as "no decay", which is a statement about the trade, whereas
    absent means "we could not compute it". The row must not invent either.

    theta_per_day is what a seller actually earns per calendar day, per share.
    Multiply by 100 for one contract. vega is per 1 percentage point of IV.
    """
    try:
        if not spot or not strike or not iv or iv <= 0 or not dte or dte <= 0:
            return {}
        g = pricer.greeks(float(spot), float(strike), max(int(dte), 1) / 365.0,
                          float(iv), "put")
        return {
            "theta_per_day": round(g.theta_per_year / 365.0, 4),
            "gamma": round(g.gamma, 6),
            "vega_per_1pct": round(g.vega_per_1pct, 4),
            "model_delta": round(g.delta, 4),
            "greeks_basis": "black_scholes_from_row_iv",
        }
    except Exception:  # noqa: BLE001 — an analysis extra must never break a screen
        return {}


def _wheel_records(rows: list[dict], as_of: str | None) -> list[dict]:
    """Wheel rows in the common shape.

    TIER "failed", not "unproven" (2 Sep 2026). The v3 backtest verdict is DO
    NOT FUND: the 200-SMA trend floor failed and META drew down -71.4%. Fixing
    this screen's INPUTS (open interest, greeks, expiry) made its DATA correct
    and left its STRATEGY result untouched.

    "Unproven" UNDERSTATED that. "Not yet shown to work" and "shown not to work"
    are opposite claims, and a reader deciding what to size needs the second
    one said out loud.

    Blocked rows travel too. A combined screen that shows only winners cannot
    answer "why is nothing eligible today", which is the question a quiet board
    actually raises.
    """
    from ..candidates import Candidate, emit
    # ALT-DATA CONTEXT, never a gate. A cash-secured put is a promise to buy
    # the stock lower, so "are the people who run it buying it with their own
    # money" is the most apt question alternative data can answer here — far
    # more so than on a momentum row. Fetched ONCE for the whole screen, and
    # failure is silent: no board may depend on a third party being up.
    _insiders, _contracts, _sells = {}, {}, {}
    try:
        from ..quiver import insider_buys, insider_sells, gov_contract_surge
        _syms = {str(r.get("symbol", "")).upper() for r in rows}
        _insiders = insider_buys(_syms, within_days=180)
        _contracts = gov_contract_surge(_syms)
        # Showing only buying would mean the alt-data panel could only ever
        # say something encouraging — a bias built into the layout itself.
        _sells = insider_sells(_syms, within_days=90)
    except Exception as exc:  # noqa: BLE001
        log.info("quiver context unavailable: %s", str(exc)[:90])

    out = []
    for c in rows:
        try:
            _sym = str(c.get("symbol", "")).upper()
            _sc = c.get("sigma_context") or {}
            _hc = c.get("history_check") or {}
            _assign_p = _sc.get("assignment_prob_pct")
            _sig_d = _sc.get("strike_sigma_distance")
            _emp_p = _hc.get("breach_pct")
            _emp_depth = _hc.get("median_breach_depth_pct")
            out.append(Candidate(
                symbol=c.get("symbol", ""), strategy="Wheel", tier="failed",
                action="sell put", as_of=as_of or "",
                entry=c.get("ref_close"),
                level=c.get("suggested_strike"), level_label="strike",
                metric=c.get("annualized_yield_pct"), metric_label="%/yr",
                eligible=bool(c.get("eligible")),
                # "clears every gate" next to a tier of "failed" reads as an
                # endorsement, and the owner read it that way: *"what do u mean
                # by wheel faield"*. Both halves are true — the NAME passes
                # today's screen, the STRATEGY lost money in backtest — but on
                # one line the good news wins. So the row now carries the
                # verdict with its numbers, per WHEEL_BACKTEST_GATES_V3.md,
                # pre-registered in f296405 BEFORE the run: G3 full-window CAGR
                # 7.61% against an 8% bar, G4 worst single name META -71.4%
                # against a 40% bar. Recommendation was DO NOT FUND.
                why=((WHEEL_SCREEN_PASS_BUT_FAILED + _fill_caveat(c))
                     if c.get("eligible")
                     else (c.get("blocks") or ["blocked"])[0]),
                provenance=((c.get("provenance") or {}).get("inputs") or []),
                gates=c.get("decision_trace") or [],
                extra={"insider_buys": _insiders.get(_sym),
                       "insider_sells": _sells.get(_sym),
                       # THE NUMBER THE OWNER ASKED TO FILTER ON (24 Sep 2026):
                       # "i shd be able to filter the candidates with good
                       # probability to sell options". Both were already
                       # computed and then buried in a detail panel.
                       #
                       # BOTH travel, never just the model one. The put-overlay
                       # study (SWING_PUT_OVERLAY_GATES_V1) is the reason: the
                       # modelled assignment rate was RIGHT at 8.4%, and the
                       # trade still lost, because assignment landed precisely
                       # on the dips that kept falling. A risk-neutral
                       # probability says how OFTEN; only the history says how
                       # FAR it went when it happened. Ranking on the model
                       # alone reproduces that study's mistake.
                       "assignment_prob_pct": _assign_p,
                       "keep_premium_prob_pct": (
                           None if _assign_p is None else round(100 - _assign_p, 1)),
                       "assignment_empirical_pct": _emp_p,
                       "breach_depth_median_pct": _emp_depth,
                       "strike_sigma_distance": _sig_d,
                       "gov_contracts": _contracts.get(_sym)},
            ))
        except Exception as exc:  # noqa: BLE001 — one bad row must not lose the screen
            log.warning("candidate record skipped for %s: %s", c.get("symbol"), exc)
    return emit(out)


# How many times to try publishing, and how long to wait between tries. The
# screen's work is expensive (82 symbols of IBKR chains, minutes of wall
# clock) and the publish is one HTTP call at the very end of it.
# 10 attempts, 15 s x attempt apart: ~11 minutes. On 13 Nov a 22-minute screen
# ran to completion and then lost its result to a DNS blip that outlasted the
# old 4 x 5 s (~30 s) — the board stayed on Thursday's prices until Monday.
_PUBLISH_ATTEMPTS = int(os.environ.get("TRADEPRO_PUBLISH_ATTEMPTS", "10"))
_PUBLISH_BACKOFF_S = float(os.environ.get("TRADEPRO_PUBLISH_BACKOFF_S", "15"))

#: HARD wall-clock ceiling for ONE publish attempt, DNS lookup included.
#:
#: requests' `timeout` governs connect and read on a SOCKET. It does not
#: govern getaddrinfo, which is a blocking C call the socket layer cannot
#: interrupt — so when DNS itself hangs, `timeout=30` does nothing.
#:
#: Measured on the 23 Oct failure, from the lane's own log:
#:     attempt 1  16:43:04
#:     attempt 2  17:11:20     <- 28 MINUTES for a "5s" backoff
#: Four attempts were supposed to span about half a minute. They spanned
#: thirty-eight, all of it inside the outage, which is why the retry added on
#: 20 Oct did not save the 23 Oct board.
#:
#: The attempt therefore runs in a worker thread and is ABANDONED at this
#: deadline. The thread may still be stuck in getaddrinfo — nothing can fix
#: that — but it no longer holds up the retry, so four attempts now actually
#: span four attempts.
_PUBLISH_ATTEMPT_DEADLINE_S = float(
    os.environ.get("TRADEPRO_PUBLISH_ATTEMPT_DEADLINE_S", "20"))

#: Where a payload goes when it cannot be published at all. A LOCAL file, which
#: this desk's storage policy otherwise forbids (Postgres + S3, never local) —
#: and the exception is the entire point: the only reason we are here is that
#: the network is the thing that failed, so every remote destination is
#: unreachable by definition. This is a crash spool, not storage. Nothing reads
#: it automatically; it exists so a day's work is recoverable by hand instead
#: of destroyed.
_PUBLISH_SPOOL = pathlib.Path.home() / ".tradepro" / "unpublished"


def _drain_spool(url: str, headers: dict) -> int:
    """Publish any board a previous run computed but could not deliver.

    THE SPOOL WAS A MORGUE, NOT A QUEUE. A payload written there stayed there
    until someone noticed and republished it by hand. On 23 Oct 2026 the screen
    computed all 338 names, lost the publish to a DNS outage, spooled the
    result — and the owner read a board dated 21 Oct for two days, with the
    correct one sitting on disk the whole time.

    So the spool is drained at the START of every run, BEFORE the expensive
    work. If the network has recovered since, the board self-heals without
    anyone looking at a log.

    ONLY EVER FORWARD. A spooled payload is published only when it is NEWER
    than what is already live — a stale file must never overwrite a fresher
    board, which is the one way this could do harm. Compared on
    generated_at_utc, the payload's own stamp, not the file's mtime.

    Failures here are logged and swallowed: a spool that cannot drain must not
    stop today's screen from running. Best-effort recovery, never a new way to
    fail.
    """
    if not _PUBLISH_SPOOL.is_dir():
        return 0
    pending = sorted(_PUBLISH_SPOOL.glob("options-candidates-*.json"))
    if not pending:
        return 0

    live_stamp = ""
    try:
        r = requests.get(url, headers=headers, timeout=(5, 20))
        if r.status_code == 200:
            live_stamp = str((r.json() or {}).get("generated_at_utc") or "")
    except Exception as exc:  # noqa: BLE001 — unknown live board, so publish none
        log.warning("spool: cannot read the live board (%s) — leaving %d "
                    "pending file(s) alone rather than risk overwriting a "
                    "fresher one", str(exc)[:80], len(pending))
        return 0

    published = 0
    for f in pending:
        try:
            payload = json.loads(f.read_text())
            stamp = str(payload.get("generated_at_utc") or "")
            if stamp <= live_stamp:
                log.info("spool: %s is not newer than the live board (%s) — "
                         "discarding rather than publishing backwards",
                         f.name, live_stamp[:19])
                f.rename(f.with_suffix(".json.superseded"))
                continue
            resp = requests.post(url, json=payload, headers=headers,
                                 timeout=(5, 60))
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}")
            rows = payload.get("candidates") or []
            log.warning(
                "spool: RECOVERED a board from %s — %d rows, %d eligible, "
                "computed %s. It was lost to a failed publish and is now live.",
                f.name, len(rows), sum(1 for x in rows if x.get("eligible")),
                stamp[:19])
            f.rename(f.with_suffix(".json.published"))
            live_stamp = stamp
            published += 1
        except Exception as exc:  # noqa: BLE001 — never block the screen
            log.warning("spool: could not republish %s (%s) — left in place",
                        f.name, str(exc)[:80])
    return published


def _publish_with_retry(url: str, payload: dict, headers: dict, rows: list):
    """POST the screen, retrying a transient network failure.

    WHY (20 Oct 2026). The screen ran, computed all 82 rows, and then threw the
    entire day away:

        NameResolutionError: Failed to resolve 'tradepro.showsoldprice.com'
        wheel screen: FAILED (exit 1)

    The host was fine either side of it — the Mac's DNS blinked for a moment.
    One unretried POST at the end of a multi-minute job meant a blink cost a
    full trading day's board, and the owner opened a screen showing the
    PREVIOUS run's date. Worse, the digest that would have told them failed on
    the same DNS: the alarm shared the failure mode with the thing it watches.

    So: retry with a linear backoff, and if every attempt fails, spool the
    payload to disk and say so at ERROR before re-raising. The raise is kept
    deliberately — a screen that could not publish has NOT succeeded, and
    swallowing it would turn a visible failure into a silently stale board,
    which is the worse of the two outcomes by a wide margin.
    """
    import concurrent.futures as _cf

    last: Exception | None = None
    for attempt in range(1, max(_PUBLISH_ATTEMPTS, 1) + 1):
        try:
            # (connect, read) explicitly, AND a hard deadline around the whole
            # call — see _PUBLISH_ATTEMPT_DEADLINE_S for why the timeout
            # argument alone is not enough when DNS is what hangs.
            # NOT a `with` block — that was the bug, caught by its own test.
            # ThreadPoolExecutor.__exit__ calls shutdown(wait=True), which
            # JOINS the hung worker on the way out: the deadline fired on time
            # and the context manager then waited for the thread anyway, so
            # the attempt still took as long as the hang. The executor is
            # abandoned explicitly instead.
            _ex = _cf.ThreadPoolExecutor(max_workers=1)
            fut = _ex.submit(requests.post, url, json=payload,
                             headers=headers, timeout=(5, 30))
            try:
                resp = fut.result(timeout=_PUBLISH_ATTEMPT_DEADLINE_S)
                _ex.shutdown(wait=False)
                return resp
            except _cf.TimeoutError:
                # A thread stuck in getaddrinfo cannot be cancelled. Let it
                # leak and move on — the process is short-lived and the
                # alternative is the 28-minute stall this exists to end.
                _ex.shutdown(wait=False)
                raise TimeoutError(
                    f"publish attempt exceeded "
                    f"{_PUBLISH_ATTEMPT_DEADLINE_S:.0f}s (DNS or connect "
                    f"hung — the socket timeout cannot interrupt it)")
            except Exception:
                _ex.shutdown(wait=False)
                raise
        except Exception as exc:  # noqa: BLE001 — retry ANY transport failure
            last = exc
            if attempt < _PUBLISH_ATTEMPTS:
                wait = _PUBLISH_BACKOFF_S * attempt
                log.warning(
                    "publish attempt %d/%d failed (%s) — retrying in %.0fs",
                    attempt, _PUBLISH_ATTEMPTS, exc, wait)
                time.sleep(wait)

    # Every attempt failed. Keep the work.
    spooled = None
    try:
        _PUBLISH_SPOOL.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        spooled = _PUBLISH_SPOOL / f"options-candidates-{stamp}.json"
        spooled.write_text(json.dumps(payload))
    except Exception as spool_exc:  # noqa: BLE001 — never mask the real error
        log.error("could not spool the unpublished payload either: %s", spool_exc)
        spooled = None

    log.error(
        "PUBLISH FAILED after %d attempts — %d candidates (%d eligible) were "
        "computed and are NOT on the board. The desk will show the PREVIOUS "
        "run's date until this is republished. Last error: %s%s",
        _PUBLISH_ATTEMPTS, len(rows), sum(1 for x in rows if x.get("eligible")),
        last,
        f" · payload kept at {spooled}" if spooled else " · payload LOST")
    raise last if last else RuntimeError("publish failed")


def run_screen(symbols: list[str] | None = None) -> dict:
    import ib_insync
    from . import push_to_api as _pta
    from ..paper import market_hours

    # Universe: explicit arg > TRADEPRO_WHEEL_UNIVERSE env (comma-separated,
    # config-driven per feedback_config_driven_no_hardcoding) > curated default.
    env_universe = [s.strip().upper() for s in
                    os.environ.get("TRADEPRO_WHEEL_UNIVERSE", "").split(",") if s.strip()]
    universe = symbols or env_universe or DEFAULT_UNIVERSE
    cfg = OptionsRiskConfig.from_env()   # capital sizing env-tunable (TRADEPRO_WHEEL_*)
    host = os.environ.get("TRADEPRO_IBKR_HOST", "127.0.0.1")
    port = int(os.environ.get("TRADEPRO_IBKR_PORT", "7500"))
    cid = int(os.environ.get("TRADEPRO_IBKR_DATA_CLIENT_ID", "97"))
    try:
        market_open = market_hours.is_open("us_equity", datetime.now(timezone.utc))
    except Exception:  # noqa: BLE001
        market_open = False
    nav_gbp = _fetch_nav_gbp()
    # The REAL book — until today both evaluate() call sites got an empty
    # PortfolioState, leaving the deploy ceiling, position cap and drawdown
    # brakes inert. Fetched once per run and threaded into every candidate.
    portfolio, book = fetch_portfolio_state(nav_gbp)
    if not book["available"]:
        log.warning("portfolio state unavailable: %s", book["reason"])
    else:
        log.info("book: %d open, £%.0f deployed (%s%% of NAV), £%.0f banked losses, symbols %s",
                 book["open_positions"], book["deployed_gbp"],
                 book["deployed_pct_of_nav"], book["realised_loss_gbp"],
                 ", ".join(book["open_symbols"]) or "none")

    # Gateway is now OPTIONAL: chain (G3) and regime (bar cache) no longer
    # need it — only IV-Rank still does (no non-Gateway source for 52w
    # OPTION_IMPLIED_VOLATILITY history exists yet). A degraded run without
    # Gateway still produces real regime + real chain data for every symbol,
    # just permanently BLOCKed on the IV-rank gate — honest, not a crash.
    ib = ib_insync.IB()
    connected = False
    # OAuth-only architecture (owner 9 Aug 2026): the local Gateway is retired —
    # chain via G3, IV via the OAuth iv-daily store. The Gateway tier survives
    # behind an OPT-IN flag for a machine that genuinely runs one; default off
    # so every screen run stops paying a 20s connect timeout + error noise.
    if os.environ.get("TRADEPRO_WHEEL_USE_GATEWAY", "0").strip().lower() in ("1", "true", "yes", "on"):
        try:
            ib.connect(host, port, clientId=cid, timeout=20)
            connected = True
        except Exception as e:  # noqa: BLE001
            log.warning("IBKR Gateway unreachable (%s) — running degraded: "
                        "chain via G3, regime via bar cache, IV-rank via OAuth store", e)
    else:
        log.info("Gateway tier disabled (OAuth-only) — chain via G3, "
                 "IV via OAuth iv-daily store; set TRADEPRO_WHEEL_USE_GATEWAY=1 to re-enable")

    # Previous push → carry-forward map, so a dark-MD run keeps the last
    # priced board (labeled) instead of collapsing to "premium unavailable".
    import requests as _rq
    carry: dict = {}
    _prev: dict | None = None
    try:
        _base, _tok = _pta.load_credentials()
        _prev = _rq.get(f"{_base.rstrip('/')}/api/options/candidates", timeout=15).json()
        carry = build_carry_map(_prev)
        if carry:
            log.info("carry-forward map: %d symbols priced within the age cap", len(carry))
    except Exception as e:  # noqa: BLE001 — no carry is a degraded, not failed, run
        log.warning("carry-forward map unavailable (%s) — dark rows won't carry", e)

    # ── WALL-CLOCK BUDGET ────────────────────────────────────────────────
    #
    # The universe went from 82 names to 642 on 22 Oct 2026, and this loop has
    # never had a deadline. At the 11s/symbol measured in-session that is ~2
    # hours, which is fine for a board read the next morning. At the 75s/symbol
    # measured PRE-OPEN — when G3 cannot read spot and every name burns two 22s
    # retry cycles — it is thirteen hours: past the close, into the next
    # session, publishing a board stamped with the day it started.
    #
    # That is not hypothetical. The capture lane carries MAX_RUN_S because one
    # of its runs took 22 hours and ate a whole day unnoticed. Making this job
    # eight times bigger without the same guard would be repeating that.
    #
    # ON EXPIRY WE PUBLISH WHAT WE HAVE, loudly, rather than nothing. A partial
    # board that says it is partial beats the alternative this desk actually
    # lived through: two consecutive days where the screen ran, failed at the
    # very end, and left the owner reading a board dated 19 Oct.
    # WALL CLOCK, NOT monotonic() — the bug that let a 3-hour budget run for
    # seventeen hours.
    #
    # time.monotonic() does not advance while macOS is asleep, and this Mac
    # sleeps repeatedly through the night (pmset log, 27 Oct: Sleep/DarkWake
    # cycles from 00:06 onward, on battery at 3% charge). So the budget was
    # measuring AWAKE time only. The 27 Oct run started 16:01, finished 08:49
    # the next morning — 16h48m of wall clock, roughly 3h of actual work — and
    # the check never once fired because monotonic() had not reached 3h.
    #
    # That is also the real cause of the publish failures blamed on DNS all
    # week. The run limped across the night and finished in a different
    # network state from the one it started in. Fix the duration and the DNS
    # symptom goes with it.
    budget_s = float(os.environ.get("TRADEPRO_SCREEN_MAX_RUN_S", 3 * 3600))
    #: Per-symbol ceiling — see the note in the loop. Healthy is 16-20s.
    per_symbol_s = float(os.environ.get("TRADEPRO_SCREEN_PER_SYMBOL_S", "90"))
    import concurrent.futures as _cf_mod
    started = _time_mod.time()
    truncated_at = None
    skipped_slow: list[str] = []

    # Recover anything a previous run computed but could not deliver, before
    # spending an hour computing today's. See _drain_spool.
    try:
        _b0, _t0 = _pta.load_credentials()
        if _b0:
            _drain_spool(f"{_b0.rstrip('/')}/api/options/candidates",
                         {"Authorization": f"Bearer {_t0}"} if _t0 else {})
    except Exception as exc:  # noqa: BLE001 — recovery must never block a run
        log.warning("spool drain skipped: %s", str(exc)[:100])

    rows = []
    try:
        for i, sym in enumerate(universe, 1):
            if _time_mod.time() - started > budget_s:
                truncated_at = i - 1
                log.error(
                    "WALL-CLOCK BUDGET REACHED after %.0f min — screened %d of "
                    "%d names and publishing those. The remaining %d are NOT on "
                    "the board and are NOT refusals: they were never reached. "
                    "Raise TRADEPRO_SCREEN_MAX_RUN_S or shrink the universe.",
                    (_time_mod.time() - started) / 60.0, truncated_at,
                    len(universe), len(universe) - truncated_at)
                break
            # ── PER-SYMBOL DEADLINE ──────────────────────────────────────
            #
            # ONE SLOW CHAIN MUST NOT COST THE BOARD. On 30 Oct 2026 three
            # symbols consumed the entire 217-minute budget — DIA ~16 min,
            # EEM ~90, GDX ~92, each on repeated "Read timed out" from the G3
            # chain — and the other 97 names were never looked at. The board
            # published 3 rows and 0 eligible, which the owner reasonably read
            # as the desk being broken.
            #
            # The fetch already has a 30s timeout; 90 minutes means retries
            # compounding across the expiry list, the month, the DTE-band
            # fallback and the spot priming. Rather than chase each site, the
            # cost is capped HERE, where no retry I failed to find can get
            # around it. Measured healthy latency is 16-20s, so 90s is roughly
            # five times headroom and still bounds a pathological run to all
            # 100 names rather than three.
            #
            # The worker is abandoned, not joined — joining it is what the
            # deadline exists to avoid. It leaks a thread that will expire on
            # its own HTTP timeout; a screen that loses 97 names is worse.
            _sym_started = _time_mod.time()
            _ex1 = _cf_mod.ThreadPoolExecutor(max_workers=1)
            try:
                _fut = _ex1.submit(
                    _screen_symbol, ib if connected else None, ib_insync, sym, cfg,
                    market_open, nav_gbp, carry_row=carry.get(sym),
                    portfolio=portfolio, book=book)
                rows.append(_fut.result(timeout=per_symbol_s))
                log.info("screened %s in %.0fs", sym, _time_mod.time() - _sym_started)
            except _cf_mod.TimeoutError:
                # NOT a refusal — it was never assessed. Said plainly so the
                # row is not later read as "this name failed a gate".
                skipped_slow.append(sym)
                log.warning(
                    "%s ABANDONED after %.0fs — the chain did not answer inside "
                    "the per-symbol budget. NOT a refusal: this name was never "
                    "assessed. Continuing so the rest of the board survives.",
                    sym, per_symbol_s)
            finally:
                _ex1.shutdown(wait=False)
    finally:
        if connected:
            ib.disconnect()

    # Every eligible row through the income engine's gates — one definition.
    try:
        income_gates = _apply_income_gates(rows)
    except Exception as exc:  # noqa: BLE001 — said on the payload, and nothing stays eligible unjudged
        income_gates = {"error": f"income engine unavailable — nothing is eligible: {str(exc)[:160]}"}
        for r in rows:
            if r.get("eligible"):
                r["eligible"] = False
                r.setdefault("blocks", []).append("income_rules: the income engine could not judge this row")

    # Crown the single BEST eligible CSP: highest annualised yield, GREEN
    # preferred over YELLOW as a tiebreak. NEVER crown a non-eligible name —
    # if nothing clears every gate, best_symbol is None (no false "best").
    def _rank_key(r: dict) -> tuple:
        regime_rank = 1.0 if r.get("regime") == "GREEN" else 0.0
        return (r.get("annualized_yield_pct") or 0.0, regime_rank)

    eligible_rows = [r for r in rows if r.get("eligible")]
    best = max(eligible_rows, key=_rank_key) if eligible_rows else None
    for r in rows:
        r["is_best"] = bool(best and r["symbol"] == best["symbol"])
    # SHORT-DATED eligibles surface separately and rank BELOW the standard
    # tier (SPEC §1.3): the short tier is an exception path. It may carry
    # the board's only actionable trade (the MRVL case) but never steals ⭐
    # from a standard candidate.
    short_eligible = [r["symbol"] for r in rows
                      if (r.get("short_tier") or {}).get("eligible")]

    data_health = screen_data_health(rows, market_open)
    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "market_open": market_open,
        "gateway_available": connected,
        "candidates": rows,
        "best_symbol": best["symbol"] if best else None,
        "income_gates": income_gates,
        "eligible_count": len(eligible_rows),
        "short_eligible": short_eligible,
        "data_health": data_health,
        # A PARTIAL BOARD MUST SAY SO. None = the whole universe was screened.
        # Without this a truncated run is indistinguishable from a universe
        # that simply got smaller, and "not reached" would read as "refused".
        # Names the chain would not answer for. Reported separately from
        # refusals because they are not the same thing: a refusal is a
        # judgement, this is an absence of one.
        "not_assessed": ({"symbols": skipped_slow, "count": len(skipped_slow),
                          "why": f"the chain did not answer within "
                                 f"{per_symbol_s:.0f}s; these were never assessed "
                                 f"and are NOT refusals"}
                         if skipped_slow else None),
        "truncated": (None if truncated_at is None else {
            "screened": truncated_at,
            "universe": len(universe),
            "not_reached": len(universe) - truncated_at,
            "why": (f"wall-clock budget of {budget_s/3600:.1f}h reached; the "
                    f"remaining names were never screened and are not refusals"),
        }),
        # The book the gates were evaluated against — so a reader can see WHY
        # capital gates fired (or that they could not be enforced at all).
        "book": book,
        # ── Multi-strategy board (owner 13 Aug: "see diff strategy ... we can
        # get into option buying as well, especially around earnings"). The
        # wheel SELLS premium; the straddle scanner BUYS it. Both surface here
        # so one screen answers "what could I do today", each labelled with
        # its own evidence status. Straddle rows are OBSERVATIONAL — their
        # pre-registered gates have not been run.
        "strategies": _strategy_board(rows),
    }
    # Central observability (feedback_central_observability_fail_loud): the
    # run's data-health verdict goes to the run log, so a degraded screen is
    # LOUD in ops — not just discoverable by reading 66 UI rows.
    try:
        from ..run_log import log_run
        log_run(
            "options-screen", "screen",
            "degraded" if data_health["degraded"] else "ok",
            error=(data_health["summary"] if data_health["degraded"] else None),
            summary=(f"{len(rows)} screened, {len(eligible_rows)} eligible, "
                     f"best={best['symbol'] if best else 'none'}; "
                     f"iv_dark={data_health['iv_dark_count']}, "
                     f"no_premium={data_health['no_premium_count']}"),
        )
    except Exception:  # noqa: BLE001 — logging must never fail the screen
        pass
    # Push to the API for the Options tab.
    base, tok = _pta.load_credentials()
    if base and tok:
        _H = {"Authorization": f"Bearer {tok}"}
        r = _publish_with_retry(
            f"{base.rstrip('/')}/api/options/candidates", payload, _H, rows)
        log.info("pushed screen: HTTP %s (%d candidates, %d eligible)",
                 r.status_code, len(rows), sum(1 for x in rows if x["eligible"]))

        # ── PHASE 1: PUBLISH WHERE EVERY OTHER SCREEN PUBLISHES ──────────
        #
        # Owner: "we want a coherant and trustworthy data and not scattered
        # data ... as user i dont have to think many screens".
        #
        # today_setups, swing_candidates, momentum_candidates and
        # post_earnings_puts all publish to /api/ingest/today-setups keyed by
        # universe. This screen went its own way to /api/options/candidates,
        # and `screener/daily_run` never joined at all — which is how two
        # things both called "wheel" came to disagree in the same afternoon
        # (1 Sep 2026: 21 eligible here, 0 in the emailed screener, on
        # different universes with different logic and different data).
        #
        # ADDITIVE ON PURPOSE. /api/options/candidates stays exactly as it is
        # and remains what the Options tab reads, so nothing breaks while the
        # other half of the migration lands. This adds ONE canonical location
        # for "what does the wheel consider a candidate today", which the
        # emailing screener can then read instead of scoring its own.
        #
        # A push failure here must never lose the screen — the real publish
        # above has already succeeded by this point.
        try:
            _art = {
                "kind": "wheel",
                "as_of_utc": payload.get("generated_at_utc"),
                "market_open": payload.get("market_open"),
                "evaluated": len(rows),
                "eligible_count": sum(1 for x in rows if x["eligible"]),
                "candidates": [x for x in rows if x["eligible"]],
                # PHASE 3: the shape every strategy emits. This screen already
                # carries per-input provenance and a full gate trace, so its
                # record is the richest of the four — and it is what the others
                # should grow toward rather than the reverse.
                "candidates_v2": _wheel_records(rows, payload.get("generated_at_utc")),
                "screened": rows,
                "data_health": payload.get("data_health"),
                "evidence": {
                    "gates_file": "quant_engine/options/risk.py::evaluate",
                    "verdict": "PAPER / CANDIDATES FOR MANUAL USE — the v3 "
                               "backtest verdict DO NOT FUND is unchanged by "
                               "this screen's inputs being correct.",
                },
            }
            _r2 = requests.post(
                f"{base.rstrip('/')}/api/ingest/today-setups",
                json={"universe": "wheel", "label": "latest", "artifact": _art},
                headers=_H, timeout=30)
            log.info("pushed wheel -> today-setups/wheel: HTTP %s", _r2.status_code)
        except Exception as _exc:  # noqa: BLE001 — the screen is already published
            log.warning("today-setups/wheel push failed (non-fatal): %s", str(_exc)[:160])
    # Owner alert on the actionable moment: the eligible set changed vs the
    # previous push (_prev was fetched above for the carry map — same snapshot).
    _maybe_send_wheel_email(payload, _prev if isinstance(_prev, dict) else None)
    return payload


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    p = run_screen()
    elig = [c["symbol"] for c in p["candidates"] if c["eligible"]]
    print(f"\nOptions screen: {len(p['candidates'])} screened, {len(elig)} eligible "
          f"(market_open={p['market_open']})")
    if p.get("best_symbol"):
        b = next(c for c in p["candidates"] if c["symbol"] == p["best_symbol"])
        print(f"  ⭐ BEST: {b['symbol']} CSP ${b['suggested_strike']} — "
              f"{b['annualized_yield_pct']}% annualised, {b['regime']}")
    else:
        print("  ⭐ BEST: none — no candidate clears every gate right now")
    for c in p["candidates"]:
        mark = "⭐" if c.get("is_best") else ("✓" if c["eligible"] else "·")
        ivr = f"{c['iv_rank']:.0f}%" if c["iv_rank"] is not None else "n/a"
        yld = f"{c['annualized_yield_pct']:.0f}%/yr" if c.get("annualized_yield_pct") else ""
        print(f"  {mark} {c['symbol']:5} regime={c['regime'] or 'n/a':6} IV-Rank={ivr:>4} {yld:>7} "
              f"{'' if c['eligible'] else '— ' + '; '.join(c['blocks'][:2])}")
    return 0
