"""ATR distance and reach shares on the spread rows: facts off daily bars."""
import numpy as np
import pandas as pd
import pytest

from tradepro_strategies import atr_reach as A


def _bars(close, rng=1.0):
    close = np.asarray(close, float)
    idx = pd.bdate_range("2020-01-01", periods=len(close))
    return pd.DataFrame({"open": close, "high": close * (1 + rng / 200), "low": close * (1 - rng / 200), "close": close}, index=idx)


def _walk(n=1500, seed=1, vol=0.01):
    r = np.random.default_rng(seed).normal(0, vol, n)
    return 100 * np.exp(np.cumsum(r))


def test_true_range_uses_the_gap_from_the_previous_close():
    b = _bars([100, 110, 110])
    b.loc[b.index[1], ["high", "low"]] = [111, 109]          # range 2, gap from 100 to 111 = 11
    assert A.true_range_pct(b).iloc[1] == pytest.approx(11.0)


def test_distance_in_atrs_is_the_distance_over_the_average_true_range():
    b = _bars(np.full(400, 100.0), rng=2.0)                   # every day's range is 2% of the price
    out = A.reach(b, right="P", distance_pct=7.0, sessions=20)
    assert out["atr_pct"] == pytest.approx(2.0, abs=0.01)
    assert out["distance_atr"] == pytest.approx(3.5, abs=0.05)
    assert out["all_days"]["p_touch"] == 0.0                   # a flat price never travels 3.5 ranges


def test_a_nearer_strike_is_reached_more_often_and_a_touch_is_at_least_a_close_beyond():
    b = _bars(_walk(), rng=1.5)
    near = A.reach(b, right="P", distance_pct=2.0, sessions=20)["all_days"]
    far = A.reach(b, right="P", distance_pct=8.0, sessions=20)["all_days"]
    assert near["p_touch"] > far["p_touch"]
    assert near["p_touch"] >= near["p_close_beyond"]


def test_calls_measure_the_move_up():
    up = _bars(100 * 1.003 ** np.arange(600), rng=1.0)
    assert A.reach(up, right="C", distance_pct=3.0, sessions=20)["all_days"]["p_touch"] == 1.0
    assert A.reach(up, right="P", distance_pct=3.0, sessions=20)["all_days"]["p_touch"] == 0.0


def test_trend_state_names_a_rising_and_a_falling_fund():
    up = pd.Series(100 * 1.002 ** np.arange(200), index=pd.bdate_range("2020-01-01", periods=200))
    assert A.trend_state(up).iloc[-1] == "up"
    assert A.trend_state(up[::-1].set_axis(up.index)).iloc[-1] == "down"
    assert pd.isna(A.trend_state(up).iloc[10])                 # no average yet: no state, not "mixed"


def test_sector_block_counts_only_days_in_todays_state_and_marks_a_thin_sample():
    px = _walk(900, seed=3)
    b = _bars(px, rng=1.5)
    fund = pd.Series(np.r_[100 * 1.002 ** np.arange(860), 100 * 1.002 ** 860 * 0.99 ** np.arange(1, 41)], index=b.index)
    out = A.reach(b, right="P", distance_pct=5.0, sessions=20, fund_close=fund)
    s = out["sector"]
    assert s["state"] == "down"
    assert s["same_state"]["n_days"] < out["all_days"]["n_days"]
    assert s["same_state"]["thin"] is True                      # only the last few weeks were "down"
    assert set(s["daily_range_pct"]) == {"up", "down", "mixed"}
    assert out["index"] is None                                 # not given: absent, never guessed


def test_link_reports_how_closely_the_name_follows_the_fund():
    px = _walk(600, seed=5)
    b = _bars(px)
    fund = pd.Series(px ** 0.5, index=b.index)                  # half the move, same direction
    link = A.reach(b, right="P", distance_pct=5.0, sessions=20, fund_close=fund)["sector"]["link"]
    assert link["corr"] > 0.99 and link["beta"] == pytest.approx(2.0, abs=0.1)


def test_too_little_history_gives_nothing():
    assert A.reach(_bars(_walk(100)), right="P", distance_pct=5.0, sessions=20) is None
    assert A.reach(None, right="P", distance_pct=5.0, sessions=20) is None
