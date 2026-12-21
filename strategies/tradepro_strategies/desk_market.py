"""The desk's market light and the watchlist momentum top 10 (owner's note, 21 Dec 2026).

Display only, labelled "not proven": neither has been tested as a rule. The
four-asset core ignores the light.

THE LIGHT, once each evening on the last close:
  GREEN  SPY and QQQ both close above their 200-day, QQQ above its 50-day, VIX
         not up more than 30% in 5 sessions, and more than 50% of S&P 500
         members above their 50-day.
  AMBER  SPY and QQQ above their 200-day but another GREEN condition fails, or
         the macro regime (get_macro_regime) is not GREEN.
  RED    SPY or QQQ closes below its 200-day, or VIX is up more than 30% in 5
         sessions.
An input that could not be read never counts as passed: the light is then
NOT KNOWN, unless a RED condition already holds.

THE TOP 10: the names on the desk's two lists (held in TradePro settings, not
read from IBKR), funds left out, ranked by the momentum engine's own score: the
mean of the 3-, 6- and 12-month returns.
"""
from __future__ import annotations

BOARD = "desk-market"
LABEL = "not proven"
GREEN, AMBER, RED, UNKNOWN = "GREEN", "AMBER", "RED", "NOT KNOWN"
VIX_RISE_PCT = 30.0
VIX_SESSIONS = 5
BREADTH_LINE_PCT = 50.0
RED_LINE = "no full-size new buys; no new cash-secured puts"
LOOKBACKS = (63, 126, 252)                       # the momentum engine's own (momentum_rotation.Params.lookbacks)
TOP_N = 10


def _n(x: float) -> str:
    return f"{x:,.2f}"


def average_line(closes: list[float], n: int) -> dict | None:
    """One close against its n-day average, and the close that would flip it on
    the next session: X is above the new average when X > (sum of the last n-1 closes) / (n-1)."""
    if len(closes) < n:
        return None
    c, avg = closes[-1], sum(closes[-n:]) / n
    return {"close": round(c, 2), "average": round(avg, 2), "above": c > avg, "flip_close": round(sum(closes[-(n - 1):]) / (n - 1), 2)}


def vix_line(closes: list[float]) -> dict | None:
    """VIX against its close 5 sessions ago, and the close that would put it more than 30% up on the next session."""
    if len(closes) < VIX_SESSIONS + 1:
        return None
    c, ref = closes[-1], closes[-1 - VIX_SESSIONS]
    return {"close": round(c, 2), "close_5_sessions_ago": round(ref, 2), "change_pct": round((c / ref - 1) * 100, 1),
            "spiked": c > ref * (1 + VIX_RISE_PCT / 100), "flip_close": round(closes[-VIX_SESSIONS] * (1 + VIX_RISE_PCT / 100), 2)}


def breadth(above: int, counted: int, members: int) -> dict | None:
    """Share of S&P 500 members above their 50-day, over the members with bars. None under 400 counted."""
    if counted < 400:
        return None
    return {"pct": round(100 * above / counted, 1), "above": above, "counted": counted, "members": members}


def light(spy: list[float] | None, qqq: list[float] | None, vix: list[float] | None, breadth_: dict | None,
          macro: str | None, *, notes: dict[str, str] | None = None) -> dict:
    """The light and every input beside it. `macro`: "GREEN" | "AMBER" | "RED" | None (not read).
    `notes`: why an input is missing, by input key."""
    notes = notes or {}
    s200, q200, q50, v = average_line(spy or [], 200), average_line(qqq or [], 200), average_line(qqq or [], 50), vix_line(vix or [])
    rows = []

    def avg_row(key, name, days, a, to_when_lost, to_when_won):
        if a is None:
            return rows.append({"input": key, "read": False, "note": notes.get(key) or f"{name} closes not read"})
        rows.append({"input": key, "read": True, "passes": a["above"],
                     "value": f"{name} {_n(a['close'])}, {'above' if a['above'] else 'below'} its {days}-day ({_n(a['average'])})",
                     "flip": (f"{name} close < {_n(a['flip_close'])} → {to_when_lost}" if a["above"]
                              else f"{name} close > {_n(a['flip_close'])} → {to_when_won}"),
                     **a})
    avg_row("spy_200d", "SPY", 200, s200, "red", "out of red")
    avg_row("qqq_200d", "QQQ", 200, q200, "red", "out of red")
    avg_row("qqq_50d", "QQQ", 50, q50, "amber", "can be green")
    if v is None:
        rows.append({"input": "vix_5_sessions", "read": False, "note": notes.get("vix_5_sessions") or "VIX closes not read"})
    else:
        rows.append({"input": "vix_5_sessions", "read": True, "passes": not v["spiked"],
                     "value": f"VIX {_n(v['close'])}, {v['change_pct']:+.1f}% in 5 sessions (the line is +{VIX_RISE_PCT:g}%)",
                     "flip": (f"VIX close < {_n(v['flip_close'])} → out of red" if v["spiked"] else f"VIX close > {_n(v['flip_close'])} → red"), **v})
    if breadth_ is None:
        rows.append({"input": "breadth_50d", "read": False, "note": notes.get("breadth_50d") or "breadth not read"})
    else:
        rows.append({"input": "breadth_50d", "read": True, "passes": breadth_["pct"] > BREADTH_LINE_PCT,
                     "value": f"{breadth_['pct']:.1f}% of S&P 500 members above their 50-day ({breadth_['above']} of {breadth_['counted']} "
                              f"with bars; {breadth_['members']} members). The line is {BREADTH_LINE_PCT:g}%",
                     "flip": None, **breadth_})
    if macro not in (GREEN, AMBER, RED):
        rows.append({"input": "macro_regime", "read": False, "note": notes.get("macro_regime") or "macro regime not read"})
    else:
        rows.append({"input": "macro_regime", "read": True, "passes": macro == GREEN, "value": f"macro regime {macro}", "flip": None})

    by = {r["input"]: r for r in rows}
    failed = lambda k: by[k]["read"] and not by[k]["passes"]          # noqa: E731
    unread = [r["input"] for r in rows if not r["read"]]
    red_keys = ("spy_200d", "qqq_200d", "vix_5_sessions")
    red = [k for k in red_keys if failed(k)]
    if red:
        colour, why = RED, "; ".join(by[k]["value"] for k in red)
    elif any(k in unread for k in red_keys):
        colour, why = UNKNOWN, "not read: " + "; ".join(by[k]["note"] for k in red_keys if k in unread)
    else:
        soft = [k for k in ("qqq_50d", "breadth_50d", "macro_regime") if failed(k)]
        if soft:
            colour, why = AMBER, "; ".join(by[k]["value"] for k in soft)
        elif unread:
            colour, why = UNKNOWN, "green or amber, not read: " + "; ".join(by[k]["note"] for k in unread)
        else:
            colour, why = GREEN, "all five conditions hold"
    return {"light": colour, "label": LABEL, "why": why, "inputs": rows,
            "flips": [r["flip"] for r in rows if r.get("flip")],
            "desk_line": RED_LINE if colour == RED else None,
            "line": f"Market light {colour} ({LABEL}): {why}" + (f". {RED_LINE[0].upper()}{RED_LINE[1:]}." if colour == RED else ""),
            "rule": "GREEN: SPY and QQQ above their 200-day, QQQ above its 50-day, VIX not up over 30% in 5 sessions, over 50% of S&P members "
                    "above their 50-day. AMBER: both above the 200-day but another condition fails, or the macro regime is not GREEN. "
                    "RED: SPY or QQQ below its 200-day, or VIX up over 30% in 5 sessions.",
            "note": "Display only. It sizes nothing by itself, and the four-asset core ignores it."}


def momentum_row(symbol: str, closes: list[float]) -> dict | None:
    """The engine's score for one name: the mean of the 3-, 6- and 12-month returns. None under 253 closes."""
    if len(closes) < LOOKBACKS[-1] + 1:
        return None
    c = closes[-1]
    rets = [c / closes[-1 - n] - 1 for n in LOOKBACKS]
    s50, s200 = sum(closes[-50:]) / 50, sum(closes[-200:]) / 200
    return {"symbol": symbol, "score": round(100 * sum(rets) / len(rets), 2),
            "ret_3m_pct": round(100 * rets[0], 1), "ret_6m_pct": round(100 * rets[1], 1), "ret_12m_pct": round(100 * rets[2], 1),
            "vs_50d_pct": round((c / s50 - 1) * 100, 1), "vs_200d_pct": round((c / s200 - 1) * 100, 1), "close": round(c, 2)}


def top10(closes_of: dict[str, list[float] | None], *, funds: set[str], desk_rows: dict[str, dict], light_colour: str,
          lists: list[dict]) -> dict:
    """Rank the list names. `closes_of`: adjusted daily closes per name (None = not read).
    `funds`: names left out as funds. `desk_rows`: today's desk verdict row per name."""
    ranked, left_out = [], {}
    for sym, closes in closes_of.items():
        if sym in funds:
            left_out[sym] = "a fund"
            continue
        row = momentum_row(sym, closes or [])
        if row is None:
            left_out[sym] = "bars not read" if not closes else f"{len(closes)} closes held, {LOOKBACKS[-1] + 1} needed for the 12-month return"
            continue
        ranked.append(row)
    ranked.sort(key=lambda r: -r["score"])
    out = []
    for i, r in enumerate(ranked[:TOP_N], 1):
        d = desk_rows.get(r["symbol"]) or {}
        e = (d.get("verify") or {}).get("earnings") or {}
        out.append({"rank": i, **r,
                    "next_earnings": e.get("next"), "next_earnings_estimated": bool(e.get("next_estimated")) if e.get("next") else None,
                    "earnings_note": None if e.get("next") else (e.get("note") or "earnings date not read"),
                    "desk_verdict": d.get("verdict"), "desk_reason": d.get("reason"),
                    "desk_note": None if d else "no desk verdict for this name today"})
    return {"heading": "Watchlist momentum top 10" + (": no new buys (the market light is RED)" if light_colour == RED else ""),
            "no_new_buys": light_colour == RED, "label": LABEL, "rows": out, "ranked": len(ranked), "left_out": left_out,
            "universe": [{"name": li.get("name"), "names": len(li.get("symbols") or [])} for li in lists],
            "universe_note": "the desk's lists as held in TradePro settings (edited on the desk); not read from IBKR",
            "rule": "ranked by the momentum engine's score: the mean of the 3-, 6- and 12-month returns on adjusted closes"}
