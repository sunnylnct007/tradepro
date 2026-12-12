"""Repair scanner — synthetic positions only."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import numpy as np
import pandas as pd

from tradepro_strategies import put_repair as R

PUT = {"symbol": "AAA", "strike": 100, "qty": -2, "premium_received": 4.0, "mark": 9.0, "expiry": "2027-01-15",
       "dte": 35, "structure": "naked"}


def _calls(oi=500):
    q = {95: (4.9, 5.1), 100: (2.9, 3.1), 105: (1.5, 1.7), 110: (0.7, 0.9), 115: (0.3, 0.5), 120: (0.1, 0.3)}
    return [{"strike": k, "bid": b, "ask": a, "open_interest": oi, "expiry": "2027-01-15"} for k, (b, a) in q.items()]


def test_underwater_by_price_or_by_mark():
    assert R.underwater(PUT, 96.0)[0] and "under the put strike" in R.underwater(PUT, 96.0)[1]
    assert R.underwater({**PUT, "mark": 5.0}, 104.0)[0]
    assert not R.underwater({**PUT, "mark": 2.0}, 104.0)[0]
    # a spread's net credit is not what its short leg was sold for
    sp = {**PUT, "structure": "credit_spread", "premium_received": 1.5, "short_leg_credit": 4.0, "mark": 3.0}
    assert not R.underwater(sp, 104.0)[0] and R.underwater({**sp, "mark": 4.5}, 104.0)[0]


def test_short_call_is_never_below_the_put_strike_or_the_price_and_the_premium_test_is_hard():
    out = R.call_spreads(PUT, _calls(), close=96.0)
    b = out["best"]
    assert b["short_call"] >= 100 and b["harm_zone_width"] == 0.0
    assert b["max_loss_per_share"] <= 4.0 and b["premium_test"] == "pass"
    # 100/105: mid 3.0−1.6 = 1.4, width 5 → max loss 3.6 ≤ 4 → passes, 28% of width
    assert (b["short_call"], b["long_call"], b["credit_mid"], b["credit_share_of_width"]) == (100.0, 105.0, 1.4, 0.28)
    # 100/110: mid 2.2, width 10 → max loss 7.8 > 4 → not shown
    assert out["not_shown"]["premium_test"] >= 1
    up = R.call_spreads(PUT, _calls(), close=106.0)
    assert up["best"] is None or up["best"]["short_call"] >= 106


def test_thin_quotes_and_thin_open_interest_are_not_shown():
    wide = [{**x, "bid": x["bid"] - 0.6, "ask": x["ask"] + 0.6} for x in _calls()]
    assert R.call_spreads(PUT, wide, close=96.0)["best"] is None
    assert R.call_spreads(PUT, _calls(oi=20), close=96.0)["best"] is None
    unserved = R.call_spreads(PUT, _calls(oi=None), close=96.0)["best"]
    assert unserved and "not served" in unserved["open_interest_note"]


def test_no_premium_on_record_shows_nothing_and_says_why():
    out = R.call_spreads({**PUT, "premium_received": None}, _calls(), close=96.0)
    assert out["best"] is None and "premium received is not on record" in out["note"]


def test_a_long_term_hold_keeps_the_short_call_at_or_above_the_cost_basis():
    out = R.call_spreads({**PUT, "premium_received": 9.0}, _calls(), close=96.0, cost_basis=108.0)
    assert out["best"]["short_call"] >= 108


def test_the_scenario_table_caps_the_spread_at_its_width_and_not_the_put():
    sp = {"short_call": 100.0, "long_call": 105.0, "credit_mid": 1.4}
    rows = {r["at"]: r for r in R.scenarios(PUT, sp, close=96.0)}
    assert rows["5% above the long call"]["call_spread_usd"] == round((1.4 - 5.0) * 200)     # capped at width
    assert rows["at the short call"]["call_spread_usd"] == 280 and rows["at the put strike"]["put_alone_usd"] == 800
    low = rows["stock 10% lower"]                                                               # 86.4
    assert low["put_alone_usd"] == round((4 - 13.6) * 200) and low["put_plus_spread_usd"] == low["put_alone_usd"] + 280


def _df(last, prior):
    c = np.r_[np.full(70, 100.0), prior, last]
    return pd.DataFrame({"close": c}, index=pd.bdate_range("2026-08-03", periods=len(c)))


def _ev():
    return SimpleNamespace(events=[], verified=True, gaps=[])


def test_scan_lists_underwater_puts_only_with_a_spread_or_none_passes_and_flags_the_day():
    rows = [PUT, {**PUT, "symbol": "BBB", "mark": 1.0}, {**PUT, "symbol": "CCC"}]
    bars = {"AAA": _df(98.5, 97.0), "BBB": _df(110.0, 109.0), "CCC": _df(96.0, 99.0)}
    wide = [{**x, "bid": x["bid"] - 0.6, "ask": x["ask"] + 0.6} for x in _calls()]
    out = R.scan("x", "", rows=rows, bars=lambda s: bars[s], events=lambda s, e: _ev(), holds={},
                 chain=lambda s, dte, lo, hi: (_calls() if s == "AAA" else wide, None, "IBKR"), today=date(2026, 12, 11))
    assert out["underwater"] == 2 and out["not_underwater"] == 1 and out["placed_orders"] == 0
    a, c = out["rows"]
    assert a["symbol"] == "AAA" and a["best"] and a["flags"]["green_day"] and len(a["scenarios_at_expiry"]) == 5
    assert a["flags"]["near_20_or_50_day_average"] and out["green_and_passing"] == ["AAA"]
    assert c["status"] == "none passes" and c["flags"]["status"].startswith("wait: red close")


def test_a_dark_chain_is_not_priced_with_its_reason_and_a_missing_holds_list_is_said():
    out = R.scan("x", "", rows=[PUT], bars=lambda s: _df(96.0, 99.0), events=lambda s, e: _ev(), holds={},
                 chain=lambda s, dte, lo, hi: ([], "IBKR: stream never warmed; Yahoo: empty", None), today=date(2026, 12, 11))
    assert out["rows"][0]["status"].startswith("NOT PRICED") and "stream never warmed" in out["rows"][0]["status"]
    assert out["not_priced"] == 1


def test_a_nan_quote_is_not_a_quote():
    legs = _calls() + [{"strike": 102.5, "bid": float("nan"), "ask": 2.2, "open_interest": 500, "expiry": "2027-01-15"}]
    out = R.call_spreads(PUT, legs, close=96.0)
    assert out["best"]["long_call"] == 105.0
    from tradepro_strategies import put_floors as F
    assert not F._two_sided({"bid": float("nan"), "ask": 1.0}) and not F._two_sided({"bid": None, "ask": 1.0})


def test_one_put_that_raises_is_named_on_its_row_and_the_job_and_tool_exist():
    def bars(s):
        if s == "BAD":
            raise RuntimeError("store down")
        return _df(98.5, 97.0)
    out = R.scan("x", "", rows=[PUT, {**PUT, "symbol": "BAD"}], bars=bars, events=lambda s, e: _ev(), holds={},
                 chain=lambda s, dte, lo, hi: (_calls(), None, "IBKR"), today=date(2026, 12, 11))
    st = {r["symbol"]: r["status"] for r in out["rows"]}
    assert st["BAD"].startswith("NOT CHECKED: RuntimeError") and st["AAA"].startswith("a call spread passes")
    import lambda_handler as H
    from tradepro_strategies.mcp import tools as t
    assert "put_repair" in H.JOBS and callable(t.put_repair)


def test_short_calls_already_open_in_the_name_are_shown_on_the_row():
    calls = [{"symbol": "AAA", "qty": -1, "strike": 105, "long_strike": 110, "expiry": "2027-01-15", "structure": "call_spread"},
             {"symbol": "AAA", "qty": 1, "strike": 110, "expiry": "2027-01-15", "structure": "long"}]
    out = R.scan("x", "", rows=[PUT], bars=lambda s: _df(98.5, 97.0), events=lambda s, e: _ev(), holds={}, calls=calls,
                 chain=lambda s, dte, lo, hi: (_calls(), None, "IBKR"), today=date(2026, 12, 11))
    r = out["rows"][0]
    assert r["short_calls_already_open"] == ["1 × 105/110C 2027-01-15 (call_spread)"] and "already open" in r["flags"]["already_has_short_calls"]


def test_cost_bases_come_from_the_statements_share_positions():
    from tradepro_strategies import put_repair as R
    rows = [{"assetCategory": "STK", "symbol": "aaa", "quantity": "300", "costBasisPrice": "41.5"},
            {"assetCategory": "STK", "symbol": "BBB", "quantity": "50", "costBasisPrice": "10"},     # under a contract
            {"assetCategory": "OPT", "symbol": "AAA 270115P00040000", "quantity": "-1", "costBasisPrice": "2"},
            {"assetCategory": "STK", "symbol": "CCC", "quantity": "-200", "costBasisPrice": "9"},    # short shares
            {"assetCategory": "STK", "symbol": "DDD", "quantity": "100", "costBasisPrice": None}]
    assert R.holds_from_statement(rows) == {"AAA": 41.5}


def test_the_lists_rebuild_only_when_the_book_is_newer():
    from tradepro_strategies.cli.live_risk import lists_are_behind
    assert lists_are_behind("2026-12-11", "2026-12-10")
    assert not lists_are_behind("2026-12-11", "2026-12-11")
    assert lists_are_behind("2026-12-11", None) and lists_are_behind(None, "2026-12-11")
