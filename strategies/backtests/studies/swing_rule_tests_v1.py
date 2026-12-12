"""Swing rule tests 6, 7, 8 on point-in-time S&P 500 membership.

Gates: strategies/SWING_RULE_TESTS_GATES_V1.md (committed before this run).

    python backtests/studies/swing_rule_tests_v1.py [--placebo]

Reads the research cache of `rotation_pit_v1` (membership CSV, yfinance bars,
sectors). Nothing is written to the golden store.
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
import rotation_pit_v1 as pit  # noqa: E402

COST = 0.0005
VERDICT_FROM = pd.Timestamp("2016-01-01")
SPLIT = pd.Timestamp("2021-01-01")
BIASED_FROM = pd.Timestamp("2008-01-01")
MIN_BARS = 100


# ── indicators ──────────────────────────────────────────────────────────

def ema(c: pd.Series, n: int) -> np.ndarray:
    return c.ewm(span=n, adjust=False).mean().to_numpy()


def rsi(c: pd.Series, n: int = 14) -> np.ndarray:
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return (100 - 100 / (1 + up / dn.replace(0, np.nan))).fillna(100).to_numpy()


class Name:
    def __init__(self, sym, df, member):
        self.sym = sym
        self.dates = df.index.to_numpy()
        self.o = df["Open"].to_numpy(float)
        self.c = df["Close"].to_numpy(float)
        c = df["Close"]
        self.e20, self.e50, self.rsi = ema(c, 20), ema(c, 50), rsi(c)
        r = c.pct_change()
        self.vol20 = (r.rolling(20).std() * math.sqrt(252)).to_numpy()
        self.vol60 = (r.rolling(60).std() * math.sqrt(252)).to_numpy()
        self.member = member
        self.warm = np.arange(len(c)) >= MIN_BARS


# ── simulators ──────────────────────────────────────────────────────────

def sim_bracket(nm: Name, sig: np.ndarray, up: float, dn: float, life: int, short: bool):
    """Enter next open; exit at the first close beyond a bracket, else at `life`."""
    out, n, i = [], len(nm.c), 0
    idx = np.flatnonzero(sig)
    k = 0
    while k < len(idx):
        i = idx[k]
        e = i + 1
        if e + life >= n or not (nm.o[e] > 0):
            break
        px = nm.o[e]
        x = e + life
        for j in range(e, e + life + 1):
            r = (1 - nm.c[j] / px) if short else (nm.c[j] / px - 1)
            if r >= up or r <= dn:
                x = j
                break
        r = (1 - nm.c[x] / px) if short else (nm.c[x] / px - 1)
        out.append((i, e, x, r - 2 * COST))
        while k < len(idx) and idx[k] < x:      # one position per name
            k += 1
    return out


def sim_sell_strength(nm: Name, sig: np.ndarray, life: int = 30):
    out, n = [], len(nm.c)
    idx = np.flatnonzero(sig)
    k = 0
    while k < len(idx):
        i = idx[k]
        e = i + 1
        if e + life >= n or not (nm.o[e] > 0):
            break
        x, forced = e + life, True
        for j in range(e, e + life + 1):
            if nm.c[j] <= nm.e20[j]:
                x, forced = j, False
                break
        out.append((i, e, x, 1 - nm.c[x] / nm.o[e] - 2 * COST, forced))
        while k < len(idx) and idx[k] < x:
            k += 1
    return out


def _ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bs_put(s, k, vol, t):
    if not (vol > 0 and t > 0 and s > 0 and k > 0):
        return max(k - s, 0.0)
    d1 = (math.log(s / k) + 0.5 * vol * vol * t) / (vol * math.sqrt(t))
    return k * _ncdf(-(d1 - vol * math.sqrt(t))) - s * _ncdf(-d1)


def spread_cost(nm: Name, i: int, k: float, life: int = 25):
    """Cost at expiry as a share of width; short strike k, long 5% below."""
    if i + life >= len(nm.c):
        return None
    lo = 0.95 * k
    cost = min(max((k - nm.c[i + life]) / (k - lo), 0.0), 1.0)
    t = life / 252
    cr = (bs_put(nm.c[i], k, nm.vol20[i], t) - bs_put(nm.c[i], lo, nm.vol20[i], t)) / (k - lo)
    return cost, cr


# ── statistics ──────────────────────────────────────────────────────────

def jack_t(vals: np.ndarray, months: np.ndarray):
    """Delete-one-month jackknife t of the mean."""
    if len(vals) < 2:
        return None
    df = pd.DataFrame({"v": vals, "m": months}).groupby("m")["v"].agg(["sum", "count"])
    g = len(df)
    if g < 3:
        return None
    tot, cnt = df["sum"].sum(), df["count"].sum()
    loo = (tot - df["sum"]) / (cnt - df["count"])
    se = math.sqrt((g - 1) / g * ((loo - loo.mean()) ** 2).sum())
    return round(float(vals.mean() / se), 2) if se > 0 else None


def summary(t: pd.DataFrame, col: str = "ret") -> dict:
    if not len(t):
        return {"n": 0}
    v = t[col].to_numpy()
    by = t.groupby(t["entry"].dt.year)[col].mean()
    return {"n": int(len(v)), "mean_pct": round(100 * v.mean(), 2),
            "win_pct": round(100 * (v > 0).mean(), 1), "worst_pct": round(100 * v.min(), 1),
            "t": jack_t(v, t["entry"].dt.to_period("M").astype(str).to_numpy()),
            "years_positive": f"{int((by > 0).sum())} of {len(by)}",
            "worst_year": [int(by.idxmin()), round(100 * by.min(), 2)],
            "by_year": {int(y): round(100 * x, 2) for y, x in by.items()}}


def halves(t: pd.DataFrame, col: str = "ret") -> dict:
    v = t[t.entry >= VERDICT_FROM]
    return {"verdict_window": summary(v, col),
            "half_2016_2020": summary(v[v.entry < SPLIT], col),
            "half_2021_on": summary(v[v.entry >= SPLIT], col),
            "biased_2008_2015": summary(t[(t.entry >= BIASED_FROM) & (t.entry < VERDICT_FROM)], col)}


# ── run ─────────────────────────────────────────────────────────────────

def frame(rows, names, cols=("sig", "e", "x", "ret")):
    recs = []
    for nm, tr in zip(names, rows):
        for r in tr:
            d = dict(zip(cols, r))
            d.update(sym=nm.sym, signal=nm.dates[d["sig"]], entry=nm.dates[d["e"]], exit=nm.dates[d["x"]],
                     vol60=nm.vol60[d["sig"]])
            recs.append(d)
    t = pd.DataFrame(recs)
    if len(t):
        for c in ("signal", "entry", "exit"):
            t[c] = pd.to_datetime(t[c])
    return t


def run(names: list[Name], spy: pd.DataFrame, sectors: dict, earn: dict, label: str) -> dict:
    wk = spy["Close"].resample("W-FRI").last().dropna()
    wk.index = spy["Close"].groupby(pd.Grouper(freq="W-FRI")).apply(lambda s: s.index[-1] if len(s) else pd.NaT).dropna().values
    spy_ok = (spy["Close"] > wk.rolling(20).mean().reindex(spy.index).ffill()).to_dict()
    spy_o, spy_c = spy["Open"].to_dict(), spy["Close"].to_dict()

    r6, r6a, rnull, r7, r8 = [], [], [], [], []
    for nm in names:
        base = nm.member & nm.warm
        up = nm.e20 > nm.e50
        s6 = base & up & (nm.c <= nm.e50 * 1.02) & (nm.rsi < 45)
        ok = np.array([bool(spy_ok.get(pd.Timestamp(d), False)) for d in nm.dates]) if s6.any() else s6
        r6.append(sim_bracket(nm, s6, 0.10, -0.07, 25, False))
        r6a.append(sim_bracket(nm, s6 & ok, 0.10, -0.07, 25, False))
        rnull.append(sim_bracket(nm, base & up, 0.10, -0.07, 25, False))
        r7.append(sim_sell_strength(nm, base & (nm.rsi > 70) & (nm.c > nm.e20 * 1.08)))
        r8.append(sim_bracket(nm, base & (nm.e20 < nm.e50) & (nm.c >= nm.e20) & (nm.rsi > 55), 0.08, -0.06, 20, True))

    t6, t6a, tn, t8 = frame(r6, names), frame(r6a, names), frame(rnull, names), frame(r8, names)
    t7 = frame(r7, names, ("sig", "e", "x", "ret", "forced"))
    out = {"label": label, "names": len(names)}

    def vs_null(t):
        v, nv = t[t.entry >= VERDICT_FROM].copy(), tn[tn.entry >= VERDICT_FROM]
        mu = nv.groupby("sym")["ret"].mean()
        v["ex"] = v["ret"] - v["sym"].map(mu)
        v = v.dropna(subset=["ex"])
        res = {}
        for k, g in (("verdict_window", v), ("half_2016_2020", v[v.entry < SPLIT]), ("half_2021_on", v[v.entry >= SPLIT])):
            res[k] = {"n": int(len(g)), "excess_pct": round(100 * g.ex.mean(), 2) if len(g) else None,
                      "t": jack_t(g.ex.to_numpy(), g.entry.dt.to_period("M").astype(str).to_numpy()) if len(g) else None}
        return res

    def vs_spy(t):
        v = t[t.entry >= VERDICT_FROM]
        s = np.array([spy_c.get(x, np.nan) / spy_o.get(e, np.nan) - 1 for e, x in zip(v.entry, v.exit)])
        return round(100 * float(np.nanmean(v.ret.to_numpy() - s)), 2) if len(v) else None

    for key, t in (("test6", t6), ("test6a_spy_filter", t6a)):
        out[key] = {**halves(t), "vs_null": vs_null(t), "mean_less_spy_pct": vs_spy(t)}
    out["null_any_uptrend_day"] = {**halves(tn), "mean_less_spy_pct": vs_spy(tn)}

    # splits (verdict window, test 6)
    v6 = t6[t6.entry >= VERDICT_FROM].copy()
    if len(v6):
        v6["sector"] = v6.sym.map(lambda s: sectors.get(s, "unknown"))
        out["test6"]["by_sector"] = {k: {"n": int(len(g)), "mean_pct": round(100 * g.ret.mean(), 2),
                                         "win_pct": round(100 * (g.ret > 0).mean(), 1)}
                                     for k, g in v6.groupby("sector")}
        v6["volb"] = pd.qcut(v6.vol60, 3, labels=["low", "mid", "high"])
        out["test6"]["by_vol_tercile"] = {str(k): {"n": int(len(g)), "mean_pct": round(100 * g.ret.mean(), 2),
                                                   "win_pct": round(100 * (g.ret > 0).mean(), 1),
                                                   "worst_pct": round(100 * g.ret.min(), 1)}
                                          for k, g in v6.groupby("volb", observed=True)}

    # 6b: earnings inside the window, covered names only
    if earn and len(v6):
        by = {nm.sym: nm for nm in names}
        rows = []
        for r in v6.itertuples():
            ds = earn.get(r.sym) or earn.get(r.sym.replace(".", "-"))
            if not ds:
                continue
            ds = pd.to_datetime(ds)
            if not (ds.min() <= r.signal <= ds.max()):
                continue
            nm = by[r.sym]
            end = pd.Timestamp(nm.dates[min(r.e + 25, len(nm.dates) - 1)])
            rows.append((r.ret, bool(((ds > r.signal) & (ds <= end)).any()), r.entry))
        b = pd.DataFrame(rows, columns=["ret", "earn", "entry"])
        out["test6b_earnings"] = {
            "coverage": f"{len(b)} of {len(v6)} verdict-window trades have earnings dates",
            "no_report_in_window": summary(b[~b.earn]), "report_in_window": summary(b[b.earn])}

    # 6c: put spread cost
    by = {nm.sym: nm for nm in names}

    v = t6[t6.entry >= VERDICT_FROM]
    ratio = float(np.median([by[r.sym].e50[r.sig] / by[r.sym].c[r.sig] for r in v.itertuples()])) if len(v) else 1.0

    def costs(t, at_ema):
        rows = []
        for r in t[t.entry >= VERDICT_FROM].itertuples():
            nm = by[r.sym]
            x = spread_cost(nm, r.sig, nm.e50[r.sig] if at_ema else nm.c[r.sig] * ratio)
            if x:
                rows.append((r.sym, r.entry, x[0], x[1]))
        return pd.DataFrame(rows, columns=["sym", "entry", "cost", "model_credit"])
    c6, cn = costs(t6, True), costs(tn, False)
    if len(c6) and len(cn):
        c6["ex"] = c6.cost - c6.sym.map(cn.groupby("sym").cost.mean())
        c6 = c6.dropna(subset=["ex"])

        def cc(g):
            return {"n": int(len(g)), "cost_pct_of_width": round(100 * g.cost.mean(), 1),
                    "full_loss_pct": round(100 * (g.cost >= 1).mean(), 1),
                    "model_credit_pct_of_width_not_graded": round(100 * g.model_credit.mean(), 1),
                    "cost_less_any_uptrend_day_same_name": round(100 * g.ex.mean(), 1),
                    "t": jack_t(g.ex.to_numpy(), g.entry.dt.to_period("M").astype(str).to_numpy())}
        out["test6c_put_spread"] = {"verdict_window": cc(c6), "half_2016_2020": cc(c6[c6.entry < SPLIT]),
                                    "half_2021_on": cc(c6[c6.entry >= SPLIT]),
                                    "any_uptrend_day_same_moneyness_cost_pct_of_width": round(100 * cn.cost.mean(), 1),
                                    "median_short_strike_over_close": round(ratio, 4)}

    out["test7_sell_strength"] = halves(t7)
    v7 = t7[t7.entry >= VERDICT_FROM]
    if len(v7):
        out["test7_sell_strength"]["forced_at_30_sessions_pct"] = round(100 * v7.forced.mean(), 1)
    out["test8_downtrend_short"] = halves(t8)
    return out


def load_real():
    lists = pit.membership(False)
    current = set(lists.iloc[-1])
    first_day = {}
    for d, m in lists.items():
        for t in m:
            first_day.setdefault(t, d)
    bars = pd.read_parquet(pit.CACHE / "bars.parquet")
    bars = {s: g.set_index("date").drop(columns="sym").sort_index() for s, g in bars.groupby("sym")}
    spy = bars.pop("SPY")
    sec = json.loads((pit.CACHE / "sectors.json").read_text())
    sectors = {**{k: v for k, v in sec.get("_removed", {}).items() if v}, **sec.get("_current", {})}
    ever = set().union(*lists[lists.index >= BIASED_FROM - pd.Timedelta(days=400)].values)
    pit_names, reused = [], []
    for s, df in bars.items():
        if s not in ever or len(df) < MIN_BARS + 30:
            continue
        joined = max(first_day[s], pd.Timestamp(pit.PRICE_FROM))
        if s not in current and df.index[0] > joined + pd.Timedelta(days=pit.REUSE_GRACE_DAYS):
            reused.append(s)
            continue
        mem = pit.member_frame(lists, df.index, [s])[s].to_numpy()
        pit_names.append(Name(s, df, mem))
    from tradepro_strategies import momentum_rotation as mr
    surv = [x.replace("-", ".") for x in mr.load_universe()[0]]
    c0 = [Name(s, bars[s], np.ones(len(bars[s]), bool)) for s in surv if s in bars and len(bars[s]) >= MIN_BARS + 30]
    cov = pit.coverage(lists, set(bars) - set(reused))
    p = os.path.expanduser("~/.tradepro/research/earnings_history.json")
    earn = json.load(open(p)) if os.path.exists(p) else {}
    return pit_names, c0, spy, sectors, earn, cov, reused


def placebo():
    rng = np.random.default_rng(7)
    dates = pd.bdate_range("2012-01-02", "2026-11-30")
    names = []
    for k in range(300):
        r = rng.normal(0, 0.02, len(dates))
        c = 100 * np.exp(np.cumsum(r - 0.0002))
        o = np.r_[c[0], c[:-1]] * np.exp(rng.normal(0, 0.004, len(dates)))
        names.append(Name(f"P{k}", pd.DataFrame({"Open": o, "Close": c}, index=dates), np.ones(len(dates), bool)))
    s = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, len(dates))))
    spy = pd.DataFrame({"Open": np.r_[s[0], s[:-1]], "Close": s}, index=dates)
    return run(names, spy, {}, {}, "placebo: random-walk prices, no effect by construction")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--placebo", action="store_true")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "swing_rule_tests_v1_result.json"))
    a = ap.parse_args(argv)
    if a.placebo:
        print(json.dumps(placebo(), indent=1))
        return 0
    pit_names, c0, spy, sectors, earn, cov, reused = load_real()
    out = {"gates": "SWING_RULE_TESTS_GATES_V1.md", "membership_pin": pit.PIN,
           "bars_to": str(spy.index[-1].date()), "unpriced_member_pct_by_year": cov,
           "reused_tickers_dropped": len(reused),
           "point_in_time_sp500": run(pit_names, spy, sectors, earn, "S&P 500 members on the day (verdict)"),
           "c0_survivor_list": run(c0, spy, sectors, earn, "today's harvest list, every year (survivor-biased, no verdict)"),
           "placebo": placebo()}
    Path(a.out).write_text(json.dumps(out, indent=1))
    print("wrote", a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
