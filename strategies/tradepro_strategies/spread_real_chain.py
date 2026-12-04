"""SPREAD_REAL_CHAIN_V1 — captured credits vs 20-year break-even (pre-registered).

Rules: strategies/SPREAD_REAL_CHAIN_GATES_V1.md. The credit is what TradePro's
own chain capture recorded (bid/ask); the loss side is the same spread held to
expiry over the name's whole price history (no option model). Places nothing.
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from .spread_check import history_odds

PLACEMENTS = ("d20", "d30", "cr15", "cr20")
WIDTH_SHARE = 20 / 450
SLIP, COMM = 0.03, 0.0065
DTE = (30, 45)
MIN_UNITS = 20
MULTIPLE = 1.5


def _third_friday(d: date) -> bool:
    return d.weekday() == 4 and 15 <= d.day <= 21


def pick(legs: list[dict], spot: float, placement: str) -> dict | None:
    """One spread from one (capture day, expiry) set of captured puts, or None."""
    puts = sorted((x for x in legs if x.get("bid") and x.get("ask") and float(x["ask"]) > 0
                   and float(x["strike"]) < spot), key=lambda x: float(x["strike"]))
    if len(puts) < 2:
        return None
    mid = {float(x["strike"]): (float(x["bid"]) + float(x["ask"])) / 2 for x in puts}
    by_k = {float(x["strike"]): x for x in puts}
    ks = sorted(mid)

    def long_for(k):
        below = [j for j in ks if j < k]
        if not below:
            return None
        return min(below, key=lambda j: abs(j - (k - spot * WIDTH_SHARE)))

    def credit_share(k):
        lk = long_for(k)
        return None if lk is None else (mid[k] - mid[lk]) / (k - lk)

    if placement in ("d20", "d30"):
        target = -0.20 if placement == "d20" else -0.30
        cand = [k for k in ks if by_k[k].get("delta") is not None]
        if not cand:
            return None
        k = min(cand, key=lambda j: abs(float(by_k[j]["delta"]) - target))
        if abs(float(by_k[k]["delta"]) - target) > 0.08:
            return None
    else:
        need = 0.15 if placement == "cr15" else 0.20
        ok = [j for j in ks if (credit_share(j) or 0) >= need]
        if not ok:
            return None
        k = min(ok)
    lk = long_for(k)
    if lk is None:
        return None
    s, l = by_k[k], by_k[lk]
    w = k - lk
    return {"short": k, "long": lk, "width": w,
            "credit_mid": mid[k] - mid[lk] - 2 * (SLIP + COMM),
            "credit_natural": float(s["bid"]) - float(l["ask"]) - 2 * COMM,
            "short_delta": s.get("delta")}


def _sessions(dates: pd.DatetimeIndex, d: date, exp: date) -> int:
    return max(1, int(np.busday_count(d, exp)))


def run(names: list[str], *, captures, load) -> dict:
    """`captures(sym)` → captured legs; `load(sym)` → daily bars. Both injectable."""
    units: list[dict] = []
    no_trade: dict[str, int] = {p: 0 for p in PLACEMENTS}
    for sym in names:
        bars = load(sym)
        legs = [x for x in (captures(sym) or []) if x.get("right") == "P"]
        if bars is None or not len(bars) or not legs:
            continue
        f = bars["adj_factor"].fillna(1.0).astype(float) if "adj_factor" in bars.columns else 1.0
        df = pd.DataFrame({k: bars[k].astype(float) * f for k in ("high", "low", "close")})
        df.index = pd.to_datetime([str(t)[:10] for t in bars.index])
        df = df[~df.index.duplicated(keep="last")].sort_index()
        C, Hh, L = (df[k].to_numpy() for k in ("close", "high", "low"))
        mid_i = len(df) // 2
        groups: dict[tuple, list] = {}
        for x in legs:
            groups.setdefault((str(x["expiry"])[:10], str(x["capture_date"])[:10]), []).append(x)
        first_day: dict[str, str] = {}
        for (exp, day) in sorted(groups):
            e, d = date.fromisoformat(exp), date.fromisoformat(day)
            if not _third_friday(e) or not DTE[0] <= (e - d).days <= DTE[1]:
                continue
            first_day.setdefault(exp, day)
        for exp, day in first_day.items():
            g = groups[(exp, day)]
            spot = next((float(x["spot"]) for x in g if x.get("spot")), None)
            if not spot:
                continue
            e, d = date.fromisoformat(exp), date.fromisoformat(day)
            n_s = _sessions(df.index, d, e)
            for p in PLACEMENTS:
                sp = pick(g, spot, p)
                if sp is None:
                    no_trade[p] += 1
                    continue
                sd, ld = 1 - sp["short"] / spot, 1 - sp["long"] / spot
                full = history_odds(C, Hh, L, right="P", short_dist=sd, long_dist=ld, sessions=n_s)
                h1 = history_odds(C[:mid_i], Hh[:mid_i], L[:mid_i], right="P", short_dist=sd, long_dist=ld, sessions=n_s)
                h2 = history_odds(C[mid_i:], Hh[mid_i:], L[mid_i:], right="P", short_dist=sd, long_dist=ld, sessions=n_s)
                u = {"symbol": sym, "placement": p, "capture_day": day, "expiry": exp, "spot": spot,
                     "sessions": n_s, **sp,
                     "credit_share": sp["credit_mid"] / sp["width"],
                     "credit_share_natural": sp["credit_natural"] / sp["width"],
                     "break_even": full.get("avg_loss_share_of_width"),
                     "break_even_h1": h1.get("avg_loss_share_of_width"),
                     "break_even_h2": h2.get("avg_loss_share_of_width"),
                     "history_from": str(df.index[0].date())}
                if e <= df.index[-1].date():           # already expired: what actually happened
                    # chain strikes are traded dollars: compare with the TRADED close on expiry day
                    raw = bars["close"].astype(float)
                    raw.index = pd.to_datetime([str(t)[:10] for t in bars.index])
                    s_exp = float(raw.loc[:pd.Timestamp(e)].iloc[-1])
                    payout = min(max(sp["short"] - s_exp, 0.0), sp["width"])
                    u["realised_pnl_share"] = (sp["credit_mid"] - payout) / sp["width"]
                    u["expiry_close"] = s_exp
                units.append(u)
    return {"units": units, "no_trade": no_trade, "summary": summarise(units)}


def summarise(units: list[dict]) -> dict:
    out = {}
    for p in PLACEMENTS:
        us = [u for u in units if u["placement"] == p and u["break_even"] is not None]
        if not us:
            out[p] = {"n": 0, "verdict": "INCONCLUSIVE", "why": ["no units"]}
            continue
        cr = float(np.mean([u["credit_share"] for u in us]))
        crn = float(np.mean([u["credit_share_natural"] for u in us]))
        be = float(np.mean([u["break_even"] for u in us]))
        b1 = float(np.mean([u["break_even_h1"] for u in us if u["break_even_h1"] is not None]))
        b2 = float(np.mean([u["break_even_h2"] for u in us if u["break_even_h2"] is not None]))
        edge = float(np.mean([u["credit_share"] - u["break_even"] for u in us]))
        why = []
        if len(us) < MIN_UNITS:
            v = "INCONCLUSIVE"
            why.append(f"{len(us)} units < {MIN_UNITS}")
        else:
            for name, b in (("full", be), ("half 1", b1), ("half 2", b2)):
                if not cr >= MULTIPLE * b:
                    why.append(f"{name}: credit {cr:.1%} < {MULTIPLE} × break-even {b:.1%}")
            if not edge > 0:
                why.append(f"credit − break-even {edge:+.1%} ≤ 0")
            v = "PASS" if not why else "FAIL"
        done = [u for u in us if "realised_pnl_share" in u]
        out[p] = {"n": len(us), "names": len({u['symbol'] for u in us}), "verdict": v, "why": why,
                  "credit_mid": round(cr, 4), "credit_natural": round(crn, 4),
                  "break_even": round(be, 4), "break_even_h1": round(b1, 4), "break_even_h2": round(b2, 4),
                  "credit_over_break_even": round(cr / be, 2) if be > 0 else None,
                  "edge_share": round(edge, 4),
                  "median_short_delta": (round(float(np.median([float(u["short_delta"]) for u in us
                                                                 if u.get("short_delta") is not None])), 3)
                                         if any(u.get("short_delta") is not None for u in us) else None),
                  "expired": {"n": len(done),
                              "mean_realised_pnl_share": (round(float(np.mean([u["realised_pnl_share"] for u in done])), 4)
                                                          if done else None),
                              "losers": sum(1 for u in done if u["realised_pnl_share"] < 0)}}
    return out
