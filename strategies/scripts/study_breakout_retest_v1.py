"""BREAKOUT_RETEST_GATES_V1 — frozen rules in that file. Stored bars only.

    PYTHONPATH=. python scripts/study_breakout_retest_v1.py [--out result.json]
"""
from __future__ import annotations

import argparse
import json
import math

import numpy as np
import pandas as pd

from tradepro_strategies.daily_bars import load_bars, load_daily

GROUPS = {"MU": "SNDK WDC STX SKHY", "NVDA": "AMD AVGO MRVL ARM TSM QCOM", "AMAT": "LRCX KLAC ASML",
          "ANET": "CRDO DELL HPE VRT SMCI", "ORCL": "PLTR CRWV SNOW MDB NOW CRM",
          "MSFT": "AAPL GOOGL AMZN META TSLA NFLX", "COIN": "HOOD APP SHOP UBER", "CAT": "GE JPM GS XOM"}
LEADER = {m: k for k, v in GROUPS.items() for m in [k, *v.split()]}
START, HALF = "2025-12-01", "2026-06-16"
BASE, N = 18, 78
SLIP, COMM = 0.0005, 0.0001


DROPPED: list[str] = []


def mixed_volume(g: pd.DataFrame) -> bool:
    """Two sources, or a step in volume units, inside one session (amendment)."""
    v = g["v"].to_numpy(float)
    r = [np.median(v[i:i + 6]) / max(np.median(v[i - 6:i]), 1) for i in range(6, len(v) - 11)]
    return g["src"].nunique() > 1 or max(r) > 6 or min(r) < 1 / 6


def sessions(sym: str) -> dict:
    """date -> (78, OHLCV + vwap + ema20) on the fixed 09:30–15:55 grid."""
    d = load_bars(sym, "5m", lookback_days=420)
    if d is None:
        return {}
    et = d.index.tz_convert("America/New_York")
    m = et.hour * 60 + et.minute
    d = d[(m >= 570) & (m < 960)]
    et = d.index.tz_convert("America/New_York")
    ema = d["close"].astype(float).ewm(span=20, adjust=False).mean()     # carries across sessions, as charts do
    slot = (et.hour * 60 + et.minute - 570) // 5
    out = {}
    for day, g in pd.DataFrame({"o": d["open"], "h": d["high"], "l": d["low"], "c": d["close"], "v": d["volume"],
                                "ema": ema, "s": slot, "src": d["source"] if "source" in d else "", "d": [str(x) for x in et.date]}).groupby("d"):
        if len(g) < 75 or day < START:
            continue
        if mixed_volume(g):
            DROPPED.append(f"{sym} {day}")
            continue
        g = g.drop_duplicates("s").set_index("s").reindex(range(N))
        g[["c", "ema"]] = g[["c", "ema"]].ffill().bfill()
        for k in "ohl":
            g[k] = g[k].fillna(g["c"])
        g["v"] = g["v"].fillna(0.0)
        tp = (g.h + g.l + g.c) / 3
        g["vwap"] = ((tp * g.v).cumsum() / g.v.cumsum().replace(0, np.nan)).ffill().fillna(g.c)
        out[day] = {k: g[k].to_numpy(float) for k in ("o", "h", "l", "c", "v", "ema", "vwap")}
    return out


def daily(sym: str) -> pd.DataFrame | None:
    d = load_daily(sym, require_ohlc=True, lookback_days=900)
    if d is None or len(d) < 80:
        return None
    d = d[["open", "high", "low", "close"]].astype(float)
    d.index = [str(t)[:10] for t in d.index]
    d = d[~d.index.duplicated(keep="last")]
    pc = d.close.shift(1)
    tr = pd.concat([d.high - d.low, (d.high - pc).abs(), (d.low - pc).abs()], axis=1).max(axis=1)
    d["atr"], d["sma200"] = tr.rolling(14).mean(), d.close.rolling(200).mean()
    d["sh"] = d.high.where((d.high > d.high.shift(1)) & (d.high > d.high.shift(-1)))
    d["sl"] = d.low.where((d.low < d.low.shift(1)) & (d.low < d.low.shift(-1)))
    return d


def context(dd: pd.DataFrame, day: str) -> dict | None:
    """Everything known before the open of `day`."""
    k = dd.index.searchsorted(day)
    if k < 61:
        return None
    p = dd.iloc[:k]
    w = p.iloc[-61:-1]          # a swing needs its following bar: the last session cannot be one yet
    return {"pc": p.close.iloc[-1], "atr": p.atr.iloc[-1], "ma": p.sma200.iloc[-1],
            "up": [p.high.iloc[-1], *w.sh.dropna()], "dn": [p.low.iloc[-1], *w.sl.dropna()]}


def verdicts(q: dict, qpc: float, ld: dict) -> np.ndarray:
    """Per completed bar: +2/−2 trend, +1/−1 lean, 0 range; NaN before 10:30."""
    out = np.full(N, np.nan)
    qa = np.sign(q["c"] - q["vwap"])
    hi, lo = ld["h"][:6].max(), ld["l"][:6].min()
    for i in range(11, N):
        c2 = 1 if (qa[i - 2:i + 1] > 0).all() else -1 if (qa[i - 2:i + 1] < 0).all() else 0
        ch = [np.sign(q["c"][i] - qpc), c2, 1 if ld["c"][i] > hi else -1 if ld["c"][i] < lo else 0,
              np.sign(ld["c"][i] - ld["vwap"][i])]
        up, dn = sum(x > 0 for x in ch), sum(x < 0 for x in ch)
        w = qa[max(0, i - 24):i + 1]
        w = w[w != 0]
        crosses = int((w[1:] != w[:-1]).sum())
        out[i] = 0 if crosses >= 4 else 2 if up == 4 else -2 if dn == 4 else 1 if up == 3 else -1 if dn == 3 else 0
    return out


def flip(s: dict) -> dict:
    """The mirror: negate prices, so one long rule serves both directions."""
    return {"o": -s["o"], "h": -s["l"], "l": -s["h"], "c": -s["c"], "v": s["v"], "ema": -s["ema"], "vwap": -s["vwap"]}


def trades(s: dict, ctx: dict, q: dict, qpc: float, ver: np.ndarray, side: int, variant: str, funnel: dict) -> list[dict]:
    if side < 0:
        s, ver = flip(s), -ver
        ctx = {"pc": -ctx["pc"], "atr": ctx["atr"], "ma": -ctx["ma"], "up": [-x for x in ctx["dn"]]}
        q, qpc = flip(q), -qpc
    o, h, l, c, v, ema, vw = (s[k] for k in ("o", "h", "l", "c", "v", "ema", "vwap"))
    fh = v[:12].mean()
    out, i = [], 12 + BASE
    while i < 69 and len(out) < 3:                                        # 15:15 is bar 69
        bh, bl = h[i - BASE:i].max(), l[i - BASE:i].min()
        px = abs(c[i])
        mv, qm = (c[i] - ctx["pc"]) / abs(ctx["pc"]), (q["c"][i] - qpc) / abs(qpc)
        base = ((bh - bl) / px <= 0.015 and bl <= vw[i - 1] <= bh and v[i - BASE:i].mean() <= 0.5 * fh)
        brk = c[i] > bh and c[i] > vw[i] and v[i] >= 2 * v[i - 20:i].mean()
        if not (base and brk and mv > 0 and mv >= 2 * qm):
            i += 1
            continue
        funnel["breakouts"] = funnel.get("breakouts", 0) + 1
        lim, j, fill = (bh if variant == "A" else c[i]), i + 1, None
        while j < 69:
            if l[j] < lim:
                fill = min(lim, o[j])
                break
            if c[j] < ema[j] or (c[j] < c[j - 1] and v[j] > 0.6 * v[i]):
                break
            j += 1
        if fill is None:
            funnel["no_fill"] = funnel.get("no_fill", 0) + 1
            i = j + 1
            continue
        e = j
        stop = min(bh, ema[e - 1]) - 0.001 * px
        risk = fill - stop
        lv = [x for x in [*ctx["up"], ctx["ma"]] if x == x and x > fill]
        t1 = min(lv) if lv else fill + 1.5 * risk
        if risk <= 0 or risk > ctx["atr"] or t1 - fill < 1.5 * risk - 1e-9:
            k = "risk_or_rr"
            funnel[k] = funnel.get(k, 0) + 1
            i = e + 1
            continue
        x, why, j = None, None, e
        while x is None:
            if j == N - 1:
                x, why = c[j] - SLIP * px, "close"
            elif l[j] <= stop:
                x, why, j = o[j + 1] - SLIP * px, "stop", j + 1
            elif j > e and h[j] > t1:
                x, why = t1, "T1"
            elif c[j] < ema[j]:
                x, why, j = o[j + 1] - SLIP * px, "ema20", j + 1
            else:
                j += 1
        pnl = x - fill - COMM * px
        out.append({"entry_bar": e, "exit_bar": j, "verdict": int(ver[e - 1]), "r": pnl / risk, "pct": 100 * pnl / px,
                    "risk_pct": 100 * risk / px, "why": why, "fill": abs(fill), "exit": abs(x)})
        i = j + 1
    return out


def clustered_t(x: pd.Series, day: pd.Series) -> float:
    e = (x - x.mean()).groupby(day).sum()
    se = math.sqrt((e ** 2).sum()) / len(x)
    return float(x.mean() / se) if se > 0 else float("nan")


def grade(t: pd.DataFrame) -> dict:
    on = t[t.verdict >= 1]
    if not len(on):
        return {"trades": 0, "result": "no trades"}
    f = lambda d: round(float(d.r.mean()), 3) if len(d) else None
    h1, h2, rng, tr = on[on.day < HALF], on[on.day >= HALF], t[t.verdict == 0], on[on.verdict == 2]
    month = on.groupby(on.day.str[:7]).r.sum()
    g = {"trades": len(on), "mean_r": f(on), "half1_r": f(h1), "half2_r": f(h2), "n_halves": [len(h1), len(h2)],
         "win_at_t1_pct": round(100 * float((on.why == "T1").mean()), 1), "profitable_pct": round(100 * float((on.r > 0).mean()), 1),
         "mean_pct": round(float(on.pct.mean()), 3), "excess_pct": round(float(on.excess.mean()), 3),
         "t_day": round(clustered_t(on.r, on.day), 2), "worst_month_r": round(float(month.min()), 1),
         "trend_r": f(tr), "n_trend": len(tr), "lean_r": f(on[on.verdict == 1]), "range_r": f(rng), "n_range": len(rng),
         "median_risk_pct": round(float(on.risk_pct.median()), 2), "exits": on.why.value_counts().to_dict()}
    ck = {"mean>0.25R": g["mean_r"] > .25, "half1": (g["half1_r"] or -9) > .25, "half2": (g["half2_r"] or -9) > .25,
          "T1>=45%": g["win_at_t1_pct"] >= 45, "n>=60": len(on) >= 60, "month>=-3R": g["worst_month_r"] >= -3,
          "trend-range>=0.2R": bool(len(rng) and len(tr) and g["trend_r"] - g["range_r"] >= .2),
          "excess>0": g["excess_pct"] > 0, "t>=2": g["t_day"] >= 2}
    return {**g, "checks": ck, "result": "PASS" if all(ck.values()) else "FAIL: " + ", ".join(k for k, ok in ck.items() if not ok)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    a = ap.parse_args()
    S = {s: sessions(s) for s in ["QQQ", *LEADER]}
    D = {s: daily(s) for s in ["QQQ", *LEADER]}
    cover, rows, trim, funnels = {}, [], [], {}
    days = sorted(S["QQQ"])
    # mean path of all names, % from the open, for the excess line
    mean_path = {d: np.nanmean([100 * (S[s][d]["c"] / S[s][d]["o"][0] - 1) for s in LEADER if d in S[s]], axis=0) for d in days}
    for s, lead in LEADER.items():
        n = 0
        for d in S[s]:
            if d not in S["QQQ"] or d not in S[lead] or D[s] is None:
                continue
            ctx, qx = context(D[s], d), context(D["QQQ"], d)
            prev = [x for x in S[s] if x < d]
            if not ctx or not qx or (prev and D[s].index[D[s].index.searchsorted(d) - 1] == prev[-1]
                                     and abs(S[s][prev[-1]]["c"][-1] / ctx["pc"] - 1) > 0.02):
                continue
            n += 1
            x, q = S[s][d], S["QQQ"][d]
            ver = verdicts(q, qx["pc"], S[lead][d])
            for side in (1, -1):
                for var in "AB":
                    key = f"{var}-{'long' if side > 0 else 'short'}"
                    for t in trades(x, ctx, q, qx["pc"], ver, side, var, funnels.setdefault(key, {})):
                        mp = mean_path[d]
                        mkt = side * (mp[min(t["exit_bar"], N - 1)] - mp[t["entry_bar"] - 1])
                        rows.append({"rule": key, "symbol": s, "day": d, **t, "excess": t["pct"] - mkt})
            # trim now or wait
            for name, hit in (("trend", ver == 2), ("lean", ver == 1), ("range", ver == 0)):
                ok = [i for i in range(11, 66) if hit[i] and x["c"][i] >= 1.02 * ctx["pc"] and x["c"][i] > x["ema"][i]]
                if ok:
                    i = ok[0]
                    j = next((k for k in range(i + 1, N - 1) if x["c"][k] < x["ema"][k]), None)
                    later = x["o"][j + 1] if j is not None else x["c"][N - 1]
                    trim.append({"kind": name, "symbol": s, "day": d, "gain": 100 * (later / x["o"][i + 1] - 1),
                                 "to_close": 100 * (x["c"][N - 1] / x["o"][i + 1] - 1)})
        cover[s] = n
    T = pd.DataFrame(rows)
    out = {"sessions_used": cover, "days": [days[0], days[-1], len(days)], "dropped_mixed_volume": len(DROPPED), "funnel": funnels,
           "grades": {k: grade(T[T.rule == k]) for k in ("A-long", "B-long", "A-short", "B-short")} if len(T) else {}}
    tr = pd.DataFrame(trim)
    out["trim_or_wait"] = {k: {"n": len(g), "days": g.day.nunique(), "wait_minus_now_pct": round(float(g.gain.mean()), 3),
                               "median": round(float(g.gain.median()), 3), "better_pct": round(100 * float((g.gain > 0).mean()), 1),
                               "t_day": round(clustered_t(g.gain, g.day), 2),
                               "halves": [round(float(g[g.day < HALF].gain.mean()), 3), round(float(g[g.day >= HALF].gain.mean()), 3)],
                               "hold_to_close_pct": round(float(g.to_close.mean()), 3),
                               "hold_to_close_t": round(clustered_t(g.to_close, g.day), 2),
                               "worst_pct": round(float(g.gain.min()), 2)} for k, g in tr.groupby("kind")}
    print(json.dumps(out, indent=1))
    if a.out:
        json.dump({**out, "rows": rows}, open(a.out, "w"))


if __name__ == "__main__":
    main()
