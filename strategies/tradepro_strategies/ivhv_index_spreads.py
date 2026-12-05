"""IVHV_INDEX_SPREADS_V1 — does IV/HV >= 1.15 pick better index put spreads?

Rules: strategies/IVHV_INDEX_SPREADS_GATES_V1.md (committed before any result).
SPY/QQQ daily bars from the golden store; implied vol = VIX/VXN (Yahoo,
labelled). Places nothing.
"""
from __future__ import annotations

import math
from collections import defaultdict

import numpy as np
import pandas as pd

from .spread_backtest import bs_put

PAIRS = {"SPY": "^VIX", "QQQ": "^VXN"}
R = 0.04
THRESH = 1.15
SHAPE_THRESH = (1.0, 1.3)
Z_DELTA = {0.30: 0.524401, 0.20: 0.841621}   # Φ⁻¹(1 − |Δ|) for put delta −Δ
WIDTH_SHARE = 0.05
COST_ENTRY, COST_EXIT = 0.03, 0.02
SKEW_SLOPE = 2.0
MIN_N = 250
EXITS = ("expiry", "tp50", "tp50_stop30")


def _sigma(atm, S, K, skew: bool):
    if not skew:
        return atm
    return atm * (1.0 + SKEW_SLOPE * np.maximum(np.log(S / K), 0.0))


def frame(bars: pd.DataFrame, vol: pd.Series) -> pd.DataFrame:
    """Adjusted closes, HV30, EMAs, 30-day low and the vol index on one index."""
    f = bars["adj_factor"].fillna(1.0).astype(float) if "adj_factor" in bars.columns else 1.0
    idx = pd.to_datetime([str(t)[:10] for t in bars.index])
    px = pd.DataFrame({k: (bars[k] if k in bars.columns else bars["close"]).astype(float).to_numpy() * np.asarray(f)
                       for k in ("high", "low", "close")}, index=idx)
    px = px[~px.index.duplicated(keep="last")].sort_index()
    c = px["close"]
    v = vol.copy()
    v.index = pd.to_datetime([str(t)[:10] for t in v.index])
    v = v[~v.index.duplicated(keep="last")].sort_index()
    df = pd.DataFrame({"close": c})
    lr = np.log(df["close"]).diff()
    df["hv30"] = lr.rolling(30).std() * math.sqrt(252)
    df["ema50"] = df["close"].ewm(span=50, adjust=False).mean()
    df["ema200"] = df["close"].ewm(span=200, adjust=False).mean()
    df["low30"] = df["close"].rolling(30).min()
    df["iv"] = v.reindex(df.index) / 100.0
    df["trend"] = (df["close"] > df["ema50"]) & (df["close"] > df["ema200"])
    # The income engine's trend (SPREAD_RULES_V1 R3): close above the 200-day
    # SMA and above the cloud top from the ONE Ichimoku definition it uses.
    try:
        from .paper.strategies._equity_trader_signal import compute_indicators
        ich = compute_indicators(pd.DataFrame({"High": px["high"], "Low": px["low"], "Close": c}))
        cloud_top = pd.Series(np.asarray(ich["cloud_top"], float), index=df.index)
        sma200 = df["close"].rolling(200).mean()
        df["trend_engine"] = (df["close"] > sma200) & (df["close"] > cloud_top)
    except Exception:  # noqa: BLE001 — only SPREAD_RULES_V1 reads it
        df["trend_engine"] = False
    return df


def trades(df: pd.DataFrame, *, delta: float = 0.30, horizon: int = 20, skew: bool = False,
           expiry_of=None, trend_col: str = "trend") -> pd.DataFrame:
    """One spread per trend-qualified day with the full exit set.

    `expiry_of(i)` returns the row index of entry i's expiry (None = no
    trade); default is a fixed `horizon` sessions. `trend_col` picks the trend
    filter. Both added for SPREAD_RULES_V1; the defaults reproduce V1 exactly."""
    C = df["close"].to_numpy(); IV = df["iv"].to_numpy(); HV = df["hv30"].to_numpy()
    L30 = df["low30"].to_numpy(); TR = df[trend_col].to_numpy()
    dates = df.index
    z = Z_DELTA[delta]
    if expiry_of is None:
        expiry_of = lambda i: i + horizon if i + horizon < len(df) else None  # noqa: E731
    rows, skipped = [], 0
    for i in range(200, len(df) - 1):
        if not TR[i]:
            continue
        e = expiry_of(i)
        if e is None or e <= i or e >= len(df):
            continue
        S, iv, hv = C[i], IV[i], HV[i]
        if not (np.isfinite(iv) and np.isfinite(hv) and iv > 0 and hv > 0):
            skipped += 1
            continue
        T0 = (dates[e] - dates[i]).days / 365.0
        K1 = S * math.exp(-(z * iv * math.sqrt(T0) - (R + 0.5 * iv * iv) * T0))
        K2 = K1 - WIDTH_SHARE * S
        w = K1 - K2
        s1, s2 = _sigma(iv, S, K1, skew), _sigma(iv, S, K2, skew)
        credit = float(bs_put(S, K1, T0, s1, R) - bs_put(S, K2, T0, s2, R))
        # hold to expiry
        Se = C[e]
        pay = min(max(K1 - Se, 0.0), w)
        res = {"date": dates[i], "expiry": dates[e], "days": (dates[e] - dates[i]).days, "credit_share": credit / w, "iv": iv, "hv30": hv,
               "r_atm": iv / hv, "r_short": float(s1) / hv,
               "pnl_expiry": (credit - pay) / w - COST_ENTRY}
        # take profit 50% (b) and with the 30-day-low stop (c), repriced daily
        tp = st = None
        for j in range(i + 1, e + 1):
            Sj, ivj = C[j], IV[j]
            Tj = (dates[e] - dates[j]).days / 365.0
            if j == e or not np.isfinite(ivj) or ivj <= 0:
                debit = min(max(K1 - Sj, 0.0), w) if j == e else None
            else:
                debit = float(bs_put(Sj, K1, Tj, _sigma(ivj, Sj, K1, skew), R)
                              - bs_put(Sj, K2, Tj, _sigma(ivj, Sj, K2, skew), R))
            if debit is None:
                continue
            final = j == e
            extra = 0.0 if final else COST_EXIT
            if st is None and not final and Sj < L30[i]:
                st = (credit - debit) / w - COST_ENTRY - extra
            if debit <= 0.5 * credit or final:
                v = (credit - debit) / w - COST_ENTRY - extra
                if tp is None:
                    tp = v
                if st is None:
                    st = v
            if tp is not None and st is not None:
                break
        res["pnl_tp50"], res["pnl_tp50_stop30"] = tp, st
        rows.append(res)
    out = pd.DataFrame(rows)
    out.attrs["skipped_missing_vol"] = skipped
    return out


def _block_t(hi: pd.DataFrame, lo: pd.DataFrame, col: str) -> tuple[float | None, int]:
    mh = hi.groupby(hi["date"].dt.to_period("M"))[col].mean()
    ml = lo.groupby(lo["date"].dt.to_period("M"))[col].mean()
    d = (mh - ml).dropna()
    if len(d) < 3 or d.std(ddof=1) == 0:
        return None, len(d)
    return float(d.mean() / (d.std(ddof=1) / math.sqrt(len(d)))), len(d)


def grade(t: pd.DataFrame, *, ratio: str = "r_atm", exit_: str = "expiry", thresh: float = THRESH) -> dict:
    col = f"pnl_{exit_}"
    t = t.dropna(subset=[col])
    hi, lo = t[t[ratio] >= thresh], t[t[ratio] < thresh]
    mid = t["date"].min() + (t["date"].max() - t["date"].min()) / 2
    halves = []
    for part in (t[t["date"] < mid], t[t["date"] >= mid]):
        h, l = part[part[ratio] >= thresh], part[part[ratio] < thresh]
        halves.append(round(float(h[col].mean() - l[col].mean()), 4) if len(h) and len(l) else None)
    bt, months = _block_t(hi, lo, col)
    yr_all = t.groupby(t["date"].dt.year)[col].mean()
    yr_hi = hi.groupby(hi["date"].dt.year)[col].mean()
    why = []
    if len(hi) < MIN_N or len(lo) < MIN_N:
        verdict = "INCONCLUSIVE"
        why.append(f"n HIGH {len(hi)} / LOW {len(lo)} < {MIN_N}")
    else:
        if not hi[col].mean() > 0:
            why.append(f"mean HIGH {hi[col].mean():+.2%} ≤ 0")
        for k, hv in enumerate(halves, 1):
            if hv is None or not hv > 0:
                why.append(f"half {k}: HIGH − LOW {hv}")
        if bt is None or bt < 2.0:
            why.append(f"block t {bt if bt is None else round(bt, 2)} < 2.0")
        if len(yr_hi) and yr_hi.min() < yr_all.min():
            why.append(f"worst year HIGH {yr_hi.min():+.2%} ({int(yr_hi.idxmin())}) < ALL {yr_all.min():+.2%} ({int(yr_all.idxmin())})")
        verdict = "PASS" if not why else "FAIL"
    return {"verdict": verdict, "why": why, "n_all": len(t), "n_high": len(hi), "n_low": len(lo),
            "share_high": round(len(hi) / len(t), 3) if len(t) else None,
            "mean_all": round(float(t[col].mean()), 4), "mean_high": round(float(hi[col].mean()), 4) if len(hi) else None,
            "mean_low": round(float(lo[col].mean()), 4) if len(lo) else None,
            "win_high": round(float((hi[col] > 0).mean()), 3) if len(hi) else None,
            "win_low": round(float((lo[col] > 0).mean()), 3) if len(lo) else None,
            "halves_high_minus_low": halves, "block_t": None if bt is None else round(bt, 2), "months": months,
            "worst_year_all": (int(yr_all.idxmin()), round(float(yr_all.min()), 4)) if len(yr_all) else None,
            "worst_year_high": (int(yr_hi.idxmin()), round(float(yr_hi.min()), 4)) if len(yr_hi) else None,
            "credit_share_high": round(float(hi["credit_share"].mean()), 4) if len(hi) else None,
            "credit_share_low": round(float(lo["credit_share"].mean()), 4) if len(lo) else None}


#: Which source answered each vol-index load (bar store, or the Yahoo fallback).
VOL_SOURCES: dict[str, str] = {}


def load_vol(sym: str) -> pd.Series:
    """The vol index through the strangle desk's loader: the bar store first,
    Yahoo only as its labelled fallback. One fetch site, not a new one."""
    from .cli.index_strangle_paper import _series_src
    got = _series_src(sym, period="max")
    if not got:
        raise RuntimeError(f"no series for {sym} from the bar store or its Yahoo fallback")
    d, src = got
    VOL_SOURCES[sym] = src
    return d["Close" if "Close" in d.columns else "close"].astype(float)


def run(load_bars=None, load_vol_=load_vol) -> dict:
    if load_bars is None:
        from .daily_bars import load_bars as _lb
        load_bars = lambda s: _lb(s, "1d")  # noqa: E731
    out: dict = {"source": {"underlying": "golden bar store (adj_factor applied)",
                            "implied_vol": "Yahoo ^VIX / ^VXN daily close (labelled; not in the golden store)"},
                 "results": defaultdict(dict)}
    for sym, vsym in PAIRS.items():
        df = frame(load_bars(sym), load_vol_(vsym))
        out["source"][sym] = {"from": str(df.index[200].date()), "to": str(df.index[-1].date()),
                              "vol_days": int(df["iv"].notna().sum())}
        for skew in (False, True):
            for delta in (0.30, 0.20):
                for horizon in (20, 27):
                    t = trades(df, delta=delta, horizon=horizon, skew=skew)
                    key = f"{'skew' if skew else 'flat'}/d{int(delta*100)}/h{horizon}"
                    cell = {"skipped_missing_vol": t.attrs.get("skipped_missing_vol")}
                    for ratio in ("r_atm", "r_short"):
                        for exit_ in EXITS:
                            cell[f"{ratio}/{exit_}"] = grade(t, ratio=ratio, exit_=exit_)
                    if delta == 0.30 and horizon == 20:
                        cell["shape"] = {str(th): grade(t, ratio="r_atm", exit_="expiry", thresh=th)
                                         for th in SHAPE_THRESH}
                    out["results"][sym][key] = cell
    out["source"]["implied_vol_answered_by"] = dict(VOL_SOURCES)
    prim = [out["results"][s][f"{p}/d30/h20"]["r_atm/expiry"] for s in PAIRS for p in ("flat", "skew")]
    vs = [g["verdict"] for g in prim]
    out["verdict"] = ("INCONCLUSIVE" if "INCONCLUSIVE" in vs and "FAIL" not in vs
                      else "PASS" if all(v == "PASS" for v in vs) else "FAIL")
    out["results"] = dict(out["results"])
    return out
