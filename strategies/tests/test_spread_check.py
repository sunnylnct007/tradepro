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


FX = 0.76  # GBP per USD, injected


def test_the_30pct_bar_is_gone_a_thin_credit_passes_when_history_pays_for_it():
    # owner rule 4 Dec 2026: 20% of width, break-even 5% everywhere → 1.5×5% = 7.5% ≤ 20%
    h = [{"n": 50, "avg_loss_share_of_width": 0.05, "from": "a", "to": "b"}] * 2
    v, why = S.verdict(0.20, {"n": 100, "avg_loss_share_of_width": 0.05}, h, width=10, fx_gbp_per_usd=FX)
    assert v == "PASS", why


def test_credit_must_clear_one_and_a_half_times_break_even():
    h = [{"n": 50, "avg_loss_share_of_width": 0.20, "from": "a", "to": "b"}] * 2
    # break-even 20% → needs 30%; 29% fails, 30% passes
    v, why = S.verdict(0.29, {"n": 100, "avg_loss_share_of_width": 0.20}, h, width=10, fx_gbp_per_usd=FX)
    assert v == "FAIL" and any("1.5 × break-even 20.0%" in w for w in why)
    assert S.verdict(0.30, {"n": 100, "avg_loss_share_of_width": 0.20}, h, width=10, fx_gbp_per_usd=FX)[0] == "PASS"


def test_pass_needs_both_halves():
    full = {"n": 100, "avg_loss_share_of_width": 0.10}
    ok = [{"n": 50, "avg_loss_share_of_width": 0.05, "from": "a", "to": "b"}] * 2
    bad = [ok[0], {"n": 50, "avg_loss_share_of_width": 0.50, "from": "c", "to": "d"}]
    assert S.verdict(0.35, full, ok, width=10, fx_gbp_per_usd=FX)[0] == "PASS"
    v, why = S.verdict(0.35, full, bad, width=10, fx_gbp_per_usd=FX)
    assert v == "FAIL" and any(w.startswith("half 2") for w in why)


def test_worth_the_ticket_share_and_dollars():
    clean = [{"n": 50, "avg_loss_share_of_width": 0.0, "from": "a", "to": "b"}] * 2
    full = {"n": 100, "avg_loss_share_of_width": 0.0}
    v, why = S.verdict(0.08, full, clean, width=20, fx_gbp_per_usd=FX)      # 8% of width
    assert v == "FAIL" and any("not worth the ticket" in w and "10%" in w for w in why)
    v, why = S.verdict(0.15, full, clean, width=5, fx_gbp_per_usd=FX)       # $0.75 a share
    assert v == "FAIL" and any("$0.75" in w for w in why)


def test_max_loss_in_pounds():
    clean = [{"n": 50, "avg_loss_share_of_width": 0.0, "from": "a", "to": "b"}] * 2
    full = {"n": 100, "avg_loss_share_of_width": 0.0}
    # width $50, credit 20% = $10 → loss $40 × 100 × 0.76 = £3,040 > £3,000
    v, why = S.verdict(0.20, full, clean, width=50, fx_gbp_per_usd=FX)
    assert v == "FAIL" and any("£3,040" in w for w in why)
    assert S.verdict(0.20, full, clean, width=50, fx_gbp_per_usd=FX,
                     rule=dict(S.RULE_DEFAULTS, max_loss_gbp=3500))[0] == "PASS"


def test_an_uncomputable_part_is_a_fail_not_a_pass():
    v, why = S.verdict(0.40, {"n": 0}, [], width=10, fx_gbp_per_usd=FX)
    assert v == "FAIL" and "cannot be computed" in why[0]
    v, why = S.verdict(0.40, {"n": 100, "avg_loss_share_of_width": 0.0},
                       [{"n": 50, "avg_loss_share_of_width": 0.0, "from": "a", "to": "b"}] * 2, width=10)
    assert v == "FAIL" and any("GBP/USD" in w for w in why)


def test_rule_comes_from_settings_kv_key_by_key():
    r, src = S.rule_from_kv({"expectancy_multiple": 2, "as_of": "2026-12-04"})
    assert r["expectancy_multiple"] == 2.0 and r["min_credit_share"] == 0.10 and "2026-12-04" in src
    assert S.rule_from_kv(None)[0] == S.RULE_DEFAULTS


def test_check_end_to_end_with_injected_bars_and_legs():
    rng = np.random.default_rng(0)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 1200)))
    bars = _bars(c)
    spot = float(c[-1])
    ks, kl = round(spot * 0.9), round(spot * 0.9) - 5
    legs = [{"strike": ks, "bid": 1.9, "ask": 2.1, "delta": -0.15}, {"strike": kl, "bid": 0.4, "ask": 0.6}]
    r = S.check("XYZ", "2027-01-15", ks, kl, base="http://x", token="t", today=date(2026, 12, 2),
                bars=bars, legs=legs, events={"events": [], "names": "none"},
                rule_kv={}, fx=(FX, "injected"))
    assert r["ok"] and r["live"]["mid_credit"] == 1.5 and r["live"]["credit_share_of_width"] == 0.3
    assert r["verdict"] in ("PASS", "FAIL") and r["history"]["full"]["n"] > 1000
    assert "expectancy_per_spread_usd_at_mid" in r["history"]
    assert r["placed_orders"] == 0
    assert r["rule"]["expectancy_multiple"] == 1.5 and r["rule"]["source"].startswith("defaults")
    assert r["rule"]["required_credit_share"] is not None and "timing" in r["rule"]


def test_wrong_way_strikes_are_refused():
    r = S.check("XYZ", "2027-01-15", 100, 105, right="P", base="x", token="t", bars=_bars(np.full(200, 100.0)),
                legs=[], events={})
    assert r["ok"] is False and "farther strike" in r["error"]


def test_owner_input_spread_rule_validates_and_merges():
    from tradepro_strategies import owner_inputs as OI
    store = {"spread_rule": {"expectancy_multiple": 1.5, "min_credit_usd": 1.0}}
    out = OI.apply("spread_rule", '{"expectancy_multiple": 2}', reason="tighter after a bad month",
                   read=store.get, write=store.__setitem__)
    assert out["ok"] and store["spread_rule"]["expectancy_multiple"] == 2.0
    assert store["spread_rule"]["min_credit_usd"] == 1.0 and store["spread_rule"]["as_of"]
    assert store["owner_inputs_log"]["entries"][-1]["old"] == {"expectancy_multiple": 1.5}
    import pytest
    for bad in ('{"expectancy_multiple": 0.5}', '{"credit": 0.3}', "not json", "{}"):
        with pytest.raises(OI.OwnerInputError):
            OI.apply("spread_rule", bad, reason="x", read=store.get, write=store.__setitem__)
