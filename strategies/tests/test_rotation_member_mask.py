"""GATES_V5: an optional point-in-time membership mask on Panels (3 Dec 2026).

A name outside the index on the decision date cannot be picked; with no mask
the decision is unchanged (live and every earlier study)."""
from dataclasses import replace

import numpy as np
import pandas as pd

from tradepro_strategies import momentum_rotation as M


def _panels(n_names=30, n_days=400, seed=1):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2024-01-01", periods=n_days)
    syms = [f"S{i:02d}" for i in range(n_names)]
    drift = np.linspace(-0.0005, 0.0015, n_names)
    px = 100 * np.exp(np.cumsum(rng.normal(drift, 0.015, (n_days, n_names)), axis=0))
    adj = pd.DataFrame(px, index=dates, columns=syms)
    sectors = {s: ("A" if i % 2 else "B") for i, s in enumerate(syms)}
    spy = pd.Series(100 * np.exp(np.cumsum(np.full(n_days, 0.0006))), index=dates)
    vol = pd.DataFrame(1e7, index=dates, columns=syms)
    return M.Panels(dates=dates, adj_close=adj, adj_open=adj, raw_close=adj, volume=vol,
                    spy=spy, sectors=sectors)


def test_no_mask_is_the_default():
    assert _panels().member is None


def test_a_non_member_is_never_picked_and_the_rest_still_rank():
    P = _panels()
    p = M.Params()
    D = M.derive(P, p)
    t = P.dates[-1]
    plain = M.select(t, D, P, p)
    assert plain["picks"], "fixture must produce picks"
    out = plain["picks"][0]
    mask = pd.DataFrame(True, index=P.dates, columns=P.adj_close.columns)
    mask.loc[t, out] = False
    masked = M.select(t, D, replace(P, member=mask), p)
    assert out not in masked["picks"]
    assert len(masked["picks"]) == len(plain["picks"])
    assert masked["eligible"] == plain["eligible"] - 1


def test_an_all_true_mask_changes_nothing():
    P = _panels()
    p = M.Params()
    D = M.derive(P, p)
    t = P.dates[-1]
    mask = pd.DataFrame(True, index=P.dates, columns=P.adj_close.columns)
    assert M.select(t, D, replace(P, member=mask), p)["picks"] == M.select(t, D, P, p)["picks"]


def test_a_name_missing_from_the_mask_counts_as_not_a_member():
    P = _panels()
    p = M.Params()
    D = M.derive(P, p)
    t = P.dates[-1]
    mask = pd.DataFrame(True, index=P.dates, columns=P.adj_close.columns[:5])
    picks = M.select(t, D, replace(P, member=mask), p)["picks"]
    assert set(picks) <= set(P.adj_close.columns[:5])
