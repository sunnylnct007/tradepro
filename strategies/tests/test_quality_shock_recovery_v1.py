"""QUALITY_SHOCK_RECOVERY_V1: the triggers, entries and exits on made-up prices (no cache needed)."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backtests" / "studies"))
import quality_shock_recovery_v1 as qs  # noqa: E402


def test_shock_needs_the_fall_and_twice_the_volume_and_one_per_20_sessions():
    cal = pd.bdate_range("2020-01-01", periods=80)
    c = np.full(80, 100.0)
    c[40:] = 90.0                                    # -10% on row 40
    c[45:] = 80.0                                    # another -11% five rows later: inside the 20-session gap
    C = pd.DataFrame({"A": c, "B": c}, index=cal)
    V = pd.DataFrame({"A": np.where(np.arange(80) == 40, 300.0, 100.0), "B": 100.0}, index=cal)
    ev, pre = qs.shock_mask(C, V, np.ones((80, 2), bool))
    assert list(np.flatnonzero(ev[:, 0])) == [40] and not ev[:, 1].any()
    assert pre[40, 0] == 100.0


def test_slow_fall_fires_at_the_first_close_20_percent_below_the_high():
    cal = pd.bdate_range("2019-01-01", periods=400)
    c = np.concatenate([np.full(250, 100.0), np.linspace(99, 70, 150)])
    C = pd.DataFrame({"A": c}, index=cal)
    ev, hi = qs.slow_fall_mask(C, np.ones((400, 1), bool), 0.20)
    first = int(np.flatnonzero(c <= 80)[0])
    assert list(np.flatnonzero(ev[:, 0])) == [first, first + 120][: int(ev.sum())] and ev[first, 0]
    assert hi[first, 0] == 100.0


def test_ahead_of_spy_compares_five_year_total_returns():
    n = qs.FIVE_YEARS + 2
    cal = pd.bdate_range("2010-01-01", periods=n)
    A = pd.DataFrame({"FAST": np.linspace(100, 300, n), "SLOW": np.linspace(100, 110, n)}, index=cal)
    spy = pd.Series(np.linspace(100, 200, n), index=cal)
    got = qs.ahead_of_spy(A, spy)
    assert got[-1].tolist() == [True, False] and not got[10].any()


def test_e2_waits_for_a_close_above_the_prior_ten():
    c = np.array([100.0] * 12 + [90, 89, 88, 87, 86, 85, 84, 83, 82, 81, 80, 79, 89, 90])
    e, pa = qs.entry_row("E2", c, c, c, 12, len(c))
    assert e == 24 and pa == 89                      # first close above the ten closes before it


def test_exit_at_the_first_close_through_target_or_stop():
    cf = np.array([100.0, 101, 99, 94, 110, 120])
    assert qs.exit_row(cf, 0, 5, None, None) == 5
    assert qs.exit_row(cf, 0, 5, 110.0, None) == 4
    assert qs.exit_row(cf, 0, 5, 110.0, 95.0) == 3


def test_three_exits_half_is_the_mean_of_the_other_two():
    af = np.concatenate([[100.0], np.linspace(101, 140, 20), np.linspace(139, 110, 230)])
    r = qs.three_exits(af, 0, 100.0, 250)
    assert r["reached"] and r["all"] > 30 - qs.COST - 3 and abs(r["half"] - (r["all"] + r["hold"]) / 2) < 1e-9
    assert round(r["hold"], 6) == round(10 - qs.COST, 6)
    flat = qs.three_exits(np.full(251, 100.0), 0, 100.0, 250)
    assert not flat["reached"] and flat["all"] == flat["hold"] == flat["half"]
