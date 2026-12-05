"""SPREAD_EXIT_GRID_V1 — every take-profit × loss × time exit on index put spreads.

Rules: strategies/SPREAD_EXIT_GRID_GATES_V1.md (committed before any result).
Same data, pricing and costs as IVHV_INDEX_SPREADS_V1; engine expiry rule.
Places nothing.
"""
from __future__ import annotations

import itertools
import math

import numpy as np
import pandas as pd

from . import ivhv_index_spreads as V
from . import spread_rules as SR
from .spread_backtest import bs_put

TPS = (None, 0.50, 0.60, 0.75, 0.90)
LOSSES = ("none", "low30", "loss1x", "loss2x", "touch", "below2")
TIMES = (None, 7)
CURRENT = (0.50, "low30", None)
MIN_N = 250


def label(c) -> str:
    tp, ls, tm = c
    return f"tp{'-' if tp is None else int(tp * 100)}|{ls}|{'t-' if tm is None else f't{tm}'}"


def paths(df: pd.DataFrame, *, skew: bool, expiry_of) -> list[dict]:
    """One entry per trend day with its daily spread-value path."""
    C = df["close"].to_numpy(); IV = df["iv"].to_numpy(); HV = df["hv30"].to_numpy()
    L30 = df["low30"].to_numpy(); TR = df["trend"].to_numpy(); dates = df.index
    z = V.Z_DELTA[0.30]
    out = []
    for i in range(200, len(df) - 1):
        if not TR[i]:
            continue
        e = expiry_of(i)
        if e is None or e <= i or e >= len(df):
            continue
        S, iv, hv = C[i], IV[i], HV[i]
        if not (np.isfinite(iv) and np.isfinite(hv) and iv > 0 and hv > 0):
            continue
        T0 = (dates[e] - dates[i]).days / 365.0
        K1 = S * math.exp(-(z * iv * math.sqrt(T0) - (V.R + 0.5 * iv * iv) * T0))
        w = V.WIDTH_SHARE * S
        K2 = K1 - w
        credit = float(bs_put(S, K1, T0, V._sigma(iv, S, K1, skew), V.R)
                       - bs_put(S, K2, T0, V._sigma(iv, S, K2, skew), V.R))
        steps = []
        for j in range(i + 1, e + 1):
            Sj, ivj = C[j], IV[j]
            left = (dates[e] - dates[j]).days
            if j == e:
                d = min(max(K1 - Sj, 0.0), w)
            elif np.isfinite(ivj) and ivj > 0:
                Tj = left / 365.0
                d = float(bs_put(Sj, K1, Tj, V._sigma(ivj, Sj, K1, skew), V.R)
                          - bs_put(Sj, K2, Tj, V._sigma(ivj, Sj, K2, skew), V.R))
            else:
                continue
            steps.append((d, Sj, left, j == e))
        out.append({"date": dates[i], "credit": credit, "w": w, "K1": K1, "low30": L30[i], "steps": steps})
    return out


def exit_pnl(p: dict, combo) -> float:
    tp, ls, tm = combo
    cr, w, K1 = p["credit"], p["w"], p["K1"]
    for d, Sj, left, final in p["steps"]:
        hit = final
        if not final:
            if tp is not None and d <= (1 - tp) * cr:
                hit = True
            elif ls == "low30" and Sj < p["low30"]:
                hit = True
            elif ls == "loss1x" and d >= 2 * cr:
                hit = True
            elif ls == "loss2x" and d >= 3 * cr:
                hit = True
            elif ls == "touch" and Sj <= K1:
                hit = True
            elif ls == "below2" and Sj <= 0.98 * K1:
                hit = True
            elif tm is not None and left <= tm:
                hit = True
        if hit:
            return (cr - d) / w - V.COST_ENTRY - (0.0 if final else V.COST_EXIT)
    return float("nan")


def grid(ps: list[dict]) -> pd.DataFrame:
    combos = list(itertools.product(TPS, LOSSES, TIMES))
    data = {label(c): [exit_pnl(p, c) for p in ps] for c in combos}
    df = pd.DataFrame(data)
    df.insert(0, "date", [p["date"] for p in ps])
    return df


def summarise(t: pd.DataFrame, col: str) -> dict:
    s = t[["date", col]].dropna()
    yr = s.groupby(s["date"].dt.year)[col].mean()
    mid = s["date"].min() + (s["date"].max() - s["date"].min()) / 2
    return {"n": len(s), "mean": float(s[col].mean()), "win": float((s[col] > 0).mean()),
            "halves": [float(s.loc[s["date"] < mid, col].mean()), float(s.loc[s["date"] >= mid, col].mean())],
            "worst_year": (int(yr.idxmin()), float(yr.min()))}


def block_t(t: pd.DataFrame, a: str, b: str) -> float | None:
    if a == b:
        return None
    m = t.groupby(t["date"].dt.to_period("M"))[[a, b]].mean().dropna()
    d = m[a] - m[b]
    sd = d.std(ddof=1)
    return float(d.mean() / (sd / math.sqrt(len(d)))) if len(d) > 2 and sd > 0 else None


def run(load_bars=None, load_vol_=V.load_vol) -> dict:
    if load_bars is None:
        from .daily_bars import load_bars as _lb
        load_bars = lambda s: _lb(s, "1d")  # noqa: E731
    tables, src = {}, {}
    for sym, vsym in V.PAIRS.items():
        df = V.frame(load_bars(sym), load_vol_(vsym))
        mo = SR.expiry_monthly(df.index)
        src[sym] = {"from": str(df.index[200].date()), "to": str(df.index[-1].date())}
        for skew in (False, True):
            tables[(sym, "skew" if skew else "flat")] = grid(paths(df, skew=skew, expiry_of=mo))
    cols = [label(c) for c in itertools.product(TPS, LOSSES, TIMES)]
    hold, cur = label((None, "none", None)), label(CURRENT)
    rows = []
    for c in cols:
        cells = {k: summarise(t, c) for k, t in tables.items()}
        flat = {s: cells[(s, "flat")] for s in V.PAIRS}
        hold_wy = {s: summarise(tables[(s, "flat")], hold)["worst_year"][1] for s in V.PAIRS}
        eligible = (all(v["n"] >= MIN_N and v["mean"] > 0 for v in cells.values())
                    and all(min(flat[s]["halves"]) > 0 for s in V.PAIRS)
                    and all(flat[s]["worst_year"][1] > hold_wy[s] for s in V.PAIRS))
        rows.append({"combo": c, "avg_mean": float(np.mean([v["mean"] for v in cells.values()])),
                     "eligible": eligible,
                     "t_vs_current": {s: block_t(tables[(s, "flat")], c, cur) for s in V.PAIRS},
                     "cells": {f"{s}_{p}": v for (s, p), v in cells.items()}})
    rows.sort(key=lambda r: -r["avg_mean"])
    elig = [r for r in rows if r["eligible"]]
    rec = elig[0] if elig else None
    if rec is None:
        decision = "NO COMBO ELIGIBLE — trade-off table for the owner, no recommendation"
    elif all((rec["t_vs_current"][s] or 0) >= 2.5 for s in V.PAIRS):
        decision = f"RECOMMEND {rec['combo']} (beats current exit t>=2.5 on both)"
    else:
        decision = f"BEST ELIGIBLE {rec['combo']} but does not beat current exit at t>=2.5 — engine exit unchanged"
    return {"source": src, "vol_sources": dict(V.VOL_SOURCES), "decision": decision,
            "recommended": rec["combo"] if rec else None, "current": cur, "hold": hold, "rows": rows}
