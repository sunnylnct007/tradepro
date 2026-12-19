"""DEEP_PULLBACK_V1: a member 8% or more below its 50-day average, 20 sessions.

    python3 backtests/studies/deep_pullback_v1.py [--write]

Gates and method: strategies/DEEP_PULLBACK_V1.md, committed before this file
produced a number. Point-in-time S&P 500 members from the rotation_pit_v1 cache.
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
HOLD, COST = 20, 0.10
DEPTH = -8.0
OUT = ROOT / "backtests" / "deep_pullback_v1_result.json"


def world():
    lists = pit.membership(False)
    bars = pd.read_parquet(pit.CACHE / "bars.parquet")
    C = bars.pivot_table(index="date", columns="sym", values="Close", aggfunc="last").sort_index()
    A = bars.pivot_table(index="date", columns="sym", values="Adj Close", aggfunc="last").sort_index()
    spy_c, spy_a = C.pop("SPY"), A.pop("SPY")
    cal = spy_c.dropna().index
    C, A = C.reindex(cal), A.reindex(cal)
    syms = list(C.columns)
    M = pit.member_frame(lists, cal, syms).reindex(columns=syms).fillna(False).astype(bool)
    cov = pit.coverage(lists, set(syms))
    return cal, C, A, M, spy_c.reindex(cal), spy_a.reindex(cal), cov


def forward(A: pd.DataFrame, h: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """h-session return in %, a name whose bars end inside the hold valued at
    its last close. Second frame: True where that happened."""
    last = A.apply(lambda s: s.last_valid_index())
    filled = A.ffill()
    f = (filled.shift(-h) / A - 1) * 100
    pos = pd.Series(np.arange(len(A)), index=A.index)
    endpos = last.map(pos)
    idx = np.arange(len(A))[:, None]
    ended = pd.DataFrame((idx + h > endpos.to_numpy()[None, :]) & (endpos.to_numpy()[None, :] < len(A) - 1), index=A.index, columns=A.columns)
    f.iloc[len(A) - h:] = np.nan              # no full window left in the data at all
    alive_end = endpos.to_numpy() >= len(A) - 1
    f = f.where(~((idx + h > len(A) - 1) & alive_end[None, :]))
    return f, ended & A.notna()


def entries(sig: pd.DataFrame, hold: int) -> list[tuple[int, str]]:
    out = []
    first = sig & ~sig.shift(1, fill_value=False)
    for s in sig.columns:
        busy = -1
        for i in np.flatnonzero(first[s].to_numpy()):
            if i > busy:
                out.append((int(i), s))
                busy = i + hold
    return out


def tmonth(df: pd.DataFrame, col: str) -> float | None:
    m = df.groupby(df.entry.dt.to_period("M"))[col].mean().to_numpy()
    m = m[np.isfinite(m)]
    return None if len(m) < 6 or m.std(ddof=1) == 0 else float(m.mean() / (m.std(ddof=1) / math.sqrt(len(m))))


def block(df: pd.DataFrame) -> dict:
    if not len(df):
        return {"n": 0}
    r = lambda x: None if x is None or not np.isfinite(x) else round(float(x), 2)  # noqa: E731
    return {"n": int(len(df)), "months": int(df.entry.dt.to_period("M").nunique()), "names": int(df.sym.nunique()),
            "mean_return_pct": r(df.ret.mean()), "median_return_pct": r(df.ret.median()), "won_pct": round(100 * float((df.ret > 0).mean())),
            "excess_vs_all_members_pts": r(df.x_all.mean()), "t_vs_all_members": r(tmonth(df, "x_all")),
            "excess_vs_own_average_pts": r(df.x_own.mean()), "t_vs_own": r(tmonth(df, "x_own")),
            "excess_vs_spy_pts": r(df.x_spy.mean()), "t_vs_spy": r(tmonth(df, "x_spy")),
            "down_more_than_20pct_share": round(100 * float((df.ret < -20).mean()), 1), "worst_pct": r(df.ret.min()),
            "bars_ended_inside_hold": int(df.ended.sum())}


def run(w, lo: float, hi: float, hold: int = HOLD) -> pd.DataFrame:
    cal, C, A, M, spy_c, spy_a, _ = w
    v50 = (C / C.rolling(50).mean() - 1) * 100
    f, ended = forward(A, hold)
    period = pd.Series(cal >= START, index=cal)
    ok = M & f.notna()
    allm = f.where(ok).mean(axis=1)
    own = f.where(ok & period.to_numpy()[:, None]).mean(axis=0)
    spy_f = (spy_a.shift(-hold) / spy_a - 1) * 100
    sig = M & (v50 <= hi) & (v50 > lo) & period.to_numpy()[:, None]
    above200 = C > C.rolling(200).mean()
    spy_up = spy_c > spy_c.rolling(200).mean()
    rows = []
    for i, s in entries(sig, hold):
        r = f[s].iat[i]
        if not np.isfinite(r):
            continue
        r -= COST
        rows.append({"entry": cal[i], "sym": s, "ret": r, "x_all": r - allm.iat[i], "x_own": r - own[s], "x_spy": r - spy_f.iat[i],
                     "ended": bool(ended[s].iat[i]), "above200": bool(above200[s].iat[i]), "spy_up": bool(spy_up.iat[i]),
                     "depth": float(v50[s].iat[i])})
    return pd.DataFrame(rows)


def main() -> int:
    w = world()
    t = run(w, -np.inf, DEPTH)
    full, h1, h2 = block(t), block(t[t.entry < SPLIT]), block(t[t.entry >= SPLIT])
    by = t.groupby(t.entry.dt.year).x_all.sum()
    tot = float(by.sum())
    share = round(100 * float(by.max()) / tot, 1) if tot > 0 else None
    gates = [
        {"id": "D1", "test": "at least 1,000 entries", "result": f"{full['n']} entries", "pass": full["n"] >= 1000},
        {"id": "D2", "test": "excess over the same-day all-member average above 0, t at least 2.0",
         "result": f"{full['excess_vs_all_members_pts']} pts, t {full['t_vs_all_members']}",
         "pass": bool(full["excess_vs_all_members_pts"] > 0 and (full["t_vs_all_members"] or 0) >= 2.0)},
        {"id": "D3", "test": "excess over the name's own average above 0, t at least 2.0",
         "result": f"{full['excess_vs_own_average_pts']} pts, t {full['t_vs_own']}",
         "pass": bool(full["excess_vs_own_average_pts"] > 0 and (full["t_vs_own"] or 0) >= 2.0)},
        {"id": "D4", "test": "D2's mean above 0 in both halves",
         "result": f"{h1['excess_vs_all_members_pts']} / {h2['excess_vs_all_members_pts']} pts",
         "pass": bool(h1["excess_vs_all_members_pts"] > 0 and h2["excess_vs_all_members_pts"] > 0)},
        {"id": "D5", "test": "no calendar year above 40% of the summed D2 excess",
         "result": "summed excess is not positive" if share is None else f"largest year {int(by.idxmax())}: {share}%",
         "pass": bool(share is not None and share <= 40)},
    ]
    out = {"study": "DEEP_PULLBACK_V1", "gates_file": "strategies/DEEP_PULLBACK_V1.md",
           "verdict": "PASS" if all(g["pass"] for g in gates) else "FAIL", "passed": sum(g["pass"] for g in gates), "of": len(gates),
           "gates": gates, "period": {"from": str(t.entry.min())[:10], "to": str(t.entry.max())[:10]},
           "graded": {"all": full, "first_half": h1, "second_half": h2,
                      "by_year_excess_vs_all_members_pts": {int(y): round(float(v), 2) for y, v in t.groupby(t.entry.dt.year).x_all.mean().items()},
                      "entries_by_year": {int(y): int(v) for y, v in t.groupby(t.entry.dt.year).size().items()}},
           "reported": {
               "fall_4_to_8pct": block(run(w, DEPTH, -4.0)), "fall_15pct_or_more": block(t[t.depth <= -15]),
               "above_200d": block(t[t.above200]), "below_200d": block(t[~t.above200]),
               "spy_above_200d": block(t[t.spy_up]), "spy_below_200d": block(t[~t.spy_up]),
               "hold_5": block(run(w, -np.inf, DEPTH, 5)), "hold_10": block(run(w, -np.inf, DEPTH, 10)),
               "member_days_without_a_price_pct_by_year": w[6]},
           "cost_pct_round_trip": COST}
    print(json.dumps(out, indent=1))
    if "--write" in sys.argv:
        OUT.write_text(json.dumps(out, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
