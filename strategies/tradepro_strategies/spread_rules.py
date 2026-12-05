"""SPREAD_RULES_V1 — rulebook vs income engine on exit, expiry window and trend.

Rules: strategies/SPREAD_RULES_GATES_V1.md (committed before any result).
Reuses the IVHV_INDEX_SPREADS_V1 machinery (same data, pricing and costs).
Places nothing.
"""
from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import ivhv_index_spreads as V

MIN_N = 250


def _third_friday(y: int, m: int) -> date:
    d = date(y, m, 15)
    return d + timedelta(days=(4 - d.weekday()) % 7)


def expiry_weekly(dates: pd.DatetimeIndex):
    """Rulebook R2: the week's last trading day, 21–30 days out, nearest 25."""
    ds = [d.date() for d in dates]
    week_end = np.array([i == len(ds) - 1 or ds[i + 1].isocalendar()[:2] != ds[i].isocalendar()[:2]
                         for i in range(len(ds))])
    ends = np.flatnonzero(week_end)
    ord_ = np.array([d.toordinal() for d in ds])

    def f(i):
        cand = [j for j in ends[np.searchsorted(ends, i + 1):np.searchsorted(ends, i + 40)]
                if 21 <= ord_[j] - ord_[i] <= 30]
        if not cand:
            return None
        return min(cand, key=lambda j: (abs(ord_[j] - ord_[i] - 25), j))
    return f


def expiry_monthly(dates: pd.DatetimeIndex):
    """Engine R2: last trading day on/before the third Friday of the first
    month whose expiry is 25–60 days out."""
    ds = [d.date() for d in dates]
    ord_ = np.array([d.toordinal() for d in ds])

    def f(i):
        y, m = ds[i].year, ds[i].month
        for _ in range(4):
            tf = _third_friday(y, m).toordinal()
            j = int(np.searchsorted(ord_, tf, side="right")) - 1
            if j > i and 25 <= ord_[j] - ord_[i] <= 60 and tf - ord_[j] <= 4:
                return j
            m += 1
            if m == 13:
                y, m = y + 1, 1
        return None
    return f


def _blocks(t: pd.DataFrame, col: str) -> pd.Series:
    t = t.dropna(subset=[col])
    return t.groupby(t["date"].dt.to_period("M"))[col].mean()


def compare(a: pd.DataFrame, col_a: str, b: pd.DataFrame, col_b: str) -> dict:
    """Rulebook (a) vs engine (b), graded per the gates."""
    a = a.dropna(subset=[col_a]); b = b.dropna(subset=[col_b])
    ba, bb = _blocks(a, col_a), _blocks(b, col_b)
    d = (ba - bb).dropna()
    t = float(d.mean() / (d.std(ddof=1) / math.sqrt(len(d)))) if len(d) > 2 and d.std(ddof=1) > 0 else None
    mid = (d.index.min().to_timestamp() + (d.index.max().to_timestamp() - d.index.min().to_timestamp()) / 2) if len(d) else None
    halves = ([round(float(d[[p.to_timestamp() < mid for p in d.index]].mean()), 4),
               round(float(d[[p.to_timestamp() >= mid for p in d.index]].mean()), 4)] if len(d) else [None, None])
    ya = a.groupby(a["date"].dt.year)[col_a].mean(); yb = b.groupby(b["date"].dt.year)[col_b].mean()
    if len(a) < MIN_N or len(b) < MIN_N:
        grade = "INCONCLUSIVE"
    elif t is not None and t >= 2.0 and all(h is not None and h > 0 for h in halves) and ya.min() >= yb.min():
        grade = "RULEBOOK BETTER"
    elif t is not None and t <= -2.0:
        grade = "ENGINE BETTER"
    else:
        grade = "NO DIFFERENCE"
    return {"grade": grade, "n_rulebook": len(a), "n_engine": len(b), "months": len(d),
            "mean_rulebook": round(float(a[col_a].mean()), 4), "mean_engine": round(float(b[col_b].mean()), 4),
            "win_rulebook": round(float((a[col_a] > 0).mean()), 3), "win_engine": round(float((b[col_b] > 0).mean()), 3),
            "block_diff": round(float(d.mean()), 4) if len(d) else None, "block_t": None if t is None else round(t, 2),
            "halves": halves,
            "worst_year_rulebook": (int(ya.idxmin()), round(float(ya.min()), 4)),
            "worst_year_engine": (int(yb.idxmin()), round(float(yb.min()), 4)),
            "avg_days_rulebook": round(float(a["days"].mean()), 1), "avg_days_engine": round(float(b["days"].mean()), 1)}


def run(load_bars=None, load_vol_=V.load_vol) -> dict:
    if load_bars is None:
        from .daily_bars import load_bars as _lb
        load_bars = lambda s: _lb(s, "1d")  # noqa: E731
    out: dict = {"results": {}, "source": {}}
    for sym, vsym in V.PAIRS.items():
        df = V.frame(load_bars(sym), load_vol_(vsym))
        wk, mo = expiry_weekly(df.index), expiry_monthly(df.index)
        out["source"][sym] = {"from": str(df.index[200].date()), "to": str(df.index[-1].date()),
                              "trend_days": int(df["trend"].iloc[200:].sum()),
                              "trend_engine_days": int(df["trend_engine"].iloc[200:].sum())}
        res = {}
        for skew in (False, True):
            p = "skew" if skew else "flat"
            A = V.trades(df, skew=skew, expiry_of=wk, trend_col="trend")
            B = V.trades(df, skew=skew, expiry_of=mo, trend_col="trend")
            C = V.trades(df, skew=skew, expiry_of=wk, trend_col="trend_engine")
            D = V.trades(df, skew=skew, expiry_of=mo, trend_col="trend_engine")
            res[p] = {"C1_exit": compare(A, "pnl_expiry", A, "pnl_tp50_stop30"),
                      "C2_expiry": compare(A, "pnl_expiry", B, "pnl_expiry"),
                      "C3_trend": compare(A, "pnl_expiry", C, "pnl_expiry"),
                      "C0_all": compare(A, "pnl_expiry", D, "pnl_tp50_stop30")}
        out["results"][sym] = res
    out["source"]["implied_vol_answered_by"] = dict(V.VOL_SOURCES)
    decision = {}
    for c in ("C1_exit", "C2_expiry", "C3_trend", "C0_all"):
        gs = [out["results"][s][p][c]["grade"] for s in V.PAIRS for p in ("flat", "skew")]
        if all(g == "RULEBOOK BETTER" for g in gs):
            decision[c] = "ADOPT the rulebook setting"
        elif all(out["results"][s]["flat"][c]["grade"] == "ENGINE BETTER" for s in V.PAIRS):
            decision[c] = "KEEP the engine setting (engine better)"
        else:
            decision[c] = "NO DIFFERENCE — engine keeps its rule; owner's call"
        decision[c + "_grades"] = gs
    out["decision"] = decision
    return out
