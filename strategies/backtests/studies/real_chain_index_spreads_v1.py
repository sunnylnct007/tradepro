"""Index credit spreads at real historical bid/ask (free DoltHub chain snapshots).

Gates: strategies/REAL_CHAIN_INDEX_SPREADS_GATES_V1.md (committed first).

    python backtests/studies/real_chain_index_spreads_v1.py [--chains DIR]

Reads ~/.cache/tradepro/dolthub_options/{SPY,QQQ}.jsonl (see fetch.py there).
`--chains DIR` holds chain_SPY.json / chain_QQQ.json from TradePro's own capture,
for the source cross-check.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from tradepro_strategies import ivhv_index_spreads as V
from tradepro_strategies.spread_backtest import bs_put

CACHE = Path.home() / ".cache" / "tradepro" / "dolthub_options"
FEE = 0.002
WIDTH = 0.025


def load_quotes(sym: str) -> pd.DataFrame:
    rows = []
    for line in (CACHE / f"{sym}.jsonl").read_text().splitlines():
        x = json.loads(line)
        for r in x.get("rows") or []:
            rows.append((x["date"], r["expiration"], r["call_put"], r["strike"], r["bid"], r["ask"], r["vol"], r["delta"]))
    q = pd.DataFrame(rows, columns=["date", "expiry", "right", "strike", "bid", "ask", "iv", "delta"])
    for c in ("strike", "bid", "ask", "iv", "delta"):
        q[c] = pd.to_numeric(q[c], errors="coerce")
    q["date"], q["expiry"] = pd.to_datetime(q["date"]), pd.to_datetime(q["expiry"])
    return q.drop_duplicates(["date", "expiry", "right", "strike"])


def load_px(sym: str) -> pd.DataFrame:
    from tradepro_strategies.daily_bars import load_bars
    b = load_bars(sym, "1d")
    idx = pd.to_datetime([str(t)[:10] for t in b.index])
    f = b["adj_factor"].fillna(1.0).astype(float).to_numpy() if "adj_factor" in b.columns else 1.0
    px = pd.DataFrame({"raw": b["close"].astype(float).to_numpy(), "adj": b["close"].astype(float).to_numpy() * f}, index=idx)
    return px[~px.index.duplicated(keep="last")].sort_index()


def pick(side: pd.DataFrame, target: float, lo: float, hi: float, S: float, sign: int):
    """(short row, long row) or None. sign −1 = put spread (long below), +1 = call spread."""
    s = side[(side.bid > 0) & (side.ask >= side.bid) & side.delta.abs().between(lo, hi)]
    if not len(s):
        return None
    sh = s.iloc[(s.delta.abs() - target).abs().argsort()[:1]].iloc[0]
    gap = sign * (side.strike - sh.strike)
    lg = side[(side.ask > 0) & (gap >= 0.015 * S) & (gap <= 0.04 * S)]
    if not len(lg):
        return None
    want = sh.strike + sign * WIDTH * S
    lg = lg.iloc[(lg.strike - want).abs().argsort()[:1]].iloc[0]
    return sh, lg


def trades(sym: str, q: pd.DataFrame, px: pd.DataFrame, iv: pd.Series) -> tuple[pd.DataFrame, dict]:
    days = px.index
    rows, skipped = [], {"no_expiry": 0, "no_put_legs": 0, "put_credit_not_positive": 0, "not_expired_yet": 0, "no_spot": 0}
    for d, g in q.groupby("date"):
        if d not in px.index:
            skipped["no_spot"] += 1
            continue
        S = float(px.raw[d])
        ex = [e for e in g.expiry.unique() if 21 <= (pd.Timestamp(e) - d).days <= 45]
        if not ex:
            skipped["no_expiry"] += 1
            continue
        e = pd.Timestamp(min(ex, key=lambda x: abs((pd.Timestamp(x) - d).days - 30)))
        j = int(days.searchsorted(e, side="right")) - 1
        if e > days[-1] or j < 0 or days[j] <= d:
            skipped["not_expired_yet"] += 1
            continue
        ST = float(px.raw.iloc[j])
        x = g[g.expiry == e]
        r = {"date": d, "expiry": e, "settle": days[j], "dte": (e - d).days, "S": S, "ST": ST}
        T = r["dte"] / 365.0
        v = float(iv.get(d, np.nan))
        for side, right, tgt, lo, hi, sign in (("put", "Put", 0.20, 0.13, 0.28, -1), ("call", "Call", 0.15, 0.09, 0.22, 1)):
            got = pick(x[x.right == right], tgt, lo, hi, S, sign)
            if got is None:
                continue
            sh, lg = got
            w = abs(sh.strike - lg.strike)
            nat = (sh.bid - lg.ask) / w
            mid = ((sh.bid + sh.ask) / 2 - (lg.bid + lg.ask) / 2) / w
            cost = min(max(sign * (ST - sh.strike), 0.0), w) / w
            r.update({f"{side}_w": w, f"{side}_k": sh.strike, f"{side}_delta": sh.delta, f"{side}_nat": nat, f"{side}_mid": mid,
                      f"{side}_cost": cost, f"{side}_iv_short": sh.iv, f"{side}_iv_long": lg.iv})
            if nat > 0:
                r[f"{side}_pnl"] = nat - cost - FEE - (FEE if cost > 0 else 0.0)
            if side == "put" and np.isfinite(v) and v > 0:
                r["put_model_skew"] = float(bs_put(S, sh.strike, T, V._sigma(v, S, sh.strike, True), V.R)
                                            - bs_put(S, lg.strike, T, V._sigma(v, S, lg.strike, True), V.R)) / w
        if "put_w" not in r:
            skipped["no_put_legs"] += 1
            continue
        if "put_pnl" not in r:
            skipped["put_credit_not_positive"] += 1
        if "put_pnl" in r and "call_pnl" in r:
            wm = max(r["put_w"], r["call_w"])
            r["condor_pnl"] = (r["put_nat"] * r["put_w"] + r["call_nat"] * r["call_w"]
                               - r["put_cost"] * r["put_w"] - r["call_cost"] * r["call_w"]) / wm - 2 * FEE \
                - (FEE if (r["put_cost"] > 0 or r["call_cost"] > 0) else 0.0)
        rows.append(r)
    return pd.DataFrame(rows), skipped


def month_t(s: pd.DataFrame, col: str):
    m = s.groupby(s["date"].dt.to_period("M"))[col].mean().dropna()
    sd = m.std(ddof=1)
    return round(float(m.mean() / (sd / math.sqrt(len(m)))), 2) if len(m) > 2 and sd > 0 else None


def pct(x, n=2):
    return None if x is None or not np.isfinite(x) else round(100 * float(x), n)


def summary(t: pd.DataFrame, side: str) -> dict:
    s = t.dropna(subset=[f"{side}_pnl"])
    if not len(s):
        return {"n": 0}
    yr = s.groupby(s.date.dt.year)[f"{side}_pnl"].mean()
    out = {"n": len(s), "mean_pnl_pct_of_width": pct(s[f"{side}_pnl"].mean()), "win_pct": pct((s[f"{side}_pnl"] > 0).mean(), 1),
           "t_monthly_block": month_t(s, f"{side}_pnl"), "worst_year": [int(yr.idxmin()), pct(yr.min())],
           "by_year": {int(y): pct(v) for y, v in yr.items()}}
    if side in ("put", "call"):
        c = s[f"{side}_cost"].mean()
        out.update({"credit_bid_ask_pct_of_width": pct(s[f"{side}_nat"].mean()), "credit_mid_pct_of_width": pct(s[f"{side}_mid"].mean()),
                    "cost_at_expiry_pct_of_width": pct(c), "full_loss_pct": pct((s[f"{side}_cost"] >= 1).mean(), 1),
                    "credit_over_cost_bid_ask": round(float(s[f"{side}_nat"].mean() / c), 2) if c > 0 else None,
                    "credit_over_cost_mid": round(float(s[f"{side}_mid"].mean() / c), 2) if c > 0 else None,
                    "mean_short_delta": round(float(s[f"{side}_delta"].mean()), 3), "mean_width_pct_of_spot": pct((s[f"{side}_w"] / s.S).mean())})
    return out


def account(t: pd.DataFrame, px: pd.DataFrame, col: str) -> dict:
    s = t.dropna(subset=[col]).sort_values("date")
    eq, last, pts = 1.0, pd.Timestamp.min, []
    for r in s.itertuples():
        if r.date <= last:
            continue
        eq *= 1 + getattr(r, col)
        last = r.settle
        pts.append((r.date, r.settle, eq))
    if len(pts) < 3:
        return {"cycles": len(pts)}
    start, end = pts[0][0], pts[-1][1]
    yrs = (end - start).days / 365.25
    curve = np.array([1.0] + [p[2] for p in pts])
    dd = float((curve / np.maximum.accumulate(curve) - 1).min())
    idx = px.adj[start:end]
    return {"cycles": len(pts), "from": str(start.date()), "to": str(end.date()),
            "spread_account_yearly_pct": pct(eq ** (1 / yrs) - 1), "spread_account_worst_drawdown_pct": pct(dd, 1),
            "index_yearly_pct": pct((idx.iloc[-1] / idx.iloc[0]) ** (1 / yrs) - 1),
            "index_worst_drawdown_pct": pct(float((idx / idx.cummax() - 1).min()), 1)}


def cross_check(q: pd.DataFrame, path: Path) -> dict:
    c = pd.read_json(path)
    c["date"] = pd.to_datetime(c["capture_date"]).dt.tz_localize(None).dt.normalize()
    c["expiry"] = pd.to_datetime(c["expiry"]).dt.tz_localize(None).dt.normalize()
    c["right"] = c["right"].map({"P": "Put", "C": "Call"})
    c = c[(c.bid > 0) & (c.ask > 0)]
    m = q.merge(c, on=["date", "expiry", "right", "strike"], suffixes=("_d", "_t"))
    m = m[(m.bid_d > 0) & m.delta_d.abs().between(0.10, 0.35)]
    if not len(m):
        return {"matched_quotes": 0}
    md, mt = (m.bid_d + m.ask_d) / 2, (m.bid_t + m.ask_t) / 2
    return {"matched_quotes": len(m), "days": int(m.date.nunique()),
            "median_abs_gap_pct_of_mid": pct(((md - mt).abs() / mt).median(), 1),
            "median_signed_gap_pct_of_mid": pct(((md - mt) / mt).median(), 1)}


def price_rule(sym: str, vsym: str, t: pd.DataFrame, mid) -> dict:
    """Amendment 2: take the trade only when credit >= 1.5x the historical break-even."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import index_spread_yield_early_close_v1 as Y
    from tradepro_strategies.daily_bars import load_bars
    hist = Y.trades(V.frame(load_bars(sym, "1d"), V.load_vol(vsym)))[["date", "cost_put"]].sort_values("date")
    hist["be"] = hist["cost_put"].expanding().mean()
    hist["known_from"] = hist["date"] + pd.Timedelta(days=75)       # expiry (<=30d) + 45 days
    s = t.dropna(subset=["put_pnl"]).sort_values("date")
    s = pd.merge_asof(s, hist[["known_from", "be"]].sort_values("known_from"), left_on="date", right_on="known_from")
    s["ratio"] = s["put_nat"] / s["be"]
    out = {"historical_break_even_pct_of_width": [pct(s.be.min()), pct(s.be.max())]}
    for label, m in (("taken_at_1.5x", s.ratio >= 1.5), ("rejected_at_1.5x", s.ratio < 1.5),
                     ("taken_at_1.25x", s.ratio >= 1.25), ("rejected_at_1.25x", s.ratio < 1.25)):
        g = s[m]
        out[label] = {"n": len(g)} if not len(g) else {
            "n": len(g), "share_of_entries_pct": pct(len(g) / len(s), 1),
            "mean_pnl_pct_of_width": pct(g.put_pnl.mean()), "win_pct": pct((g.put_pnl > 0).mean(), 1),
            "t_monthly_block": month_t(g, "put_pnl"),
            "first_half": [int((g.date < mid).sum()), pct(g[g.date < mid].put_pnl.mean())],
            "second_half": [int((g.date >= mid).sum()), pct(g[g.date >= mid].put_pnl.mean())],
            "credit_pct_of_width": pct(g.put_nat.mean()), "cost_pct_of_width": pct(g.put_cost.mean()),
            "by_year": {int(y): [len(x), pct(x.put_pnl.mean())] for y, x in g.groupby(g.date.dt.year)}}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chains", default="")
    ap.add_argument("--symbols", default="SPY,XLK,DIA")
    a = ap.parse_args(argv)
    out = {"gates": "REAL_CHAIN_INDEX_SPREADS_GATES_V1.md", "source": "DoltHub post-no-preference/options"}
    for sym, vsym in (("SPY", "^VIX"), ("XLK", None), ("DIA", None)):
        if sym not in a.symbols.split(",") or not (CACHE / f"{sym}.jsonl").exists():
            continue
        q, px = load_quotes(sym), load_px(sym)
        if vsym:
            vol = V.load_vol(vsym)
            vol.index = pd.to_datetime([str(x)[:10] for x in vol.index])
            vol = vol[~vol.index.duplicated()] / 100.0
        else:
            vol = pd.Series(dtype=float)
        t, skipped = trades(sym, q, px, vol)
        mid = t.date.min() + (t.date.max() - t.date.min()) / 2
        h1, h2 = t[t.date < mid], t[t.date >= mid]
        res = {"snapshots": int(q.date.nunique()), "first": str(q.date.min().date()), "last": str(q.date.max().date()),
               "trades": len(t), "skipped": skipped, "half_split": str(mid.date())}
        for side in ("put", "call", "condor"):
            res[side] = {"all": summary(t, side), "first_half": summary(h1, side), "second_half": summary(h2, side)}
        res["put_account_vs_index"] = account(t, px, "put_pnl")
        res["condor_account_vs_index"] = account(t, px, "condor_pnl")
        both = t.dropna(subset=["put_pnl", "condor_pnl"]).copy()
        both["d"] = both.condor_pnl - both.put_pnl
        res["condor_minus_put"] = {"n": len(both), "all": pct(both.d.mean()), "t_monthly_block": month_t(both, "d"),
                                   "first_half": pct(both[both.date < mid].d.mean()), "second_half": pct(both[both.date >= mid].d.mean())}
        mc = t.dropna(subset=["put_model_skew"]) if "put_model_skew" in t.columns else t.iloc[0:0]
        if len(mc):
            res["model_check_real_mid_over_model"] = {int(y): round(float(g.put_mid.mean() / g.put_model_skew.mean()), 2)
                                                      for y, g in mc.groupby(mc.date.dt.year)}
            res["model_check_real_mid_over_model"]["all"] = round(float(mc.put_mid.mean() / mc.put_model_skew.mean()), 2)
        res["skew_points_long_minus_short_iv"] = {int(y): round(100 * float((g.put_iv_long - g.put_iv_short).median()), 2)
                                                  for y, g in t.groupby(t.date.dt.year)}
        if vsym:
            res["price_rule_R1"] = price_rule(sym, vsym, t, mid)
        f = Path(a.chains) / f"chain_{sym}.json" if a.chains else None
        if f and f.exists():
            res["source_cross_check"] = cross_check(q, f)
        out[sym] = res
    p = Path(__file__).resolve().parents[1] / "real_chain_index_spreads_v1_result.json"
    p.write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(out, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
