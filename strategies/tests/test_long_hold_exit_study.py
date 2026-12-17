"""The exit-rule study must find an edge that is there, and none where there is none."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backtests" / "studies"))
import long_hold_exit_v1 as L  # noqa: E402


def frame(rows):
    return pd.DataFrame(rows, index=pd.bdate_range("2019-01-01", periods=len(rows["A"])))


def test_rebound_day_is_the_first_higher_close_within_five_sessions():
    px = [100.0] * 25 + [90, 89, 91, 92, 93]
    vol = [10.0] * 25 + [30, 10, 10, 10, 10]
    c, v = frame({"A": px}), frame({"A": vol})
    assert list(np.flatnonzero(L.rebound_days(c, v)[:, 0])) == [27]
    assert not L.rebound_days(c, frame({"A": [10.0] * 30})).any()                # no heavy volume
    late = frame({"A": [100.0] * 25 + [90, 89, 88, 87, 86, 85, 86]})
    assert not L.rebound_days(late, frame({"A": [10.0] * 25 + [30] + [10] * 6})).any()


def test_rejection_needs_the_touch_the_lower_close_and_the_weak_half():
    n = 80
    c = pd.Series(np.linspace(110, 95, n)); h, l = c + 0.5, c - 0.5
    avg = c.rolling(50).mean().shift(1).iloc[-1]
    def last(high, low, close):
        f = [frame({"A": list(x[:-1]) + [y]}) for x, y in ((h, high), (l, low), (c, close))]
        return bool(L.rejections(*f)["50-day average"][-1, 0])
    assert last(avg + 1, avg - 5, avg - 4)
    assert not last(avg - 1, avg - 5, avg - 4)          # never reached it
    assert not last(avg + 1, avg - 5, avg - 0.5)        # closed in the upper half
    assert not last(avg + 5, avg - 2, avg + 0.5)        # closed above it


def simulate(drift):
    rng = np.random.default_rng(3)
    T, N = 900, 90
    r, start = rng.normal(0, .015, (T, N)), np.zeros((T, N), bool)
    start[rng.random((T, N)) < .01] = True
    for k in range(1, 6):
        r[k:] += drift / 5 * start[:-k]
    c = pd.DataFrame(100 * np.exp(r.cumsum(axis=0)), index=pd.bdate_range("2018-01-01", periods=T))
    ok = c.notna() & (np.arange(T)[:, None] > 70)
    return c, ok, start & ok.to_numpy()


def test_a_planted_edge_is_found_and_a_random_walk_shows_none():
    for drift, lo, hi in ((.02, 1.6, 2.4), (0.0, -.35, .35)):
        c, ok, start = simulate(drift)
        raw, ex = L.forward_excess(c, ok, L.vol_third(c, ok), 5)
        s = L.at(start, ex, raw, c.index.to_numpy())
        assert lo < s["excess_pct"] < hi and (abs(s["t"]) > 5) == (drift > 0), s


def test_waiting_for_a_hit_sells_there_and_otherwise_at_the_last_session():
    c, ok, _ = simulate(0.0)
    start, hit = np.zeros(c.shape, bool), np.zeros(c.shape, bool)
    start[100:140, :] = True
    assert L.wait_for(start, hit, c, ok, L.vol_third(c, ok), c.index.to_numpy())["rejection_came_pct"] == 0
    hit[:, :] = True
    s = L.wait_for(start, hit, c, ok, L.vol_third(c, ok), c.index.to_numpy())
    one = (c.shift(-1) / c - 1).to_numpy()[100:140].mean()
    assert s["rejection_came_pct"] == 100 and abs(s["raw_pct"] - 100 * one) < .01
