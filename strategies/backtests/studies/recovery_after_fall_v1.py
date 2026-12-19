"""RECOVERY_AFTER_FALL_V1: large names after a 20% fall; run-up before the peak.

    python3 backtests/studies/recovery_after_fall_v1.py [--write]

Gates and method: strategies/RECOVERY_AFTER_FALL_V1.md, committed before this
file produced a number. Point-in-time S&P 500 members, rotation_pit_v1 cache.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
import rotation_pit_v1 as pit  # noqa: E402

START, SPLIT = pd.Timestamp("2008-01-01"), pd.Timestamp("2017-01-01")
YEAR, COST, LARGE_N = 252, 0.10, 50
HORIZONS = (126, 252, 504, 756)
NAMED = ["TSLA", "AAPL", "GOOGL"]
OUT = ROOT / "backtests" / "recovery_after_fall_v1_result.json"


def world():
    lists = pit.membership(False)
    bars = pd.read_parquet(pit.CACHE / "bars.parquet")
    piv = lambda col: bars.pivot_table(index="date", columns="sym", values=col, aggfunc="last").sort_index()  # noqa: E731
    C, A, V = piv("Close"), piv("Adj Close"), piv("Volume")
    spy = A.pop("SPY")
    C.pop("SPY"), V.pop("SPY")
    cal = spy.dropna().index
    C, A, V = C.reindex(cal), A.reindex(cal), V.reindex(cal)
    syms = list(A.columns)
    M = pit.member_frame(lists, cal, syms).reindex(columns=syms).fillna(False).astype(bool)
    dv = (C * V).rolling(YEAR, min_periods=200).mean().shift(1).where(M)
    large = dv.rank(axis=1, ascending=False) <= LARGE_N
    return cal, A, M, large, spy.reindex(cal), pit.coverage(lists, set(syms))


def events(cal, A, M, large, spy, depth: float) -> pd.DataFrame:
    n = len(cal)
    hi = A.shift(1).rolling(YEAR, min_periods=200).max()
    sig = ((A <= (1 - depth) * hi) & M).to_numpy()
    spy_a = spy.to_numpy(float)
    first = int(np.searchsorted(cal.values, START.to_datetime64()))
    rows = []
    for k, s in enumerate(A.columns):
        a = A[s].to_numpy(float)
        valid = np.flatnonzero(np.isfinite(a))
        if not len(valid):
            continue
        end = int(valid[-1])
        f = pd.Series(a).ffill().to_numpy()
        busy = -1
        for i in np.flatnonzero(sig[:, k]):
            if i < first or i <= busy:
                continue
            w0 = max(0, i - YEAR)
            p = w0 + int(np.nanargmax(a[w0:i]))
            peak = a[p]
            after = np.flatnonzero(a[i + 1:end + 1] >= peak)
            rec = int(after[0]) + 1 if len(after) else None
            busy = i + (min(rec, YEAR) if rec is not None else YEAR)
            if i + YEAR > n - 1:
                continue                              # no full year of calendar after it
            base = a[p - YEAR] if p - YEAR >= 0 else np.nan
            ret = (f[i + YEAR] / a[i] - 1) * 100 - COST
            rows.append({"sym": s, "entry": cal[i], "i": int(i), "peak_day": cal[p], "fall": (a[i] / peak - 1) * 100,
                         "runup": (peak / base - 1) * 100 if np.isfinite(base) and base > 0 else np.nan,
                         "rec": rec, "ended": bool(end < i + YEAR), "ret": ret,
                         "ex": ret - (spy_a[i + YEAR] / spy_a[i] - 1) * 100, "large": bool(large.iat[i, k])})
    df = pd.DataFrame(rows)
    df["third"] = df.groupby(df.entry.dt.year).runup.transform(
        lambda x: pd.qcut(x, 3, labels=["low", "mid", "high"]) if x.notna().sum() >= 9 else pd.Series(index=x.index, dtype=object))
    return df


def tq(df: pd.DataFrame, col: str = "ex") -> float | None:
    m = df.groupby(df.entry.dt.to_period("Q"))[col].mean().to_numpy()
    m = m[np.isfinite(m)]
    return None if len(m) < 6 or m.std(ddof=1) == 0 else round(float(m.mean() / (m.std(ddof=1) / math.sqrt(len(m)))), 2)


def block(df: pd.DataFrame, n_cal: int) -> dict:
    if df.empty:
        return {"events": 0}
    out = {"events": int(len(df)), "names": int(df.sym.nunique()), "mean_fall_pct": round(float(df.fall.mean()), 1),
           "ret_252_pct": round(float(df.ret.mean()), 2), "median_ret_252_pct": round(float(df.ret.median()), 2),
           "excess_vs_spy_pts": round(float(df.ex.mean()), 2), "t_by_quarter": tq(df),
           "up_pct": round(100 * float((df.ret > 0).mean())), "beat_spy_pct": round(100 * float((df.ex > 0).mean())),
           "down_20_more_pct": round(100 * float((df.ret <= -20).mean()), 1), "worst_pct": round(float(df.ret.min()), 1),
           "prices_ended_pct": round(100 * float(df.ended.mean()), 1)}
    for h in HORIZONS:
        d = df[df.i + h <= n_cal - 1]
        out[f"regained_{h}_pct"] = None if d.empty else round(100 * float((d.rec.notna() & (d.rec <= h)).mean()))
    full = df[df.i + HORIZONS[-1] <= n_cal - 1]
    out["median_sessions_to_regain"] = None if full.empty else (
        float(full.rec.fillna(10 ** 6).median()) if full.rec.fillna(10 ** 6).median() < 10 ** 6 else f"more than {HORIZONS[-1]}")
    return out


def rec_share(df: pd.DataFrame) -> float:
    return 100 * float((df.rec.notna() & (df.rec <= YEAR)).mean()) if len(df) else float("nan")


def main() -> int:
    cal, A, M, large, spy, cov = world()
    n = len(cal)
    ev = events(cal, A, M, large, spy, 0.20)
    L = ev[ev.large]
    h1, h2 = L[L.entry < SPLIT], L[L.entry >= SPLIT]
    T = ev[ev.third.notna()]
    gap = lambda d: rec_share(d[d.third == "high"]) - rec_share(d[d.third == "low"])  # noqa: E731
    g_all, g1, g2 = gap(T), gap(T[T.entry < SPLIT]), gap(T[T.entry >= SPLIT])
    by = L.groupby(L.entry.dt.year).ex.sum()
    tot = float(L.ex.sum())
    share = round(100 * float(by.max()) / tot, 1) if tot > 0 else None
    t_l = tq(L)
    gates = [
        {"id": "R1", "test": "at least 300 events in large names", "result": f"{len(L)} events", "pass": len(L) >= 300},
        {"id": "R2", "test": "large names: mean 252-session excess over SPY above 0, t at least 2.0",
         "result": f"{round(float(L.ex.mean()), 2)} pts, t {t_l}", "pass": bool(L.ex.mean() > 0 and (t_l or 0) >= 2.0)},
        {"id": "R3", "test": "R2's mean above 0 in both halves", "result": f"{round(float(h1.ex.mean()), 2)} / {round(float(h2.ex.mean()), 2)} pts",
         "pass": bool(h1.ex.mean() > 0 and h2.ex.mean() > 0)},
        {"id": "R4", "test": "top run-up third regains its high within 252 sessions less often than the bottom third by 10 points or more, sign holds in both halves",
         "result": f"{round(g_all, 1)} pts ({round(g1, 1)} / {round(g2, 1)})", "pass": bool(g_all <= -10 and g1 < 0 and g2 < 0)},
        {"id": "R5", "test": "no calendar year above 40% of R2's summed excess",
         "result": "summed excess is not positive" if share is None else f"largest year {int(by.idxmax())}: {share}%", "pass": bool(share is not None and share <= 40)},
    ]
    deeper = {}
    for d in (0.30, 0.40):
        e = events(cal, A, M, large, spy, d)
        deeper[f"fall_{int(d * 100)}pct"] = {"large": block(e[e.large], n), "rest": block(e[~e.large], n)}
    named = {s: [{"entry": str(r.entry.date()), "fall_pct": round(r.fall, 1), "runup_pct": None if not np.isfinite(r.runup) else round(r.runup),
                  "sessions_to_regain": None if pd.isna(r.rec) else int(r.rec), "ret_252_pct": round(r.ret, 1), "excess_vs_spy_pts": round(r.ex, 1)}
                 for r in ev[ev.sym == s].itertuples()] for s in NAMED}
    out = {"study": "RECOVERY_AFTER_FALL_V1", "gates_file": "strategies/RECOVERY_AFTER_FALL_V1.md",
           "verdict": "PASS" if all(g["pass"] for g in gates) else "FAIL", "passed": sum(g["pass"] for g in gates), "of": len(gates), "gates": gates,
           "period": {"from": str(ev.entry.min().date()), "to": str(ev.entry.max().date())},
           "graded": {"large": block(L, n), "large_first_half": block(h1, n), "large_second_half": block(h2, n),
                      "runup_thirds_all_members": {k: {**block(T[T.third == k], n), "median_runup_pct": round(float(T[T.third == k].runup.median()))} for k in ("low", "mid", "high")}},
           "reported": {"all_members": block(ev, n), "rest": block(ev[~ev.large], n),
                        "large_by_runup": {k: block(L[L.third == k], n) for k in ("low", "mid", "high")},
                        "runup_thirds_excess_t": {k: tq(T[T.third == k]) for k in ("low", "mid", "high")},
                        **deeper, "named": named,
                        "large_excess_by_year": {int(y): round(float(v), 1) for y, v in L.groupby(L.entry.dt.year).ex.mean().items()}},
           "member_days_without_a_price_pct": {str(y): v for y, v in cov.items() if y in (2008, 2012, 2016, 2020, 2024)}}
    print(json.dumps(out, indent=1))
    if "--write" in sys.argv:
        OUT.write_text(json.dumps(out, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
