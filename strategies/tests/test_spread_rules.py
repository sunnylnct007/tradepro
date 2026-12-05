"""SPREAD_RULES_V1 expiry mechanics (no network)."""
from __future__ import annotations

from datetime import date

import pandas as pd

from tradepro_strategies import spread_rules as R


def _days(a="2025-01-01", b="2025-06-30"):
    return pd.bdate_range(a, b)


def test_weekly_expiry_is_a_week_end_21_to_30_days_out_nearest_25():
    d = _days()
    f = R.expiry_weekly(d)
    for i in range(0, 60, 7):
        j = f(i)
        assert j is not None
        gap = (d[j] - d[i]).days
        assert 21 <= gap <= 30 and d[j].weekday() == 4
        assert abs(gap - 25) <= 3


def test_monthly_expiry_is_the_first_third_friday_25_to_60_days_out():
    d = _days()
    f = R.expiry_monthly(d)
    pos = {x.date(): k for k, x in enumerate(d)}
    assert d[f(pos[date(2025, 1, 2)])].date() == date(2025, 2, 21)   # 17 Jan is only 15 days out
    assert d[f(pos[date(2025, 1, 24)])].date() == date(2025, 2, 21)  # 28 days: inside 25–60
    assert d[f(pos[date(2025, 1, 31)])].date() == date(2025, 3, 21)  # 21 Feb is 21 days: too near


def test_compare_grades_a_clear_winner():
    idx = pd.bdate_range("2010-01-01", periods=600)
    a = pd.DataFrame({"date": idx, "x": 0.05, "days": 25.0})
    b = pd.DataFrame({"date": idx, "x": 0.0, "days": 40.0})
    a.loc[::7, "x"] = 0.02                       # vary so the block sd is non-zero
    g = R.compare(a, "x", b, "x")
    assert g["grade"] == "RULEBOOK BETTER"
    assert R.compare(b, "x", a, "x")["grade"] == "ENGINE BETTER"
