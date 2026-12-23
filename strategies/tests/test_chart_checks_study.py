"""CHART_CHECKS_SPREAD_LOSS_V1: the study's arithmetic (no network)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from tradepro_strategies import chart_checks_study as S


def _series(n=900, seed=1, vol=0.012):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0, vol, n)))
    return [d.date().isoformat() for d in pd.bdate_range(end="2026-12-04", periods=n)], c


def test_a_row_uses_only_closes_up_to_its_date_and_the_loss_is_measured_at_expiry():
    dates, c = _series()
    rows = S.rows_for(dates, c)
    later = c.copy(); later[600:] *= 3.0
    early = [r for r in S.rows_for(dates, later) if r["date"] < dates[600 - S.SESSIONS]]
    same = [r for r in rows if r["date"] < dates[600 - S.SESSIONS]]
    assert early == same and len(same) > 50                              # nothing after a date reaches it
    r = rows[0]
    i = dates.index(r["date"])
    move = np.std(np.diff(np.log(c[i - 60:i + 1])), ddof=1) * np.sqrt(S.SESSIONS)
    assert abs(r["P"] - np.clip(((1 - move) - c[i + S.SESSIONS] / c[i]) / S.WIDTH, 0, 1)) < 1e-12
    assert r["C4"] == (r["C1"] and r["C2"] and r["C3"]) and r["P@1.5"] <= r["P@1.0"] <= r["P@0.5"]
    assert dates.index(rows[1]["date"]) - i == S.STEP and rows[-1]["date"] <= dates[-1 - S.SESSIONS]


def test_the_difference_and_the_pass_marks():
    rng = np.random.default_rng(0)
    rows = []
    for k in range(4000):
        ok = bool(k % 2)
        rows.append({"month": f"20{16 + k // 400:02d}-{1 + (k // 34) % 12:02d}", "date": f"20{16 + k // 400:02d}-{1 + (k // 34) % 12:02d}-{1 + k % 28:02d}",
                     "C1": ok, "C2": ok, "C3": bool(rng.integers(0, 2)), "C4": ok, "C5": ok, "C6": ok,
                     "P": float(rng.uniform(0, 0.1) if ok else rng.uniform(0.1, 0.3)), "C": 0.1})
    out = S.judge(rows)
    assert out["C1"]["verdict"] == "REDUCES LOSSES" and out["C1"]["difference_pts"] < -10 and out["C1"]["range95_pts"][1] < 0
    assert out["C3"]["verdict"] == "does not reduce losses"               # a coin flip does not clear the range
    assert out["C5"]["difference_pts"] == 0.0 and out["C5"]["G1"] is False
    few = S.difference(rows[:400], "C1", "P")
    assert few["note"] == "not enough data"
