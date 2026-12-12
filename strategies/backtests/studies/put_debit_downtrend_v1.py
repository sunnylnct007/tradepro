"""Put debit spreads opened below the 200-day average. Gates: PUT_DEBIT_DOWNTREND_GATES_V1.md."""
import json, math
from pathlib import Path
import numpy as np, pandas as pd
from tradepro_strategies.daily_bars import load_daily

SPLIT = pd.Timestamp("2017-01-01")
GAP = 20


def series(sym):
    df = load_daily(sym)
    c = (df["close"] * df["adj_factor"].fillna(1.0)).astype(float)
    c.index = pd.DatetimeIndex(c.index).tz_localize(None).normalize()
    return c[~c.index.duplicated()]


def episodes(on: np.ndarray) -> np.ndarray:
    ep, cur, off = np.full(len(on), -1), -1, GAP
    for i, x in enumerate(on):
        if x:
            if off >= GAP:
                cur += 1
            ep[i], off = cur, 0
        else:
            off += 1
    return ep


def jack(d: pd.DataFrame, base: float):
    g = d.groupby("ep")["pay"].agg(["sum", "count"])
    if len(g) < 3:
        return None
    loo = (g["sum"].sum() - g["sum"]) / (g["count"].sum() - g["count"]) - base
    se = math.sqrt((len(g) - 1) / len(g) * ((loo - loo.mean()) ** 2).sum())
    return round(float((d.pay.mean() - base) / se), 2) if se else None


def run(sym, width, life):
    c = series(sym)
    on = (c < c.rolling(200).mean()).to_numpy() & (np.arange(len(c)) >= 199)
    valid = np.arange(len(c)) >= 199
    pay = np.clip((1 - c.shift(-life) / c) / width, 0, 1)
    d = pd.DataFrame({"date": c.index, "pay": pay.to_numpy(), "on": on, "ep": episodes(on)})[valid]
    d = d.dropna(subset=["pay"])
    allm, g = d.pay.mean(), d[d.on]
    out = {"all_days": [len(d), round(100 * allm, 1)], "gate_on": [len(g), round(100 * g.pay.mean(), 1)],
           "gate_off": round(100 * d[~d.on].pay.mean(), 1), "pays_anything_pct": {"all": round(100 * (d.pay > 0).mean(), 1), "gate_on": round(100 * (g.pay > 0).mean(), 1)},
           "t_episode_jackknife": jack(g, allm), "episodes": int(g.ep.nunique())}
    for k, m in (("to_2016", d.date < SPLIT), ("from_2017", d.date >= SPLIT)):
        h = d[m]
        out[k] = {"all": round(100 * h.pay.mean(), 1), "gate_on": [int(h.on.sum()), round(100 * h[h.on].pay.mean(), 1)]}
    eps = []
    for e, x in g.groupby("ep"):
        rest = g[g.ep != e]
        eps.append({"from": str(x.date.iloc[0].date()), "to": str(x.date.iloc[-1].date()), "entries": len(x),
                    "mean": round(100 * x.pay.mean(), 1), "gate_on_without_it": round(100 * rest.pay.mean(), 1)})
    out["by_episode"] = [e for e in eps if e["entries"] >= 10]
    out["small_episodes"] = sum(1 for e in eps if e["entries"] < 10)
    out["lowest_with_one_episode_removed"] = min(e["gate_on_without_it"] for e in eps)
    big = max(eps, key=lambda e: e["entries"])
    out["without_largest_episode"] = [big["from"], big["gate_on_without_it"]]
    no = g.iloc[::1].copy(); keep, last = [], -10**9
    pos = {dt: i for i, dt in enumerate(c.index)}
    for r in no.itertuples():
        if pos[r.date] - last >= life:
            keep.append(r.pay); last = pos[r.date]
    out["non_overlapping"] = [len(keep), round(100 * float(np.mean(keep)), 1)]
    return out


res = {s: {f"w{int(w*100)}_L{l}": run(s, w, l) for w in (0.10, 0.07) for l in (20, 40)} for s in ("QQQ", "SPY", "SMH")}
Path(__file__).resolve().parents[1].joinpath("put_debit_downtrend_v1_result.json").write_text(json.dumps(res, indent=1))
for s, r in res.items():
    for k, v in r.items():
        print(s, k, {x: v[x] for x in v if x != "by_episode"})
    for e in r["w10_L20"]["by_episode"]:
        print("   ", e)
