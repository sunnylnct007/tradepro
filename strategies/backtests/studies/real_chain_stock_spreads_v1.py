"""Single-stock put spreads at real historical bid/ask (free DoltHub snapshots).

Gates: strategies/REAL_CHAIN_STOCK_SPREADS_GATES_V1.md (committed first).

    python backtests/studies/real_chain_stock_spreads_v1.py [--dry]

Reads ~/.cache/tradepro/dolthub_options/STOCKS.jsonl (see fetch_stocks.py there).
`--dry` prints counts only, for checking the mechanics without seeing a result.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path

import numpy as np
import pandas as pd

from tradepro_strategies import ivhv_index_spreads as V
from tradepro_strategies.spread_backtest import bs_put

CACHE = Path.home() / ".cache" / "tradepro" / "dolthub_options"
FEE = 0.002
SPLITS = ("any_day", "after_earnings", "pullback")


def load_quotes() -> pd.DataFrame:
    rows = []
    for line in (CACHE / "STOCKS.jsonl").read_text().splitlines():
        x = json.loads(line)
        for r in x.get("rows") or []:
            rows.append((x["date"], r["act_symbol"], r["expiration"], r["strike"], r["bid"], r["ask"], r["vol"], r["delta"]))
    q = pd.DataFrame(rows, columns=["date", "sym", "expiry", "strike", "bid", "ask", "iv", "delta"])
    for c in ("strike", "bid", "ask", "iv", "delta"):
        q[c] = pd.to_numeric(q[c], errors="coerce")
    q["date"], q["expiry"] = pd.to_datetime(q["date"]), pd.to_datetime(q["expiry"])
    q["sym"] = q["sym"].str.replace(".", "-", regex=False)
    return q.drop_duplicates(["date", "sym", "expiry", "strike"])


def load_px(sym: str):
    from tradepro_strategies.daily_bars import load_bars
    try:
        b = load_bars(sym, "1d")
    except Exception:  # noqa: BLE001
        return None
    if b is None or not len(b):
        return None
    idx = pd.to_datetime([str(t)[:10] for t in b.index])
    f = b["adj_factor"].fillna(1.0).astype(float).to_numpy() if "adj_factor" in b.columns else 1.0
    px = pd.DataFrame({"close": b["close"].astype(float).to_numpy(), "adj": b["close"].astype(float).to_numpy() * f}, index=idx)
    px = px[~px.index.duplicated(keep="last")].sort_index()
    a = px["adj"]
    px["e20"], px["e50"] = a.ewm(span=20, adjust=False).mean(), a.ewm(span=50, adjust=False).mean()
    d = a.diff()
    up = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    px["rsi"] = (100 - 100 / (1 + up / dn.replace(0, np.nan))).fillna(100)
    px["pullback"] = (px.e20 > px.e50) & (a <= px.e50 * 1.02) & (px.rsi < 45) & (np.arange(len(px)) >= 100)
    px["hv20"] = np.log(a).diff().rolling(20).std() * math.sqrt(252)
    return px


def chain_spot(x: pd.DataFrame):
    """Strike at −0.50 delta, from the two listed puts nearest it."""
    y = x.dropna(subset=["delta"]).copy()
    y["g"] = (y.delta + 0.5).abs()
    y = y.sort_values("g").head(2)
    if not len(y) or y.g.iloc[0] > 0.12:
        return None
    if len(y) == 2 and y.delta.iloc[0] != y.delta.iloc[1]:
        (d0, k0), (d1, k1) = (y.delta.iloc[0], y.strike.iloc[0]), (y.delta.iloc[1], y.strike.iloc[1])
        k = k0 + (-0.5 - d0) * (k1 - k0) / (d1 - d0)
        if min(k0, k1) * 0.9 <= k <= max(k0, k1) * 1.1:
            return float(k)
    return float(y.strike.iloc[0])


def leg(x: pd.DataFrame, short, S: float, share: float, lo: float, hi: float):
    gap = short.strike - x.strike
    c = x[(x.ask > 0) & (gap >= lo * S) & (gap <= hi * S)]
    if not len(c):
        return None
    return c.iloc[(c.strike - (short.strike - share * S)).abs().argsort()[:1]].iloc[0]


def trades(q: pd.DataFrame, earn: dict) -> tuple[pd.DataFrame, dict]:
    rows, info = [], {"names_without_bars": [], "names_without_quotes": []}
    for sym, qs in q.groupby("sym"):
        px = load_px(sym)
        if px is None:
            info["names_without_bars"].append(sym)
            continue
        days = px.index
        pos = {d: i for i, d in enumerate(days)}
        ed = pd.to_datetime(earn.get(sym) or earn.get(sym.replace("-", ".")) or [])
        ed = ed.sort_values() if len(ed) else ed
        # sessions-after-report for every day: index of day − index of first session on/after the report
        rep_idx = np.array([int(days.searchsorted(e)) for e in ed]) if len(ed) else np.array([], int)
        for d, g in qs.groupby("date"):
            i = pos.get(d)
            if i is None:
                continue
            ex = [e for e in g.expiry.unique() if 21 <= (pd.Timestamp(e) - d).days <= 45]
            if not ex:
                continue
            e = pd.Timestamp(min(ex, key=lambda z: abs((pd.Timestamp(z) - d).days - 30)))
            j = int(days.searchsorted(e, side="right")) - 1
            if e > days[-1] or j <= i:
                continue
            x = g[g.expiry == e]
            cs = chain_spot(x)
            close = float(px.close.iloc[i])
            if cs is None and not close > 0:
                continue
            use_chain = cs is not None and abs(close / cs - 1) > 0.05
            S = cs if use_chain else close
            ST = S * float(px.adj.iloc[j] / px.adj.iloc[i])
            s = x[(x.bid > 0) & (x.ask >= x.bid) & x.delta.abs().between(0.18, 0.33)]
            if not len(s):
                continue
            sh = s.iloc[(s.delta.abs() - 0.25).abs().argsort()[:1]].iloc[0]
            r = {"sym": sym, "date": d, "expiry": e, "dte": (e - d).days, "S": S, "chain_spot": use_chain,
                 "stock_ret": float(px.adj.iloc[j] / px.adj.iloc[i] - 1), "delta": sh.delta,
                 "pullback": bool(px.pullback.iloc[i]), "i": i, "short_strike": float(sh.strike)}
            if len(ed):
                since = i - rep_idx
                r["earn_cov"] = bool(ed.min() <= d <= ed.max() + pd.Timedelta(days=100))
                r["after_earnings"] = bool(((since >= 1) & (since <= 3)).any())
                r["earnings_inside"] = bool(((ed > d) & (ed <= e)).any())
            else:
                r["earn_cov"], r["after_earnings"], r["earnings_inside"] = False, False, None
            for tag, share, lo, hi in (("w5", 0.05, 0.025, 0.08), ("w10", 0.10, 0.07, 0.13)):
                lg = leg(x, sh, S, share, lo, hi)
                if lg is None:
                    continue
                w = sh.strike - lg.strike
                nat = (sh.bid - lg.ask) / w
                mid = ((sh.bid + sh.ask) / 2 - (lg.bid + lg.ask) / 2) / w
                cost = min(max(sh.strike - ST, 0.0), w) / w
                r.update({f"{tag}_nat": nat, f"{tag}_mid": mid, f"{tag}_cost": cost, f"{tag}_width": w / S, f"{tag}_long": float(lg.strike), f"{tag}_long_delta": float(lg.delta)})
                if nat > 0:
                    r[f"{tag}_pnl"] = nat - cost - FEE - (FEE if cost > 0 else 0.0)
                    r[f"{tag}_pnl_f50"] = (nat + mid) / 2 - cost - FEE - (FEE if cost > 0 else 0.0)
                if tag == "w5":
                    hv = float(px.hv20.iloc[i])
                    if np.isfinite(hv) and hv > 0:
                        T = r["dte"] / 365.0
                        r["model"] = float(bs_put(S, sh.strike, T, hv, V.R) - bs_put(S, lg.strike, T, hv, V.R)) / w
            if "w5_nat" in r:
                rows.append(r)
    return pd.DataFrame(rows), info


def pct(x, n=2):
    return None if x is None or not np.isfinite(x) else round(100 * float(x), n)


def month_t(s: pd.DataFrame, col: str):
    m = s.groupby(s["date"].dt.to_period("M"))[col].mean().dropna()
    sd = m.std(ddof=1)
    return round(float(m.mean() / (sd / math.sqrt(len(m)))), 2) if len(m) > 2 and sd > 0 else None


def jack_t(s: pd.DataFrame, col: str):
    g = s.groupby(s["date"].dt.to_period("M"))[col].agg(["sum", "count"])
    if len(g) < 3:
        return None
    loo = (g["sum"].sum() - g["sum"]) / (g["count"].sum() - g["count"])
    se = math.sqrt((len(g) - 1) / len(g) * ((loo - loo.mean()) ** 2).sum())
    return round(float(s[col].mean() / se), 2) if se > 0 else None


def block(s: pd.DataFrame, tag: str = "w5") -> dict:
    s = s.dropna(subset=[f"{tag}_pnl"])
    if not len(s):
        return {"n": 0}
    c = s[f"{tag}_cost"].mean()
    return {"n": len(s), "names": int(s.sym.nunique()),
            "credit_bid_ask_pct_of_width": pct(s[f"{tag}_nat"].mean()), "cost_at_expiry_pct_of_width": pct(c),
            "credit_over_cost": round(float(s[f"{tag}_nat"].mean() / c), 2) if c > 0 else None,
            "mean_pnl_pct_of_width": pct(s[f"{tag}_pnl"].mean()), "mean_pnl_midway_fill": pct(s[f"{tag}_pnl_f50"].mean()),
            "win_pct": pct((s[f"{tag}_pnl"] > 0).mean(), 1), "full_loss_pct": pct((s[f"{tag}_cost"] >= 1).mean(), 1),
            "t_monthly_block": month_t(s, f"{tag}_pnl"), "stock_mean_return_pct": pct(s.stock_ret.mean()),
            "mean_short_delta": round(float(s.delta.mean()), 3), "mean_width_pct_of_spot": pct(s[f"{tag}_width"].mean(), 1)}


def split_report(t: pd.DataFrame, mask, name_mean: pd.Series, mid, tag: str = "w5") -> dict:
    s = t[mask]
    out = {"all": block(s, tag), "first_half": block(s[s.date < mid], tag), "second_half": block(s[s.date >= mid], tag)}
    v = s.dropna(subset=[f"{tag}_pnl"]).copy()
    if len(v):
        out["by_year"] = {int(y): [len(g), pct(g[f"{tag}_pnl"].mean())] for y, g in v.groupby(v.date.dt.year)}
        v["ex"] = v[f"{tag}_pnl"] - v.sym.map(name_mean)
        out["vs_same_name_any_day"] = {k: {"excess_pct": pct(g.ex.mean()), "t": jack_t(g, "ex")} for k, g in
                                       (("all", v), ("first_half", v[v.date < mid]), ("second_half", v[v.date >= mid])) if len(g)}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args(argv)
    q = load_quotes()
    p = os.path.expanduser("~/.tradepro/research/earnings_history.json")
    earn = json.load(open(p)) if os.path.exists(p) else {}
    t, info = trades(q, earn)
    if a.dry:
        print({"quote_rows": len(q), "snapshot_dates": int(q.date.nunique()), "names_quoted": int(q.sym.nunique()),
               "trades": len(t), "names_traded": int(t.sym.nunique()), "chain_spot_share_pct": pct(t.chain_spot.mean(), 1),
               "earnings_covered_pct": pct(t.earn_cov.mean(), 1), "after_earnings_n": int((t.after_earnings & t.earn_cov).sum()),
               "pullback_n": int(t.pullback.sum()), "mean_delta": round(float(t.delta.mean()), 3),
               "mean_width_pct": pct(t.w5_width.mean(), 1), "w10_share_pct": pct(t.w10_nat.notna().mean(), 1), **info})
        return 0
    wanted = [n for n in json.loads((CACHE / "stock_names.json").read_text()) if n not in ("SPY", "QQQ", "IWM")]
    info["names_without_quotes"] = sorted(set(wanted) - set(q.sym.unique()))
    mid = t.date.min() + (t.date.max() - t.date.min()) / 2
    nm = t.dropna(subset=["w5_pnl"]).groupby("sym")["w5_pnl"].mean()
    masks = {"any_day": pd.Series(True, index=t.index), "after_earnings": t.after_earnings & t.earn_cov, "pullback": t.pullback}
    out = {"gates": "REAL_CHAIN_STOCK_SPREADS_GATES_V1.md", "first": str(t.date.min().date()), "last": str(t.date.max().date()),
           "half_split": str(mid.date()), "trades": len(t), "names": int(t.sym.nunique()), **info,
           "chain_spot_share_pct": pct(t.chain_spot.mean(), 1), "earnings_covered_pct": pct(t.earn_cov.mean(), 1),
           "splits": {k: split_report(t, m, nm, mid) for k, m in masks.items()},
           "width_10pct_reported": {k: block(t[m], "w10") for k, m in masks.items()}}
    v = t.dropna(subset=["w5_pnl"])
    cov = v[v.earn_cov]
    out["any_day_by_earnings_inside_life"] = {"report_inside": block(cov[cov.earnings_inside == True]),  # noqa: E712
                                              "no_report_inside": block(cov[cov.earnings_inside == False])}  # noqa: E712
    per = {}
    for sym, g in v.groupby("sym"):
        b = block(g)
        mc = g.dropna(subset=["model"])
        b["real_mid_over_model"] = round(float(mc.w5_mid.mean() / mc.model.mean()), 2) if len(mc) and mc.model.mean() > 0 else None
        b["pullback"] = {k: block(g[g.pullback]).get(k) for k in ("n", "mean_pnl_pct_of_width", "credit_over_cost")}
        b["after_earnings"] = {k: block(g[g.after_earnings & g.earn_cov]).get(k) for k in ("n", "mean_pnl_pct_of_width", "credit_over_cost")}
        per[sym] = b
    out["by_name"] = per
    big = {s: b for s, b in per.items() if b["n"] >= 50}
    out["names_positive"] = f"{sum(1 for b in big.values() if b['mean_pnl_pct_of_width'] > 0)} of {len(big)}"
    top5 = sorted(big, key=lambda s: -big[s]["mean_pnl_pct_of_width"])[:5]
    out["any_day_without_five_best_names"] = {"removed": top5, **block(v[~v.sym.isin(top5)])}
    mc = v.dropna(subset=["model"])
    out["model_check_real_mid_over_model"] = {"all": round(float(mc.w5_mid.mean() / mc.model.mean()), 2),
                                              **{int(y): round(float(g.w5_mid.mean() / g.model.mean()), 2) for y, g in mc.groupby(mc.date.dt.year)}}
    f = Path(__file__).resolve().parents[1] / "real_chain_stock_spreads_v1_result.json"
    f.write_text(json.dumps(out, indent=1, default=str))
    print("wrote", f)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
