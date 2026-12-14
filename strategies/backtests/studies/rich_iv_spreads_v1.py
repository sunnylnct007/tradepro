"""Test 13: credit spreads sold only when options are rich (IV >= 1.2x realised and IV rank >= 50).

Gates: strategies/RICH_IV_SPREADS_GATES_V1.md (committed first).

    python backtests/studies/rich_iv_spreads_v1.py [--dry]

Reads the free DoltHub snapshots in ~/.cache/tradepro/dolthub_options/.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from real_chain_stock_spreads_v1 import jack_t, load_px, month_t, pct  # noqa: E402

CACHE = Path.home() / ".cache" / "tradepro" / "dolthub_options"
FEE, ALLOW = 0.002, 0.25
OWNER = ["MU", "AMD", "NVDA", "GOOGL", "AVGO", "ORCL", "STX", "WDC", "DELL", "META", "MRVL", "PLTR", "SNDK", "HOOD", "SNOW", "CRDO"]
RATIO, RANK = 1.2, 50.0


def load(files: list[str], right: str) -> pd.DataFrame:
    rows = []
    for fn in files:
        p = CACHE / fn
        if not p.exists():
            continue
        with open(p) as f:
            for line in f:
                x = json.loads(line)
                for r in x.get("rows") or []:
                    if "call_put" in r and r["call_put"] != right:
                        continue
                    rows.append((x["date"], r.get("act_symbol") or fn.split(".")[0], r["expiration"], r["strike"], r["bid"], r["ask"], r["vol"], r["delta"]))
    q = pd.DataFrame(rows, columns=["date", "sym", "expiry", "strike", "bid", "ask", "iv", "delta"])
    for c in ("strike", "bid", "ask", "iv", "delta"):
        q[c] = pd.to_numeric(q[c], errors="coerce")
    q["date"], q["expiry"] = pd.to_datetime(q["date"]), pd.to_datetime(q["expiry"])
    q["sym"] = q["sym"].str.replace(".", "-", regex=False)
    q = q[(q.delta > 0) if right == "Call" else (q.delta < 0)]
    return q.drop_duplicates(["date", "sym", "expiry", "strike"])


def atm(x: pd.DataFrame):
    """(strike at 0.50 delta, its IV) from the listed option nearest 0.50 delta."""
    y = x.dropna(subset=["delta"])
    if not len(y):
        return None, None
    g = (y.delta.abs() - 0.5).abs()
    k = g.idxmin()
    if g.loc[k] > 0.12:
        return None, None
    iv = float(y.iv.loc[k])
    return float(y.strike.loc[k]), (iv if np.isfinite(iv) and iv > 0 else None)


def iv_readings(qp: pd.DataFrame) -> pd.DataFrame:
    """One 30-day IV reading per name per snapshot, with its one-year rank."""
    out = []
    for (sym, d), g in qp.groupby(["sym", "date"]):
        dte = (g.expiry - d).dt.days
        ok = g[(dte >= 18) & (dte <= 50)]
        if not len(ok):
            continue
        e = min(ok.expiry.unique(), key=lambda z: abs((pd.Timestamp(z) - d).days - 30))
        _k, iv = atm(ok[ok.expiry == e])
        if iv is not None:
            out.append((sym, d, iv))
    r = pd.DataFrame(out, columns=["sym", "date", "iv30"]).sort_values(["sym", "date"])
    ranks = []
    for sym, g in r.groupby("sym"):
        dates, iv = g.date.to_numpy(), g.iv30.to_numpy()
        for i in range(len(g)):
            lo = np.searchsorted(dates, dates[i] - np.timedelta64(365, "D"))
            w = iv[lo:i]
            if len(w) >= 100 and w.max() > w.min():
                ranks.append(float(np.clip(100 * (iv[i] - w.min()) / (w.max() - w.min()), 0, 100)))
            else:
                ranks.append(np.nan)
    r["rank"] = ranks
    return r


def trades(q: pd.DataFrame, ivr: pd.DataFrame, earn: dict, right: str, lo: int, hi: int, aim: int) -> pd.DataFrame:
    sgn = 1 if right == "Put" else -1
    ivx = ivr.set_index(["sym", "date"])
    rows = []
    for sym, qs in q.groupby("sym"):
        px = load_px(sym)
        if px is None:
            continue
        days = px.index
        pos = {d: i for i, d in enumerate(days)}
        ed = pd.to_datetime(earn.get(sym) or [])
        for d, g in qs.groupby("date"):
            i = pos.get(d)
            if i is None or (sym, d) not in ivx.index:
                continue
            ex = [e for e in g.expiry.unique() if lo <= (pd.Timestamp(e) - d).days <= hi]
            if not ex:
                continue
            e = pd.Timestamp(min(ex, key=lambda z: abs((pd.Timestamp(z) - d).days - aim)))
            j = int(days.searchsorted(e, side="right")) - 1
            if e > days[-1] or j <= i:
                continue
            x = g[g.expiry == e]
            cs, _iv = atm(x)
            close = float(px.close.iloc[i])
            if cs is None and not close > 0:
                continue
            S = cs if (cs is not None and abs(close / cs - 1) > 0.05) else close
            ST = S * float(px.adj.iloc[j] / px.adj.iloc[i])
            s = x[(x.bid > 0) & (x.ask >= x.bid) & x.delta.abs().between(0.20, 0.30)]
            if not len(s):
                continue
            sh = s.iloc[(s.delta.abs() - 0.25).abs().argsort()[:1]].iloc[0]
            hv = float(px.hv20.iloc[i])
            rd = ivx.loc[(sym, d)]
            r = {"sym": sym, "date": d, "expiry": e, "dte": (e - d).days, "iv30": float(rd.iv30), "rank": float(rd["rank"]),
                 "hv20": hv, "ratio": float(rd.iv30) / hv if np.isfinite(hv) and hv > 0 else np.nan,
                 "stock_ret": float(px.adj.iloc[j] / px.adj.iloc[i] - 1), "delta": float(sh.delta),
                 "earnings_inside": bool(((ed > d) & (ed <= e)).any()) if len(ed) and ed.min() <= d else None}
            for tag, share, a, b in (("w5", 0.05, 0.025, 0.08), ("w10", 0.10, 0.07, 0.13)):
                gap = sgn * (sh.strike - x.strike)
                c = x[(x.ask > 0) & (gap >= a * S) & (gap <= b * S)]
                if not len(c):
                    continue
                lg = c.iloc[(c.strike - (sh.strike - sgn * share * S)).abs().argsort()[:1]].iloc[0]
                w = abs(sh.strike - lg.strike)
                nat = (sh.bid - lg.ask) / w
                mid = ((sh.bid + sh.ask) / 2 - (lg.bid + lg.ask) / 2) / w
                fill = mid - ALLOW * (mid - nat)
                if not (mid > 0 and fill > 0 and fill < 1):
                    continue
                cost = min(max(sgn * (sh.strike - ST), 0.0), w) / w
                fee = FEE + (FEE if cost > 0 else 0.0)
                r.update({f"{tag}_fill": fill, f"{tag}_cost": cost, f"{tag}_pnl": fill - cost - fee,
                          f"{tag}_pnl_bidask": nat - cost - fee, f"{tag}_pnl_mid": mid - cost - fee})
            if "w5_pnl" in r:
                rows.append(r)
    t = pd.DataFrame(rows)
    if len(t):
        t["has_rank"] = t["rank"].notna() & t.ratio.notna()
        t["rich"] = t.has_rank & (t.ratio >= RATIO) & (t["rank"] >= RANK)
        t["ratio_only"] = t.has_rank & (t.ratio >= RATIO)
        t["rank_only"] = t.has_rank & (t["rank"] >= RANK)
        t["group"] = np.where(t.sym == "SPY", "SPY", np.where(t.sym.isin(OWNER), "owner", "other"))
    return t


def block(s: pd.DataFrame, tag: str = "w5") -> dict:
    s = s.dropna(subset=[f"{tag}_pnl"])
    if not len(s):
        return {"n": 0}
    c = s[f"{tag}_cost"].mean()
    return {"n": int(len(s)), "names": int(s.sym.nunique()), "credit_pct_of_width": pct(s[f"{tag}_fill"].mean()),
            "cost_at_expiry_pct_of_width": pct(c), "credit_over_cost": round(float(s[f"{tag}_fill"].mean() / c), 2) if c > 0 else None,
            "mean_pnl_pct_of_width": pct(s[f"{tag}_pnl"].mean()), "at_bid_ask": pct(s[f"{tag}_pnl_bidask"].mean()),
            "at_mid": pct(s[f"{tag}_pnl_mid"].mean()), "win_pct": pct((s[f"{tag}_pnl"] > 0).mean(), 1),
            "full_loss_pct": pct((s[f"{tag}_cost"] >= 1).mean(), 1), "t_monthly_block": month_t(s, f"{tag}_pnl"),
            "stock_mean_return_pct": pct(s.stock_ret.mean()), "mean_ratio": round(float(s.ratio.mean()), 2),
            "mean_rank": round(float(s["rank"].mean()), 0)}


def halves(s: pd.DataFrame, mid, tag: str = "w5") -> dict:
    return {"all": block(s, tag), "first_half": block(s[s.date < mid], tag), "second_half": block(s[s.date >= mid], tag)}


def shares(s: pd.DataFrame, by) -> dict:
    g = s.groupby(by)["w5_pnl"].agg(["sum", "count", "mean"])
    tot = float(g["sum"].sum())
    return {"largest": str(g["sum"].idxmax()), "largest_share_of_profit_pct": round(100 * float(g["sum"].max() / tot), 0) if tot > 0 else None,
            "by": {str(k): [int(r["count"]), pct(r["mean"])] for k, r in g.iterrows()}}


def account(s: pd.DataFrame) -> dict:
    s = s.dropna(subset=["w5_pnl"]).sort_values(["date", "sym"])
    if not len(s):
        return {"trades": 0}
    nav, peak, worst, open_, taken = 1.0, 1.0, 0.0, [], 0
    for d, g in s.groupby("date", sort=True):
        for o in [o for o in open_ if o[0] <= d]:
            nav += o[3]
            open_.remove(o)
        peak = max(peak, nav); worst = min(worst, nav / peak - 1)
        for r in g.itertuples():
            if any(o[1] == r.sym for o in open_) or sum(o[2] for o in open_) >= 0.30 * nav:
                continue
            risk = 0.015 * nav
            unit = 1 - r.w5_fill + 2 * FEE
            open_.append((r.expiry, r.sym, risk, r.w5_pnl * risk / unit))
            taken += 1
    for o in sorted(open_):
        nav += o[3]
        peak = max(peak, nav); worst = min(worst, nav / peak - 1)
    yrs = max((s.expiry.max() - s.date.min()).days / 365.25, 0.5)
    return {"trades_taken": taken, "yearly_pct": round(100 * (nav ** (1 / yrs) - 1), 2) if nav > 0 else None,
            "worst_fall_pct": round(100 * worst, 1), "years": round(yrs, 1)}


def report(t: pd.DataFrame, spy_below: pd.Series | None) -> dict:
    v = t[t.has_rank].copy()
    if not len(v):
        return {"trades": 0}
    mid = v.date.min() + (v.date.max() - v.date.min()) / 2
    nm = v.groupby("sym")["w5_pnl"].mean()
    v["ex"] = v.w5_pnl - v.sym.map(nm)
    rich = v[v.rich]
    out = {"first": str(v.date.min().date()), "last": str(v.date.max().date()), "half_split": str(mid.date()),
           "trades_all": int(len(t)), "trades_with_rank": int(len(v)), "names": int(v.sym.nunique()),
           "no_filter": halves(v, mid), "rich": halves(rich, mid), "not_rich": block(v[~v.rich]),
           "ratio_condition_alone": block(v[v.ratio_only]), "rank_condition_alone": block(v[v.rank_only])}
    out["rich_vs_same_name_no_filter"] = {k: {"n": int(len(g)), "excess_pct": pct(g.ex.mean()), "t": jack_t(g, "ex")} for k, g in
                                          (("all", rich), ("first_half", rich[rich.date < mid]), ("second_half", rich[rich.date >= mid])) if len(g)}
    if len(rich):
        out["rich_by_name"], out["rich_by_year"] = shares(rich, "sym"), shares(rich, rich.date.dt.year)
        big = rich.groupby("sym")["w5_pnl"].agg(["mean", "count"])
        top5 = list(big[big["count"] >= 20].sort_values("mean", ascending=False).index[:5])
        out["rich_without_five_best_names"] = {"removed": top5, **block(rich[~rich.sym.isin(top5)])}
        out["by_group"] = {k: {"no_filter": block(v[v.group == k]), "rich": block(rich[rich.group == k])} for k in ("owner", "SPY", "other")}
        e = rich[rich.earnings_inside.notna()]
        out["rich_by_earnings_inside"] = {"inside": block(e[e.earnings_inside == True]), "not_inside": block(e[e.earnings_inside == False])}  # noqa: E712
        if spy_below is not None:
            b = rich.date.map(spy_below)
            out["rich_by_market"] = {"spy_below_200d": block(rich[b == True]), "spy_above_200d": block(rich[b == False])}  # noqa: E712
    out["width_10pct"] = {"no_filter": block(v, "w10"), "rich": block(rich, "w10")}
    out["account_1_5pct_risk"] = {"no_filter": account(v), "rich": account(rich)}
    R = out["rich"]
    if R["all"].get("n", 0) >= 100:
        a = R["all"]
        ok = lambda b: b.get("n", 0) > 0  # noqa: E731
        x = out["rich_vs_same_name_no_filter"]
        g = {"R1": all(ok(R[k]) and (R[k]["credit_over_cost"] or 0) >= 1.5 for k in R),
             "R2": a["mean_pnl_pct_of_width"] > 0 and (a["t_monthly_block"] or 0) >= 2 and all(ok(R[k]) and R[k]["mean_pnl_pct_of_width"] > 0 for k in R),
             "R3": all(k in x and x[k]["excess_pct"] > 0 and (x[k]["t"] or 0) >= 2 for k in ("all", "first_half", "second_half")),
             "R4": (out["rich_by_name"]["largest_share_of_profit_pct"] or 999) <= 40 and (out["rich_by_year"]["largest_share_of_profit_pct"] or 999) <= 40
                   and (out["rich_without_five_best_names"].get("mean_pnl_pct_of_width") or -1) > 0}
        g["verdict"] = "PASS" if all(g.values()) else "FAIL"
    else:
        g = {"verdict": "TOO FEW", "rich_trades": R["all"].get("n", 0)}
    out["gates"] = g
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    p = os.path.expanduser("~/.tradepro/research/earnings_history.json")
    earn = json.load(open(p)) if os.path.exists(p) else {}
    qp = load(["STOCKS.jsonl", "STOCKS_T13.jsonl", "SPY.jsonl"], "Put")
    qc = load(["STOCK_CALLS.jsonl", "SPY.jsonl"], "Call")
    ivr = iv_readings(qp)
    tp = trades(qp, ivr, earn, "Put", 30, 45, 37)
    if a.dry:
        print({"put_rows": len(qp), "call_rows": len(qc), "names_put": int(qp.sym.nunique()), "names_call": int(qc.sym.nunique()),
               "iv_readings": len(ivr), "with_rank": int(ivr["rank"].notna().sum()), "put_trades": len(tp),
               "with_rank_trades": int(tp.has_rank.sum()), "rich_n": int(tp.rich.sum()),
               "owner_names_quoted": sorted(set(qp.sym.unique()) & set(OWNER)),
               "owner_names_absent": sorted(set(OWNER) - set(qp.sym.unique()))})
        return 0
    spx = load_px("SPY")
    below = (spx.adj < spx.adj.rolling(200).mean()) if spx is not None else None
    out = {"gates_file": "RICH_IV_SPREADS_GATES_V1.md", "owner_names_absent": sorted(set(OWNER) - set(qp.sym.unique())),
           "not_in_source": ["QQQ", "IWM", "GLD", "TLT", "SMH"],
           "puts_30_45": report(tp, below),
           "puts_21_50_side_run": report(trades(qp, ivr, earn, "Put", 21, 50, 30), below),
           "calls_30_45_reported": report(trades(qc, ivr, earn, "Call", 30, 45, 37), below),
           "calls_21_50_reported": report(trades(qc, ivr, earn, "Call", 21, 50, 30), below)}
    for k in ("puts_21_50_side_run", "calls_30_45_reported", "calls_21_50_reported"):
        out[k].pop("gates", None)
    f = Path(__file__).resolve().parents[1] / "rich_iv_spreads_v1_result.json"
    f.write_text(json.dumps(out, indent=1, default=str))
    P = out["puts_30_45"]
    print(json.dumps({k: P.get(k) for k in ("trades_with_rank", "names", "no_filter", "rich", "not_rich", "ratio_condition_alone",
                                             "rank_condition_alone", "rich_vs_same_name_no_filter", "gates", "account_1_5pct_risk")}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
