"""DESK_VERDICT_BACKTEST_V1: the desk-verdict BUY rules on daily bars.

    python3 backtests/studies/desk_verdict_backtest_v1.py [--write]

Gates and method: strategies/DESK_VERDICT_BACKTEST_V1.md, committed before this
file produced a number. The live verdict function is called for every past
day; earnings, 30-minute bars and news are not replayed (no history here).
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tradepro_strategies import desk_verdict as D  # noqa: E402

SET_A = list(D.TREND_LANE)
BUY_ON_18_DEC = ["AAPL", "ACN", "COST", "HD", "WMT"]
SPLIT = "2017-01-01"
COST_PCT = 0.10
H_GRADED, H_SHORT, MAX_HOLD = 20, 5, 60
LOOK = 260
CLEAR = {"checks": [{"check": "earnings", "status": "CLEAR", "why": "not replayed"}]}
FLAT30 = [{"t": str(i), "high": 1.0} for i in range(10)]
OUT = ROOT / "backtests" / "desk_verdict_backtest_v1_result.json"


def load(sym: str):
    from tradepro_strategies.daily_bars import load_daily
    df = load_daily(sym, fetched_by="desk-verdict-backtest")
    if df is None or len(df) < 400 or not {"high", "low", "close"} <= set(df.columns):
        return None
    df = df.dropna(subset=["high", "low", "close"])
    f = df["adj_factor"].fillna(1.0).to_numpy(float) if "adj_factor" in df.columns else np.ones(len(df))
    return {"dates": [str(i)[:10] for i in df.index], "high": df["high"].to_numpy(float), "low": df["low"].to_numpy(float),
            "close": df["close"].to_numpy(float), "tr": df["close"].to_numpy(float) * f}


def verdicts(b: dict) -> list[dict | None]:
    """The live verdict on every day with 260 bars behind it."""
    out: list[dict | None] = [None] * len(b["dates"])
    rows = [{"date": d, "high": h, "low": lo, "close": c} for d, h, lo, c in zip(b["dates"], b["high"], b["low"], b["close"])]
    for t in range(LOOK - 1, len(rows)):
        v = D.verdict("X", rows[t - LOOK + 1:t + 1], as_of=rows[t]["date"], earnings=lambda _c: CLEAR,
                      bars30=lambda: FLAT30, news=lambda: [], news_since=rows[t]["date"])
        out[t] = {"verdict": v["verdict"], "step": v["step"], "stop": v["stop"], "targets": v["targets"],
                  "pullback": v["reason"].startswith("uptrend pullback")}
    return out


def fwd(x: np.ndarray, t: int, h: int) -> float | None:
    return (x[t + h] / x[t] - 1) * 100 if t + h < len(x) else None


def trades(sym: str, b: dict, vs: list, spy: dict) -> tuple[list[dict], dict]:
    n = len(b["dates"])
    own = {h: float(np.mean([(b["tr"][t + h] / b["tr"][t] - 1) * 100 for t in range(LOOK - 1, n - h)])) for h in (H_SHORT, H_GRADED)}
    spy_at = {d: i for i, d in enumerate(spy["dates"])}
    out, busy_until, prev_buy = [], -1, False
    groups: dict[str, list[float]] = {"NO downtrend": [], "WAIT too extended": [], "WAIT no setup": [], "BUY (every BUY day)": []}
    for t in range(LOOK - 1, n):
        v = vs[t]
        r20, k = fwd(b["tr"], t, H_GRADED), spy_at.get(b["dates"][t])
        if r20 is not None:
            g = ("NO downtrend" if v["step"].startswith("1") else "WAIT too extended" if v["step"].startswith("6")
                 else "WAIT no setup" if v["step"] == "7 no setup" else "BUY (every BUY day)" if v["verdict"] == D.BUY else None)
            if g:
                groups[g].append(r20 - own[H_GRADED])
        is_buy = v["verdict"] == D.BUY
        if is_buy and not prev_buy and t > busy_until and r20 is not None and k is not None and k + H_GRADED < len(spy["tr"]):
            row = {"sym": sym, "entry": b["dates"][t], "pullback": v["pullback"]}
            for h in (H_SHORT, H_GRADED):
                r = fwd(b["tr"], t, h) - COST_PCT
                row[f"ret{h}"] = r
                row[f"spy{h}"] = r - fwd(spy["tr"], k, h)
                row[f"own{h}"] = r - own[h]
            # the rule's own exit, on closes
            stop, tgt = v["stop"], (v["targets"] or [None])[-1]
            j = t
            for j in range(t + 1, min(t + MAX_HOLD, n - 1) + 1):
                if (stop is not None and b["close"][j] < stop) or (tgt is not None and b["close"][j] >= tgt):
                    break
            row["rule_ret"] = (b["tr"][j] / b["tr"][t] - 1) * 100 - COST_PCT
            row["rule_hold"] = j - t
            row["rule_exit"] = "stop" if stop is not None and b["close"][j] < stop else "target" if tgt is not None and b["close"][j] >= tgt else "time"
            row["rule_own"] = row["rule_ret"] - own[H_GRADED] * row["rule_hold"] / H_GRADED
            out.append(row)
            busy_until = t + H_GRADED
        prev_buy = is_buy
    return out, groups


def tstat(rows: list[dict], key: str) -> float | None:
    by: dict[str, list[float]] = {}
    for r in rows:
        by.setdefault(r["entry"], []).append(r[key])
    m = np.array([np.mean(v) for v in by.values()])
    return None if len(m) < 3 or m.std(ddof=1) == 0 else float(m.mean() / (m.std(ddof=1) / math.sqrt(len(m))))


def block(rows: list[dict]) -> dict:
    if not rows:
        return {"n": 0}
    r = lambda x: None if x is None else round(float(x), 2)  # noqa: E731
    out = {"n": len(rows), "entry_dates": len({x["entry"] for x in rows})}
    for h in (H_SHORT, H_GRADED):
        out[f"sessions_{h}"] = {"mean_return_pct": r(np.mean([x[f"ret{h}"] for x in rows])),
                                "won_pct": round(100 * float(np.mean([x[f"ret{h}"] > 0 for x in rows]))),
                                "excess_vs_spy_pts": r(np.mean([x[f"spy{h}"] for x in rows])), "t_vs_spy": r(tstat(rows, f"spy{h}")),
                                "excess_vs_own_average_pts": r(np.mean([x[f"own{h}"] for x in rows])), "t_vs_own": r(tstat(rows, f"own{h}"))}
    ex = [x["rule_exit"] for x in rows]
    out["rule_exit"] = {"mean_return_pct": r(np.mean([x["rule_ret"] for x in rows])),
                        "won_pct": round(100 * float(np.mean([x["rule_ret"] > 0 for x in rows]))),
                        "excess_vs_own_average_pts": r(np.mean([x["rule_own"] for x in rows])), "t_vs_own": r(tstat(rows, "rule_own")),
                        "median_hold": float(np.median([x["rule_hold"] for x in rows])),
                        "ended_pct": {k: round(100 * ex.count(k) / len(ex)) for k in ("stop", "target", "time")}}
    return out


def study(names: list[str], spy: dict, cache: dict) -> tuple[list[dict], dict, list[str]]:
    rows, groups, missing = [], {}, []
    for s in names:
        if s not in cache:
            b = load(s)
            cache[s] = None if b is None else trades(s, b, verdicts(b), spy)
        if cache[s] is None:
            missing.append(s)
            continue
        t, g = cache[s]
        rows += t
        for k, v in g.items():
            groups.setdefault(k, []).extend(v)
    return rows, groups, missing


def main() -> int:
    spy = load("SPY")
    cache: dict = {}
    a, ga, miss_a = study(SET_A, spy, cache)
    full = block(a)
    g20 = full["sessions_20"]
    first, second = [x for x in a if x["entry"] < SPLIT], [x for x in a if x["entry"] >= SPLIT]
    h1, h2 = block(first), block(second)
    tot = sum(x["own20"] for x in a)
    by_name = {s: sum(x["own20"] for x in a if x["sym"] == s) for s in SET_A}
    top = max(by_name, key=by_name.get)
    share = round(100 * by_name[top] / tot, 1) if tot > 0 else None
    gates = [
        {"id": "B1", "test": "at least 150 entries", "result": f"{full['n']} entries", "pass": full["n"] >= 150},
        {"id": "B2", "test": "20-session excess vs SPY above 0, t at least 2.0",
         "result": f"{g20['excess_vs_spy_pts']} pts, t {g20['t_vs_spy']}", "pass": bool(g20["excess_vs_spy_pts"] > 0 and (g20["t_vs_spy"] or 0) >= 2.0)},
        {"id": "B3", "test": "20-session excess vs the name's own average above 0, t at least 2.0",
         "result": f"{g20['excess_vs_own_average_pts']} pts, t {g20['t_vs_own']}",
         "pass": bool(g20["excess_vs_own_average_pts"] > 0 and (g20["t_vs_own"] or 0) >= 2.0)},
        {"id": "B4", "test": "B3's mean above 0 in both halves",
         "result": f"{h1['sessions_20']['excess_vs_own_average_pts']} / {h2['sessions_20']['excess_vs_own_average_pts']} pts",
         "pass": bool(h1["sessions_20"]["excess_vs_own_average_pts"] > 0 and h2["sessions_20"]["excess_vs_own_average_pts"] > 0)},
        {"id": "B5", "test": "no name above 40% of the summed excess vs own average",
         "result": "summed excess is not positive" if share is None else f"largest share {share}%", "pass": bool(share is not None and share <= 40)},
    ]
    core = []
    try:
        import requests
        from tradepro_strategies.cli.push_to_api import load_credentials
        base, token = load_credentials()
        art = requests.get(f"{base.rstrip('/')}/api/today-setups/desk_verdicts/latest",
                           headers={"Authorization": f"Bearer {token}"} if token else {}, timeout=30).json().get("artifact") or {}
        core = sorted({r["symbol"] for r in art.get("rows") or []})
    except Exception as exc:  # noqa: BLE001
        print(f"set B not read: {exc}")
    b, _gb, miss_b = study(core, spy, cache) if core else ([], {}, [])
    five = [x for x in a + [y for y in b if y["sym"] not in SET_A] if x["sym"] in BUY_ON_18_DEC]
    out = {
        "study": "DESK_VERDICT_BACKTEST_V1", "gates_file": "strategies/DESK_VERDICT_BACKTEST_V1.md",
        "verdict": "PASS" if all(g["pass"] for g in gates) else "FAIL", "passed": sum(g["pass"] for g in gates), "of": len(gates),
        "gates": gates, "period": {"from": min(x["entry"] for x in a), "to": max(x["entry"] for x in a), "split": SPLIT},
        "set_a": {"names": SET_A, "not_read": miss_a, "all": full, "first_half": h1, "second_half": h2,
                  "pullback_entries": block([x for x in a if x["pullback"]]),
                  "range_low_entries": block([x for x in a if not x["pullback"]]),
                  "other_verdicts_20_sessions_vs_own_average": {k: {"days": len(v), "mean_pts": round(float(np.mean(v)), 2) if v else None}
                                                                for k, v in ga.items()},
                  "entries_by_name": {s: sum(x["sym"] == s for x in a) for s in SET_A}},
        "set_b_reported": {"names": len(core), "not_read": miss_b, "all": block(b)},
        "buy_names_on_18_dec_reported": {s: block([x for x in five if x["sym"] == s]) for s in BUY_ON_18_DEC},
        "not_replayed": ["earnings within 2 sessions", "30-minute swing highs", "news"],
        "cost_pct_round_trip": COST_PCT,
    }
    print(json.dumps(out, indent=1))
    if "--write" in sys.argv:
        OUT.write_text(json.dumps(out, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
