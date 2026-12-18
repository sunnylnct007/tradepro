"""FUNDAMENTAL_RANKS_V1 — the study. The plan, gates and predictions are in
strategies/FUNDAMENTAL_RANKS_V1.md, committed before this was run.

    python backtests/studies/fundamental_ranks_v1.py --panel    # build the monthly figures panel (slow, cached)
    python backtests/studies/fundamental_ranks_v1.py            # run and write the result

Reads the `rotation_pit_v1` price cache and the `fundamentals_pit_v1` facts
cache. Writes nothing to the golden store.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))
import fundamentals_pit_build as fb  # noqa: E402
import rotation_pit_v1 as pit  # noqa: E402
import technical_scan_v1 as ts  # noqa: E402

from tradepro_strategies import fundamentals_pit as F  # noqa: E402

FIRST, LATE = "2012-01-01", "2018-01-01"
COST = 0.001                 # of the value traded, each way
MEASURES = ["V1", "V2", "Q1", "Q2", "T1", "T2", "T3", "C1", "C2"]
LABEL = {"V1": "earnings yield", "V2": "free cash flow yield", "Q1": "return on assets", "Q2": "operating margin",
         "T1": "12-month return, skipping the latest month", "T2": "closeness to the 52-week high",
         "T3": "low one-year volatility", "C1": "earnings yield + return on assets + 12-month return",
         "C2": "free cash flow yield, stocks above their 200-day average only"}
GATES = {"min_ranked": 300, "min_share": 0.70, "excess_pts": 2.0, "t": 3.0, "dd_pts": 10.0}
OUT = HERE.parent / "fundamental_ranks_v1_result.json"
PANEL = fb.CACHE / "monthly_panel.parquet"


# ── pure pieces (tested) ────────────────────────────────────────────────

def month_ends(cal: pd.DatetimeIndex, first: str) -> list[pd.Timestamp]:
    s = pd.Series(cal, index=cal)
    ends = s.groupby([cal.year, cal.month]).max()
    return [d for d in ends if d >= pd.Timestamp(first)]


def later_splits(cal: pd.DatetimeIndex, splits: pd.Series) -> pd.Series:
    """For each session, the product of the ratios of every split AFTER it.

    THE PRICE CACHE'S "Close" IS ALREADY DIVIDED BY EVERY LATER SPLIT (found
    18 Dec 2026: Apple's May 2014 close reads 22, not 625). So
        the price actually quoted that day = Close × later_splits
        shares that day = shares as filed × later_splits(count day) ÷ later_splits(that day)
        market value = shares as filed × later_splits(count day) × Close
    The first run of this study used Close as if it were unadjusted, which
    made every company that later split look cheap — a view of the future.
    `splits`: ratio indexed by the split's effective date (2-for-1 → 2.0)."""
    f = pd.Series(1.0, index=cal)
    for d, ratio in splits.items():
        if ratio and ratio > 0:
            f[cal < pd.Timestamp(d)] *= float(ratio)
    return f


def fetch_splits(symbols: list[str]) -> pd.DataFrame:
    import logging
    import warnings

    import yfinance as yf
    warnings.filterwarnings("ignore")
    logging.disable(logging.CRITICAL)
    rows = []
    for i in range(0, len(symbols), 100):
        chunk = symbols[i:i + 100]
        d = yf.download([pit.yahoo(t) for t in chunk], start=pit.PRICE_FROM, progress=False, auto_adjust=False,
                        actions=True, group_by="ticker", threads=True, timeout=30)
        for t in chunk:
            try:
                x = d[pit.yahoo(t)]["Stock Splits"].dropna()
            except KeyError:
                rows.append({"sym": t, "date": pd.NaT, "ratio": np.nan})      # asked, no answer
                continue
            rows.append({"sym": t, "date": pd.NaT, "ratio": 1.0})             # asked and answered
            rows += [{"sym": t, "date": k, "ratio": float(v)} for k, v in x[x > 0].items()]
        print(f"  splits {min(i + 100, len(symbols))}/{len(symbols)}", flush=True)
    logging.disable(logging.NOTSET)
    return pd.DataFrame(rows)


def top_bottom(score: pd.Series) -> tuple[list[str], list[str], list[list[str]]]:
    """Top fifth, bottom fifth, and all five fifths (best first) of the ranked names."""
    s = score.dropna().sort_values(ascending=False, kind="mergesort")
    n = len(s) // 5
    if n == 0:
        return [], [], []
    names = list(s.index)
    fifths = [names[i * n:(i + 1) * n] if i < 4 else names[4 * n:] for i in range(5)]
    return names[:n], names[-n:], fifths


def held_return(names: list[str], prev: list[str], ret: pd.Series) -> tuple[float, float]:
    """(net return of an equal-weight basket for the month, turnover)."""
    if not names:
        return np.nan, 0.0
    w = pd.Series(1.0 / len(names), index=names)
    w0 = pd.Series(1.0 / len(prev), index=prev) if prev else pd.Series(dtype=float)
    turn = float(w.subtract(w0, fill_value=0.0).abs().sum())
    gross = float(ret.reindex(names).fillna(0.0).mean())
    return gross - COST * turn, turn


def cagr(r: pd.Series) -> float:
    r = r.dropna()
    return float((1 + r).prod() ** (12 / len(r)) - 1) * 100 if len(r) else np.nan


def max_dd(r: pd.Series) -> float:
    v = (1 + r.dropna()).cumprod()
    return float((v / v.cummax() - 1).min()) * 100 if len(v) else np.nan


def tstat(e: pd.Series) -> float:
    e = e.dropna()
    return float(e.mean() / (e.std(ddof=1) / np.sqrt(len(e)))) if len(e) > 2 and e.std(ddof=1) > 0 else np.nan


def grade(top: pd.Series, ew: pd.Series, bot: pd.Series, spy: pd.Series, ranked: pd.Series, members: pd.Series) -> dict:
    idx = top.dropna().index
    top, ew, bot, spy = top.loc[idx], ew.loc[idx], bot.loc[idx], spy.loc[idx]
    e = top - ew
    half = len(idx) // 2
    h1, h2 = e.iloc[:half], e.iloc[half:]
    avg_ranked, share = float(ranked.loc[idx].mean()), float((ranked.loc[idx] / members.loc[idx]).mean())
    g = {"months": len(idx), "avg_ranked": round(avg_ranked, 0), "avg_share_of_members": round(share, 3),
         "top_cagr": round(cagr(top), 2), "equal_weight_cagr": round(cagr(ew), 2), "bottom_cagr": round(cagr(bot), 2),
         "spy_cagr": round(cagr(spy), 2), "excess_pts": round(cagr(top) - cagr(ew), 2), "t": round(tstat(e), 2),
         "half1_excess_pts_ann": round(float(h1.mean()) * 1200, 2), "half2_excess_pts_ann": round(float(h2.mean()) * 1200, 2),
         "top_max_dd": round(max_dd(top), 1), "spy_max_dd": round(max_dd(spy), 1)}
    v0 = avg_ranked >= GATES["min_ranked"] and share >= GATES["min_share"]
    gates = {"V0": bool(v0), "G1": bool(g["excess_pts"] >= GATES["excess_pts"]),
             "G2": bool(h1.mean() > 0 and h2.mean() > 0), "G3": bool(g["t"] >= GATES["t"]),
             "G4": bool(g["top_cagr"] > g["bottom_cagr"]), "G5": bool(g["top_cagr"] > g["spy_cagr"]),
             "G6": bool(g["top_max_dd"] >= g["spy_max_dd"] - GATES["dd_pts"])}
    g["gates"] = gates
    g["verdict"] = "UNDERPOWERED" if not v0 else ("PASS" if all(gates.values()) else "FAIL")
    return g


# ── the monthly figures panel ───────────────────────────────────────────

def parse_rows(g: pd.DataFrame) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in g.itertuples():
        out.setdefault(r.concept, []).append({
            "start": date.fromisoformat(r.start) if isinstance(r.start, str) else None,
            "end": date.fromisoformat(r.end), "val": r.val, "filed": date.fromisoformat(r.filed), "rank": r.rank})
    return out


def build_panel(ends: list[pd.Timestamp], mem: pd.DataFrame) -> pd.DataFrame:
    facts = pd.read_parquet(fb.CACHE / "facts.parquet")
    rows = []
    groups = dict(tuple(facts.groupby("sym")))
    for i, (sym, g) in enumerate(groups.items()):
        if sym not in mem.columns:
            continue
        R = parse_rows(g)
        for d in ends:
            if not bool(mem.at[d, sym]):
                continue
            day = d.date()
            rec = {"date": d, "sym": sym}
            ends_seen = []
            for c in ("net_income", "revenue", "operating_income", "operating_cash_flow", "capital_spending"):
                v = F.ttm(R[c], day) if c in R else None
                rec[c] = v["value"] if v else np.nan
                if v:
                    ends_seen.append(v["period_end"])
            a = F.level(R["assets"], day) if "assets" in R else None
            rec["assets"] = a["value"] if a else np.nan
            sh = F.level(R["shares"], day) if "shares" in R else None
            if sh is None and "shares_diluted_avg" in R:
                k = F.known(R["shares_diluted_avg"], day)
                if k:
                    (s0, e0), r0 = max(k.items(), key=lambda kv: (kv[0][1], -(kv[0][1] - kv[0][0]).days))
                    sh = {"value": r0["val"], "period_end": e0}
            rec["shares"] = sh["value"] if sh else np.nan
            rec["shares_date"] = pd.Timestamp(sh["period_end"]) if sh else pd.NaT
            rec["stale"] = (not ends_seen) or (day - max(ends_seen)).days > F.STALE_DAYS
            rows.append(rec)
        if i % 100 == 0:
            print(f"  panel {i}/{len(groups)}", flush=True)
    return pd.DataFrame(rows)


# ── the run ─────────────────────────────────────────────────────────────

def scores(D: dict, panel: pd.DataFrame, ends: list[pd.Timestamp], splits: pd.DataFrame) -> dict[str, pd.DataFrame]:
    adj, raw, mem = D["c"], D["raw"], D["mem"]
    cal = adj.index
    answered = set(splits.loc[splits["ratio"].notna() & splits["date"].isna(), "sym"])
    ev = splits.dropna(subset=["date"])
    by = {s: g.set_index("date")["ratio"] for s, g in ev.groupby("sym")}
    sf = pd.DataFrame({s: later_splits(cal, by.get(s, pd.Series(dtype=float))) for s in adj.columns})
    known_splits = pd.Series([s in answered for s in adj.columns], index=adj.columns)
    hist = adj.notna().rolling(252, min_periods=252).sum() >= 252
    rets = adj.pct_change(fill_method=None)
    t1 = adj.shift(21) / adj.shift(252) - 1
    t2 = adj / adj.rolling(252, min_periods=200).max()
    t3 = -rets.rolling(252, min_periods=200).std()
    above200 = adj > adj.rolling(200, min_periods=200).mean()

    def wide(col):
        return panel.pivot(index="date", columns="sym", values=col).reindex(index=ends, columns=adj.columns)
    ni, rev, opi, cfo, capex, assets, shares = (wide(c) for c in (
        "net_income", "revenue", "operating_income", "operating_cash_flow", "capital_spending", "assets", "shares"))
    sdate = wide("shares_date")
    fresh = ~wide("stale").astype("boolean").fillna(True).astype(bool)
    # shares on the rebalance day = shares as filed × splits since the count's date
    adj_shares = shares.copy()
    for d in ends:
        pos = cal.searchsorted(pd.DatetimeIndex(sdate.loc[d].fillna(d)), side="right") - 1
        f_then = pd.Series([sf.iat[max(p, 0), j] for j, p in enumerate(pos)], index=adj.columns)
        adj_shares.loc[d] = shares.loc[d] * f_then          # × Close (already divided by later splits) = market value
    mv = adj_shares * raw.reindex(ends)
    mv.loc[:, ~known_splits.to_numpy()] = np.nan              # no split history → no market value, not a guess
    ok = (mem.reindex(ends) & hist.reindex(ends)).fillna(False)
    S = {"V1": (ni / mv).where(fresh), "V2": ((cfo - capex) / mv).where(fresh),
         "Q1": (ni / assets).where(fresh), "Q2": (opi / rev.where(rev > 0)).where(fresh),
         "T1": t1.reindex(ends), "T2": t2.reindex(ends), "T3": t3.reindex(ends)}
    S = {k: v.where(ok & (mv > 0) if k in ("V1", "V2") else ok) for k, v in S.items()}
    pr = {k: S[k].rank(axis=1, pct=True) for k in ("V1", "Q1", "T1")}
    S["C1"] = (pr["V1"] + pr["Q1"] + pr["T1"]) / 3            # NaN unless all three exist
    S["C2"] = S["V2"].where(above200.reindex(ends).fillna(False))
    return S


def run(D: dict, panel: pd.DataFrame, splits: pd.DataFrame) -> dict:
    adj = D["c"]
    ends = [d for d in month_ends(adj.index, FIRST) if d in set(panel["date"])]
    filled = adj.ffill()
    mret = filled.reindex(ends).pct_change(fill_method=None).shift(-1)      # return over the month AFTER each rebalance
    spy = D["spy"]["c"].reindex(ends).pct_change(fill_method=None).shift(-1)
    S = scores(D, panel, ends, splits)
    members = D["mem"].reindex(ends).sum(axis=1)
    sect = json.loads((pit.CACHE / "sectors.json").read_text())
    sector = {**sect.get("_removed", {}), **sect.get("_current", {})}
    out = {}
    for m in MEASURES:
        sc = S[m]
        series = {k: [] for k in ("top", "bot", "ew", "sec")}
        fif = [[] for _ in range(5)]
        ranked, turns, prev = [], [], {"top": [], "bot": [], "ew": [], "sec": []}
        for d in ends[:-1]:
            row, r = sc.loc[d].dropna(), mret.loc[d]
            top, bot, fifths = top_bottom(row)
            ranked.append(len(row))
            names = {"top": top, "bot": bot, "ew": list(row.index)}
            by_sec: dict[str, list[str]] = {}
            for s in row.index:
                by_sec.setdefault(sector.get(s) or "unknown", []).append(s)
            names["sec"] = [x for g in by_sec.values() for x in top_bottom(row.loc[g])[0]]
            for k in series:
                v, t = held_return(names[k], prev[k], r)
                series[k].append(v)
                if k == "top":
                    turns.append(t)
                prev[k] = names[k]
            for i in range(5):
                fif[i].append(float(r.reindex(fifths[i]).fillna(0.0).mean()) if fifths else np.nan)
        idx = pd.DatetimeIndex(ends[:-1])
        P = {k: pd.Series(v, index=idx) for k, v in series.items()}
        rk, mb, sp = pd.Series(ranked, index=idx), members.loc[idx], spy.loc[idx]
        g = grade(P["top"], P["ew"], P["bot"], sp, rk, mb)
        late = idx >= pd.Timestamp(LATE)
        g["from_2018"] = {k: v for k, v in grade(P["top"][late], P["ew"][late], P["bot"][late], sp[late], rk[late], mb[late]).items()
                          if k in ("months", "top_cagr", "equal_weight_cagr", "spy_cagr", "excess_pts", "t", "avg_share_of_members")}
        g["within_sectors"] = {"top_cagr": round(cagr(P["sec"]), 2), "excess_pts": round(cagr(P["sec"]) - cagr(P["ew"]), 2),
                               "t": round(tstat(P["sec"] - P["ew"]), 2)}
        g["fifths_gross_cagr_best_first"] = [round(cagr(pd.Series(x, index=idx)), 2) for x in fif]
        g["avg_monthly_turnover"] = round(float(np.mean(turns)), 2)
        g["label"] = LABEL[m]
        out[m] = g
    return {"study": "fundamental_ranks_v1", "run_on": date.today().isoformat(),
            "window": [str(ends[0])[:10], str(ends[-1])[:10]], "cost_each_way": COST, "gates": GATES, "measures": out}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--panel", action="store_true")
    a = ap.parse_args(argv)
    D = ts.load()
    ends = month_ends(D["c"].index, FIRST)
    if a.panel or not PANEL.exists():
        p = build_panel(ends, D["mem"])
        p.to_parquet(PANEL, index=False)
        print(f"panel: {len(p)} rows, {p['sym'].nunique()} companies")
        if a.panel:
            return 0
    sp = fb.CACHE / "splits.parquet"
    if not sp.exists():
        fetch_splits(sorted(D["c"].columns)).to_parquet(sp, index=False)
    res = run(D, pd.read_parquet(PANEL), pd.read_parquet(sp))
    OUT.write_text(json.dumps(res, indent=1))
    for m, g in res["measures"].items():
        print(f"{m} {g['label'][:44]:44} {g['verdict']:12} top {g['top_cagr']:6.2f} ew {g['equal_weight_cagr']:6.2f} "
              f"bot {g['bottom_cagr']:6.2f} spy {g['spy_cagr']:6.2f} excess {g['excess_pts']:+.2f} t {g['t']:.2f} "
              f"halves {g['half1_excess_pts_ann']:+.1f}/{g['half2_excess_pts_ann']:+.1f} n {g['avg_ranked']:.0f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
