"""33 short-term technical setups on point-in-time S&P 500 members.

Gates: strategies/TECHNICAL_SCAN_GATES_V1.md (committed before this ran).

    python backtests/studies/technical_scan_v1.py [--dry | --placebo-only]

Reads the `rotation_pit_v1` research cache. Writes nothing to the golden store.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rotation_pit_v1 as pit  # noqa: E402

COST, HOLDS = 0.0010, (2, 5, 10)
S0, SMID, HOLD0, HMID = (pd.Timestamp(x) for x in ("2008-01-01", "2013-01-01", "2018-01-01", "2022-01-01"))
MIN_N, MIN_EX, MIN_T, TOP = 300, 0.0030, 3.0, 5


def load():
    lists = pit.membership(False)
    current, first_day = set(lists.iloc[-1]), {}
    for d, m in lists.items():
        for t in m:
            first_day.setdefault(t, d)
    b = pd.read_parquet(pit.CACHE / "bars.parquet")
    b = b.drop_duplicates(["date", "sym"], keep="last")
    w = {c: b.pivot(index="date", columns="sym", values=c) for c in ("Open", "Close", "Adj Close", "Volume")}
    cal = w["Close"]["SPY"].dropna().index
    w = {k: v.reindex(cal) for k, v in w.items()}
    spy = {"o": w["Open"]["SPY"] * w["Adj Close"]["SPY"] / w["Close"]["SPY"], "c": w["Adj Close"]["SPY"]}
    keep, reused = [], 0
    for s in w["Close"].columns:
        if s == "SPY" or s not in first_day:
            continue
        f = w["Close"][s].first_valid_index()
        if f is None or w["Close"][s].notna().sum() < 130:
            continue
        joined = max(first_day[s], pd.Timestamp(pit.PRICE_FROM))
        if s not in current and f > joined + pd.Timedelta(days=pit.REUSE_GRACE_DAYS):
            reused += 1
            continue
        keep.append(s)
    raw = w["Close"][keep]
    adj = w["Adj Close"][keep]
    opn = w["Open"][keep] * adj / raw
    mem = pit.member_frame(lists, cal, keep).reindex(index=cal, columns=keep).fillna(False).astype(bool)
    return {"o": opn, "c": adj, "raw": raw, "v": w["Volume"][keep], "mem": mem, "spy": spy, "reused": reused}


def rsi(c, n):
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + up / dn.where(dn > 0, 1e-12))


def setups(D):
    c, o, v = D["c"], D["o"], D["v"]
    ret, pc = c.pct_change(fill_method=None), c.shift(1)
    s20, s50, s200, sd = c.rolling(20).mean(), c.rolling(50).mean(), c.rolling(200).mean(), c.rolling(20).std()
    r2, r14, up200, dn200 = rsi(c, 2), rsi(c, 14), c > s200, c < s200
    hi20, lo20 = c >= c.rolling(20).max(), c <= c.rolling(20).min()
    hi252, lo252 = c >= c.rolling(252).max(), c <= c.rolling(252).min()
    volx = v >= 2 * v.shift(1).rolling(20).mean()
    macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    ms = macd.ewm(span=9, adjust=False).mean()
    gap = o / pc - 1
    bw = 4 * sd / s20
    sq = (bw <= bw.rolling(126).min()).astype(float).rolling(5).max() > 0
    rel5 = c.pct_change(5, fill_method=None).sub(D["spy"]["c"].pct_change(5, fill_method=None), axis=0)
    down3 = (ret < 0) & (ret.shift(1) < 0) & (ret.shift(2) < 0) & (c / c.shift(3) - 1 <= -0.05)
    return {
        "RSI2 under 5, above 200d": (r2 < 5) & up200, "RSI2 under 5, below 200d": (r2 < 5) & dn200,
        "RSI2 over 95, above 200d": (r2 > 95) & up200, "RSI2 over 95, below 200d": (r2 > 95) & dn200,
        "RSI14 under 30": r14 < 30, "RSI14 over 70": r14 > 70,
        "below lower Bollinger": c < s20 - 2 * sd, "above upper Bollinger": c > s20 + 2 * sd,
        "20-day high": hi20, "20-day low": lo20, "52-week high": hi252, "52-week low": lo252,
        "52-week high on 2x volume": hi252 & volx,
        "golden cross": s50 > s200, "death cross": (s50 < s200),
        "MACD cross up": macd > ms, "MACD cross down": macd < ms,
        "gap up 3% held": (gap >= .03) & (c > o), "gap up 3% faded": (gap >= .03) & (c < o),
        "gap down 3% recovered": (gap <= -.03) & (c > o), "gap down 3% continued": (gap <= -.03) & (c < o),
        "3 down days, above 200d": down3 & up200,
        "+5% day on 2x volume": (ret >= .05) & volx, "-5% day on 2x volume": (ret <= -.05) & volx,
        "squeeze then 20-day high": sq & hi20, "squeeze then 20-day low": sq & lo20,
        "pullback to 20d in uptrend": (s20 > s50) & (s50 > s200) & (c <= s20),
        "cross above 50d": c > s50, "cross below 50d": c < s50,
        "cross above 200d": up200, "cross below 200d": dn200,
        "8 pts behind SPY in 5 days": rel5 <= -.08, "8 pts ahead of SPY in 5 days": rel5 >= .08}


def valid(D):
    c = D["c"]
    r = c.pct_change(fill_method=None)
    bad = (r.abs() > .40) & ((c.shift(-1) / c.shift(1) - 1).abs() < .10)
    near = bad.astype(float).rolling(21, center=True, min_periods=1).max() > 0
    ok = D["mem"] & (D["raw"] > 5) & (c.notna().cumsum() > 252) & c.notna() & ~near
    return ok, int(bad.sum().sum())


def trade_returns(D, h):
    """Return of entering at the next open and leaving at the h-th close, by signal day."""
    exit_c = D["c"].ffill(limit=h).shift(-h)
    return exit_c / D["o"].shift(-1) - 1


def jack_t(v, m):
    g = pd.DataFrame({"v": v, "m": m}).groupby("m")["v"].agg(["sum", "count"])
    k = len(g)
    if k < 6:
        return 0.0
    loo = (g["sum"].sum() - g["sum"]) / (g["count"].sum() - g["count"])
    se = math.sqrt((k - 1) / k * ((loo - loo.mean()) ** 2).sum())
    return float(np.mean(v) / se) if se > 0 else 0.0


def collect(D, ok, sig, spy200, move=None):
    """All trades of one setup: a frame with the three holds side by side."""
    prev = sig.shift(1, fill_value=False)
    fresh = (sig & ~prev & ok & ok.shift(1, fill_value=False)).to_numpy()
    di, ci = np.nonzero(fresh)
    if move is not None:            # placebo: another valid member on the same day
        okn = ok.to_numpy()
        ci = np.array([move.choice(np.flatnonzero(okn[d])) for d in di], dtype=int) if len(di) else ci
    return di, ci, spy200[di]


def measure(R, di, ci, months, dates, lo, hi):
    ent = dates[di]
    k = (ent >= lo) & (ent < hi)
    out = {}
    for h in HOLDS:
        raw, ex, spx = R[h]["raw"][di[k], ci[k]], R[h]["ex"][di[k], ci[k]], R[h]["spy"][di[k]]
        g = np.isfinite(raw) & np.isfinite(ex)
        out[h] = (raw[g], ex[g], spx[g], months[di[k]][g], ent[k][g])
    return out


def grade(raw, ex, spx, mon, ent, sign):
    e = sign * ex - COST
    r = sign * raw - COST
    yr = pd.Series(e).groupby(pd.DatetimeIndex(ent).year).sum()
    tot = e.sum()
    a, b = e[ent < HMID], e[ent >= HMID]
    t = jack_t(e, mon)
    share = float(yr.max() / tot) if tot > 0 else None
    usable = float((raw - COST - spx).mean()) if sign > 0 else float(r.mean())
    G = {"T1": bool(e.mean() >= .003), "T2": bool(t >= 2.33),
         "T3": bool(len(a) and len(b) and a.mean() > 0 and b.mean() > 0),
         "T4": bool(usable > 0), "T5": bool(share is not None and share <= .40)}
    return {"n": len(e), "excess_pct": round(100 * e.mean(), 2), "t": round(t, 2),
            "half1_2018_2021_pct": round(100 * a.mean(), 2) if len(a) else None,
            "half2_2022_on_pct": round(100 * b.mean(), 2) if len(b) else None,
            "raw_return_pct": round(100 * r.mean(), 2), "win_pct": round(100 * (r > 0).mean(), 1),
            "worst_pct": round(100 * r.min(), 1), "usable_margin_pct": round(100 * usable, 2),
            "largest_year_share_pct": round(100 * share) if share is not None else None,
            "by_year_excess_pct": {int(y): round(100 * float(x), 2) for y, x in
                                   pd.Series(e).groupby(pd.DatetimeIndex(ent).year).mean().items()},
            "gates": G, "pass": all(G.values())}


def scan(D, ok, S, R, spy200, dates, months, rng=None):
    cells, store = [], {}
    end = dates[-1] + np.timedelta64(1, "D")
    for name, sig in S.items():
        di, ci, st = collect(D, ok, sig, spy200, rng)
        for reg, mask in (("all", np.ones(len(di), bool)), ("SPY above 200d", st == 1), ("SPY below 200d", st == 0)):
            a = measure(R, di[mask], ci[mask], months, dates, np.datetime64(S0), np.datetime64(HOLD0))
            b = measure(R, di[mask], ci[mask], months, dates, np.datetime64(HOLD0), end)
            for h in HOLDS:
                raw, ex, spx, mon, ent = a[h]
                if len(ex) < 30:
                    continue
                sign = 1 if ex.mean() >= 0 else -1
                t = jack_t(ex, mon)
                e1, e2 = ex[ent < np.datetime64(SMID)], ex[ent >= np.datetime64(SMID)]
                same = len(e1) > 0 and len(e2) > 0 and np.sign(e1.mean()) == np.sign(e2.mean())
                hx = b[h][1]
                cells.append({"setup": name, "market": reg, "hold": h, "side": "buy" if sign > 0 else "short",
                              "n": len(ex), "excess_pct": round(100 * ex.mean(), 3), "t": round(t, 2),
                              "h1_pct": round(100 * e1.mean(), 3) if len(e1) else None,
                              "h2_pct": round(100 * e2.mean(), 3) if len(e2) else None,
                              "later_n": len(hx), "later_excess_pct": round(100 * hx.mean(), 3) if len(hx) else None,
                              "later_t": round(jack_t(hx, b[h][3]), 2) if len(hx) else None,
                              "candidate": bool(len(ex) >= MIN_N and abs(ex.mean()) - COST > MIN_EX
                                                and abs(t) >= MIN_T and same)})
                store[(name, reg, h)] = (b[h], sign)
    return cells, store


def choose(cells):
    best = {}
    for x in cells:
        if x["candidate"] and (x["setup"] not in best or abs(x["t"]) > abs(best[x["setup"]]["t"])):
            best[x["setup"]] = x
    return sorted(best.values(), key=lambda x: -abs(x["t"]))[:TOP]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="data and signal counts only, no returns")
    ap.add_argument("--placebo-only", action="store_true")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "technical_scan_v1_result.json"))
    a = ap.parse_args(argv)
    D = load()
    ok, bad = valid(D)
    dates = D["c"].index.to_numpy()
    months = pd.DatetimeIndex(dates).strftime("%Y-%m").to_numpy()
    sc = D["spy"]["c"]
    sm = sc.rolling(200).mean()
    spy200 = np.where(sm.isna(), -1, (sc >= sm).astype(int))
    S = setups(D)
    info = {"names": D["c"].shape[1], "from": str(dates[0])[:10], "to": str(dates[-1])[:10], "bad_prints": bad,
            "reused_tickers_dropped": D["reused"],
            "valid_names_by_year": {int(y): int(n) for y, n in
                                    ok.sum(axis=1).groupby(ok.index.year).mean().round().items()}}
    if a.dry:
        info["signals"] = {k: int(collect(D, ok, s, spy200)[0].size) for k, s in S.items()}
        print(json.dumps(info, indent=1))
        return 0
    R = {}
    for h in HOLDS:
        raw = trade_returns(D, h)
        base = raw.where(ok).mean(axis=1)
        sp = (D["spy"]["c"].shift(-h) / D["spy"]["o"].shift(-1) - 1).to_numpy()
        raw.loc[~np.isfinite(sp)] = np.nan
        R[h] = {"raw": raw.to_numpy(), "ex": raw.sub(base, axis=0).to_numpy(), "spy": sp}
    plc, _ = scan(D, ok, S, R, spy200, dates, months, np.random.default_rng(7))
    placebo = {"cells": len(plc), "abs_t_2_or_more": sum(abs(x["t"]) >= 2 for x in plc),
               "abs_t_3_or_more": sum(abs(x["t"]) >= 3 for x in plc), "candidates": sum(x["candidate"] for x in plc)}
    if a.placebo_only:
        print(json.dumps({**info, "placebo": placebo}, indent=1))
        return 0
    cells, store = scan(D, ok, S, R, spy200, dates, months)
    picks = choose(cells)
    graded = []
    for x in picks:
        tr, sign = store[(x["setup"], x["market"], x["hold"])]
        graded.append({"search": x, "graded_2018_on": grade(*tr, sign)})
    top20 = sorted((c for c in cells if c["n"] >= MIN_N), key=lambda c: -abs(c["t"]))[:20]
    kept = sum(1 for c in top20 if c["later_excess_pct"] is not None
               and np.sign(c["later_excess_pct"]) == np.sign(c["excess_pct"]))
    out = {"gates_file": "TECHNICAL_SCAN_GATES_V1.md", "data": info, "placebo": placebo, "cells_tested": len(cells),
           "cells_abs_t_2": sum(abs(c["t"]) >= 2 for c in cells), "candidate_cells": sum(c["candidate"] for c in cells),
           "top20_kept_sign_later": kept, "graded": graded, "top20_search": top20, "cells": cells}
    Path(a.out).write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({k: v for k, v in out.items() if k != "cells"}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
