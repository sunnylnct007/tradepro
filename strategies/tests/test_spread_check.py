"""spread_check (spec T4, 2 Dec 2026): no coin-flip spreads."""
from datetime import date

import numpy as np
import pandas as pd

from tradepro_strategies import spread_check as S


def _bars(closes):
    c = np.asarray(closes, float)
    idx = pd.bdate_range("2020-01-01", periods=len(c))
    return pd.DataFrame({"open": c, "high": c * 1.001, "low": c * 0.999, "close": c}, index=idx)


def test_sessions_between_counts_weekdays_after_today_through_expiry():
    assert S.sessions_between(date(2026, 12, 2), date(2026, 12, 4)) == 2      # Thu, Fri
    assert S.sessions_between(date(2026, 12, 4), date(2026, 12, 7)) == 1      # Mon


def test_history_counts_a_put_spread_through_the_width():
    # price drops 10% at session 5 and stays: a 5%/10% put spread loses fully
    c = np.r_[np.full(5, 100.0), np.full(20, 90.0)]
    r = S.history_odds(c, c, c, right="P", short_dist=0.05, long_dist=0.10, sessions=10)
    assert r["n"] == 15 and r["p_short_finished_itm"] > 0 and r["p_full_loss"] > 0
    flat = S.history_odds(np.full(40, 100.0), np.full(40, 100.0), np.full(40, 100.0),
                          right="C", short_dist=0.05, long_dist=0.10, sessions=10)
    assert flat["avg_loss_share_of_width"] == 0 and flat["p_short_touched"] == 0


def test_a_credit_below_the_owner_bar_fails_even_with_clean_history():
    v, why = S.verdict(0.20, {"n": 100, "avg_loss_share_of_width": 0.05}, [])
    assert v == "FAIL" and "30%" in why[0]


def test_a_rich_credit_with_losing_history_fails_and_says_coin_flip():
    v, why = S.verdict(0.35, {"n": 100, "avg_loss_share_of_width": 0.40}, [])
    assert v == "FAIL" and any("coin flip" in w for w in why)


def test_pass_needs_both_halves():
    full = {"n": 100, "avg_loss_share_of_width": 0.10}
    ok = [{"n": 50, "avg_loss_share_of_width": 0.05, "from": "a", "to": "b"}] * 2
    bad = [ok[0], {"n": 50, "avg_loss_share_of_width": 0.50, "from": "c", "to": "d"}]
    assert S.verdict(0.35, full, ok)[0] == "PASS"
    assert S.verdict(0.35, full, bad)[0] == "FAIL"


def test_check_end_to_end_with_injected_bars_and_legs():
    rng = np.random.default_rng(0)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 1200)))
    bars = _bars(c)
    spot = float(c[-1])
    ks, kl = round(spot * 0.9), round(spot * 0.9) - 5
    legs = [{"strike": ks, "bid": 1.9, "ask": 2.1, "delta": -0.15}, {"strike": kl, "bid": 0.4, "ask": 0.6}]
    r = S.check("XYZ", "2027-01-15", ks, kl, base="http://x", token="t", today=date(2026, 12, 2),
                bars=bars, legs=legs, events={"events": [], "names": "none"})
    assert r["ok"] and r["live"]["mid_credit"] == 1.5 and r["live"]["credit_share_of_width"] == 0.3
    assert r["verdict"] in ("PASS", "FAIL") and r["history"]["full"]["n"] > 1000
    assert "expectancy_per_spread_usd_at_mid" in r["history"]
    assert r["placed_orders"] == 0


def test_wrong_way_strikes_are_refused():
    r = S.check("XYZ", "2027-01-15", 100, 105, right="P", base="x", token="t", bars=_bars(np.full(200, 100.0)),
                legs=[], events={})
    assert r["ok"] is False and "farther strike" in r["error"]
