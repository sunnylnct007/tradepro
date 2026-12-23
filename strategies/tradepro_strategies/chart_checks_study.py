"""CHART_CHECKS_SPREAD_LOSS_V1: do the chart checks reduce spread losses? A study, NO orders.

Pass marks: strategies/CHART_CHECKS_SPREAD_LOSS_GATES_V1.md, registered before the run.
Whatever it finds, the TRADE_LIST_V2 checks do not change before 29 Jan 2027.

    python -m tradepro_strategies.chart_checks_study          # prints the result as JSON
"""
from __future__ import annotations

import json
from typing import Any

import numpy as np

from .trade_list import hv_series, swing_points

VERSION = "CHART_CHECKS_SPREAD_LOSS_V1"
SESSIONS, STEP, WIDTH, NEED_BEFORE = 17, 5, 0.05, 252
DRAWS, SEED, MIN_ROWS = 2000, 7, 300
SUSPECT_MOVE = 0.4      # a one-day log move this large is a likely adjustment seam; an added check only
CHECKS = {"C1": ("P", "latest swing low above the one before"), "C2": ("P", "close above the 50-day average"),
          "C3": ("P", "close at least 5% below the 12-month high close"), "C4": ("P", "C1, C2 and C3 together"),
          "C5": ("C", "all call chart checks together"), "C6": ("P", "30-day volatility over 1.5 times its one-year median")}
ASSISTANT = {"C1": 0.5, "C2": 0.3, "C3": 0.4, "C4": 1.2, "C5": 1.6, "C6": -3.8}
DISTANCES = (0.5, 0.75, 1.0, 1.25, 1.5)


def rows_for(dates: list[str], closes) -> list[dict]:
    """One row per test date: the pass/fail of each check from closes up to that date only, and
    the put and call loss of the spread held 17 sessions."""
    c = np.asarray(closes, float)
    hv = hv_series(c)
    jump = np.concatenate([[False], np.abs(np.diff(np.log(c))) > SUSPECT_MOVE])
    out = []
    for i in range(NEED_BEFORE, len(c) - SESSIONS, STEP):
        w = c[:i + 1]
        px = float(w[-1])
        vol = float(np.std(np.diff(np.log(w[-61:])), ddof=1))
        if not vol > 0:
            continue
        move = vol * np.sqrt(SESSIONS)
        ratio = float(c[i + SESSIONS]) / px
        s20, s50, s200 = float(w[-20:].mean()), float(w[-50:].mean()), float(w[-200:].mean())
        lows, highs = swing_points(w, high=False), swing_points(w, high=True)
        year = hv[i - NEED_BEFORE + 1:i + 1]
        year = year[np.isfinite(year)]
        c1 = len(lows) >= 2 and lows[-1][1] > lows[-2][1]
        c2 = px > s50
        c3 = px <= float(w[-NEED_BEFORE:].max()) * 0.95
        c5 = (len(highs) >= 2 and highs[-1][1] < highs[-2][1] and px < s200 and px > s20
              and s50 * 0.96 <= px <= s50 * 1.03)
        row = {"month": str(dates[i])[:7], "date": str(dates[i])[:10], "C1": c1, "C2": c2, "C3": c3, "C4": c1 and c2 and c3, "C5": c5,
               "suspect": bool(jump[i - NEED_BEFORE + 1:i + SESSIONS + 1].any()),
               "C6": bool(len(year) and np.isfinite(hv[i]) and hv[i] > 1.5 * float(np.median(year))),
               "P": float(np.clip(((1 - move) - ratio) / WIDTH, 0, 1)), "C": float(np.clip((ratio - (1 + move)) / WIDTH, 0, 1))}
        for d in DISTANCES:
            row[f"P@{d}"] = float(np.clip(((1 - d * move) - ratio) / WIDTH, 0, 1))
        out.append(row)
    return out


def difference(rows: list[dict], check: str, side: str, *, draws: int = DRAWS, seed: int = SEED) -> dict:
    """Average loss, passes minus fails, in points of width, with a 95% range from resampling
    calendar months."""
    p = np.array([r[check] for r in rows], bool)
    loss = np.array([r[side] for r in rows], float)
    out: dict[str, Any] = {"pass_rows": int(p.sum()), "fail_rows": int((~p).sum())}
    if out["pass_rows"] < MIN_ROWS or out["fail_rows"] < MIN_ROWS:
        return {**out, "note": "not enough data"}
    months = sorted({r["month"] for r in rows})
    pos = {m: k for k, m in enumerate(months)}
    mi = np.array([pos[r["month"]] for r in rows])
    n = len(months)
    agg = np.zeros((n, 4))                       # per month: pass loss sum, pass n, fail loss sum, fail n
    np.add.at(agg[:, 0], mi[p], loss[p]); np.add.at(agg[:, 1], mi[p], 1)
    np.add.at(agg[:, 2], mi[~p], loss[~p]); np.add.at(agg[:, 3], mi[~p], 1)
    rng = np.random.default_rng(seed)
    pick = rng.integers(0, n, size=(draws, n))
    t = agg[pick].sum(axis=1)
    ok = (t[:, 1] > 0) & (t[:, 3] > 0)
    d = (t[ok, 0] / t[ok, 1] - t[ok, 2] / t[ok, 3]) * 100
    return {**out, "avg_loss_pass_pct": round(float(loss[p].mean()) * 100, 2), "avg_loss_fail_pct": round(float(loss[~p].mean()) * 100, 2),
            "difference_pts": round(float(loss[p].mean() - loss[~p].mean()) * 100, 2),
            "range95_pts": [round(float(np.percentile(d, 2.5)), 2), round(float(np.percentile(d, 97.5)), 2)], "months": n}


def judge(rows: list[dict]) -> dict:
    """The registered pass marks, per check, over these rows."""
    rows = sorted(rows, key=lambda r: r["date"])
    mid = rows[len(rows) // 2]["date"]
    halves = [[r for r in rows if r["date"] < mid], [r for r in rows if r["date"] >= mid]]
    out = {}
    for check, (side, what) in CHECKS.items():
        full = difference(rows, check, side)
        hs = [difference(h, check, side, draws=200) for h in halves]
        if "note" in full:
            out[check] = {"check": what, "side": side, **full, "verdict": "not enough data"}
            continue
        g1 = full["range95_pts"][1] < 0
        g2 = all("difference_pts" in h and h["difference_pts"] < 0 for h in hs)
        out[check] = {"check": what, "side": side, **full, "halves_difference_pts": [h.get("difference_pts") for h in hs],
                      "split_at": mid, "G1": g1, "G2": g2, "verdict": "REDUCES LOSSES" if g1 and g2 else "does not reduce losses"}
    return out


def run(load=None, symbols: list[str] | None = None) -> dict:
    if symbols is None:
        from .spread_candidates import universe
        symbols = universe()[0]
    if load is None:
        from .daily_bars import load_bars
        load = lambda s: load_bars(s, "1d", fetched_by="chart_checks_study")  # noqa: E731
    rows, used, short = [], 0, []
    for s in symbols:
        try:
            b = load(s)
        except Exception:  # noqa: BLE001
            b = None
        if b is None or len(b) < NEED_BEFORE + SESSIONS + STEP:
            short.append(s)
            continue
        used += 1
        rows += rows_for([str(i)[:10] for i in b.index], b["close"].to_numpy(float))
    window = [r for r in rows if "2022-01" <= r["month"] <= "2026-11"]
    full, like = judge(rows), judge(window)
    clean = [r for r in rows if not r["suspect"]]
    for k, v in like.items():
        r = v.get("range95_pts")
        v["assistant_difference_pts"] = ASSISTANT[k]
        v["agrees_with_assistant"] = None if not r else bool(r[0] <= ASSISTANT[k] <= r[1])
    by = lambda rs: {str(d): round(float(np.mean([r[f"P@{d}"] for r in rs])) * 100, 1) for d in DISTANCES}  # noqa: E731
    return {"version": VERSION, "names_used": used, "names_without_enough_bars": len(short), "rows": len(rows),
            "first_test_date": min(r["date"] for r in rows), "last_test_date": max(r["date"] for r in rows),
            "full_period": full,
            "added_check_not_registered": {"what": "full period without rows whose year before or 17 sessions after hold a one-day move over 40%",
                                           "rows_dropped": len(rows) - len(clean), "checks": judge(clean)},
            "window_2022_2026": {"rows": len(window), "checks": like},
            "put_loss_pct_by_distance_in_normal_moves": {"full_period": by(rows), "window_2022_2026": by(window)},
            "avg_loss_pct": {"put": round(float(np.mean([r["P"] for r in rows])) * 100, 2), "call": round(float(np.mean([r["C"] for r in rows])) * 100, 2)}}


if __name__ == "__main__":
    print(json.dumps(run(), indent=1))
