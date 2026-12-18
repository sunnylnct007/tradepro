"""FUNDAMENTAL_RANKS_V1 harness — the pure pieces, on made-up numbers."""
from __future__ import annotations

import pathlib
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backtests" / "studies"))
import fundamental_ranks_v1 as S  # noqa: E402


def test_month_ends_are_the_last_session_of_each_month():
    cal = pd.bdate_range("2012-01-02", "2012-03-30")
    assert [str(d)[:10] for d in S.month_ends(cal, "2012-01-01")] == ["2012-01-31", "2012-02-29", "2012-03-30"]


def test_market_value_uses_the_splits_that_came_after_the_share_count():
    cal = pd.bdate_range("2020-01-01", periods=6)
    f = S.later_splits(cal, pd.Series({pd.Timestamp("2020-01-06"): 2.0}))      # 2-for-1 effective on the 4th session
    assert list(f) == [2, 2, 2, 1, 1, 1]
    # 100 shares filed on day 1 at a quoted 100 → the cache's Close reads 50 before the split and 50 after
    close = pd.Series([50, 50, 50, 50, 50, 50.0], index=cal)
    assert 100 * f.iloc[0] * close.iloc[0] == 10_000          # valued before the split
    assert 100 * f.iloc[0] * close.iloc[5] == 10_000          # same count, valued after it
    assert list(S.later_splits(cal, pd.Series(dtype=float))) == [1] * 6


def test_fifths_take_the_best_scores_first_and_too_few_names_give_nothing():
    s = pd.Series({f"S{i}": float(i) for i in range(10)})
    top, bot, fifths = S.top_bottom(s)
    assert top == ["S9", "S8"] and bot == ["S1", "S0"] and len(fifths) == 5
    assert S.top_bottom(pd.Series({"A": 1.0, "B": 2.0})) == ([], [], [])


def test_cost_is_charged_on_what_changes():
    ret = pd.Series({"A": 0.10, "B": 0.00, "C": -0.10})
    net, turn = S.held_return(["A", "B"], [], ret)
    assert turn == 1.0 and abs(net - (0.05 - S.COST)) < 1e-12
    net, turn = S.held_return(["A", "B"], ["A", "B"], ret)
    assert turn == 0.0 and net == 0.05
    net, turn = S.held_return(["A", "C"], ["A", "B"], ret)
    assert turn == 1.0 and abs(net - (0.0 - S.COST)) < 1e-12


def _series(vals):
    return pd.Series(vals, index=pd.date_range("2012-01-31", periods=len(vals), freq="ME"))


def test_a_measure_that_wins_every_month_passes_and_one_with_too_few_names_is_underpowered():
    rng = np.random.default_rng(1)
    n = 120
    ew = _series(rng.normal(0.008, 0.03, n))
    top, bot, spy = ew + 0.004 + rng.normal(0, 0.003, n), ew - 0.004, ew - 0.001
    ranked, members = _series([400.0] * n), _series([500.0] * n)
    g = S.grade(top, ew, bot, spy, ranked, members)
    assert g["verdict"] == "PASS" and all(g["gates"].values()) and g["excess_pts"] > 2
    thin = S.grade(top, ew, bot, spy, _series([200.0] * n), members)
    assert thin["verdict"] == "UNDERPOWERED"


def test_a_measure_that_fails_one_half_or_loses_to_the_index_fails():
    rng = np.random.default_rng(2)
    n = 120
    ew = _series(rng.normal(0.008, 0.03, n))
    edge = np.r_[np.full(60, 0.012), np.full(60, -0.002)]
    g = S.grade(ew + edge, ew, ew - 0.004, ew - 0.001, _series([400.0] * n), _series([500.0] * n))
    assert g["gates"]["G2"] is False and g["verdict"] == "FAIL"
    g2 = S.grade(ew + 0.004, ew, ew - 0.004, ew + 0.01, _series([400.0] * n), _series([500.0] * n))
    assert g2["gates"]["G5"] is False and g2["verdict"] == "FAIL"
