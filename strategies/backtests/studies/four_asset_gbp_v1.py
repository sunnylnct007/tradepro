"""The four-asset hold in pounds with London-listed funds.

Gates: strategies/FOUR_ASSET_GBP_V1.md (committed first, b9c329a4).

    python backtests/studies/four_asset_gbp_v1.py [--write]

Reads ~/.cache/tradepro/four_asset_gbp/: adj.parquet (Yahoo adjusted closes; a research
cache, not the golden bar store), bankrate.csv (Bank of England series IUDBEDR) and,
when present, ibkr_check.json (IBKR month-end closes for the London lines).
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

CACHE = Path.home() / ".cache" / "tradepro" / "four_asset_gbp"
OUT = Path(__file__).resolve().parents[1] / "four_asset_gbp_v1_result.json"
START = pd.Timestamp("2006-01-01")
LIVE_FROM = pd.Timestamp("2026-07-01")
TRADE_COST = 0.0010
BAD_PRINT = 0.10

# sleeve: (London pound line on Yahoo, US proxy, UCITS fee % a year, proxy fee % a year)
SLEEVES = {
    "sp500": ("CSP1.L", "SPY", 0.07, 0.0945),
    "nasdaq100": ("EQQQ.L", "QQQ", 0.30, 0.20),
    "treasury20": ("IBTL.L", "TLT", 0.07, 0.15),
    "gold": ("SGLN.L", "GLD", 0.12, 0.40),
}
HEDGED = {"sp500": "IGUS.L", "nasdaq100": "EQGB.L"}
FOUR = list(SLEEVES)
THREE = ["sp500", "nasdaq100", "treasury20"]
DIST = ("EQQQ.L", "IBTL.L")                      # distributing lines whose Yahoo adjusted close omits the payouts
CLOSE, DIVS = pd.DataFrame(), pd.DataFrame()


def load() -> tuple[pd.DataFrame, pd.Series]:
    global CLOSE, DIVS
    adj = pd.read_parquet(CACHE / "adj.parquet").sort_index()
    adj.index = pd.to_datetime(adj.index)
    adj = adj[adj.index.dayofweek < 5]
    CLOSE = pd.read_parquet(CACHE / "close.parquet").sort_index()
    CLOSE.index = pd.to_datetime(CLOSE.index)
    DIVS = pd.read_parquet(CACHE / "div.parquet").sort_index()
    adj = adj[adj[["SPY", "CSP1.L", "EQQQ.L"]].notna().any(axis=1)]      # a session in New York or London
    br = pd.read_csv(CACHE / "bankrate.csv")
    br = pd.Series(br["IUDBEDR"].to_numpy(float), index=pd.to_datetime(br["DATE"], format="%d %b %Y")).sort_index()
    rf = br.reindex(adj.index.union(br.index)).ffill().reindex(adj.index) / 100.0 / 252.0
    return adj, rf


def first_full_year(s: pd.Series) -> pd.Timestamp:
    return pd.Timestamp(year=s.dropna().index[0].year + 1, month=1, day=1)


def line_return(adj: pd.DataFrame, line: str, proxy_gbp: pd.Series) -> tuple[pd.Series, int]:
    """Daily total return of a London line, with bad prints removed at the price level.

    Yahoo prints some London closes in the wrong currency. A close more than 10% away from the
    251-session median of line / proxy is dropped and the last good close carried, so the move is
    deferred, never counted twice. Yahoo's adjusted close leaves out the distributions of the
    lines in DIST; for those the return is rebuilt from the close and the distributions.
    """
    px = (CLOSE if line in DIST else adj)[line].reindex(adj.index)
    ratio = px / proxy_gbp
    med = ratio.rolling(251, center=True, min_periods=20).median()
    bad = px.notna() & ((ratio / med - 1).abs() > BAD_PRINT)
    px = px.where(~bad).ffill()
    r = px.pct_change()
    if line in DIST:
        d = DIVS[line].dropna()
        d = d.groupby(adj.index[np.minimum(adj.index.searchsorted(d.index), len(adj.index) - 1)]).sum()
        r = (px + d.reindex(px.index).fillna(0.0)) / px.shift(1) - 1
    return r, int(bad.sum())


def spliced(adj: pd.DataFrame, line: str, proxy: str, fee: float, proxy_fee: float) -> tuple[pd.Series, dict]:
    """Daily pound return: fee-adjusted proxy up to the line's first full year, the line after."""
    fx = adj["GBPUSD=X"].ffill()
    level = adj[proxy].ffill() / fx
    pr = level.pct_change() - (fee - proxy_fee) / 100.0 / 252.0
    own, nbad = line_return(adj, line, level)
    cut = first_full_year(adj[line])
    use_own = (adj.index >= cut) & own.notna()
    r = pr.where(~use_own, own)
    ov = adj.index[use_own]
    ov = ov[ov <= month_ends(adj.index)[-2]]
    a, b = (1 + own[ov]).cumprod(), (1 + pr[ov]).cumprod()
    yrs = (ov[-1] - ov[0]).days / 365.25
    ma, mb = a.groupby([ov.year, ov.month]).last(), b.groupby([ov.year, ov.month]).last()
    d = (ma.pct_change() - mb.pct_change()).dropna()
    info = {"line": line, "proxy": proxy, "own_prices_from": str(cut.date()), "bad_prints_dropped": nbad,
            "overlap_years": round(yrs, 1),
            "fund_yearly_pct": round(100 * (a.iloc[-1] ** (1 / yrs) - 1), 2),
            "proxy_in_pounds_yearly_pct": round(100 * (b.iloc[-1] ** (1 / yrs) - 1), 2),
            "gap_pts_a_year": round(100 * (a.iloc[-1] ** (1 / yrs) - b.iloc[-1] ** (1 / yrs)), 2),
            "monthly_gap_sd_pts": round(100 * float(d.std()), 2)}
    return r, info


def month_ends(idx: pd.DatetimeIndex) -> pd.DatetimeIndex:
    s = pd.Series(idx, index=idx)
    return pd.DatetimeIndex(s.groupby([idx.year, idx.month]).last().values)


def simulate(R: pd.DataFrame, target: dict, rule: str, cost: float, rebalance_cost: bool = True) -> tuple[pd.Series, dict]:
    """rule: 'quarter' (reset at quarter-ends), 'band' (reset when any sleeve leaves 20-30%), 'hold' (never)."""
    cols = list(target)
    t = np.array([target[c] for c in cols])
    days = R.index
    me = set(month_ends(days)[:-1])
    v = t * (1 - cost)
    out, pending, n, turn = {}, False, 0, 1.0
    for d in days:
        v = v * (1 + R.loc[d, cols].to_numpy())
        if pending:
            tot = v.sum()
            tr = np.abs(tot * t - v).sum() / tot
            v = tot * t * (1 - (cost * tr if rebalance_cost else 0.0))
            n, turn, pending = n + 1, turn + tr, False
        if d in me:
            w = v / v.sum()
            if rule == "quarter" and d.month in (3, 6, 9, 12):
                pending = True
            elif rule == "band" and ((w < 0.20) | (w > 0.30)).any():
                pending = True
        out[d] = v.sum()
    yrs = (days[-1] - days[0]).days / 365.25
    return pd.Series(out), {"rebalances": n, "turnover_a_year": round(turn / yrs, 3)}


def stats(nav: pd.Series, rf: pd.Series) -> dict:
    r = nav.pct_change().dropna()
    ex = r - rf.reindex(r.index).fillna(0.0)
    yrs = (nav.index[-1] - nav.index[0]).days / 365.25
    return {"from": str(nav.index[0].date()), "to": str(nav.index[-1].date()),
            "yearly_pct": round(100 * ((nav.iloc[-1] / nav.iloc[0]) ** (1 / yrs) - 1), 2),
            "sharpe": round(float(ex.mean() / ex.std() * math.sqrt(252)), 2),
            "volatility_pct": round(100 * float(r.std() * math.sqrt(252)), 1),
            "worst_fall_pct": round(100 * float((nav / nav.cummax() - 1).min()), 1)}


def monthly(nav: pd.Series) -> pd.Series:
    return nav.groupby([nav.index.year, nav.index.month]).last()


def report(nav: pd.Series, rf: pd.Series) -> dict:
    mid = nav.index[0] + (nav.index[-1] - nav.index[0]) / 2
    cut = lambda a, b: nav[(nav.index >= pd.Timestamp(a)) & (nav.index <= pd.Timestamp(b))]  # noqa: E731
    out = {"full": stats(nav, rf), "first_half": stats(nav[nav.index < mid], rf), "second_half": stats(nav[nav.index >= mid], rf)}
    for k, (a, b) in {"2006_2015": ("2005-12-31", "2015-12-31"), "2016_latest": ("2015-12-31", "2100-01-01"),
                      "2022": ("2021-12-31", "2022-12-31")}.items():
        seg = cut(a, b)
        if len(seg) > 200 and seg.index[0] <= pd.Timestamp(a) + pd.Timedelta(days=10):
            out[k] = stats(seg, rf)
    m = monthly(nav)
    r12 = m.pct_change(12).dropna()
    if len(r12):
        y, mo = r12.idxmin()
        out["worst_12_months"] = {"return_pct": round(100 * float(r12.min()), 1), "ending": f"{y}-{mo:02d}"}
    mr = m.pct_change().dropna()
    under = (m < m.cummax()).astype(int)
    run = under.groupby((under == 0).cumsum()).cumsum()
    out["monthly"] = {"months": int(len(mr)), "mean_gain_per_100k_pounds": round(100000 * float(mr.mean())),
                      "median_gain_per_100k_pounds": round(100000 * float(mr.median())),
                      "worst_month_per_100k_pounds": round(100000 * float(mr.min())),
                      "months_with_a_gain_pct": round(100 * float((mr > 0).mean()), 1),
                      "longest_stretch_below_a_high_months": int(run.max())}
    return out


def stress(adj: pd.DataFrame) -> dict:
    me = month_ends(adj.index[adj["SPY"].notna()])[:-1]
    m = adj.ffill().loc[me]
    inputs = {"HYG/IEF below": (m["HYG"] / m["IEF"], -1), "IEF/SHY below": (m["IEF"] / m["SHY"], -1),
              "UUP above": (m["UUP"], 1), "SMH/QQQ below": (m["SMH"] / m["QQQ"], -1)}
    out = {"month_end": str(me[-1].date())}
    for k, (ser, sign) in inputs.items():
        avg = ser.rolling(10).mean()
        out[k] = bool(((ser > avg) if sign > 0 else (ser < avg)).iloc[-1])
    return out


def main(write: bool) -> int:
    adj, rf = load()
    last_month_end = month_ends(adj.index)[-2]            # the running month is not complete
    R, track = {}, {}
    for k, (line, proxy, fee, pfee) in SLEEVES.items():
        R[k], track[k] = spliced(adj, line, proxy, fee, pfee)
    R = pd.DataFrame(R)
    Rall = R[R.index >= START].dropna()
    Rp = Rall[Rall.index <= last_month_end]
    res = {"study": "FOUR_ASSET_GBP_V1", "gates": "strategies/FOUR_ASSET_GBP_V1.md", "gates_commit": "b9c329a4",
           "data": "Yahoo adjusted closes (research cache), Bank of England Bank Rate", "data_to": str(adj.index[-1].date()),
           "primary_to": str(last_month_end.date()), "trade_cost_bp": TRADE_COST * 1e4,
           "fees_pct": {k: {"ucits": v[2], "proxy": v[3]} for k, v in SLEEVES.items()}, "tracking": track}

    eq = {k: 0.25 for k in FOUR}
    V, navs = {}, {}
    for name, target, rule in (("A", eq, "quarter"), ("A-band", eq, "band"), ("A-3", {k: 1 / 3 for k in THREE}, "quarter")):
        nav, info = simulate(Rp, target, rule, TRADE_COST)
        nav0, _ = simulate(Rp, target, rule, 0.0)
        navs[name] = nav
        V[name] = {**report(nav, rf), **info, "yearly_pct_without_trading_cost": stats(nav0, rf)["yearly_pct"]}
    B = {}
    for name, target, rule in (("CSPX alone", {"sp500": 1.0}, "hold"), ("60/40", {"sp500": 0.6, "treasury20": 0.4}, "quarter")):
        nav, _ = simulate(Rp, target, rule, TRADE_COST, rebalance_cost=False)
        navs[name] = nav
        B[name] = report(nav, rf)
    for k in FOUR:                                     # each sleeve alone, for information
        nav, _ = simulate(Rp, {k: 1.0}, "hold", 0.0)
        B[f"sleeve {k}"] = {"full": stats(nav, rf)}

    # global tracker from July 2008: VT in pounds, then VWRL, then VWRP
    fx = adj["GBPUSD=X"].ffill()
    vt = (adj["VT"].ffill() / fx).pct_change() - (0.14 - 0.06) / 100 / 252
    g = vt.copy()
    for line in ("VWRL.L", "VWRP.L"):
        own, cut = line_return(adj, line, adj["VT"].ffill() / fx)[0], first_full_year(adj[line])
        ok = (adj.index >= cut) & own.notna()
        g = g.where(~ok, own)
    g = g[(g.index >= pd.Timestamp("2008-07-01")) & (g.index <= last_month_end)].dropna()
    navg, _ = simulate(pd.DataFrame({"world": g}), {"world": 1.0}, "hold", TRADE_COST)
    navA8, _ = simulate(Rp[Rp.index >= g.index[0]], eq, "quarter", TRADE_COST)
    navS8, _ = simulate(Rp[Rp.index >= g.index[0]], {"sp500": 1.0}, "hold", TRADE_COST)
    B["global tracker (from Jul 2008)"] = report(navg, rf)
    B["A over the same dates"] = report(navA8, rf)
    B["CSPX alone over the same dates"] = {"full": stats(navS8, rf)}

    # hedged equity sleeves
    usd = {"sp500": adj["SPY"].ffill(), "nasdaq100": adj["QQQ"].ffill()}      # a hedged line follows the dollar price
    h = {k: line_return(adj, t, usd[k])[0] for k, t in HEDGED.items()}
    hcut = max(first_full_year(adj[t]) for t in HEDGED.values())
    Rh = Rp.copy()
    for k in HEDGED:
        Rh[k] = h[k].reindex(Rh.index).fillna(0.0)
    Rh = Rh[Rh.index >= hcut]
    navh, _ = simulate(Rh, eq, "quarter", TRADE_COST)
    navu, _ = simulate(Rp[Rp.index >= hcut], eq, "quarter", TRADE_COST)
    navsu, _ = simulate(Rp[Rp.index >= hcut], {"sp500": 1.0}, "hold", TRADE_COST)
    V["A-hedged"] = {"from": str(hcut.date()), "hedged": stats(navh, rf), "A_same_dates": stats(navu, rf),
                     "CSPX_alone_same_dates": stats(navsu, rf)}

    # VUAG against CSP1, as a check on the S&P line
    spx = adj["SPY"].ffill() / fx
    both = pd.DataFrame({t: line_return(adj, t, spx)[0] for t in ("VUAG.L", "CSP1.L")})
    both = both[(both.index >= first_full_year(adj["VUAG.L"])) & (both.index <= last_month_end)].dropna()
    yrs = (both.index[-1] - both.index[0]).days / 365.25
    cg = (1 + both).prod() ** (1 / yrs) - 1
    res["vuag_minus_csp1_pts_a_year"] = round(100 * float(cg["VUAG.L"] - cg["CSP1.L"]), 2)

    # gates
    a, s, a3 = V["A"], B["CSPX alone"], V["A-3"]
    mean_fee = float(np.mean([SLEEVES[k][2] for k in FOUR]))
    trading = round(a["yearly_pct_without_trading_cost"] - a["full"]["yearly_pct"], 3)
    gates = [
        ("G1", "A's yearly return no more than 2.5 points below CSPX alone",
         f"{a['full']['yearly_pct']}% vs {s['full']['yearly_pct']}%", a["full"]["yearly_pct"] >= s["full"]["yearly_pct"] - 2.5),
        ("G2", "A's worst fall no more than 60% of CSPX's",
         f"{a['full']['worst_fall_pct']}% vs {s['full']['worst_fall_pct']}% ({round(100 * a['full']['worst_fall_pct'] / s['full']['worst_fall_pct'])}%)",
         abs(a["full"]["worst_fall_pct"]) <= 0.6 * abs(s["full"]["worst_fall_pct"])),
        ("G3", "A's Sharpe above CSPX's in both halves",
         f"{a['first_half']['sharpe']} vs {s['first_half']['sharpe']}; {a['second_half']['sharpe']} vs {s['second_half']['sharpe']}",
         a["first_half"]["sharpe"] > s["first_half"]["sharpe"] and a["second_half"]["sharpe"] > s["second_half"]["sharpe"]),
        ("G4", "without gold: worst fall no more than 60% of CSPX's (graded, does not decide the verdict)",
         f"{a3['full']['worst_fall_pct']}% vs {s['full']['worst_fall_pct']}%; Sharpe {a3['full']['sharpe']}",
         abs(a3["full"]["worst_fall_pct"]) <= 0.6 * abs(s["full"]["worst_fall_pct"])),
        ("G5", "mean fund fee plus trading under 0.35 points a year",
         f"{round(mean_fee, 3)} + {trading} = {round(mean_fee + trading, 3)}", mean_fee + trading < 0.35),
    ]
    res["variants"], res["benchmarks"] = V, B
    res["gate_results"] = [{"id": i, "test": t, "result": r, "pass": bool(ok)} for i, t, r, ok in gates]
    need = {x["id"]: x["pass"] for x in res["gate_results"]}
    res["verdict"] = "PASS" if all(need[i] for i in ("G1", "G2", "G3", "G5")) else "FAIL"

    # the owner's live period, the mix only
    live = Rall[Rall.index >= LIVE_FROM]
    nl, _ = simulate(live, eq, "quarter", 0.0)
    res["mix_since_1_jul_2026"] = {"to": str(live.index[-1].date()), "A_pct": round(100 * (nl.iloc[-1] - 1), 2),
                                   **{f"{k}_pct": round(100 * float((1 + live[k]).prod() - 1), 2) for k in FOUR}}
    res["stress_inputs_on"] = stress(adj)
    chk = CACHE / "ibkr_check.json"
    if chk.exists():
        res["ibkr_check"] = json.loads(chk.read_text())
    print(json.dumps(res, indent=1, default=str))
    if write:
        OUT.write_text(json.dumps(res, indent=1, default=str) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main("--write" in sys.argv))
