"""Yield filter (real cost at expiry) and the early-close rule (model) on index spreads.

Gates: strategies/INDEX_SPREAD_YIELD_AND_EARLY_CLOSE_GATES_V1.md (committed first).

    python backtests/studies/index_spread_yield_early_close_v1.py [--placebo] [--chains DIR]

`--chains DIR` holds chain_SPY.json / chain_QQQ.json saved from
/api/options/quotes-daily for the model check (optional).
"""
from __future__ import annotations

import argparse
import io
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from tradepro_strategies import ivhv_index_spreads as V
from tradepro_strategies import spread_rules as SR
from tradepro_strategies.spread_backtest import bs_put

Z_PUT, Z_CALL = 0.841621, 1.036433          # 0.20-delta put, 0.15-delta call
WIDTH = 0.025
RULE = 0.15
SPLIT = pd.Timestamp("2017-01-01")
CACHE = Path.home() / ".cache" / "tradepro" / "fred"


def bs_call(S, K, T, sig):
    return bs_put(S, K, T, sig, V.R) + S - K * np.exp(-V.R * np.maximum(T, 0.0))


def yields() -> pd.DataFrame:
    CACHE.mkdir(parents=True, exist_ok=True)
    out = {}
    for s in ("DGS10", "DGS3MO"):
        f = CACHE / f"{s}.csv"
        if not f.exists():
            import requests
            r = requests.get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={s}&cosd=2005-01-01", timeout=60)
            r.raise_for_status()
            f.write_text(r.text)
        d = pd.read_csv(io.StringIO(f.read_text()))
        d.columns = ["date", "v"]
        out[s] = pd.to_numeric(d.set_index(pd.to_datetime(d["date"]))["v"], errors="coerce")
    return pd.DataFrame(out)


def strikes(S, iv, T):
    drift = (V.R + 0.5 * iv * iv) * T
    return S * math.exp(-Z_PUT * iv * math.sqrt(T) + drift), S * math.exp(Z_CALL * iv * math.sqrt(T) + drift)


def early(cr, d, w, final_d):
    """(value paid to close, exit step or None) under the 15% rule."""
    hit = np.flatnonzero(d < RULE * (w - d))
    if len(hit):
        return float(d[hit[0]]), int(hit[0])
    return float(final_d), None


def trades(df: pd.DataFrame) -> pd.DataFrame:
    C, IV, dates = df["close"].to_numpy(), df["iv"].to_numpy(), df.index
    exp = SR.expiry_weekly(dates)
    rows = []
    for i in range(200, len(df) - 1):
        e = exp(i)
        S, iv = C[i], IV[i]
        if e is None or e <= i or e >= len(df) or not (np.isfinite(iv) and iv > 0):
            continue
        T0 = (dates[e] - dates[i]).days / 365.0
        kp, kc = strikes(S, iv, T0)
        w = WIDTH * S
        js = np.arange(i + 1, e)
        Sj, ivj = C[js], IV[js]
        ok = np.isfinite(ivj) & (ivj > 0)
        js, Sj, ivj = js[ok], Sj[ok], ivj[ok]
        Tj = np.array([(dates[e] - dates[j]).days / 365.0 for j in js])
        r = {"date": dates[i], "life": e - i,
             "cost_put": min(max(kp - C[e], 0.0), w) / w, "cost_call": min(max(C[e] - kc, 0.0), w) / w}
        for run, skew in (("flat", False), ("skew", True)):
            cr = float(bs_put(S, kp, T0, V._sigma(iv, S, kp, skew), V.R) - bs_put(S, kp - w, T0, V._sigma(iv, S, kp - w, skew), V.R))
            d = (bs_put(Sj, kp, Tj, V._sigma(ivj, Sj, kp, skew), V.R)
                 - bs_put(Sj, kp - w, Tj, V._sigma(ivj, Sj, kp - w, skew), V.R)) if len(js) else np.array([])
            paid, step = early(cr, d, w, r["cost_put"] * w)
            r[f"put_{run}_credit"] = cr / w
            r[f"put_{run}_hold"] = cr / w - r["cost_put"] - V.COST_ENTRY
            r[f"put_{run}_early"] = (cr - paid) / w - V.COST_ENTRY - (V.COST_EXIT if step is not None else 0.0)
            r[f"put_{run}_early_paid"] = paid / w
            r[f"put_{run}_early_days"] = (js[step] - i) if step is not None else e - i
            r[f"put_{run}_closed_early"] = step is not None
        cr = float(bs_call(S, kc, T0, iv) - bs_call(S, kc + w, T0, iv))
        d = (bs_call(Sj, kc, Tj, ivj) - bs_call(Sj, kc + w, Tj, ivj)) if len(js) else np.array([])
        paid, step = early(cr, d, w, r["cost_call"] * w)
        r["call_flat_credit"] = cr / w
        r["call_flat_hold"] = cr / w - r["cost_call"] - V.COST_ENTRY
        r["call_flat_early"] = (cr - paid) / w - V.COST_ENTRY - (V.COST_EXIT if step is not None else 0.0)
        r["call_flat_early_paid"] = paid / w
        r["call_flat_early_days"] = (js[step] - i) if step is not None else e - i
        r["call_flat_closed_early"] = step is not None
        rows.append(r)
    return pd.DataFrame(rows)


# ── statistics ──────────────────────────────────────────────────────────

def year_jack(t: pd.DataFrame, col: str, cond: str):
    def diff(x):
        a, b = x.loc[x[cond], col], x.loc[~x[cond], col]
        return a.mean() - b.mean() if len(a) and len(b) else np.nan
    full = diff(t)
    yrs = t["date"].dt.year
    loo = np.array([diff(t[yrs != y]) for y in sorted(yrs.unique())])
    loo = loo[np.isfinite(loo)]
    g = len(loo)
    se = math.sqrt((g - 1) / g * ((loo - loo.mean()) ** 2).sum()) if g > 2 else 0
    return full, (full / se if se > 0 else None)


def month_t(t: pd.DataFrame, a: str, b: str):
    m = t.groupby(t["date"].dt.to_period("M"))[[a, b]].mean().dropna()
    d = m[a] - m[b]
    sd = d.std(ddof=1)
    return float(d.mean() / (sd / math.sqrt(len(d)))) if len(d) > 2 and sd > 0 else None


def pct(x, n=1):
    return None if x is None or not np.isfinite(x) else round(100 * float(x), n)


def yield_filter(t: pd.DataFrame) -> dict:
    out = {"days": {c: int(t[c].sum()) for c in ("rising", "falling", "inverted")}, "all_days": len(t)}
    for side in ("put", "call"):
        col = f"cost_{side}"
        out[f"{side}_cost_all_days_pct_of_width"] = pct(t[col].mean())
        out[f"{side}_corr_yield_change_vs_cost"] = round(float(t["dy20"].corr(t[col])), 3)
        for c in ("rising", "falling", "inverted"):
            full, tt = year_jack(t, col, c)
            h1, _ = year_jack(t[t.date < SPLIT], col, c)
            h2, _ = year_jack(t[t.date >= SPLIT], col, c)
            x22, _ = year_jack(t[t.date.dt.year != 2022], col, c)
            run = "skew" if side == "put" else "flat"
            out[f"{side}_{c}"] = {
                "cost_in_state": pct(t.loc[t[c], col].mean()), "cost_other_days": pct(t.loc[~t[c], col].mean()),
                "diff_points": pct(full), "t_year_jackknife": None if tt is None else round(tt, 2),
                "diff_to_2016": pct(h1), "diff_from_2017": pct(h2), "diff_without_2022": pct(x22),
                "MODEL_pnl_in_state": pct(t.loc[t[c], f"{side}_{run}_hold"].mean()),
                "MODEL_pnl_other_days": pct(t.loc[~t[c], f"{side}_{run}_hold"].mean())}
    return out


def early_close(t: pd.DataFrame) -> dict:
    out = {}
    for key in ("put_flat", "put_skew", "call_flat"):
        h, e = f"{key}_hold", f"{key}_early"
        side = key.split("_")[0]
        yh, ye = t.groupby(t.date.dt.year)[h].mean(), t.groupby(t.date.dt.year)[e].mean()

        def ratio(x, paid):
            return round(float(x[f"{key}_credit"].mean() / x[paid].mean()), 2) if x[paid].mean() > 0 else None
        a, b = t[t.date < SPLIT], t[t.date >= SPLIT]
        out[key] = {
            "n": len(t), "MODEL_hold_pct": pct(t[h].mean(), 2), "MODEL_early_pct": pct(t[e].mean(), 2),
            "diff_pct": pct(t[e].mean() - t[h].mean(), 2), "t_monthly_block": None if month_t(t, e, h) is None else round(month_t(t, e, h), 2),
            "diff_to_2016": pct(a[e].mean() - a[h].mean(), 2), "diff_from_2017": pct(b[e].mean() - b[h].mean(), 2),
            "worst_year_hold": [int(yh.idxmin()), pct(yh.min())], "worst_year_early": [int(ye.idxmin()), pct(ye.min())],
            "closed_early_pct": pct(t[f"{key}_closed_early"].mean()), "mean_days_held_early": round(float(t[f"{key}_early_days"].mean()), 1),
            "mean_days_held_hold": round(float(t["life"].mean()), 1),
            "per_100_days_at_risk_hold": pct(100 * t[h].sum() / t["life"].sum(), 2),
            "per_100_days_at_risk_early": pct(100 * t[e].sum() / t[f"{key}_early_days"].sum(), 2),
            "credit_over_cost_hold": {"all": ratio(t, f"cost_{side}"), "to_2016": ratio(a, f"cost_{side}"), "from_2017": ratio(b, f"cost_{side}")},
            "credit_over_cost_early": {"all": ratio(t, f"{key}_early_paid"), "to_2016": ratio(a, f"{key}_early_paid"), "from_2017": ratio(b, f"{key}_early_paid")},
            "win_hold_pct": pct((t[h] > 0).mean()), "win_early_pct": pct((t[e] > 0).mean())}
    return out


def model_check(sym: str, df: pd.DataFrame, path: Path) -> dict:
    q = pd.read_json(path)
    q["capture_date"] = pd.to_datetime(q["capture_date"]).dt.tz_localize(None).dt.normalize()
    q["expiry"] = pd.to_datetime(q["expiry"]).dt.tz_localize(None).dt.normalize()
    rows = []
    for (cd, ex), g in q.groupby(["capture_date", "expiry"]):
        dte = (ex - cd).days
        iv = df["iv"].reindex([cd]).iloc[0] if cd in df.index else np.nan
        S = float(g["spot"].dropna().median()) if g["spot"].notna().any() else np.nan
        if not (21 <= dte <= 45) or not np.isfinite(iv) or not np.isfinite(S):
            continue
        T = dte / 365.0
        kp, kc = strikes(S, iv, T)
        w = WIDTH * S
        for side, k1, k2, right in (("put", kp, kp - w, "P"), ("call", kc, kc + w, "C")):
            x = g[(g["right"] == right) & (g["bid"] > 0) & (g["ask"] > 0)]
            if len(x) < 2:
                continue
            s1 = x.iloc[(x["strike"] - k1).abs().argsort()[:1]].iloc[0]
            s2 = x.iloc[(x["strike"] - k2).abs().argsort()[:1]].iloc[0]
            if s1.strike == s2.strike or abs(s1.strike - k1) > 0.01 * S or abs(s2.strike - k2) > 0.01 * S:
                continue
            wd = abs(s1.strike - s2.strike)
            f = bs_put if side == "put" else (lambda S_, K_, T_, sg, r=None: bs_call(S_, K_, T_, sg))
            flat = float(f(S, s1.strike, T, iv, V.R) - f(S, s2.strike, T, iv, V.R)) / wd
            skew = float(f(S, s1.strike, T, V._sigma(iv, S, s1.strike, side == "put"), V.R)
                         - f(S, s2.strike, T, V._sigma(iv, S, s2.strike, side == "put"), V.R)) / wd
            rows.append({"date": cd, "side": side, "src": s1.source,
                         "mid": ((s1.bid + s1.ask) / 2 - (s2.bid + s2.ask) / 2) / wd, "natural": (s1.bid - s2.ask) / wd,
                         "flat": flat, "skew": skew})
    r = pd.DataFrame(rows)
    out = {}
    for side in ("put", "call"):
        x = r[r.side == side] if len(r) else r
        if not len(x):
            out[side] = {"days": 0}
            continue
        out[side] = {"days": int(x.date.nunique()), "quotes": len(x), "sources": x.src.value_counts().to_dict(),
                     "real_mid_pct_of_width": pct(x.mid.median()), "real_bid_ask_pct_of_width": pct(x.natural.median()),
                     "model_flat_pct_of_width": pct(x.flat.median()), "model_skew_pct_of_width": pct(x["skew"].median()),
                     "real_mid_over_model_flat": round(float((x.mid / x.flat).median()), 2),
                     "real_mid_over_model_skew": round(float((x.mid / x["skew"]).median()), 2),
                     "real_bid_ask_over_model_skew": round(float((x.natural / x["skew"]).median()), 2)}
    return out


def placebo(paths: int = 16) -> dict:
    """Random walks priced at their true constant volatility: early close at a
    fair price must earn the same as holding, before costs."""
    dates = pd.bdate_range("2007-01-02", "2026-11-30")
    vol, res = 0.16, {"put_flat": [], "call_flat": []}
    for seed in range(paths):
        rng = np.random.default_rng(100 + seed)
        r = rng.normal((V.R - 0.5 * vol * vol) / 252, vol / math.sqrt(252), len(dates))
        t = trades(pd.DataFrame({"close": 100 * np.exp(np.cumsum(r)), "iv": vol}, index=dates))
        for k in res:
            res[k].append(float((t[f"{k}_early"] + np.where(t[f"{k}_closed_early"], V.COST_EXIT, 0) - t[f"{k}_hold"]).mean()))
    return {"paths": paths, **{f"{k}_early_minus_hold_before_costs_pct": {
        "mean": pct(np.mean(v), 2), "se": pct(np.std(v, ddof=1) / math.sqrt(paths), 2),
        "one_path_sd": pct(np.std(v, ddof=1), 2)} for k, v in res.items()}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--placebo", action="store_true")
    ap.add_argument("--chains", default="")
    a = ap.parse_args(argv)
    if a.placebo:
        print(json.dumps(placebo(), indent=1))
        return 0
    from tradepro_strategies.daily_bars import load_bars
    y = yields()
    out = {"gates": "INDEX_SPREAD_YIELD_AND_EARLY_CLOSE_GATES_V1.md", "placebo": placebo()}
    for sym, vsym in V.PAIRS.items():
        df = V.frame(load_bars(sym, "1d"), V.load_vol(vsym))
        yy = y.reindex(df.index.union(y.index)).ffill().reindex(df.index)
        df["dy20"] = yy["DGS10"] - yy["DGS10"].shift(20)
        df["curve"] = yy["DGS10"] - yy["DGS3MO"]
        t = trades(df)
        t = t.join(df[["dy20", "curve"]], on="date").dropna(subset=["dy20", "curve"])
        t["rising"], t["falling"], t["inverted"] = t.dy20 > 0.25, t.dy20 < -0.25, t.curve < 0
        out[sym] = {"from": str(t.date.min().date()), "to": str(t.date.max().date()), "trades": len(t),
                    "vol_source": V.VOL_SOURCES.get(vsym),
                    "MODEL_credit_pct_of_width": {k: pct(t[f"{k}_credit"].mean()) for k in ("put_flat", "put_skew", "call_flat")},
                    "yield_filter_REAL": yield_filter(t), "early_close_MODEL": early_close(t)}
        f = Path(a.chains) / f"chain_{sym}.json" if a.chains else None
        if f and f.exists():
            out[sym]["model_check"] = model_check(sym, df, f)
    p = Path(__file__).resolve().parents[1] / "index_spread_yield_early_close_v1_result.json"
    p.write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(out, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
