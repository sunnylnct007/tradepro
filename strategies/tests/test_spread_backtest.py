"""SPREAD_BACKTEST_V1 — the pieces the verdict rests on."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from tradepro_strategies import spread_backtest as B


def test_black_scholes_put_matches_the_hand_value():
    # S=K=100, T=1, σ=0.2, r=4%: d1=0.3, d2=0.1 → 100e^-0.04·N(-0.1) − 100·N(-0.3) = 6.004
    assert float(B.bs_put(100, 100, 1, 0.2)) == pytest.approx(6.004, abs=2e-3)
    assert float(B.bs_put(90, 100, 0, 0.2)) == 10.0          # expiry → intrinsic


def test_strikes_sit_on_the_traded_grid_below_the_range_bottom():
    assert B.spread_strikes(450, 430) == (425.0, 405.0, 20.0)   # 20 wide at $450 (spec)
    assert B.spread_strikes(45, 43.0) == (42.0, 40.0, 2.0)      # strictly below the bottom
    # an adjusted price of 24 with factor 0.6 traded at 40: grid laid on 40, mapped back
    k1, k2, w = B.spread_strikes(24.0, 23.4, factor=0.6)
    assert (round(k1 / 0.6, 6), round(w / 0.6, 6)) == (38.0, 2.0)


def test_monthly_expiry_30_to_45_days():
    assert B.monthly_expiry(date(2026, 12, 4)) == date(2027, 1, 15)
    # from an expiry Friday the next monthly is 28 days out and the one after 56:
    # no monthly in the window → no trade (counted in triggers_not_traded)
    assert B.monthly_expiry(date(2026, 11, 20)) is None


def _paths(prices, hv=0.25):
    S = np.asarray(prices, float)[None, :]
    return S, np.full_like(S, hv)


def test_stop_fires_on_a_close_below_the_bottom_before_anything_else():
    S, hv = _paths([100, 99, 94, 95] + [95] * 20)
    r = B.simulate(S, hv, np.array([95.0]), np.array([5.0]), np.array([96.0]), 1.0, 1.0)
    assert B.EXIT_NAMES[r["reason"][0]] == "stop" and r["exit_day"][0] == 2
    assert r["pnl"][0] < 0


def test_take_profit_at_half_the_credit():
    S, hv = _paths(list(np.linspace(100, 115, 25)))
    r = B.simulate(S, hv, np.array([95.0]), np.array([5.0]), np.array([90.0]), 1.0, 1.0)
    assert B.EXIT_NAMES[r["reason"][0]] == "take_profit"
    assert r["debit"][0] < r["credit_model"][0]


def test_expiry_pays_capped_intrinsic_and_time_exit_before_it():
    # flat at the short strike, wide stop: no TP (value stays high), time exit 5 sessions out
    S, hv = _paths([95.0] * 25, hv=0.4)
    r = B.simulate(S, hv, np.array([95.0]), np.array([5.0]), np.array([50.0]), 1.0, 1.0)
    assert B.EXIT_NAMES[r["reason"][0]] == "time" and r["exit_day"][0] == 24 - 5


def test_costs_scale_with_the_adjustment_factor():
    S, hv = _paths(list(np.linspace(100, 115, 25)))
    a = B.simulate(S, hv, np.array([95.0]), np.array([5.0]), np.array([90.0]), 1.0, 1.0, 1.0)
    b = B.simulate(S, hv, np.array([95.0]), np.array([5.0]), np.array([90.0]), 1.0, 1.0, 0.5)
    assert b["credit"][0] - a["credit"][0] == pytest.approx(2 * (0.03 + 0.0065) * 0.5)


def _bars(close):
    c = np.asarray(close, float)
    idx = pd.bdate_range("2010-01-04", periods=len(c), tz="UTC")
    return pd.DataFrame({"open": c, "high": c * 1.005, "low": c * 0.995, "close": c,
                         "adj_factor": 1.0}, index=idx)


def test_trigger_needs_trend_strength_red_day_and_the_top_half():
    n = 400
    rng = np.random.default_rng(1)
    up = 100 * np.exp(np.cumsum(0.0015 + rng.normal(0, 0.01, n)))
    spy = pd.Series(100 * np.exp(np.cumsum(np.full(n, 0.0002))), index=pd.bdate_range("2010-01-04", periods=n))
    df = B.indicators(_bars(up), spy)
    m = B.trigger_mask(df)
    assert m.any()
    hit = df[m]
    assert (hit["close"] > hit["sma50"]).all() and (hit["close"] > hit["sma200"]).all()
    assert (hit["close"] <= hit["top"]).all() and (hit["close"] >= (hit["top"] + hit["bottom"]) / 2).all()
    assert (df["close"].diff()[m] < 0).all()
    down = 100 * np.exp(np.cumsum(-0.0015 + rng.normal(0, 0.01, n)))
    assert not B.trigger_mask(B.indicators(_bars(down), spy)).any()


def test_verdict_rules():
    good = {"n": 40, "mean_credit_share": 0.20, "break_even_share": 0.10, "edge_per_trade_share": 0.05,
            "trigger_minus_baseline": 0.01}
    assert B.verdict({"half_1": good, "half_2": good}, good)[0] == "PASS"
    thin = dict(good, mean_credit_share=0.14)
    v, why = B.verdict({"half_1": good, "half_2": thin}, good)
    assert v == "FAIL" and "1.5 × break-even" in why[0]
    v, why = B.verdict({"half_1": good, "half_2": good}, dict(good, trigger_minus_baseline=-0.001))
    assert v == "FAIL" and "random days" in why[0]
    assert B.verdict({"half_1": dict(good, n=12), "half_2": good}, good)[0] == "INCONCLUSIVE"


def test_iv_hv_ratio_from_captured_puts():
    n = 300
    c = 100 * np.exp(np.cumsum(np.random.default_rng(2).normal(0, 0.0126, n)))  # ~20% vol
    df = B.indicators(_bars(c), pd.Series(c, index=pd.bdate_range("2010-01-04", periods=n)))
    d = str(df.index[-1].date())
    hv = float(df["hv"].iloc[-1])
    caps = [{"capture_date": d, "expiry": str((df.index[-1] + pd.Timedelta(days=35)).date()), "right": "P",
             "delta": -0.25, "iv": 1.3 * hv},
            {"capture_date": d, "expiry": str((df.index[-1] + pd.Timedelta(days=35)).date()), "right": "P",
             "delta": -0.10, "iv": 1.5 * hv},
            {"capture_date": d, "expiry": str((df.index[-1] + pd.Timedelta(days=5)).date()), "right": "P",
             "delta": -0.25, "iv": 9.0}]          # outside 20–60 DTE: ignored
    r = B.iv_hv_ratios(caps, df)
    assert r["short"] == pytest.approx(1.3) and r["long"] == pytest.approx(1.5) and r["capture_days"] == 1


def test_run_end_to_end_with_injected_bars_places_nothing():
    n = 1500
    rng = np.random.default_rng(3)
    a = 100 * np.exp(np.cumsum(0.0006 + rng.normal(0, 0.012, n)))
    spy = 100 * np.exp(np.cumsum(0.0003 + rng.normal(0, 0.008, n)))
    bars = {"AAA": _bars(a), "SPY": _bars(spy)}
    r = B.run(["AAA"], load=bars.get, captures=lambda s: [], adjust=False)
    assert r["ok"] and r["placed_orders"] == 0 and r["model"] == "hv_only"
    assert r["verdict"] in ("PASS", "FAIL", "INCONCLUSIVE") and r["full"]["n"] > 0
    t = r["trades"][0]
    assert t["exit_reason"] in B.EXIT_NAMES and "baseline_pnl_share" in t
    assert isinstance(r["triggers_not_traded"], dict)
    assert "owner_ticket_rule_view" in r and B.slim(r)["trades_latest_20"]
    # no captures at all and adjust=True → refuses rather than pretending
    assert B.run(["AAA"], load=bars.get, captures=lambda s: [], adjust=True)["ok"] is False


def test_macro_calendar_is_loaded_and_sorted():
    m = B.load_macro()
    assert len(m) == 103 + 155 and m == sorted(m) and str(m[0].date()) == "2014-01-16"


def test_v2_placements_pick_the_strike_the_rule_names():
    T = 30
    d20 = B.choose_short("d20", 450, 430, 1.0, 0.25, 1.0, 1.1, T)
    d30 = B.choose_short("d30", 450, 430, 1.0, 0.25, 1.0, 1.1, T)
    assert d30[0] > d20[0]                                   # 30-delta sits closer to spot
    assert abs(B._put_delta(450, d30[0], T / 252, 0.25) + 0.30) < 0.05
    assert B.choose_short("support", 450, 431, 1.0, 0.25, 1.0, 1.1, T)[0] == 430.0
    k15, k20 = (B.choose_short(p, 450, 430, 1.0, 0.25, 1.0, 1.1, T)[0] for p in ("cr15", "cr20"))
    assert k20 >= k15                                        # more credit needs a closer strike
    assert B.choose_short("cr20", 450, 430, 1.0, 0.01, 1.0, 1.0, T) is None   # no vol, no credit → no trade


def test_v2_stop_levels_and_the_t_bar():
    assert B.stop_level("support", 430, 425) == 430 and B.stop_level("strike", 430, 425) == 425
    assert B.stop_level("none", 430, 425) == 0.0
    good = {"n": 40, "mean_credit_share": 0.20, "break_even_share": 0.10, "edge_per_trade_share": 0.05,
            "trigger_minus_baseline": 0.01}
    cell = {"verdict": "PASS", "why": [], "full": dict(good, edge_t=1.9)}
    v, why = B.verdict_v2(cell)
    assert v == "FAIL" and "15-cell" in why[0]
    assert B.verdict_v2(dict(cell, full=dict(good, edge_t=2.5)))[0] == "PASS"
