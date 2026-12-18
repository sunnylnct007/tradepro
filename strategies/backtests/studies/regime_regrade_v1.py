"""Re-grade of the 27 Sep regime table on EXCESS over a matched control.

Gates: strategies/QUALITY_SHOCK_RECOVERY_V1_AMENDMENT_1.md, section D
(committed before this ran). Same trades and same gates as
REGIME_CONDITIONING_GATES_V1; each trade's return has the same symbol's mean
return over the same number of sessions, from its other sessions above the
200-day, taken off it.

    python backtests/studies/regime_regrade_v1.py
"""
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, ".")
import backtests.studies.regime_conditioning_v1 as rc  # noqa: E402
from tradepro_strategies.universe import universe_symbols  # noqa: E402


def with_excess(trades, data):
    """Adds `excess` (percentage points) to every trade."""
    by = defaultdict(list)
    for t in trades:
        by[t["sym"]].append(t)
    for sym, ts in by.items():
        c = np.asarray(data[sym][0], float)
        n = len(c)
        sma = np.full(n, np.nan)
        cs = np.cumsum(np.insert(c, 0, 0.0))
        sma[199:] = (cs[200:] - cs[:-200]) / 200
        base = (c > sma) & (np.arange(n) >= 210)
        base[[t["i"] for t in ts]] = False
        ctrl = {}
        for t in ts:
            k = max(1, int(t["hold"]))
            if k not in ctrl:
                f = 100 * (c[k:] / c[:-k] - 1)
                m = base[:-k] & np.isfinite(f) & (np.abs(f) < 100 * rc.MAX_DAY_MOVE * 3)
                ctrl[k] = float(f[m].mean()) if m.any() else float("nan")
            t["excess"] = t["ret"] - ctrl[k]
    return [t for t in trades if math.isfinite(t.get("excess", float("nan")))]


def clustered_t(ts, key):
    d = defaultdict(list)
    for t in ts:
        d[t["date"]].append(t[key])
    m = np.array([np.mean(v) for v in d.values()])
    return float(m.mean() / (m.std(ddof=1) / math.sqrt(len(m)))) if len(m) > 2 and m.std(ddof=1) > 0 else float("nan")


def main() -> int:
    syms = sorted({s.upper() for s in universe_symbols(strict=False, harvested_only=False)})
    data = rc._load_many(syms + ["SPY"], "regime regrade")
    regimes = rc.build_regimes(data["SPY"])
    trades = with_excess(rc.swing_trades({k: v for k, v in data.items() if k != "SPY"}), data)
    tagged = [t for t in trades if t["date"] in regimes]
    cells = defaultdict(list)
    for t in tagged:
        cells[regimes[t["date"]]].append(t)
    table = {}
    for (vol, trend), g in sorted(cells.items()):
        table[f"{vol}/{trend}"] = {
            "n": len(g), "raw_pct": round(float(np.mean([t["ret"] for t in g])), 2),
            "excess_pct": round(float(np.mean([t["excess"] for t in g])), 2),
            "t_clustered_excess": round(clustered_t(g, "excess"), 2),
            "win_pct": round(100 * float(np.mean([t["ret"] > 0 for t in g])), 1)}
    out = {"names": len(data) - 1, "trades": len(trades), "in_labelled_sessions": len(tagged),
           "pooled": {"raw_pct": round(float(np.mean([t["ret"] for t in tagged])), 2),
                      "excess_pct": round(float(np.mean([t["excess"] for t in tagged])), 2),
                      "t_clustered_excess": round(clustered_t(tagged, "excess"), 2)},
           "cells": table}
    Path("backtests/regime_regrade_v1_result.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))
    # The 27 Sep gates, unchanged, read on excess.
    ex = [{**t, "ret": t["excess"]} for t in trades]
    tg, qual, se = rc.report("SWING on EXCESS over the matched control", ex, regimes)
    rc.grade("SWING on EXCESS", tg, qual, se, regimes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
