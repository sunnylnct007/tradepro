"""Spread check (spec SPEC_REGIME_PLAYBOOK_AND_BACKTEST_TOOLS, T4 — 2 Dec 2026).

One question, asked before ANY credit spread is proposed to the owner: does
THIS credit beat what THIS distance has cost on THIS symbol before?

Owner rule (2 Dec 2026): no coin-flip trades. A replay of a real put spread
showed it barely positive over history — a coin flip dressed as income — and
call spreads "win ~70% whatever the timing", so the win rate decides nothing;
credit versus width does.

What it does
  live      the two legs from the IBKR chain route: mid and natural credit,
            credit as a share of width, short-leg delta
  history   every past session in the golden bar store replayed at the SAME
            distance from spot (as a % of spot) and the SAME number of
            sessions to expiry: how often the short strike finished in the
            money, was touched, and the spread lost its full width — and the
            AVERAGE LOSS as a share of width, which is the credit needed just
            to break even
  verdict   PASS only if credit ≥ the owner's bar (30% of width) AND the
            historical expectancy at the live mid credit is positive over the
            full record AND in each half. Anything else is FAIL, with reasons.

Honest limits, stated on every reply:
  * bars only — no option prices before today; early exits (take-profit,
    stop) are not modelled, so this is hold-to-expiry
  * windows start every session, so they overlap: n_independent ≈ n / DTE
  * the store's depth is what it is (IBKR's 1000-bar cap → ~4 years for some
    names); the date range used is returned
  * TradePro places nothing.
"""
from __future__ import annotations

from datetime import date
from typing import Any

import numpy as np

OWNER_MIN_CREDIT_TO_WIDTH = 0.30   # spec §3 T4, owner's bar


def sessions_between(today: date, expiry: date) -> int:
    """US weekday sessions from today (exclusive) to expiry (inclusive).
    Holidays are not removed — at most a session or two over a quarter."""
    one = np.timedelta64(1, "D")
    return max(1, int(np.busday_count(np.datetime64(today) + one, np.datetime64(expiry) + one)))


def history_odds(close: np.ndarray, high: np.ndarray, low: np.ndarray, *, right: str,
                 short_dist: float, long_dist: float, sessions: int) -> dict[str, Any]:
    """Replay a spread at fixed % distances from spot over every start session.

    right='P': short strike = S·(1 − short_dist), long = S·(1 − long_dist),
    loses when price falls. right='C': strikes above spot, loses when it rises.
    Loss is in units of WIDTH (0 = expired worthless, 1 = full width)."""
    n = len(close) - sessions
    if n <= 0:
        return {"n": 0}
    s0 = close[:n]
    end = close[sessions:sessions + n]
    if right == "P":
        ks, kl = s0 * (1 - short_dist), s0 * (1 - long_dist)
        width = ks - kl
        # lowest low in (start, expiry]
        win = np.lib.stride_tricks.sliding_window_view(low[1:], sessions)[:n]
        touched = win.min(axis=1) <= ks
        itm = end < ks
        loss = np.clip((ks - end) / width, 0.0, 1.0)
    else:
        ks, kl = s0 * (1 + short_dist), s0 * (1 + long_dist)
        width = kl - ks
        win = np.lib.stride_tricks.sliding_window_view(high[1:], sessions)[:n]
        touched = win.max(axis=1) >= ks
        itm = end > ks
        loss = np.clip((end - ks) / width, 0.0, 1.0)
    return {
        "n": int(n),
        "n_independent": int(max(1, n // sessions)),
        "p_short_finished_itm": round(float(itm.mean()), 3),
        "p_short_touched": round(float(touched.mean()), 3),
        "p_full_loss": round(float((loss >= 1.0).mean()), 3),
        "avg_loss_share_of_width": round(float(loss.mean()), 4),
        "_loss": loss,
    }


def verdict(credit_to_width: float | None, full: dict, halves: list[dict]) -> tuple[str, list[str]]:
    why: list[str] = []
    if credit_to_width is None:
        return "FAIL", ["no live credit — the legs are not quoted"]
    if credit_to_width < OWNER_MIN_CREDIT_TO_WIDTH:
        why.append(f"credit {credit_to_width:.0%} of width < owner's {OWNER_MIN_CREDIT_TO_WIDTH:.0%}")
    if not full.get("n"):
        why.append("no history long enough for this DTE")
    else:
        e = credit_to_width - full["avg_loss_share_of_width"]
        if e <= 0:
            why.append(f"history: average loss {full['avg_loss_share_of_width']:.0%} of width ≥ credit "
                       f"{credit_to_width:.0%} — negative expectancy (a coin flip or worse)")
        for i, h in enumerate(halves, 1):
            if h.get("n") and credit_to_width - h["avg_loss_share_of_width"] <= 0:
                why.append(f"half {i} ({h['from']}→{h['to']}): average loss {h['avg_loss_share_of_width']:.0%} "
                           f"of width ≥ credit — the edge does not hold in both halves")
    return ("PASS" if not why else "FAIL"), why


def check(sym: str, expiry: str, short_strike: float, long_strike: float, *, right: str = "P",
          base: str, token: str, today: date | None = None,
          bars=None, legs: list[dict] | None = None, events: dict | None = None) -> dict[str, Any]:
    """The spread check. `bars`, `legs`, `events` are injectable for tests."""
    from . import income_spreads as I
    today = today or date.today()
    sym, right = sym.upper(), (right or "P").upper()
    out: dict[str, Any] = {"symbol": sym, "expiry": expiry, "right": right,
                           "short_strike": short_strike, "long_strike": long_strike, "placed_orders": 0}
    width = abs(float(short_strike) - float(long_strike))
    if right not in ("P", "C") or width <= 0:
        return {**out, "ok": False, "error": "right must be P or C and the strikes must differ"}
    if (right == "P" and long_strike >= short_strike) or (right == "C" and long_strike <= short_strike):
        return {**out, "ok": False, "error": "a CREDIT spread buys the farther strike: put long < short, call long > short"}
    out["width"] = width

    # ── history from the golden store ──
    if bars is None:
        from .daily_bars import load_bars
        bars = load_bars(sym, "1d", lookback_days=365 * 12, fetched_by="spread_check")
    if bars is None or len(bars) < 80:
        return {**out, "ok": False, "error": "no settled daily bars held for this symbol"}
    c = bars["close"].to_numpy(float)
    h, l = bars["high"].to_numpy(float), bars["low"].to_numpy(float)
    spot = float(c[-1])
    sess = sessions_between(today, date.fromisoformat(expiry))
    sd = (spot - short_strike) / spot if right == "P" else (short_strike - spot) / spot
    ld = (spot - long_strike) / spot if right == "P" else (long_strike - spot) / spot
    out.update(spot=round(spot, 2), spot_as_of=str(bars.index[-1])[:10], sessions_to_expiry=sess,
               short_distance_pct=round(sd * 100, 2), long_distance_pct=round(ld * 100, 2))
    if sd <= 0:
        out.setdefault("warnings", []).append("the short strike is AT or IN the money")
    full = history_odds(c, h, l, right=right, short_dist=sd, long_dist=ld, sessions=sess)
    mid = len(c) // 2
    halves = []
    for a, b in ((0, mid), (mid, len(c))):
        hh = history_odds(c[a:b], h[a:b], l[a:b], right=right, short_dist=sd, long_dist=ld, sessions=sess)
        hh.pop("_loss", None)
        hh.update({"from": str(bars.index[a])[:10], "to": str(bars.index[b - 1])[:10]})
        halves.append(hh)
    full.pop("_loss", None)
    full.update({"from": str(bars.index[0])[:10], "to": str(bars.index[-1])[:10]})
    out["history"] = {"full": full, "halves": halves,
                      "breakeven_credit_share_of_width": full.get("avg_loss_share_of_width")}

    # ── live legs ──
    if legs is None:
        legs, note = _chain(base, token, sym, expiry, right)
    else:
        note = "injected"
    by_k = {float(x["strike"]): x for x in legs if x.get("strike") is not None}
    sh, lg = by_k.get(float(short_strike)), by_k.get(float(long_strike))
    ctw = None
    if sh and lg and None not in (sh.get("bid"), sh.get("ask"), lg.get("bid"), lg.get("ask")):
        mid_credit = (sh["bid"] + sh["ask"]) / 2 - (lg["bid"] + lg["ask"]) / 2
        natural = sh["bid"] - lg["ask"]
        ctw = mid_credit / width
        out["live"] = {"mid_credit": round(mid_credit, 2), "natural_credit": round(natural, 2),
                       "credit_share_of_width": round(ctw, 3), "short_delta": sh.get("delta"),
                       "breakeven_at_expiry": round(short_strike - mid_credit if right == "P"
                                                    else short_strike + mid_credit, 2),
                       "max_loss_per_spread": round((width - mid_credit) * 100, 2),
                       "source": note}
        if full.get("n"):
            e = ctw - full["avg_loss_share_of_width"]
            out["history"]["expectancy_per_spread_usd_at_mid"] = round(e * width * 100, 2)
    else:
        out["live"] = {"error": f"legs not quoted for {expiry} ({note})"}

    # ── events inside the life (OWNER BASICS 3: name every one) ──
    out["events"] = events if events is not None else I.events_in_life(base, sym, expiry)

    v, why = verdict(ctw, full, halves)
    out.update(ok=True, verdict=v, reasons=why, owner_min_credit_share=OWNER_MIN_CREDIT_TO_WIDTH,
               limits=["bars only: hold-to-expiry, no early exit modelled",
                       f"windows overlap: ~{full.get('n_independent', 0)} independent of {full.get('n', 0)}",
                       f"history {full.get('from')} → {full.get('to')} (the store's depth)"])
    return out


def _chain(base: str, token: str, sym: str, expiry: str, right: str) -> tuple[list[dict], str]:
    """Live legs for one expiry and side, through the API's IBKR chain route
    (the income engine's reader, generalised to calls)."""
    import requests
    h = {"Authorization": f"Bearer {token}"} if token else {}
    d = date.fromisoformat(expiry)
    try:
        r = requests.get(f"{base.rstrip('/')}/api/ibkr/chain/{sym}",
                         params={"month": d.strftime("%b%y").upper(), "right": right, "maxStrikes": 40,
                                 "expiry": d.strftime("%Y%m%d")}, headers=h, timeout=120)
        j = r.json() if r.status_code == 200 else {}
    except Exception as exc:  # noqa: BLE001
        return [], str(exc)[:120]
    legs = [{"strike": x.get("strike"), "bid": x.get("bid"), "ask": x.get("ask"), "delta": x.get("delta")}
            for x in (j.get("legs") or [])]
    quoted = [x for x in legs if x["bid"] is not None and x["ask"] is not None]
    return quoted, (str(j.get("error") or "") or ("live" if quoted else "cold quotes — market closed or cache cold"))
