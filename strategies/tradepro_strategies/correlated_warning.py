"""CORRELATED_WARNING_V1 — do sector, index, futures and option-pricing readings
warn before a stock's drop, and does sell-and-rebuy beat holding?

Rules: strategies/CORRELATED_WARNING_GATES_V1.md (committed before any result).
Research only. Places nothing.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

START = "2007-01-01"
MIN_BARS = 1260
BREADTH_ETFS = ("XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB")
DROP, LOOK, PRE = 0.15, 63, 5
COST = 0.0010
CONFIRM = 3
ALWAYS_ON = 0.60
T_MIN = 2.5
READINGS = ("SEC50", "SEC20", "SECREL", "IDX50", "BREADTH", "TERM", "VOLUP", "VOLJUMP",
            "GAP", "OWN50", "ANY2", "ANY3", "ANY2+OWN")
PER_STOCK = {"SEC50", "SEC20", "SECREL", "OWN50", "ANY2", "ANY3", "ANY2+OWN"}


def confirm(state: pd.Series, n: int = CONFIRM) -> pd.Series:
    """On only after n sessions in a row on; off only after n in a row off."""
    s = state.astype(float)
    on = s.rolling(n).min() == 1
    off = s.rolling(n).max() == 0
    out = pd.Series(np.where(on, 1.0, np.where(off, 0.0, np.nan)), index=s.index)
    return out.ffill().fillna(0.0).astype(bool)


def drops(c: np.ndarray) -> list[tuple[int, int]]:
    """(peak, trough) index pairs: a close ≥15% under the prior 63-session high."""
    out, i, n = [], LOOK, len(c)
    while i < n:
        w = c[i - LOOK:i]
        if not np.isfinite(c[i]) or not np.isfinite(w).all() or c[i] > (1 - DROP) * w.max():
            i += 1
            continue
        peak = i - LOOK + int(np.argmax(w))
        j = i + 1
        while j < n and not (np.isfinite(c[j]) and c[j] >= np.nanmax(c[j - LOOK:j])):
            j += 1
        seg = c[peak:min(j, n)]
        out.append((peak, peak + int(np.nanargmin(seg))))
        i = j + 1
    return out


def rule_returns(state: np.ndarray, o: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Daily returns of: sell at the next open after `state` turns on, buy back
    at the next open after it turns off. Hold = close-to-close."""
    n = len(c)
    held = np.ones(n, dtype=bool)          # held at the close of day t
    held[1:] = ~state[:-1]
    r = np.zeros(n)
    for t in range(1, n):
        if not (np.isfinite(c[t]) and np.isfinite(c[t - 1]) and np.isfinite(o[t])):
            continue
        h0, h1 = held[t - 1], held[t]
        if h0 and h1:
            r[t] = c[t] / c[t - 1] - 1
        elif h0:
            r[t] = o[t] / c[t - 1] - 1 - COST
        elif h1:
            r[t] = c[t] / o[t] - 1 - COST
    return r


def portfolio(daily: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Equal weight, rebalanced monthly → (monthly returns, daily NAV)."""
    nav, start, months = [], 1.0, {}
    for per, g in daily.groupby(daily.index.to_period("M")):
        live = g.columns[g.iloc[0].notna()]
        if len(live) == 0:
            continue
        path = (1 + g[live].fillna(0)).cumprod().mean(axis=1) * start
        nav.append(path)
        months[per] = path.iloc[-1] / start - 1
        start = path.iloc[-1]
    return pd.Series(months), pd.concat(nav)


def _maxdd(nav: pd.Series) -> float:
    return float((nav / nav.cummax() - 1).min())


def _t(x: pd.Series) -> float | None:
    x = x.dropna()
    sd = x.std(ddof=1)
    return float(x.mean() / (sd / math.sqrt(len(x)))) if len(x) > 2 and sd > 0 else None


def market_readings(spy_c, spy_o, etf_c: pd.DataFrame, vix, vix3m) -> pd.DataFrame:
    idx = spy_c.index
    vix, vix3m = vix.reindex(idx).ffill(), vix3m.reindex(idx).ffill()
    b = etf_c[list(BREADTH_ETFS)]
    above = (b > b.rolling(50).mean()).sum(axis=1)
    gap = (spy_o / spy_c.shift(1) - 1) <= -0.01
    return pd.DataFrame({
        "IDX50": spy_c < spy_c.rolling(50).mean(),
        "BREADTH": above < len(BREADTH_ETFS) / 2,
        "TERM": vix > vix3m,
        "VOLUP": vix >= 1.25 * vix.rolling(63).median(),
        "VOLJUMP": vix / vix.shift(5) - 1 >= 0.20,
        "GAP": gap.rolling(3).max().fillna(0).astype(bool),
    }, index=idx)


def stock_readings(c: pd.Series, etf: pd.Series, spy_c: pd.Series, mkt: pd.DataFrame) -> pd.DataFrame:
    r = pd.DataFrame(index=c.index)
    r["SEC50"] = etf < etf.rolling(50).mean()
    r["SEC20"] = etf < etf.rolling(20).mean()
    r["SECREL"] = (etf / etf.shift(20) - spy_c / spy_c.shift(20)) <= -0.03
    r["OWN50"] = c < c.rolling(50).mean()
    for k in mkt.columns:
        r[k] = mkt[k]
    fam = (r["SEC50"].astype(int) + r["IDX50"].astype(int)
           + (r["TERM"] | r["VOLUP"]).astype(int) + r["GAP"].astype(int))
    r["ANY2"], r["ANY3"] = fam >= 2, fam >= 3
    r["ANY2+OWN"] = r["ANY2"] & r["OWN50"]
    return r[list(READINGS)].fillna(False).astype(bool)


def evaluate(C: pd.DataFrame, O: pd.DataFrame, etf_of: dict, etf_c: pd.DataFrame,
             spy_c, spy_o, vix, vix3m) -> dict:
    mkt = market_readings(spy_c, spy_o, etf_c, vix, vix3m)
    dates = C.index
    mid = dates[0] + (dates[-1] - dates[0]) / 2
    variants = [(k, m) for k in READINGS for m in ("raw", "confirmed")]
    live = C.notna() & C.rolling(50).mean().notna()
    hold = C.pct_change(fill_method=None).where(live)
    hold_m, hold_nav = portfolio(hold)
    years = (dates[-1] - dates[0]).days / 365.25
    acc = {v: {"rule": {}, "info": [], "warn": [0, 0], "ahead": [], "on_share": [],
               "trips": 0, "cheaper": 0, "turns": 0, "false": 0, "stock_years": 0.0}
           for v in variants}
    n_drops = 0
    for s in C.columns:
        c = C[s]
        etf = etf_c[etf_of[s]].reindex(dates) if etf_of[s] in etf_c else spy_c
        R = stock_readings(c, etf, spy_c, mkt)
        ok = live[s].to_numpy()
        cv, ov = c.to_numpy(), O[s].to_numpy()
        dr = drops(cv)
        n_drops += len(dr)
        in_drop = np.zeros(len(cv), dtype=bool)
        for p, t in dr:
            in_drop[max(0, p - PRE):t + 1] = True
        fwd = (c.shift(-20) / c - 1)
        fwd_ex = (fwd - fwd.mean()).to_numpy()
        for k, m in variants:
            st = R[k] if m == "raw" else confirm(R[k])
            sv = st.to_numpy() & ok
            a = acc[(k, m)]
            a["rule"][s] = pd.Series(rule_returns(sv, ov, cv), index=dates).where(live[s])
            a["on_share"].append(float(sv[ok].mean()) if ok.any() else 0.0)
            a["stock_years"] += ok.sum() / 252
            turn_on = np.flatnonzero(sv[1:] & ~sv[:-1]) + 1
            turn_off = np.flatnonzero(~sv[1:] & sv[:-1]) + 1
            a["turns"] += len(turn_on)
            a["false"] += int((~in_drop[turn_on]).sum())
            for t in turn_on:
                if np.isfinite(fwd_ex[t]):
                    a["info"].append((dates[t], fwd_ex[t]))
            for t in turn_on:
                nxt = turn_off[turn_off > t]
                if len(nxt) and t + 1 < len(ov) and nxt[0] + 1 < len(ov):
                    sell, buy = ov[t + 1], ov[nxt[0] + 1]
                    if np.isfinite(sell) and np.isfinite(buy):
                        a["trips"] += 1
                        a["cheaper"] += int(buy < sell)
            for p, t in dr:
                a["warn"][1] += 1
                on = np.flatnonzero(sv[max(0, p - PRE):t + 1])
                if len(on) and cv[p] > cv[t]:
                    d = max(0, p - PRE) + on[0]
                    ahead = min(1.0, (cv[d] - cv[t]) / (cv[p] - cv[t]))
                    a["ahead"].append(ahead)
                    a["warn"][0] += int(ahead >= 0.5)
    rows = []
    hold_cagr = float(hold_nav.iloc[-1] ** (1 / years) - 1)
    hold_dd = _maxdd(hold_nav)
    for (k, m), a in acc.items():
        rm, rnav = portfolio(pd.DataFrame(a["rule"]))
        diff = (rm - hold_m).dropna()
        d_idx = diff.index.to_timestamp()
        h1, h2 = diff[d_idx < mid].mean(), diff[d_idx >= mid].mean()
        info = pd.DataFrame(a["info"], columns=["date", "x"])
        im = info.groupby(info["date"].dt.to_period("M"))["x"].mean() if len(info) else pd.Series(dtype=float)
        i_idx = im.index.to_timestamp() if len(im) else im.index
        i1 = float(im[i_idx < mid].mean()) if len(im) else None
        i2 = float(im[i_idx >= mid].mean()) if len(im) else None
        on_share = float(np.mean(a["on_share"]))
        warn_share = a["warn"][0] / a["warn"][1] if a["warn"][1] else 0.0
        cagr, dd = float(rnav.iloc[-1] ** (1 / years) - 1), _maxdd(rnav)
        t_act, t_info = _t(diff), _t(im)
        warns = warn_share >= 0.60 and on_share <= ALWAYS_ON
        informs = (t_info is not None and t_info <= -T_MIN and i1 is not None and i1 < 0 and i2 < 0)
        act = (t_act is not None and t_act >= T_MIN and h1 > 0 and h2 > 0 and dd > hold_dd)
        softens = (not act) and dd >= 0.75 * hold_dd and (hold_cagr - cagr) <= 0.02
        grade = ("ACT" if act else "SHOW" if (warns and informs) or softens else "FAIL")
        rows.append({
            "reading": k, "mode": m, "grade": grade,
            "warns": warns, "informs": informs, "act": act, "softens": softens,
            "on_share_pct": round(100 * on_share, 1),
            "drops_warned_pct": round(100 * warn_share, 1),
            "median_fall_ahead_pct": round(100 * float(np.median(a["ahead"])), 1) if a["ahead"] else None,
            "false_alarm_pct": round(100 * a["false"] / a["turns"], 1) if a["turns"] else None,
            "turns_per_stock_year": round(a["turns"] / a["stock_years"], 2),
            "fwd20_excess_pct": round(100 * float(info["x"].mean()), 2) if len(info) else None,
            "fwd20_t": None if t_info is None else round(t_info, 2),
            "fwd20_halves_pct": [None if v is None else round(100 * v, 2) for v in (i1, i2)],
            "rule_cagr_pct": round(100 * cagr, 2), "rule_maxdd_pct": round(100 * dd, 1),
            "vs_hold_monthly_pct": round(100 * float(diff.mean()), 3),
            "vs_hold_t": None if t_act is None else round(t_act, 2),
            "vs_hold_halves_pct": [round(100 * float(h1), 3), round(100 * float(h2), 3)],
            "bought_back_cheaper_pct": round(100 * a["cheaper"] / a["trips"], 1) if a["trips"] else None,
            "round_trips": a["trips"],
        })
    return {"hold": {"cagr_pct": round(100 * hold_cagr, 2), "maxdd_pct": round(100 * hold_dd, 1)},
            "stocks": int(C.shape[1]), "drops": n_drops,
            "from": str(dates[0].date()), "to": str(dates[-1].date()), "midpoint": str(mid.date()),
            "rows": rows}


def run() -> dict:
    from .daily_bars import load_bars
    from .ivhv_index_spreads import VOL_SOURCES, load_vol
    from .sector_rs import sector_etf_for
    from .spread_candidates import universe

    def adj(sym):
        df = load_bars(sym, "1d")
        if df is None or len(df) < MIN_BARS:
            return None
        df = df[df.index >= START]
        df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
        df = df[~df.index.duplicated(keep="last")]
        f = df["adj_factor"].fillna(1.0).astype(float) if "adj_factor" in df else 1.0
        return df["close"].astype(float) * f, df["open"].astype(float) * f

    spy_c, spy_o = adj("SPY")
    cs, os_, etf_of, skipped = {}, {}, {}, []
    for s in sorted(set(universe()[0])):
        got = adj(s)
        if got is None or s in ("SPY", "QQQ", "IWM") or s in BREADTH_ETFS:
            skipped.append(s)
            continue
        cs[s], os_[s] = got
        etf_of[s] = sector_etf_for(s)[0]
    etfs = {}
    for e in sorted(set(etf_of.values()) | set(BREADTH_ETFS)):
        got = adj(e)
        if got is not None:
            etfs[e] = got[0]
    idx = spy_c.index
    C = pd.DataFrame(cs).reindex(idx)
    O = pd.DataFrame(os_).reindex(idx)
    etf_c = pd.DataFrame(etfs).reindex(idx).ffill(limit=5)
    jumps = int((C.pct_change(fill_method=None).abs() > 0.40).sum().sum())
    vix, vix3m = load_vol("^VIX"), load_vol("^VIX3M")
    for v in (vix, vix3m):
        v.index = pd.to_datetime(v.index).tz_localize(None).normalize()
    out = evaluate(C, O, etf_of, etf_c, spy_c, spy_o, vix, vix3m)
    out.update({"skipped": skipped, "vol_sources": dict(VOL_SOURCES),
                "sector_fallback_to_spy": sorted(s for s, e in etf_of.items() if e == "SPY" or e not in etfs),
                "single_day_moves_over_40pct": jumps})
    return out


if __name__ == "__main__":
    import json
    import sys
    res = run()
    if len(sys.argv) > 1:
        open(sys.argv[1], "w").write(json.dumps(res, indent=1) + "\n")
    print(json.dumps({k: v for k, v in res.items() if k != "rows"}, indent=1))
    cols = ["reading", "mode", "grade", "on_share_pct", "drops_warned_pct", "false_alarm_pct",
            "fwd20_excess_pct", "fwd20_t", "rule_cagr_pct", "rule_maxdd_pct", "vs_hold_t",
            "bought_back_cheaper_pct"]
    print(pd.DataFrame(res["rows"])[cols].to_string(index=False))
