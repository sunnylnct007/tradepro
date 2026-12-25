"""PULLBACK_FELL_ALONE_V1: a pullback in an uptrend where the stock fell and SPY did not.

    python backtests/studies/pullback_fell_alone_v1.py

Pass mark and method: strategies/PULLBACK_FELL_ALONE_GATES_V1.md, committed
before this file produced a number. Point-in-time S&P 500 members from the
rotation_pit_v1 research cache. Writes only its own result file.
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
COST, MAX_HOLD, GAP_PTS, BIG = 0.10, 5, 0.05, 0.35
OUT = ROOT / "backtests" / "pullback_fell_alone_v1_result.json"


def world():
    lists = pit.membership(False)
    bars = pd.read_parquet(pit.CACHE / "bars.parquet")
    A = bars.pivot_table(index="date", columns="sym", values="Adj Close", aggfunc="last").sort_index()
    spy = A.pop("SPY")
    cal = spy.dropna().index
    A = A.reindex(cal)
    syms = list(A.columns)
    M = pit.member_frame(lists, cal, syms).reindex(columns=syms).fillna(False).astype(bool)
    return cal, A, M, spy.reindex(cal), pit.coverage(lists, set(syms))


def signals(A, M, spy, cal, alone="alone", three_down=True, vol_before=False):
    r1 = A.pct_change(fill_method=None)
    r5 = A / A.shift(5) - 1
    s50 = A.rolling(50).mean()
    vol = r1.rolling(20).std()
    if vol_before:
        vol = vol.shift(5)
    gap = r5.sub(spy / spy.shift(5) - 1, axis=0)
    sig = M & (A > A.rolling(200).mean()) & (s50 > s50.shift(10)) & (r5 <= -vol * math.sqrt(5)) & (vol > 0)
    if alone == "alone":
        sig &= gap <= -GAP_PTS
    elif alone == "with":
        sig &= gap > -GAP_PTS
    if three_down:
        sig &= (r1 < 0) & (r1.shift(1) < 0) & (r1.shift(2) < 0)
    return sig & np.asarray(cal >= START)[:, None]


def controls(A, M):
    """k -> the equal-weight k-session return (%) of every member priced that day."""
    f = A.ffill()
    # a name that ended keeps its last close
    return {k: ((f.shift(-k) / A - 1) * 100).where(M & A.notna()).mean(axis=1) for k in range(1, MAX_HOLD + 1)}


def simulate(sig, A, cal, ctrl, spy):
    a, n = A.to_numpy(float), len(cal)
    s5 = A.rolling(5).mean().to_numpy(float)
    spy_up = (spy > spy.rolling(200).mean()).to_numpy()
    spy1 = spy.pct_change().to_numpy()
    rows, skipped = [], {"no_bar_next_session": 0, "not_finished_at_last_bar": 0}
    for j, s in enumerate(A.columns):
        col, free = a[:, j], -1
        lastpos = int(np.flatnonzero(np.isfinite(col))[-1]) if np.isfinite(col).any() else -1
        for i in np.flatnonzero(sig[s].to_numpy()):
            i = int(i)
            b = i + 1
            if b <= free:
                continue
            if b >= n or not np.isfinite(col[b]):
                skipped["no_bar_next_session"] += 1
                continue
            x = why = None
            ended = False
            for k in range(1, MAX_HOLD + 1):
                d = b + k
                if d > lastpos:
                    if lastpos >= n - 1:
                        break                         # the data itself stops: not finished
                    x, why, ended = lastpos, "bars ended", True
                    break
                if not np.isfinite(col[d]):
                    continue
                if col[d] > s5[d, j]:
                    x, why = d, "close above 5-day average"
                    break
                if k == MAX_HOLD:
                    x, why = d, "fifth close"
            if x is None:
                skipped["not_finished_at_last_bar"] += 1
                continue
            hold = max(1, x - b) if not ended else max(1, min(MAX_HOLD, x - b))
            path = col[b:x + 1]
            path = path[np.isfinite(path)]
            ret = 100 * (col[x] / col[b] - 1) - COST
            c = ctrl[min(MAX_HOLD, hold)].iat[b]
            rows.append({"sym": s, "signal": cal[i], "buy": cal[b], "sell": cal[x], "hold": int(x - b), "ret": ret,
                         "excess": ret + COST - c - COST, "why": why, "ended": ended, "spy_up": bool(spy_up[i]),
                         "big": bool(len(path) > 1 and np.any(np.abs(path[1:] / path[:-1] - 1) > BIG)),
                         "day_gap": float(col[i] / col[i - 1] - 1 - spy1[i])})
            free = x
    return pd.DataFrame(rows), skipped


def tmonth(df, col):
    m = df.groupby(df.buy.dt.to_period("M"))[col].mean().to_numpy()
    m = m[np.isfinite(m)]
    return None if len(m) < 6 or m.std(ddof=1) == 0 else round(float(m.mean() / (m.std(ddof=1) / math.sqrt(len(m)))), 2)


def r2(x):
    return None if x is None or not np.isfinite(x) else round(float(x), 2)


def block(df):
    if not len(df):
        return {"n": 0}
    return {"n": int(len(df)), "names": int(df.sym.nunique()), "months": int(df.buy.dt.to_period("M").nunique()),
            "mean_return_pct": r2(df.ret.mean()), "t_return": tmonth(df, "ret"), "won_pct": round(100 * float((df.ret > 0).mean()), 1),
            "excess_vs_all_members_pts": r2(df.excess.mean()), "t_excess": tmonth(df, "excess"),
            "first_half": [int((df.buy < SPLIT).sum()), r2(df[df.buy < SPLIT].ret.mean()), r2(df[df.buy < SPLIT].excess.mean())],
            "second_half": [int((df.buy >= SPLIT).sum()), r2(df[df.buy >= SPLIT].ret.mean()), r2(df[df.buy >= SPLIT].excess.mean())],
            "average_hold_sessions": r2(df.hold.mean()), "worst_pct": r2(df.ret.min()),
            "down_more_than_10pct_share": round(100 * float((df.ret < -10).mean()), 1),
            "ended_by": {k: int(v) for k, v in df.why.value_counts().items()}}


def old_way(sig, A, M, cal):
    """The signals graded as quality_shock_context_v1 graded its events: signal close, 10 sessions, own ordinary sessions."""
    f10 = (A.shift(-10) / A - 1) * 100
    base = M & (A > A.rolling(200).mean()) & np.asarray(cal >= START)[:, None] & ~sig
    own = f10.where(base).mean(axis=0)
    rows = []
    for s in A.columns:
        for i in np.flatnonzero(sig[s].to_numpy()):
            v = f10[s].iat[i]
            if np.isfinite(v):
                rows.append({"sym": s, "buy": cal[i], "ret": v - COST, "excess": v - COST - own[s]})
    return pd.DataFrame(rows)


def main() -> int:
    cal, A, M, spy, cov = world()
    ctrl = controls(A, M)
    run = lambda **kw: simulate(signals(A, M, spy, cal, **kw), A, cal, ctrl, spy)  # noqa: E731
    sig = signals(A, M, spy, cal)
    t, skipped = simulate(sig, A, cal, ctrl, spy)
    full = block(t)
    by = t.groupby(t.buy.dt.year).excess.sum() if len(t) else pd.Series(dtype=float)
    tot = float(by.sum()) if len(by) else 0.0
    share = round(100 * float(by.max()) / tot, 1) if tot > 0 else None
    gates = []
    if len(t):
        gates = [
            {"id": "P1", "test": "at least 300 trades", "result": f"{full['n']} trades", "pass": full["n"] >= 300},
            {"id": "P2", "test": "mean return after cost above 0, t at least 2.0",
             "result": f"{full['mean_return_pct']}%, t {full['t_return']}",
             "pass": bool(full["mean_return_pct"] > 0 and (full["t_return"] or 0) >= 2.0)},
            {"id": "P3", "test": "excess over the same-day all-member average above 0, t at least 2.0",
             "result": f"{full['excess_vs_all_members_pts']} pts, t {full['t_excess']}",
             "pass": bool(full["excess_vs_all_members_pts"] > 0 and (full["t_excess"] or 0) >= 2.0)},
            {"id": "P4", "test": "P3's mean above 0 in both halves",
             "result": f"{full['first_half'][2]} / {full['second_half'][2]} pts",
             "pass": bool((full["first_half"][2] or -1) > 0 and (full["second_half"][2] or -1) > 0)},
            {"id": "P5", "test": "no calendar year above 40% of the summed P3 excess",
             "result": "summed excess is not positive" if share is None else f"largest year {int(by.idxmax())}: {share}%",
             "pass": bool(share is not None and share <= 40)}]
    verdict = "TOO FEW" if len(t) < 300 else "PASS" if all(g["pass"] for g in gates) else "FAIL"
    ow = old_way(sig, A, M, cal)
    oww = old_way(signals(A, M, spy, cal, alone="with"), A, M, cal)
    day_specific = t.day_gap <= -0.02 if len(t) else pd.Series(dtype=bool)
    out = {"study": "PULLBACK_FELL_ALONE_V1", "gates_file": "strategies/PULLBACK_FELL_ALONE_GATES_V1.md", "verdict": verdict,
           "gates": gates, "period": {"from": str(t.buy.min())[:10], "to": str(t.buy.max())[:10]} if len(t) else None,
           "names_with_bars": int(A.shape[1]), "skipped": skipped, "graded": full,
           "by_year": {int(y): [int(len(g)), round(100 * float((g.ret > 0).mean()), 1), r2(g.ret.mean()), r2(g.excess.mean())]
                       for y, g in t.groupby(t.buy.dt.year)} if len(t) else {},
           "reported": {
               "spy_above_200d": block(t[t.spy_up]), "spy_at_or_below_200d": block(t[~t.spy_up]),
               "fell_with_the_market": block(run(alone="with")[0]), "condition_4_dropped": block(run(alone="any")[0]),
               "without_three_down_closes": block(run(three_down=False)[0]),
               "volatility_before_the_window": block(run(vol_before=True)[0]),
               "one_day_move_over_35pct_in_hold": int(t.big.sum()), "without_those": block(t[~t.big]),
               "bars_ended_inside_hold": int(t.ended.sum()),
               "member_days_without_a_price_pct_by_year": cov,
               "graded_as_quality_shock_context_v1": {
                   "all_signals_10_sessions_vs_own_ordinary": block(ow.assign(why="10 sessions", hold=10)) if len(ow) else {"n": 0},
                   "added_after_the_result_fell_with_the_market_10_sessions_vs_own_ordinary":
                       block(oww.assign(why="10 sessions", hold=10)) if len(oww) else {"n": 0},
                   "this_rule_fall_2pts_worse_than_spy_on_signal_day": block(t[day_specific]),
                   "this_rule_other": block(t[~day_specific])}},
           "cost_pct_round_trip": COST}
    OUT.write_text(json.dumps(out, indent=1, default=str) + "\n")
    print(json.dumps(out, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
