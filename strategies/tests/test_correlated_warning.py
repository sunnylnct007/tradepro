"""CORRELATED_WARNING_V1 mechanics (no network)."""
import numpy as np
import pandas as pd

from tradepro_strategies import correlated_warning as W


def test_confirm_needs_three_in_a_row_each_way():
    s = pd.Series([0, 1, 1, 0, 1, 1, 1, 0, 0, 1, 0, 0, 0], dtype=bool)
    assert W.confirm(s).astype(int).tolist() == [0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 0]


def test_drop_finds_peak_and_trough_once():
    c = np.concatenate([np.linspace(90, 100, 70), np.linspace(99, 80, 10), np.linspace(81, 120, 60)])
    assert W.drops(c) == [(69, 79)]


def test_rule_sells_at_next_open_and_buys_back_at_next_open():
    c = np.array([100.0, 100.0, 90.0, 80.0, 88.0])
    o = np.array([100.0, 100.0, 95.0, 85.0, 82.0])
    state = np.array([False, True, True, False, False])     # on at close 1, off at close 3
    r = W.rule_returns(state, o, c)
    assert abs(r[2] - (95 / 100 - 1 - W.COST)) < 1e-12      # sold at the open of day 2
    assert r[3] == 0.0                                      # out
    assert abs(r[4] - (88 / 82 - 1 - W.COST)) < 1e-12      # bought back at the open of day 4


def test_thirteen_readings_two_modes():
    assert len(W.READINGS) == 13
