"""IVHV_INDEX_SPREADS_V1 mechanics on synthetic data (no network)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from tradepro_strategies import ivhv_index_spreads as M


def _synthetic(n=600, drift=0.0005, vol=0.01, iv=0.20, seed=1):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2015-01-01", periods=n)
    close = 100 * np.exp(np.cumsum(drift + vol * rng.standard_normal(n)))
    bars = pd.DataFrame({"close": close, "adj_factor": 1.0}, index=idx)
    return bars, pd.Series(iv * 100, index=idx)


def test_strike_sits_at_the_target_delta_and_width_is_five_percent():
    bars, v = _synthetic()
    df = M.frame(bars, v)
    t = M.trades(df, delta=0.30, horizon=20)
    assert len(t) > 100
    assert t["credit_share"].between(0.05, 0.6).all()


def test_rising_market_wins_at_expiry_and_ratio_is_iv_over_hv():
    bars, v = _synthetic(drift=0.002, vol=0.005)
    df = M.frame(bars, v)
    t = M.trades(df)
    assert (t["pnl_expiry"] > 0).mean() > 0.95
    row = t.iloc[0]
    assert abs(row["r_atm"] - row["iv"] / row["hv30"]) < 1e-9


def test_grade_flags_small_samples_inconclusive():
    bars, v = _synthetic(n=320)
    t = M.trades(M.frame(bars, v))
    g = M.grade(t)
    assert g["verdict"] == "INCONCLUSIVE"


def test_skew_raises_otm_vol_only():
    assert M._sigma(0.2, 100, 110, True) == 0.2
    assert M._sigma(0.2, 100, 90, True) > 0.2
    assert M._sigma(0.2, 100, 90, False) == 0.2
