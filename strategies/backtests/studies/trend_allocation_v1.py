"""Monthly trend allocation across SPY, QQQ, TLT, GLD with SHY as cash.

Gates: strategies/TREND_ALLOCATION_GATES_V1.md (committed first).

    python backtests/studies/trend_allocation_v1.py

Reads ~/.cache/tradepro/trend_alloc/adj.parquet (Yahoo adjusted closes).
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

CACHE = Path.home() / ".cache" / "tradepro" / "trend_alloc"
COST = 0.0005
FOUR, THREE = ["SPY", "QQQ", "TLT", "GLD"], ["SPY", "QQQ", "TLT"]
START4, START3 = pd.Timestamp("2005-12-01"), pd.Timestamp("2003-09-01")
EPISODES = {"without_2008": ("2007-10-01", "2009-03-31"), "without_2022": ("2022-01-01", "2022-12-31")}


def month_ends(idx: pd.DatetimeIndex) -> pd.DatetimeIndex:
    s = pd.Series(idx, index=idx)
    return pd.DatetimeIndex(s.groupby([idx.year, idx.month]).last().values)


def targets(adj: pd.DataFrame, assets: list[str], rule: str, n: int | None, me: pd.DatetimeIndex) -> pd.DataFrame:
    """Target weights (assets + SHY) decided at each month-end close."""
    m = adj.loc[me, assets]
    if rule == "A":
        on = pd.DataFrame(True, index=me, columns=assets)
    elif n is None:                                   # 200-day average of daily closes
        on = (adj[assets] > adj[assets].rolling(200).mean()).loc[me] & adj[assets].rolling(200).mean().loc[me].notna()
    else:
        avg = m.rolling(n).mean()
        on = (m > avg) & avg.notna()
    if rule.startswith("C"):
        vol = adj[assets].pct_change().rolling(252).std().loc[me]
        base = (1 / vol).div((1 / vol).sum(axis=1), axis=0)
    else:
        base = pd.DataFrame(1.0 / len(assets), index=me, columns=assets)
    w = base.where(on, 0.0)
    w["SHY"] = 1.0 - w.sum(axis=1)
    return w.where(base.notna().all(axis=1))


def simulate(adj: pd.DataFrame, w: pd.DataFrame, start: pd.Timestamp, cost: float) -> tuple[pd.Series, float]:
    cols = list(w.columns)
    r = adj[cols].pct_change().fillna(0.0)
    days = adj.index
    eff = {}
    for t in w.dropna().index:                        # effective at the close of the next session
        k = days.get_loc(t) + 1
        if k < len(days):
            eff[days[k]] = w.loc[t].to_numpy(float)
    v, out, turn, live = None, {}, 0.0, False
    for d in days[days >= start]:
        if v is not None:
            v = v * (1 + r.loc[d].to_numpy())
        if d in eff:
            tot = 1.0 if v is None else v.sum()
            new = tot * eff[d]
            tr = np.abs(new - (v if v is not None else 0.0)).sum()
            turn += tr / tot
            v = new * (1 - cost * tr / tot)
            live = True
        if live:
            out[d] = v.sum()
    s = pd.Series(out)
    yrs = (s.index[-1] - s.index[0]).days / 365.25
    return s / s.iloc[0], turn / yrs


def stats(nav: pd.Series, shy: pd.Series) -> dict:
    r = nav.pct_change().dropna()
    ex = r - shy.pct_change().reindex(r.index).fillna(0.0)
    yrs = len(r) / 252
    return {"yearly_pct": round(100 * ((1 + r).prod() ** (1 / yrs) - 1), 2),
            "sharpe": round(float(ex.mean() / ex.std() * math.sqrt(252)), 2),
            "worst_drawdown_pct": round(100 * float((nav / nav.cummax() - 1).min()), 1)}


def without(nav: pd.Series, a: str, b: str) -> pd.Series:
    r = nav.pct_change().dropna()
    r = r[(r.index < pd.Timestamp(a)) | (r.index > pd.Timestamp(b))]
    return (1 + r).cumprod()


def report(nav: pd.Series, shy: pd.Series) -> dict:
    mid = nav.index[0] + (nav.index[-1] - nav.index[0]) / 2
    out = {"from": str(nav.index[0].date()), "to": str(nav.index[-1].date()), "full": stats(nav, shy),
           "first_half": stats(nav[nav.index < mid], shy), "second_half": stats(nav[nav.index >= mid], shy)}
    for k, (a, b) in EPISODES.items():
        out[k] = stats(without(nav, a, b), shy)
    return out


def bench(adj: pd.DataFrame, weights: dict, start: pd.Timestamp, me) -> pd.Series:
    w = pd.DataFrame({k: v for k, v in weights.items()}, index=me)
    return simulate(adj, w, start, 0.0)[0]


def main() -> int:
    adj = pd.read_parquet(CACHE / "adj.parquet").sort_index()
    adj.index = pd.to_datetime(adj.index)
    me = month_ends(adj.index)
    me = me[:-1]                                   # the running month is not a month-end yet
    shy = adj["SHY"].dropna()
    variants = {"A": (FOUR, "A", 10, START4), "B10": (FOUR, "B", 10, START4), "C10": (FOUR, "C", 10, START4)}
    for n in (6, 8, 12):
        variants[f"B{n}"], variants[f"C{n}"] = (FOUR, "B", n, START4), (FOUR, "C", n, START4)
    variants.update({"BE": (FOUR, "B", None, START4), "CE": (FOUR, "C", None, START4),
                     "BF": (THREE, "B", 10, START3), "CF": (THREE, "C", 10, START3)})
    out = {"gates": "TREND_ALLOCATION_GATES_V1.md", "data_to": str(adj.index[-1].date()), "variants": {}, "benchmarks": {}}
    navs = {}
    for name, (assets, rule, n, start) in variants.items():
        w = targets(adj, assets, rule, n, me)
        nav, turn = simulate(adj, w, start, COST)
        nav0, _ = simulate(adj, w, start, 0.0)
        navs[name] = nav
        rep = report(nav, shy)
        rep["yearly_pct_without_costs"] = stats(nav0, shy)["yearly_pct"]
        rep["turnover_per_year"] = round(turn, 2)
        live = w.dropna()
        live = live[live.index >= start]
        rep["share_of_months_held_pct"] = {a: round(100 * float((live[a] > 0).mean()), 0) for a in assets}
        rep["cash_share_mean_pct"] = round(100 * float(live["SHY"].mean()), 0)
        if name in ("B10", "C10"):
            rep["latest_signal"] = {"decided": str(w.dropna().index[-1].date()), **{a: round(float(x), 2) for a, x in w.dropna().iloc[-1].items()}}
        out["variants"][name] = rep
    for start, tag in ((START4, "from_2005"), (START3, "from_2003")):
        spy = bench(adj, {"SPY": 1.0}, start, me)
        b6040 = bench(adj, {"SPY": 0.6, "TLT": 0.4}, start, me)
        out["benchmarks"][f"SPY_{tag}"], out["benchmarks"][f"60_40_{tag}"] = report(spy, shy), report(b6040, shy)

    # gates for the two primary rules
    S = out["benchmarks"]["SPY_from_2005"]
    for name in ("B10", "C10"):
        v, g = out["variants"][name], {}
        g["G1"] = all(v[k]["sharpe"] >= S[k]["sharpe"] + 0.20 for k in ("full", "first_half", "second_half"))
        g["G2"] = abs(v["full"]["worst_drawdown_pct"]) <= abs(S["full"]["worst_drawdown_pct"]) / 2
        g["G3"] = v["full"]["yearly_pct"] >= S["full"]["yearly_pct"] - 3.0
        g["G4"] = all(v[k]["yearly_pct"] > 0 and v[k]["sharpe"] > S[k]["sharpe"] for k in EPISODES)
        g["G5"] = all(out["variants"][f"{name[0]}{n}"]["full"]["sharpe"] >= S["full"]["sharpe"] + 0.20
                      and abs(out["variants"][f"{name[0]}{n}"]["full"]["worst_drawdown_pct"]) <= abs(S["full"]["worst_drawdown_pct"]) / 2
                      and out["variants"][f"{name[0]}{n}"]["full"]["yearly_pct"] >= S["full"]["yearly_pct"] - 3.0 for n in (6, 8, 12))
        g["G6"] = abs(v["yearly_pct_without_costs"] - v["full"]["yearly_pct"]) < 0.3
        g["verdict"] = "PASS" if all(g.values()) else "FAIL"
        out["variants"][name]["gates"] = g
    out["variants_tried"] = len(variants)

    # stress inputs alone
    m = adj.loc[me]
    spy_next = m["SPY"].pct_change().shift(-1)
    inputs = {"HYG/IEF below": (m["HYG"] / m["IEF"], -1), "IEF/SHY below": (m["IEF"] / m["SHY"], -1),
              "UUP above": (m["UUP"], 1), "SMH/QQQ below": (m["SMH"] / m["QQQ"], -1)}
    st = {}
    for k, (ser, sign) in inputs.items():
        avg = ser.rolling(10).mean()
        on = ((ser > avg) if sign > 0 else (ser < avg)) & avg.notna()
        ok = avg.notna() & spy_next.notna() & (m.index >= pd.Timestamp("2008-03-01"))
        a, b = spy_next[ok & on], spy_next[ok & ~on]
        st[k] = {"months_on_pct": round(100 * float(on[ok].mean()), 0), "n_on": int(len(a)), "n_off": int(len(b)),
                 "spy_next_month_mean_on_pct": round(100 * float(a.mean()), 2), "spy_next_month_mean_off_pct": round(100 * float(b.mean()), 2),
                 "spy_next_month_worst_on_pct": round(100 * float(a.min()), 1), "spy_next_month_worst_off_pct": round(100 * float(b.min()), 1),
                 "on_now": bool(on.iloc[-1])}
    out["stress_inputs_alone"] = st

    try:
        from tradepro_strategies.daily_bars import load_bars
        g = load_bars("SPY", "1d")
        gi = pd.to_datetime([str(t)[:10] for t in g.index])
        ga = pd.Series((g["close"] * g["adj_factor"].fillna(1.0)).astype(float).to_numpy(), index=gi)
        ga = ga[~ga.index.duplicated()]
        common = [d for d in me if d in ga.index and d >= pd.Timestamp("2007-01-01")]
        gap = (ga.loc[common].pct_change() - adj["SPY"].loc[common].pct_change()).abs().dropna()
        out["spy_monthly_return_gap_vs_golden_store_pct"] = {"largest": round(100 * float(gap.max()), 2), "months": int(len(gap))}
    except Exception as e:  # noqa: BLE001
        out["spy_monthly_return_gap_vs_golden_store_pct"] = {"error": repr(e)[:120]}

    p = Path(__file__).resolve().parents[1] / "trend_allocation_v1_result.json"
    p.write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(out, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
