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


def test_similar_vol_breakeven_uses_only_days_with_todays_vol():
    rng = np.random.default_rng(5)
    calm = rng.normal(0, 0.005, 1500)
    wild = rng.normal(0, 0.03, 300)
    c = 100 * np.exp(np.cumsum(np.r_[calm, wild]))
    loss = np.r_[np.zeros(1500), np.full(300 - 20, 0.5)]        # losses only happen in wild times
    r = S.similar_vol_breakeven(c, loss)
    assert r["hv30_now_vs_median"] > 3 and r["avg_loss_share_of_width"] > 0.3
    assert loss.mean() < r["avg_loss_share_of_width"]            # the plain average understates today


def test_cross_checks_name_the_gap_without_changing_the_verdict():
    live = {"credit_share_of_width": 0.20, "natural_credit": 1.4}      # width 10 → natural 14%
    full = {"avg_loss_share_of_width": 0.12}
    x = S.cross_checks(live, 10.0, full, {"avg_loss_share_of_width": 0.15}, 1.5, "PASS")
    assert x["mid_vs_breakeven"] == 1.67 and x["natural_vs_breakeven"] == 1.17
    assert any("natural price" in g for g in x["gaps"]) and any("similar-vol" in g for g in x["gaps"])
    clean = S.cross_checks({"credit_share_of_width": 0.30, "natural_credit": 2.8}, 10.0, full,
                           {"avg_loss_share_of_width": 0.13}, 1.5, "PASS")
    assert clean["gaps"] == [] and clean["read"].startswith("all views")


def test_check_carries_similar_vol_and_cross_checks():
    rng = np.random.default_rng(0)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 1200)))
    bars = _bars(c)
    spot = float(c[-1])
    ks, kl = round(spot * 0.9), round(spot * 0.9) - 5
    legs = [{"strike": ks, "bid": 1.9, "ask": 2.1, "delta": -0.15}, {"strike": kl, "bid": 0.4, "ask": 0.6}]
    r = S.check("XYZ", "2027-01-15", ks, kl, base="http://x", token="t", today=date(2026, 12, 2),
                bars=bars, legs=legs, events={"events": [], "names": "none"}, rule_kv={}, fx=(FX, "injected"))
    assert "similar_vol" in r["history"] and r["history"]["similar_vol"]["n"] > 0
    assert r["cross_checks"]["natural_credit_share_of_width"] == 0.26     # (1.9 − 0.6) / 5


def test_outside_the_session_natural_is_not_called_a_gap():
    live = {"credit_share_of_width": 0.20, "natural_credit": 0.4}
    x = S.cross_checks(live, 10.0, {"avg_loss_share_of_width": 0.12}, {"n": 0}, 1.5, "PASS", session="after_close")
    assert not any("natural" in g for g in x["gaps"]) and "not a fill price" in x["natural_note"]
    assert "NOT checked" in x["read"] and "natural" in x["read"]
    y = S.cross_checks(live, 10.0, {"avg_loss_share_of_width": 0.12}, {"n": 0}, 1.5, "PASS", session="open")
    assert any("natural price" in g for g in y["gaps"])


def test_similar_vol_counts_episodes_not_just_days():
    rng = np.random.default_rng(5)
    c = 100 * np.exp(np.cumsum(np.r_[rng.normal(0, 0.005, 1500), rng.normal(0, 0.03, 300)]))
    r = S.similar_vol_breakeven(c, np.zeros(1780))
    assert 1 <= r["episodes"] <= 3 and r["n"] > r["episodes"]


# ── 10 Dec 2026: distances were measured from the PRIOR close in a falling tape ──

def _live_case(**kw):
    bars = _bars(np.full(300, 100.0))                      # last settled close 100
    legs = [{"strike": 90, "bid": 1.9, "ask": 2.1}, {"strike": 85, "bid": 0.4, "ask": 0.6}]
    return S.check("XYZ", "2027-01-15", 90, 85, base="http://x", token="t", today=date(2026, 12, 10),
                   bars=bars, legs=legs, events={"events": [], "names": "none"}, rule_kv={},
                   fx=(FX, "injected"), **kw)


def test_distance_is_measured_from_the_live_price_and_the_source_is_named():
    r = _live_case(live_spot=(95.0, "last"), session="open")
    assert r["spot"] == 95.0 and r["spot_is_live"] and "last trade" in r["spot_source"]
    assert r["short_distance_pct"] == round((95 - 90) / 95 * 100, 2)      # 5.26, not the 10.0 off the close
    assert r["settled_close"] == 100.0 and r["moved_since_settled_close_pct"] == -5.0
    assert not any("NO LIVE PRICE" in w for w in r.get("warnings", []))


def test_no_live_price_in_a_session_uses_the_close_and_says_so_with_the_number():
    r = _live_case(live_spot=None, session="open")
    assert r["spot"] == 100.0 and not r["spot_is_live"] and "stored close" in r["spot_source"]
    w = [x for x in r["warnings"] if "NO LIVE PRICE" in x]
    assert w and "100.00" in w[0] and r["settled_close_as_of"] in w[0]


def test_ibkrs_prior_close_field_is_not_a_live_price():
    r = _live_case(live_spot=(100.0, "prior_close"), session="open")
    assert not r["spot_is_live"] and any("NO LIVE PRICE" in w for w in r["warnings"])


def test_before_the_open_the_close_is_the_right_price_and_carries_no_warning():
    r = _live_case(live_spot=None, session="pre_open")
    assert not any("NO LIVE PRICE" in w for w in r.get("warnings", []))


def test_a_live_price_far_from_the_close_is_flagged_with_the_number():
    r = _live_case(live_spot=(50.0, "last"), session="open")
    assert any("50%" in w and "split" in w for w in r["warnings"])


def test_the_chain_reader_returns_the_price_with_its_field(monkeypatch):
    import requests

    class R:
        status_code = 200

        def json(self):
            return {"spot": 634.1, "spotSource": "last",
                    "legs": [{"strike": 600, "bid": 1.0, "ask": 1.2, "delta": -0.1}]}

    monkeypatch.setattr(requests, "get", lambda *a, **k: R())
    legs, note, live = S._chain("http://x", "t", "QQQ", "2027-01-15", "P")
    assert live == (634.1, "last") and note == "live" and len(legs) == 1


def test_a_dark_ibkr_chain_falls_back_to_yahoo_and_says_so(monkeypatch):
    import requests

    class R:
        status_code = 200

        def json(self):
            return {"error": "the stream never warmed", "legs": [{"strike": 600, "bid": None, "ask": None}]}

    monkeypatch.setattr(requests, "get", lambda *a, **k: R())
    monkeypatch.setattr(S, "_yahoo_legs", lambda sym, d, right: [{"strike": 600.0, "bid": 1.0, "ask": 1.3, "delta": None}])
    legs, note, live = S._chain("http://x", "t", "QQQ", "2027-01-15", "P")
    assert len(legs) == 1 and note.startswith("YAHOO fallback, delayed quotes") and "never warmed" in note

    monkeypatch.setattr(S, "_yahoo_legs", lambda sym, d, right: [])
    legs, note, live = S._chain("http://x", "t", "QQQ", "2027-01-15", "P")
    assert legs == [] and "never warmed" in note and "YAHOO" not in note


def test_yahoo_legs_refuse_another_expiry_and_one_sided_quotes():
    from datetime import date
    rows = [{"expiry": "2027-01-15", "right": "P", "strike": 600.0, "bid": 1.0, "ask": 1.3},
            {"expiry": "2027-01-22", "right": "P", "strike": 590.0, "bid": 1.0, "ask": 1.3},   # another expiry
            {"expiry": "2027-01-15", "right": "P", "strike": 580.0, "bid": None, "ask": 0.9},  # one-sided
            {"expiry": "2027-01-15", "right": "P", "strike": 570.0, "bid": float("nan"), "ask": 0.9},
            {"expiry": "2027-01-15", "right": "C", "strike": 700.0, "bid": 1.0, "ask": 1.3}]   # other side
    got = S._yahoo_legs("QQQ", date(2027, 1, 15), "P", fetch=lambda sym, **k: (rows, "ok"))
    assert [x["strike"] for x in got] == [600.0]
    assert S._yahoo_legs("QQQ", date(2027, 1, 15), "P", fetch=lambda sym, **k: 1 / 0) == []


def test_the_live_block_carries_each_legs_bid_and_ask_and_no_red_day_condition():
    r = _live_case(live_spot=None, session="open")
    assert set(r["live"]["short_leg"]) == {"strike", "bid", "ask"} and r["live"]["long_leg"]["ask"] is not None
    assert "red-day rule was tested and dropped" in r["rule"]["timing"]


def test_the_chain_read_asks_for_the_window_that_holds_the_spread(monkeypatch):
    import requests
    seen = {}

    class R:
        status_code = 200

        def json(self):
            return {"spot": 642.0, "spotSource": "last",
                    "legs": [{"strike": 560, "bid": 1.0, "ask": 1.2}, {"strike": 550, "bid": 0.7, "ask": 0.9}]}

    def get(url, params=None, **k):
        seen.update(params)
        return R()

    monkeypatch.setattr(requests, "get", get)
    legs, note, _ = S._chain("http://x", "t", "QQQ", "2027-01-15", "P", strikes=(560.0, 550.0), ref=640.0)
    assert note == "live" and len(legs) == 2
    assert seen["minPct"] == round(550 / 640 - 1 - 0.02, 4) and seen["maxPct"] == round(560 / 640 - 1 + 0.02, 4)


def test_quoted_legs_that_miss_the_spread_go_to_yahoo_and_name_the_missing_strike(monkeypatch):
    import requests

    class R:
        status_code = 200

        def json(self):
            return {"legs": [{"strike": 640, "bid": 9.0, "ask": 9.2}]}

    monkeypatch.setattr(requests, "get", lambda *a, **k: R())
    monkeypatch.setattr(S, "_yahoo_legs", lambda sym, d, right: [{"strike": 560.0, "bid": 1.0, "ask": 1.2, "delta": None}])
    legs, note, _ = S._chain("http://x", "t", "QQQ", "2027-01-15", "P", strikes=(560.0, 550.0), ref=640.0)
    assert note.startswith("YAHOO fallback") and "not strike(s) 560, 550" in note and legs[0]["strike"] == 560.0


# ── Fix E: price the strikes that were asked about ────────────────────────

def _route(monkeypatch, replies):
    import requests
    asked = []

    class R:
        status_code = 200

        def __init__(self, body):
            self.body = body

        def json(self):
            return self.body

    def get(url, params=None, **k):
        asked.append(dict(params))
        return R(replies[min(len(asked), len(replies)) - 1])
    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(S, "_yahoo_legs", lambda sym, d, right: [{"strike": 490.0, "bid": 1.0, "ask": 1.2, "delta": None}])
    return asked


def test_a_window_measured_from_a_stale_close_is_asked_again_from_the_live_price(monkeypatch):
    first = {"spot": 585.0, "spotSource": "last", "legs": [{"strike": 560, "bid": 9.0, "ask": 9.2}]}
    second = {"spot": 585.0, "spotSource": "last", "legs": [{"strike": 490, "bid": 2.0, "ask": 2.2}, {"strike": 470, "bid": 1.0, "ask": 1.2}]}
    asked = _route(monkeypatch, [first, second])
    legs, note, live = S._chain("http://x", "t", "XYZ", "2027-01-15", "P", strikes=(490.0, 470.0), ref=640.0)
    assert note == "live" and {x["strike"] for x in legs} == {490, 470} and live == (585.0, "last")
    assert len(asked) == 2 and asked[1]["minPct"] == round(470 / 585 - 1 - S.RETRY_PAD, 4) and asked[1]["maxPct"] == round(490 / 585 - 1 + S.RETRY_PAD, 4)


def test_a_listed_strike_with_no_quote_yet_is_asked_once_more_then_yahoo_is_named(monkeypatch):
    import time
    naps = []
    monkeypatch.setattr(time, "sleep", naps.append)
    cold = {"spot": 640.0, "spotSource": "last", "legs": [{"strike": 490, "bid": None, "ask": None}, {"strike": 470, "bid": 1.0, "ask": 1.2}]}
    asked = _route(monkeypatch, [cold, cold])
    legs, note, _ = S._chain("http://x", "t", "XYZ", "2027-01-15", "P", strikes=(490.0, 470.0), ref=640.0)
    assert len(asked) == 2 and naps == [S.RETRY_WAIT_S] and note.startswith("YAHOO fallback, delayed quotes") and "not strike(s) 490" in note


def test_a_yahoo_quote_used_in_the_session_says_quotes_delayed_beside_the_verdict(monkeypatch):
    rng = np.random.default_rng(0)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 1200)))
    ks, kl = round(float(c[-1]) * 0.9), round(float(c[-1]) * 0.9) - 5
    legs = [{"strike": ks, "bid": 1.9, "ask": 2.1, "delta": None}, {"strike": kl, "bid": 0.4, "ask": 0.6, "delta": None}]
    note = {"v": "YAHOO fallback, delayed quotes (IBKR: IBKR quoted 5 legs but not strike(s) 90)"}
    monkeypatch.setattr(S, "_chain", lambda *a, **k: (legs, note["v"], None))
    kw = dict(base="http://x", token="t", today=date(2026, 12, 2), bars=_bars(c), events={}, rule_kv={}, fx=(0.75, "test"))
    r = S.check("XYZ", "2027-01-15", ks, kl, session="open", **kw)
    assert r["quotes_delayed"] is True and r["verdict"] in ("PASS", "FAIL") and "Yahoo delayed quotes" in r["quotes_delayed_note"]
    assert "quotes_delayed" not in S.check("XYZ", "2027-01-15", ks, kl, session="closed", **kw)      # after hours every quote is a close
    note["v"] = "live"
    assert "quotes_delayed" not in S.check("XYZ", "2027-01-15", ks, kl, session="open", **kw)
