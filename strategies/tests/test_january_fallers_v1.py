"""JANUARY_FALLERS_V1: the rule's parts on made-up prices (no cache needed)."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backtests" / "studies"))
import january_fallers_v1 as jf  # noqa: E402


def _frames():
    cal = pd.bdate_range("2020-01-01", "2021-03-10")
    n = len(cal)
    C = pd.DataFrame({"UP": np.linspace(50, 100, n), "DOWN": np.linspace(100, 70, n), "NEW": np.nan, "OUT": np.linspace(100, 60, n)}, index=cal)
    C.loc[cal[-60:], "NEW"] = np.linspace(100, 50, 60)          # 60 sessions of history only
    M = pd.DataFrame(True, index=cal, columns=C.columns)
    M["OUT"] = False                                             # fell, but not a member
    return cal, C, M


def test_month_ends_drop_the_unfinished_last_month():
    cal, _, _ = _frames()
    ends = jf.month_ends(cal)
    assert cal[ends[-1]] == pd.Timestamp("2021-02-26")           # March 2021 is partial
    assert cal[ends[11]] == pd.Timestamp("2020-12-31")


def test_faller_is_a_priced_member_20_percent_below_its_high_with_enough_history():
    cal, C, M = _frames()
    i = jf.month_ends(cal)[-1]
    priced, f = jf.fallers(C, M, i)
    got = dict(zip(C.columns, f))
    assert got == {"UP": False, "DOWN": True, "NEW": False, "OUT": False}
    assert dict(zip(C.columns, priced))["OUT"] is np.False_ or not dict(zip(C.columns, priced))["OUT"]


def test_a_name_whose_prices_stop_is_valued_at_its_last_close():
    cal = pd.bdate_range("2021-01-01", periods=10)
    A = pd.DataFrame({"LIVE": np.linspace(100, 110, 10), "DEAD": [100, 90, 80] + [np.nan] * 7}, index=cal)
    r = jf.hold(A, 0, 9)
    assert round(r[0], 6) == 10.0 and round(r[1], 6) == -20.0
