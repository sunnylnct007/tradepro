"""Trade-fit panel (options/signals review item 19, 28 Nov 2026).

"The moment I search for a symbol and see its chart it should be obvious if
this is a trade I want to get in — sometimes intraday, sometimes momentum,
sometimes short." Scores ONE symbol against each setup type with arithmetic
only (no LLM): every setup's score is the share of its conditions met, each
condition listed with its number and a tick or a cross; a condition without
data counts as NOT met and says so.

House rules (spec item 19):
  - DISPLAY and ranking only, until each setup's score has its own
    pre-registered gates doc. Nothing here places an order.
  - A setup whose study FAILED shows "no tested edge" and cannot be the best
    fit (evidence table below; settings-kv `trade_fit.evidence` overrides).
  - The portfolio check runs last: a long-side setup on a segment already past
    the sector cap reads BLOCKED with the number.
  - Thresholds live in settings-kv (`trade_fit`), the defaults below are only
    the starting values.
  - The income put spread is NOT rescored here: its condition is the income
    engine's own row for the name (one definition — INCOME_PUT_SPREADS_V1).
    The covered call reads the covered-call manager's own proposal.
"""
from __future__ import annotations

import math
import time
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Optional

VERSION = "TRADE_FIT_V1"

DEFAULTS = {
    "best_fit_min_score": 70,
    "pullback_to_20dma_pct": 2.0,
    "breakout_volume_x": 1.5,
    "resistance_within_pct": 2.0,
    "short_rally_within_pct": 3.0,
    "intraday_gap_pct": 2.0,
    "intraday_rel_volume_x": 1.5,
    "intraday_range_atr_max": 0.8,
    "intraday_min_dollar_volume_usd": 20_000_000,
    "event_horizon_days": 45,
    "csp_max_open": 2,
    "stock_risk_usd": 3000,
    "min_target_gbp": 1000,
    "fx_gbp_per_usd": 0.79,
    "budget_seconds": 240,
    "post_earnings_gap_pct": 4.0,
    "post_earnings_window_sessions": 10,
    "short_history_sessions": 252,
    "iv_max_age_days": 5,
}

# Evidence per setup. status: tested (a passed / live study) | policy (the
# owner's rule, not a study) | failed (study failed → cannot be best fit).
EVIDENCE = {
    "income_put_spread": {"status": "policy", "source": "INCOME_PUT_SPREADS_V1 (pre-registered; forward record building)"},
    "call_spread_resistance": {"status": "failed", "source": "S/R level study v1 — zero edge vs placebo"},
    "covered_call": {"status": "policy", "source": "RISK_GUARDRAILS_V1 §5 (owner's covered-call rule)"},
    "momentum_long": {"status": "tested", "source": "momentum rotation backtest + swing rule OOS (+0.9%/trade)"},
    "intraday": {"status": "failed", "source": "rule 2 gap-down short and rule 7 ORB both failed (14 Nov)"},
    "short": {"status": "failed", "source": "technical shorts v1 / tight-target shorts — none passes (18 Nov)"},
    "cash_secured_put": {"status": "policy", "source": "RISK_GUARDRAILS_V1 (CSP max 2, SPY & QQQ above 50-day)"},
}

LONG_SIDE = {"income_put_spread", "momentum_long", "cash_secured_put"}

LABEL = {
    "income_put_spread": "income put spread", "call_spread_resistance": "call spread at resistance",
    "covered_call": "covered call", "momentum_long": "momentum long", "intraday": "intraday",
    "short": "short", "cash_secured_put": "cash-secured put",
}


def settings(kv: dict | None) -> dict:
    s = dict(DEFAULTS)
    for k, v in ((kv or {}).get("trade_fit") or {}).items():
        if k in s and v is not None:
            s[k] = v
    return s


def evidence(kv: dict | None) -> dict:
    e = {k: dict(v) for k, v in EVIDENCE.items()}
    for k, v in (((kv or {}).get("trade_fit") or {}).get("evidence") or {}).items():
        if k in e and isinstance(v, dict):
            e[k].update(v)
    return e


# ── technicals from settled daily bars ────────────────────────────────────

def _sma(xs: list[float], n: int) -> Optional[float]:
    return sum(xs[-n:]) / n if len(xs) >= n else None


def technicals(df) -> dict:
    """Plain numbers from daily bars (a DataFrame with close/high/low/volume)."""
    if df is None or len(df) < 30:
        return {"error": f"only {0 if df is None else len(df)} daily bars held"}
    c = [float(x) for x in df["close"]]
    h = [float(x) for x in df["high"]] if "high" in df else c
    lo = [float(x) for x in df["low"]] if "low" in df else c
    v = [float(x) for x in df["volume"]] if "volume" in df else []
    last = c[-1]
    trs = [max(h[i] - lo[i], abs(h[i] - c[i - 1]), abs(lo[i] - c[i - 1])) for i in range(1, len(c))]
    lr = [math.log(c[i] / c[i - 1]) for i in range(1, len(c)) if c[i - 1] > 0 and c[i] > 0]
    hv = None
    if len(lr) >= 20:
        tail = lr[-30:]
        m = sum(tail) / len(tail)
        hv = math.sqrt(sum((x - m) ** 2 for x in tail) / (len(tail) - 1)) * math.sqrt(252)
    vol20 = (sum(v[-21:-1]) / 20) if len(v) >= 21 else None
    return {
        "as_of": str(df.index[-1])[:10], "close": last, "sessions": len(c), "bars_from": str(df.index[0])[:10],
        "sma20": _sma(c, 20), "sma50": _sma(c, 50), "sma200": _sma(c, 200),
        "ret63_pct": (last / c[-64] - 1) * 100 if len(c) > 64 else None,
        "high20_prior": max(c[-21:-1]) if len(c) > 21 else None,
        "high60": max(c[-60:]), "low20": min(c[-20:]),
        "atr14": (sum(trs[-14:]) / 14) if len(trs) >= 14 else None,
        "hv30": hv,
        "vol_x20": (v[-1] / vol20) if (vol20 and v) else None,
        "dollar_vol20": (vol20 * last) if vol20 else None,
    }


def _above(t: dict, k: str) -> Optional[bool]:
    return None if t.get(k) is None else t["close"] > t[k]


def _c(label: str, ok: Optional[bool], detail: str) -> dict:
    return {"label": label, "ok": ok, "detail": detail if ok is not None else f"no data — {detail}"}


def _f(x, d=2) -> str:
    return "—" if x is None else f"{x:,.{d}f}"


# ── the setups ────────────────────────────────────────────────────────────

def _score(conds: list[dict]) -> int:
    return round(100 * sum(1 for c in conds if c["ok"] is True) / len(conds)) if conds else 0


def _ceiling(conds: list[dict]) -> int:
    """The score if every UNCHECKED condition came back met. An unchecked
    condition is not a fail: when it is what stands between a setup and the
    threshold, the verdict is UNDECIDED, never "No trade" (29 Nov 2026, agent
    review: PANW read "No trade" at 50/100 — one condition was "not in the
    latest income scan"; checked and met it would have been 75, the best fit)."""
    return round(100 * sum(1 for c in conds if c["ok"] is not False) / len(conds)) if conds else 0


def vol_read(iv_row: dict | None, hv30: float | None, today: date, max_age_days: int) -> dict:
    """Implied vs realised for ONE name, from the daily implied-vol store
    (/api/options/iv-daily — IBKR's 30-day implied vol, field 7283, or the ATM
    chain capture). Realised = our own HV30 from the golden bars, so the ratio
    and the HV30 shown elsewhere on the panel are the same number.

    29 Nov 2026: trade fit read IV only from the income scan's row, so for any
    name outside the scan "implied vol above realised" was blank — and the
    review agent assumed PANW's options were rich off HV30 67%, while the store
    held IV 59.6% on 27 Nov: implied BELOW realised. A stale reading (older than
    max_age_days) is shown with its date and never used as current."""
    if not iv_row or iv_row.get("iv") is None:
        return {"iv": None, "hv30": hv30, "iv_hv": None, "as_of": None, "source": None, "current": False,
                "detail": "no implied-vol reading in the store"}
    as_of = str(iv_row.get("trade_date") or "")[:10]
    try:
        age = (today - date.fromisoformat(as_of)).days
    except ValueError:
        age = None
    iv = float(iv_row["iv"])
    ratio = round(iv / hv30, 2) if hv30 else None
    current = age is not None and age <= max_age_days
    return {"iv": round(iv, 4), "hv30": None if hv30 is None else round(hv30, 4), "iv_hv": ratio, "as_of": as_of,
            "source": iv_row.get("source"), "current": current, "age_days": age,
            "detail": (f"IV {iv * 100:.1f}% vs HV30 {hv30 * 100:.1f}% = {ratio}× ({as_of}, {iv_row.get('source')})"
                       if hv30 else f"IV {iv * 100:.1f}% ({as_of}); no HV30")
                      + ("" if current else f" — STALE, {age} days old")}


def score_symbol(sym: str, *, tech: dict, etf: str, etf_tech: dict, spy_tech: dict, qqq_tech: dict,
                 intraday: dict | None, events: list[dict], book: dict, income_row: dict | None,
                 covered_call: dict | None, segment: str | None, segment_share_pct: float | None,
                 cap_pct: float | None, want_flag: str, kv: dict | None, today: date,
                 last_print: dict | None = None, iv_row: dict | None = None) -> dict:
    """Every setup's conditions, score, evidence and block for one symbol.

    book: {"shares": float, "short_put_open": bool, "naked_short_puts": int,
           "cash_available_usd": float|None, "cash_reserve_usd": float|None}
    """
    s = settings(kv)
    ev = evidence(kv)
    sym = sym.upper()
    out = {"symbol": sym, "version": VERSION, "as_of": tech.get("as_of"), "sector_etf": etf, "segment": segment}
    if tech.get("error"):
        out.update({"error": tech["error"], "setups": [], "best_fit": None,
                    "banner": f"{sym}: not scored — {tech['error']}"})
        return out
    px = tech["close"]
    # HISTORY DEPTH beside every number (agent feedback 28 Nov, item 12):
    # names listed in 2025–26 have a year or less of bars; a 200-day read on
    # them is thin, and the panel says so.
    out["history"] = {"sessions": tech.get("sessions"), "bars_from": tech.get("bars_from"),
                      "short": (tech.get("sessions") or 0) < int(s["short_history_sessions"])}
    # POST-EARNINGS GAP-UP (item 11): EARNINGS_POP_FADE_V1 (#500) FAILED —
    # after a ≥4% gap-up with the sector below its 50-day the stock was lower
    # 5 days later only 34% of the time. A pop is never a reason to short or
    # to sell a call spread.
    pop = None
    if last_print and last_print.get("gap_pct") is not None and last_print["gap_pct"] >= float(s["post_earnings_gap_pct"]) \
            and last_print.get("sessions_since") is not None \
            and last_print["sessions_since"] <= int(s["post_earnings_window_sessions"]):
        pop = (f"post-earnings gap-up {last_print['gap_pct']:+.1f}% on {last_print.get('date')} — fading it failed "
               f"its pre-registered study (EARNINGS_POP_FADE_V1: lower 5 days later only 34%)")
    out["post_earnings"] = last_print
    # Raw numbers for the daily analysis pack (review item 18): the agent reads
    # them, it never recomputes them from broker calls.
    _r = lambda x, d=2: None if x is None else round(float(x), d)  # noqa: E731
    out["tech"] = {"close": _r(px), "sma20": _r(tech.get("sma20")), "sma50": _r(tech.get("sma50")), "sma200": _r(tech.get("sma200")),
                   "ret63_pct": _r(tech.get("ret63_pct"), 1), "atr14": _r(tech.get("atr14")), "hv30": _r(tech.get("hv30"), 3),
                   "vol_x20": _r(tech.get("vol_x20"), 2), "high60": _r(tech.get("high60")), "low20": _r(tech.get("low20"))}
    vol = vol_read(iv_row, tech.get("hv30"), today, int(s["iv_max_age_days"]))
    out["vol"] = vol
    ab50, ab200 = _above(tech, "sma50"), _above(tech, "sma200")
    sector_ok = _above(etf_tech, "sma50") if not etf_tech.get("error") else None
    spy200 = _above(spy_tech, "sma200") if not spy_tech.get("error") else None
    spy50, qqq50 = _above(spy_tech, "sma50"), _above(qqq_tech, "sma50")
    rs = (tech["ret63_pct"] - etf_tech["ret63_pct"]) if (tech.get("ret63_pct") is not None and etf_tech.get("ret63_pct") is not None) else None
    out["tech"]["rs63_vs_etf_pts"] = None if rs is None else round(rs, 1)
    out["sector_regime"] = {"etf": etf, "close": None if etf_tech.get("error") else round(etf_tech["close"], 2),
                            "above_50d": sector_ok, "above_200d": None if etf_tech.get("error") else _above(etf_tech, "sma200"),
                            "ret63_pct": None if etf_tech.get("ret63_pct") is None else round(etf_tech["ret63_pct"], 1)}
    horizon = today + timedelta(days=int(s["event_horizon_days"]))
    earn = [e for e in events if str(e.get("kind")) == "earnings" and str(e.get("on", "")) <= horizon.isoformat()]
    no_event = _c(f"no earnings inside {s['event_horizon_days']} days", not earn,
                  f"earnings {earn[0]['on']}" if earn else "none dated")
    shares = float(book.get("shares") or 0)
    trend = _c("above the 50- and 200-day", (ab50 and ab200) if (ab50 is not None and ab200 is not None) else None,
               f"close {_f(px)} vs 50-day {_f(tech.get('sma50'))} / 200-day {_f(tech.get('sma200'))}")
    sector = _c(f"sector gate ({etf} above its 50-day)", sector_ok,
                f"{etf} {_f(etf_tech.get('close'))} vs 50-day {_f(etf_tech.get('sma50'))}")

    setups: dict[str, dict] = {}

    # income put spread — the engine's own row is the condition
    if income_row is None:
        eng = _c("income engine passes the name", None, "not in the latest income scan")
    elif income_row.get("reasons") or income_row.get("rejected"):
        r = income_row.get("reasons") or income_row.get("rejected")
        eng = _c("income engine passes the name", False, "rejected: " + "; ".join(map(str, r))[:160])
    else:
        eng = _c("income engine passes the name", True,
                 f"{income_row.get('expiry')} {income_row.get('short_strike')}/{income_row.get('long_strike')}P credit {income_row.get('credit_mid')}")
    setups["income_put_spread"] = {"conditions": [trend, sector, eng, no_event]}

    # call spread at resistance
    near_res = None if tech.get("high60") is None else (px >= tech["high60"] * (1 - s["resistance_within_pct"] / 100) or ab50 is False)
    ivhv = (income_row or {}).get("iv_hv_ratio")
    ivhv_detail = f"IV/HV {ivhv} (income scan)" if ivhv is not None else None
    if ivhv is None and vol["current"] and vol["iv_hv"] is not None:
        ivhv, ivhv_detail = vol["iv_hv"], vol["detail"]
    uncovered = (covered_call or {}).get("uncovered_shares", shares)
    setups["call_spread_resistance"] = {"conditions": [
        _c("at a 60-day high or below the 50-day", near_res, f"close {_f(px)}, 60-day high {_f(tech.get('high60'))}, 50-day {_f(tech.get('sma50'))}"),
        _c("implied vol above realised", None if ivhv is None else ivhv > 1.0, ivhv_detail or vol["detail"]),
        _c("not a name held long without cover", not (shares > 0 and (uncovered or 0) >= 100), f"{shares:g} shares, {uncovered or 0:g} uncovered"),
        no_event]}

    # covered call — only when shares are held; the manager's proposal decides the strike
    if shares >= 100:
        st = (covered_call or {}).get("status")
        live_i = intraday if (intraday and intraday.get("live", True)) else None
        up = (live_i or {}).get("day_pct")
        above = (live_i or {}).get("above_vwap")
        setups["covered_call"] = {"conditions": [
            _c("an uncovered 100-share lot", (uncovered or 0) >= 100, f"{uncovered or 0:g} uncovered of {shares:g}"),
            _c("up on the day and above VWAP", None if (up is None or above is None) else (up > 0 and above),
               f"{_f(up, 1)}% on the day, {'above' if above else 'below'} VWAP {_f((live_i or {}).get('vwap'))}" if up is not None
               else ((f"5-minute bars stop at {intraday.get('session')} — the last session was {intraday.get('last_market_session')}"
                      if intraday.get("store_behind") else f"market closed — last session {intraday.get('session')}")
                     if intraday else "5-minute bars for today")),
            _c("a 0.20–0.30Δ strike clear of events", None if st is None else st in ("PROPOSE", "WAIT"),
               (covered_call or {}).get("ticket") or "; ".join((covered_call or {}).get("why") or []) or "covered-call manager row")]}

    # momentum / swing long
    pull = None if tech.get("sma20") is None else abs(px / tech["sma20"] - 1) * 100 <= s["pullback_to_20dma_pct"]
    brk = None if (tech.get("high20_prior") is None or tech.get("vol_x20") is None) else (px > tech["high20_prior"] and tech["vol_x20"] >= s["breakout_volume_x"])
    entry_ok = (pull or brk) if (pull is not None or brk is not None) else None
    setups["momentum_long"] = {"conditions": [
        trend,
        _c("63-day return positive", None if tech.get("ret63_pct") is None else tech["ret63_pct"] > 0, f"{_f(tech.get('ret63_pct'), 1)}%"),
        _c(f"relative strength vs {etf} positive", None if rs is None else rs > 0, f"{_f(rs, 1)} pts over 63 days"),
        _c("pullback to the 20-day or breakout on volume", entry_ok,
           f"{_f((px / tech['sma20'] - 1) * 100 if tech.get('sma20') else None, 1)}% from the 20-day; volume ×{_f(tech.get('vol_x20'), 1)} vs 20-day"),
        sector,
        _c("market gate (SPY above its 200-day)", spy200, f"SPY {_f(spy_tech.get('close'))} vs 200-day {_f(spy_tech.get('sma200'))}")]}

    # intraday — only a LIVE session is read; a closed one is not today
    iday = intraday or {}
    if iday and not iday.get("live", True):
        if iday.get("store_behind"):
            closed = (f"5-minute bars stop at {iday.get('session')} — the last session was "
                      f"{iday.get('last_market_session')}; the 5-minute store is behind")
        else:
            closed = f"market closed — last session {iday.get('session')}"
        iday = {"closed": closed}
    gap, rvol, mins = iday.get("gap_pct"), iday.get("rel_volume"), iday.get("minutes_since_open")
    rng = iday.get("range")
    setups["intraday"] = {"conditions": [
        _c(f"gap ≥ {s['intraday_gap_pct']}%", None if gap is None else abs(gap) >= s["intraday_gap_pct"], f"gap {_f(gap, 1)}%"),
        _c(f"relative volume ≥ ×{s['intraday_rel_volume_x']} (same time of day)", None if rvol is None else rvol >= s["intraday_rel_volume_x"], f"×{_f(rvol, 1)}"),
        _c("price on the gap's side of VWAP", None if (gap is None or iday.get("above_vwap") is None) else ((gap > 0) == bool(iday["above_vwap"])),
           iday.get("closed") or (f"{'above' if iday.get('above_vwap') else 'below'} VWAP {_f(iday.get('vwap'))}" if iday else "5-minute bars for today")),
        _c("ATR room left in the day's range", None if (rng is None or tech.get("atr14") is None) else rng <= s["intraday_range_atr_max"] * tech["atr14"],
           f"range {_f(rng)} vs ATR14 {_f(tech.get('atr14'))}"),
        _c("liquid (20-day dollar volume)", None if tech.get("dollar_vol20") is None else tech["dollar_vol20"] >= s["intraday_min_dollar_volume_usd"],
           f"${_f((tech.get('dollar_vol20') or 0) / 1e6, 0)}M a day"),
        _c("past the first 15 minutes", None if mins is None else mins >= 15, f"{mins} minutes since the open" if mins is not None else (iday.get("closed") or "session not open"))]}

    if iday.get("closed"):
        for c in setups["intraday"]["conditions"]:
            c["ok"], c["detail"] = None, f"no data — {iday['closed']}"

    # short
    rally = None if tech.get("sma50") is None else (ab50 is False and px >= tech["sma50"] * (1 - s["short_rally_within_pct"] / 100))
    setups["short"] = {"conditions": [
        _c("below the 50- and 200-day", (ab50 is False and ab200 is False) if (ab50 is not None and ab200 is not None) else None,
           f"close {_f(px)} vs 50-day {_f(tech.get('sma50'))} / 200-day {_f(tech.get('sma200'))}"),
        _c(f"relative strength vs {etf} negative", None if rs is None else rs < 0, f"{_f(rs, 1)} pts over 63 days"),
        _c(f"sector gate failing ({etf} below its 50-day)", None if sector_ok is None else not sector_ok, sector["detail"]),
        _c("rallying into resistance (within 3% under the 50-day)", rally, f"close {_f(px)} vs 50-day {_f(tech.get('sma50'))}")]}

    # cash-secured put
    cash, reserve = book.get("cash_available_usd"), book.get("cash_reserve_usd") or 0
    need = px * 100
    setups["cash_secured_put"] = {"conditions": [
        _c("want-to-own flag", want_flag == "want", f"flag: {want_flag}"),
        _c("market not in a downtrend (SPY & QQQ above 50-day)", (spy50 and qqq50) if (spy50 is not None and qqq50 is not None) else None,
           f"SPY {'above' if spy50 else 'below'}, QQQ {'above' if qqq50 else 'below'} the 50-day"),
        _c("cash covers the assignment above the reserve", None if cash is None else (cash - reserve) >= need,
           f"free ${_f((cash or 0) - reserve, 0)} vs ${_f(need, 0)} for 100 shares" if cash is not None else "risk_guardrails.cash_available_usd unset"),
        _c(f"fewer than {s['csp_max_open']} cash-secured puts open", int(book.get("naked_short_puts") or 0) < int(s["csp_max_open"]),
           f"{int(book.get('naked_short_puts') or 0)} open")]}

    # blocks, evidence, scores
    over_cap = segment_share_pct is not None and cap_pct is not None and segment_share_pct > cap_pct
    rows = []
    for k, st in setups.items():
        conds = st["conditions"]
        blocked = None
        if k == "short" and (shares > 0 or book.get("short_put_open")):
            blocked = "shares held" if shares > 0 else "a short put is open on the name"
        elif k in ("short", "call_spread_resistance") and pop:
            blocked = pop
        elif k in LONG_SIDE and over_cap:
            blocked = f"{segment} {segment_share_pct:.0f}% of the book's gross long, cap {cap_pct:.0f}%"
        e = ev.get(k) or {"status": "policy", "source": "—"}
        rows.append({"setup": k, "label": LABEL[k], "score": _score(conds), "conditions": conds,
                     "ceiling": _ceiling(conds), "unchecked": [c["label"] for c in conds if c["ok"] is None],
                     "blocked": blocked, "evidence": e, "can_be_best_fit": e["status"] != "failed" and not blocked})
    rows.sort(key=lambda r: -r["score"])
    best = next((r for r in rows if r["can_be_best_fit"] and r["score"] >= s["best_fit_min_score"]), None)
    out["setups"] = rows
    out["best_fit"] = best["setup"] if best else None
    # UNDECIDED: no setup clears the bar on what was checked, but one could
    # once its unchecked conditions are read. Named, with what to check.
    und = None if best else next((r for r in rows if r["can_be_best_fit"] and r["unchecked"]
                                  and r["ceiling"] >= s["best_fit_min_score"]), None)
    out["undecided"] = None if und is None else {
        "setup": und["setup"], "score": und["score"], "ceiling": und["ceiling"],
        "unchecked": [f"{c['label']} ({c['detail'].removeprefix('no data — ')})" for c in und["conditions"] if c["ok"] is None]}
    out["maths"] = trade_maths(best["setup"], tech, s, income_row=income_row, covered_call=covered_call, vol=vol) if best else None

    def tag(r):
        if r["blocked"]:
            return f"{r['label']}: blocked ({r['blocked']})"
        n = len(r["unchecked"])
        return (f"{r['label']} {r['score']}" + (" (no tested edge)" if r["evidence"]["status"] == "failed" else "")
                + (f" ({n} unchecked)" if n and r["evidence"]["status"] != "failed" else ""))
    if best:
        lead = f"Best fit: {LABEL[best['setup']]} {best['score']}/100"
    elif und:
        lead = (f"Undecided: {und['label']} {und['score']}/100 — {und['ceiling']} if "
                + "; ".join(out["undecided"]["unchecked"]) + " checks out")
    else:
        lead = "No trade"
    shown = best or und
    others = [r for r in rows if not shown or r["setup"] != shown["setup"]]
    # every BLOCKED setup is named; the unblocked ones fill the line by score
    rest = [tag(r) for r in others if not r["blocked"]][:4] + [tag(r) for r in others if r["blocked"]]
    gate = f" · gate: BLOCKED — {segment} {segment_share_pct:.0f}% of book, cap {cap_pct:.0f}%" if over_cap else ""
    out["banner"] = f"{lead} · " + " · ".join(rest) + gate
    return out


def trade_maths(setup: str, tech: dict, s: dict, *, income_row: dict | None, covered_call: dict | None,
                vol: dict | None = None) -> dict:
    """Entry, closing-level stop, target, reward:risk, expected move, size,
    max loss and the £1k-minimum check — for the best-fit setup."""
    px = tech["close"]
    hv = tech.get("hv30")
    exp_move = round(px * hv * math.sqrt(21 / 252), 2) if hv else None
    base = {"expected_move_1m": exp_move, "expected_move_basis": "HV30 × √(21/252) — realised, not implied"}
    if vol and vol.get("current") and vol.get("iv"):
        # What the OPTIONS price as a 1-month move, beside what the stock did.
        base["expected_move_1m_implied"] = round(px * vol["iv"] * math.sqrt(21 / 252), 2)
        base["expected_move_implied_basis"] = f"IV {vol['iv'] * 100:.1f}% × √(21/252) ({vol['as_of']})"
    if setup in ("income_put_spread",) and income_row:
        return {**base, "kind": "option", "ticket": f"{income_row.get('expiry')} {income_row.get('short_strike')}/{income_row.get('long_strike')}P",
                "credit": income_row.get("credit_mid"), "max_loss_gbp": income_row.get("max_loss_gbp"),
                "note": "sized by the income engine (its row is the one definition)"}
    if setup == "covered_call" and covered_call:
        return {**base, "kind": "option", "ticket": covered_call.get("ticket"), "note": "from the covered-call manager"}
    if setup in ("momentum_long", "cash_secured_put"):
        stop = min(x for x in (tech.get("sma50"), tech.get("low20")) if x is not None) if (tech.get("sma50") or tech.get("low20")) else None
        if stop is None or stop >= px:
            return {**base, "kind": "stock", "entry": px, "stop": stop, "note": "no closing level below the entry"}
        risk = px - stop
        target = tech["high60"] if tech.get("high60") and tech["high60"] > px + risk else px + 2 * risk
        shares = math.floor(float(s["stock_risk_usd"]) / risk)
        reward_usd = shares * (target - px)
        reward_gbp = reward_usd * float(s["fx_gbp_per_usd"])
        return {**base, "kind": "stock", "entry": round(px, 2), "stop_close": round(stop, 2), "target": round(target, 2),
                "reward_risk": round((target - px) / risk, 2), "shares": shares, "max_loss_usd": round(shares * risk, 0),
                "reward_gbp": round(reward_gbp, 0), "clears_min_target": reward_gbp >= float(s["min_target_gbp"]),
                "sizing": f"${s['stock_risk_usd']:,} risk per trade (settings-kv trade_fit.stock_risk_usd)"}
    return base


def last_print_gap(report_date: str | None, df) -> dict | None:
    """The most recent print's gap: open after the report vs the close before
    it (an AMC print gaps the next session; BMO the same session — taking the
    first session whose open is after the report date's close covers both by
    measuring the larger of the two candidate gaps)."""
    if not report_date or df is None or len(df) < 3:
        return None
    try:
        d = str(report_date)[:10]
        idx = [str(x)[:10] for x in df.index]
        if d not in idx:
            after = [i for i, x in enumerate(idx) if x > d]
            if not after:
                return None
            i = after[0]
        else:
            i = idx.index(d)
        o, c = df["open"] if "open" in df else df["close"], df["close"]
        gaps = []
        if i >= 1:
            gaps.append(float(o.iloc[i]) / float(c.iloc[i - 1]) - 1)            # BMO: same session
        if i + 1 < len(df):
            gaps.append(float(o.iloc[i + 1]) / float(c.iloc[i]) - 1)            # AMC: next session
        if not gaps:
            return None
        g = max(gaps, key=abs) * 100
        return {"date": d, "gap_pct": round(g, 2), "sessions_since": len(df) - 1 - i}
    except Exception:  # noqa: BLE001
        return None


# ── intraday read from the 5-minute store ─────────────────────────────────

def intraday_read(sym: str, *, load=None, now: datetime | None = None) -> dict | None:
    """Today's session from the golden 5-minute store: day %, VWAP, gap,
    range, relative volume at the same time of day (vs the prior 5 sessions),
    minutes since the open. None when the store holds no bars for a session."""
    try:
        if load is None:
            from .daily_bars import load_bars as load
        m5 = load(sym, "5m", lookback_days=10)
        if m5 is None or len(m5) < 3:
            return None
        et = m5.index.tz_convert("America/New_York")
        days = sorted(set(et.date))
        sess = days[-1]
        mask = [d == sess for d in et.date]
        day = m5[mask]
        prior = m5[[d == days[-2] for d in et.date]] if len(days) > 1 else None
        if len(day) < 2 or prior is None or not len(prior):
            return None
        px = day["close"].astype(float)
        vol = day["volume"].astype(float) if "volume" in day else None
        vwap = float((px * vol).sum() / vol.sum()) if vol is not None and float(vol.sum()) > 0 else float(px.mean())
        last, prev_close = float(px.iloc[-1]), float(prior["close"].iloc[-1])
        t_last = et[mask][-1]
        cut = t_last.hour * 60 + t_last.minute
        rvol = None
        if vol is not None:
            past = []
            for d in days[-6:-1]:
                sel = [(x.date() == d and x.hour * 60 + x.minute <= cut) for x in et]
                past.append(float(m5[sel]["volume"].sum()))
            avg = sum(past) / len(past) if past else 0
            rvol = round(float(vol.sum()) / avg, 2) if avg > 0 else None
        from zoneinfo import ZoneInfo
        now_et = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/New_York"))
        live = sess == now_et.date() and (9 * 60 + 30) <= now_et.hour * 60 + now_et.minute < 16 * 60
        # THE STORE'S LAST DAY IS NOT THE MARKET'S (29 Nov 2026, agent: "it
        # says the last session was 23 November, when it was 27 November").
        # Compare with the exchange calendar and say when the store is behind.
        try:
            from .income_spreads import last_settled_session
            settled = last_settled_session((now or datetime.now(timezone.utc)).astimezone(timezone.utc))
        except Exception:  # noqa: BLE001
            settled = None
        behind = bool(settled and not live and sess < settled)
        return {"session": str(sess), "as_of": day.index[-1].isoformat(), "live": bool(live),
                "last_market_session": str(settled) if settled else None, "store_behind": behind,
                "day_pct": round((last / prev_close - 1) * 100, 2), "vwap": round(vwap, 2), "above_vwap": bool(last > vwap),
                "gap_pct": round((float(day["open"].iloc[0]) / prev_close - 1) * 100, 2) if "open" in day else None,
                "range": round(float(day["high"].max()) - float(day["low"].min()), 2) if "high" in day else None,
                "rel_volume": rvol, "minutes_since_open": max(0, cut - (9 * 60 + 30) + 5)}
    except Exception:  # noqa: BLE001 — absent bars read as None, never a guess
        return None


# ── the runner: many symbols, a time budget, held names first ────────────

def build(symbols: list[str], *, kv: dict | None, held_first: list[str], bars_for: Callable[[str], object],
          intraday_for: Callable[[str], Optional[dict]], events_for: Callable[[str], list[dict]],
          etf_for: Callable[[str], str], book_for: Callable[[str], dict], income_rows: dict[str, dict],
          covered_calls: dict[str, dict], segment_for: Callable[[str], Optional[str]],
          segment_share: dict[str, float], cap_pct: float | None, want_for: Callable[[str], str],
          today: date | None = None, clock=time.monotonic,
          last_print_for: Callable[[str, object], Optional[dict]] | None = None,
          iv_for: Callable[[str], Optional[dict]] | None = None) -> dict:
    s = settings(kv)
    today = today or date.today()
    t0 = clock()
    order = list(dict.fromkeys([x.upper() for x in held_first] + [x.upper() for x in symbols]))
    tech_cache: dict[str, dict] = {}
    df_cache: dict[str, object] = {}

    def tech(sym: str) -> dict:
        if sym not in tech_cache:
            df_cache[sym] = bars_for(sym)
            tech_cache[sym] = technicals(df_cache[sym])
        return tech_cache[sym]

    scored, skipped = {}, []
    for sym in order:
        if clock() - t0 > float(s["budget_seconds"]):
            skipped.append(sym)
            continue
        try:
            etf = etf_for(sym)
            seg = segment_for(sym)
            scored[sym] = score_symbol(
                sym, tech=tech(sym), etf=etf, etf_tech=tech(etf), spy_tech=tech("SPY"), qqq_tech=tech("QQQ"),
                intraday=intraday_for(sym), events=events_for(sym), book=book_for(sym), income_row=income_rows.get(sym),
                covered_call=covered_calls.get(sym), segment=seg, segment_share_pct=segment_share.get(seg) if seg else None,
                cap_pct=cap_pct, want_flag=want_for(sym), kv=kv, today=today,
                last_print=last_print_for(sym, df_cache.get(sym)) if last_print_for else None,
                iv_row=iv_for(sym) if iv_for else None)
        except Exception as exc:  # noqa: BLE001 — one name's failure is named, never hidden
            scored[sym] = {"symbol": sym, "error": f"{exc}"[:200], "setups": [], "best_fit": None,
                           "banner": f"{sym}: not scored — {str(exc)[:120]}"}
    return {"version": VERSION, "as_of_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "settings": s, "symbols": scored, "skipped_over_budget": skipped,
            "counts": {"scored": len(scored), "skipped": len(skipped),
                       "best_fit": sum(1 for r in scored.values() if r.get("best_fit"))},
            "placed_orders": 0,
            "how": "each setup's score = share of its conditions met (no data counts as not met); a setup whose study "
                   "failed cannot be the best fit; long-side setups on a segment past the sector cap read BLOCKED; "
                   "display and ranking only until each setup has its own pre-registered gates doc"}
