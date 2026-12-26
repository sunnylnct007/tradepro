"""JANUARY_FALLERS_V1: members 20%+ below their 52-week high at a month-end, held one month.

    python3 backtests/studies/january_fallers_v1.py [--write]

Pass mark and method: strategies/JANUARY_FALLERS_V1.md, committed before this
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

YEAR, MIN_HIST, DEPTH, COST = 252, 200, 0.20, 0.10
FIRST_ENTRY = pd.Timestamp("2007-12-01")
SPLIT_YEAR = 2017                      # hold months before / from this year
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
OUT = ROOT / "backtests" / "january_fallers_v1_result.json"


def month_ends(cal: pd.DatetimeIndex) -> list[int]:
    """Index of the last session of every COMPLETE month in the calendar.

    The calendar's final month is dropped: nothing says its last row is the
    month's last session."""
    per = cal.to_period("M")
    last = pd.Series(np.arange(len(cal)), index=per).groupby(level=0).max()
    return [int(v) for v in last.iloc[:-1]]


def fallers(C: pd.DataFrame, M: pd.DataFrame, i: int) -> tuple[np.ndarray, np.ndarray]:
    """(priced members, fallers among them) on row i, as boolean arrays."""
    c = C.iloc[i].to_numpy(float)
    w = C.iloc[max(0, i - YEAR + 1):i + 1]
    hi = w.max().to_numpy(float)
    enough = (w.notna().sum() >= MIN_HIST).to_numpy()
    priced = M.iloc[i].to_numpy(bool) & np.isfinite(c)
    return priced, priced & enough & (c <= (1 - DEPTH) * hi)


def hold(A: pd.DataFrame, i: int, j: int) -> np.ndarray:
    """Total return in % from row i to row j; a name whose prices stop keeps its last close."""
    a0 = A.iloc[i].to_numpy(float)
    a1 = A.iloc[i:j + 1].ffill().iloc[-1].to_numpy(float)
    return (a1 / a0 - 1) * 100


def tstat(x) -> float | None:
    x = np.asarray([v for v in x if v is not None and np.isfinite(v)], float)
    if len(x) < 3 or x.std(ddof=1) == 0:
        return None
    return round(float(x.mean() / (x.std(ddof=1) / math.sqrt(len(x)))), 2)


def mean(x) -> float | None:
    x = [v for v in x if v is not None and np.isfinite(v)]
    return round(float(np.mean(x)), 2) if x else None


def world():
    lists = pit.membership(False)
    bars = pd.read_parquet(pit.CACHE / "bars.parquet")
    piv = lambda col: bars.pivot_table(index="date", columns="sym", values=col, aggfunc="last").sort_index()  # noqa: E731
    C, A = piv("Close"), piv("Adj Close")
    spy = A.pop("SPY")
    C.pop("SPY")
    cal = spy.dropna().index
    C, A = C.reindex(cal), A.reindex(cal)
    syms = list(A.columns)
    M = pit.member_frame(lists, cal, syms).reindex(columns=syms).fillna(False).astype(bool)
    return lists, cal, C, A, M, spy.reindex(cal)


def periods(lists, cal, C, A, M, spy) -> tuple[pd.DataFrame, dict]:
    ends = month_ends(cal)
    spy_a = spy.to_numpy(float)
    rows, names = [], {}
    for i, j in zip(ends[:-1], ends[1:]):
        if cal[i] < FIRST_ENTRY:
            continue
        priced, f = fallers(C, M, i)
        r = hold(A, i, j)
        ok = np.isfinite(r)
        listed = len(lists.iloc[lists.index.searchsorted(cal[i], side="right") - 1])
        allm = float(r[priced & ok].mean())
        fr = r[f & ok]
        fall = float(fr.mean()) - COST if len(fr) else None
        s = (spy_a[j] / spy_a[i] - 1) * 100
        rows.append({"entry": cal[i], "exit": cal[j], "hold_year": int(cal[j].year), "hold_month": int(cal[j].month),
                     "members": int(listed), "no_price_pct": round(100 * (1 - int(priced.sum()) / listed), 1),
                     "fallers": int(len(fr)), "fallers_pct": None if fall is None else round(fall, 2),
                     "all_members_pct": round(allm, 2), "spy_pct": round(float(s), 2),
                     "vs_members_pts": None if fall is None else round(fall - allm, 2),
                     "vs_spy_pts": None if fall is None else round(fall - float(s), 2)})
        names[cal[j].strftime("%Y-%m")] = sorted(
            ((A.columns[k], round(float(r[k]), 1)) for k in np.flatnonzero(f & ok)), key=lambda t: -t[1])
    return pd.DataFrame(rows), names


def month_block(d: pd.DataFrame) -> dict:
    v = d.vs_members_pts.dropna()
    return {"years": int(len(v)), "mean_fallers": round(float(d.fallers.mean()), 1),
            "fallers_pct": mean(d.fallers_pct), "all_members_pct": mean(d.all_members_pct), "spy_pct": mean(d.spy_pct),
            "vs_members_pts": mean(v), "t": tstat(v), "beat_members_pct": round(100 * float((v > 0).mean())) if len(v) else None,
            "vs_spy_pts": mean(d.vs_spy_pts), "t_vs_spy": tstat(d.vs_spy_pts)}


def main() -> int:
    lists, cal, C, A, M, spy = world()
    P, names = periods(lists, cal, C, A, M, spy)
    J = P[P.hold_month == 1]
    v = J.vs_members_pts.dropna()
    h1 = J[J.hold_year < SPLIT_YEAR].vs_members_pts.dropna()
    h2 = J[J.hold_year >= SPLIT_YEAR].vs_members_pts.dropna()
    m, t = mean(v), tstat(v)
    gates = [
        {"id": "J1", "test": "mean yearly difference over all members is +1.5 points or more", "result": f"{m} pts over {len(v)} Januaries",
         "pass": bool(m is not None and m >= 1.5)},
        {"id": "J2", "test": "t of at least 2.0 on the yearly differences", "result": f"t {t}", "pass": bool((t or 0) >= 2.0)},
        {"id": "J3", "test": "mean difference above zero in both halves (2008 to 2016, 2017 to 2026)",
         "result": f"{mean(h1)} / {mean(h2)} pts", "pass": bool(len(h1) and len(h2) and h1.mean() > 0 and h2.mean() > 0)},
    ]
    by_month = {MONTHS[k - 1]: month_block(P[P.hold_month == k]) for k in range(1, 13)}
    ranked = sorted(by_month, key=lambda k: -(by_month[k]["vs_members_pts"] or -1e9))
    best = J.loc[J.vs_members_pts.idxmax()]
    worst = J.loc[J.vs_members_pts.idxmin()]
    ex_year = int(J.hold_year.max())
    ex = names[f"{ex_year}-01"]
    out = {"study": "JANUARY_FALLERS_V1", "gates_file": "strategies/JANUARY_FALLERS_V1.md",
           "verdict": "PASS" if all(g["pass"] for g in gates) else "FAIL", "passed": sum(g["pass"] for g in gates), "of": len(gates), "gates": gates,
           "january": {**month_block(J), "first_half": month_block(J[J.hold_year < SPLIT_YEAR]), "second_half": month_block(J[J.hold_year >= SPLIT_YEAR]),
                       "best_year": {"year": int(best.hold_year), "vs_members_pts": float(best.vs_members_pts)},
                       "worst_year": {"year": int(worst.hold_year), "vs_members_pts": float(worst.vs_members_pts)},
                       "mean_without_best_year_pts": mean(v.drop(J.vs_members_pts.idxmax())),
                       "t_without_best_year": tstat(v.drop(J.vs_members_pts.idxmax()))},
           "january_by_year": [{k: (str(r[k].date()) if k in ("entry", "exit") else r[k]) for k in
                                ("hold_year", "entry", "exit", "members", "no_price_pct", "fallers", "fallers_pct", "all_members_pct", "spy_pct",
                                 "vs_members_pts", "vs_spy_pts")} for r in J.to_dict("records")],
           "by_hold_month": by_month, "months_ranked_by_difference": ranked, "january_rank_of_12": ranked.index("Jan") + 1,
           "all_other_months_pooled": month_block(P[P.hold_month != 1]),
           "example": {"january": ex_year, "fallers": len(ex), "best_five": ex[:5], "worst_five": ex[-5:]}}
    print(json.dumps(out, indent=1, default=str))
    if "--write" in sys.argv:
        OUT.write_text(json.dumps(out, indent=1, default=str) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
