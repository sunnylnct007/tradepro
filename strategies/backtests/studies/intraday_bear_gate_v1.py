"""Intraday rules 2 and 7 in bear tapes (INTRADAY_BEAR_GATE_GATES_V1, 4 Dec 2026).

Replays the forward record's OWN code (intraday_shadow.build) from 2016 on the
backfilled 5-minute store and splits trades by the same gate as
shadow_books.intraday_gate: SPY's prior close below its 200-day SMA.

    AWS_PROFILE=... uv run python backtests/studies/intraday_bear_gate_v1.py
"""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

from tradepro_strategies import intraday_shadow as S
from tradepro_strategies import shadow_books as B

START = "2016-01-04"
MIN_N, MIN_MEAN, MIN_T, MAX_YEAR_SHARE = 150, 0.15, 2.5, 0.5
OUT = Path(__file__).resolve().parents[1] / "intraday_bear_gate_v1_result.json"


def gate_map() -> dict[str, bool]:
    """date -> SPY's PRIOR close below its 200-day (shadow_books.intraday_gate, verbatim)."""
    # B._adjusted reads only 720 days; the study needs SPY back to 2015 (same adjustment, longer window)
    from tradepro_strategies.daily_bars import load_daily
    df = load_daily("SPY", require_ohlc=True, lookback_days=(pd.Timestamp.today() - pd.Timestamp(START)).days + 400,
                    fetched_by="intraday-bear-gate")
    f = df["adj_factor"].fillna(1.0).astype(float) if "adj_factor" in df.columns else 1.0
    spy = pd.DataFrame({"close": df["close"].astype(float) * f})
    spy.index = pd.to_datetime([str(t)[:10] for t in df.index])
    spy = spy[~spy.index.duplicated(keep="last")].sort_index()
    sma = spy["close"].rolling(200).mean()
    idx, below = list(spy.index), {}
    for k in range(1, len(idx)):
        prev = idx[k - 1]
        if not pd.isna(sma.loc[prev]):
            below[str(idx[k].date())] = bool(spy["close"].loc[prev] < sma.loc[prev])
    return below


def stats(rows: list[dict]) -> dict:
    if not rows:
        return {"n": 0}
    rows = sorted(rows, key=lambda r: (r["date"], r["entry_time"]))
    p = np.array([r["pct"] for r in rows], dtype=float)
    sd = p.std(ddof=1) if len(p) > 1 else float("nan")
    half = len(rows) // 2
    by_year: dict[str, float] = defaultdict(float)
    for r in rows:
        by_year[r["date"][:4]] += r["usd"]
    total = sum(by_year.values())
    top_year, top_usd = max(by_year.items(), key=lambda kv: kv[1])
    return {
        "n": len(rows), "mean_pct": round(float(p.mean()), 3), "win_pct": round(float((p > 0).mean() * 100), 1),
        "t": round(float(p.mean() / sd * math.sqrt(len(p))), 2) if sd and sd > 0 else None,
        "total_usd": round(total, 2),
        "halves_mean_pct": [round(float(p[:half].mean()), 3) if half else None,
                            round(float(p[half:].mean()), 3) if len(p) - half else None],
        "halves_dates": [rows[0]["date"], rows[half]["date"] if half < len(rows) else None, rows[-1]["date"]],
        "by_year_usd": {k: round(v, 2) for k, v in sorted(by_year.items())},
        "by_year_n": {k: sum(1 for r in rows if r["date"][:4] == k) for k in sorted(by_year)},
        "top_year": top_year,
        "top_year_share": round(top_usd / total, 3) if total > 0 else None,
    }


def verdict(s: dict) -> dict:
    checks = {
        "n>=150": s.get("n", 0) >= MIN_N,
        "mean>=0.15": (s.get("mean_pct") or -9) >= MIN_MEAN,
        "t>=2.5": (s.get("t") or -9) >= MIN_T,
        "both_halves_positive": all(h is not None and h > 0 for h in s.get("halves_mean_pct", [None])),
        "no_year_over_half": s.get("total_usd", 0) > 0 and (s.get("top_year_share") or 9) <= MAX_YEAR_SHARE,
    }
    v = "PASS" if all(checks.values()) else ("TOO FEW" if not checks["n>=150"] and all(
        v for k, v in checks.items() if k != "n>=150") else "FAIL")
    return {"verdict": v, "checks": checks}


def main() -> int:
    art = S.build(start=START)
    below = gate_map()
    final = [t for t in art["trades"] if t.get("final")]
    out = {"gates": "INTRADAY_BEAR_GATE_GATES_V1.md", "start": START,
           "missing": art["missing"], "stale": art["stale"], "universe_n": art["universe_n"],
           "gated_sessions": sum(1 for d, b in below.items() if b and d >= START),
           "rules": {}}
    for rule in ("rule2", "rule7"):
        rows = [t for t in final if t["rule"] == rule]
        g = [t for t in rows if below.get(t["date"]) is True]
        u = [t for t in rows if below.get(t["date"]) is False]
        sg = stats(g)
        r = {"gated": sg, "verdict": verdict(sg), "ungated": stats(u),
             "untagged": sum(1 for t in rows if t["date"] not in below)}
        if rule == "rule7":
            r["gated_long"] = stats([t for t in g if t["side"] == "long"])
            r["gated_short"] = stats([t for t in g if t["side"] == "short"])
        out["rules"][rule] = r
        print(f"{rule}: gated n={sg.get('n')} mean={sg.get('mean_pct')} t={sg.get('t')} "
              f"halves={sg.get('halves_mean_pct')} top_year={sg.get('top_year')}:{sg.get('top_year_share')} "
              f"-> {r['verdict']['verdict']} | ungated n={r['ungated'].get('n')} mean={r['ungated'].get('mean_pct')}",
              flush=True)
    OUT.write_text(json.dumps(out, indent=1, default=str))
    print("missing:", art["missing"], "stale:", art["stale"][:5])
    return 0


if __name__ == "__main__":
    sys.exit(main())
