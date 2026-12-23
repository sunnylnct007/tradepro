"""Floors for short puts carrying earnings — synthetic positions only."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pandas as pd

from tradepro_strategies import put_floors as F


def _legs():
    # strike: (bid, ask)
    q = {100: (9.8, 10.2), 95: (7.0, 7.4), 90: (4.8, 5.2), 85: (3.0, 3.4), 80: (1.8, 2.2), 75: (0.9, 1.3), 70: (0.4, 0.8)}
    return [{"strike": k, "bid": b, "ask": a} for k, (b, a) in q.items()]


PUT = {"strike": 100, "qty": -2, "premium_received": 8.0}


def test_the_three_choices_and_their_arithmetic():
    out = F.floors_for(PUT, _legs(), close=104.0, support=91.0)
    by = {c["floor_strike"]: c for c in out["choices"]}
    assert set(by) == {90.0, 85.0, 75.0}                       # (a) ≤ 91 → 90; (b) 15% under → 85; (c) ask ≤ 2.00 → 75
    assert "(c)" in by[75.0]["why_this_strike"]
    assert "(a)" in by[90.0]["why_this_strike"] and "(b)" in by[85.0]["why_this_strike"]
    c = by[85.0]
    assert c["cost_ask"] == 3.4 and c["cost_usd"] == 680 and c["cost_share_of_premium"] == 0.425
    assert out["max_loss_before_usd"] == (100 - 8) * 200
    assert c["max_loss_after_usd"] == round((100 - 85 - 8 + 3.4) * 200)
    # −35%: stock 67.6. before = 8 − 32.4 = −24.4; after = 8 − 3.4 − 32.4 + 17.4 = −10.4
    assert out["pnl_before_usd"]["-35%"] == round(-24.4 * 200) and c["pnl_after_usd"]["-35%"] == round(-10.4 * 200)
    assert c["loss_removed_at_-35%_usd"] == 2800 and c["cost_per_usd_of_loss_removed"] == round(680 / 2800, 3)


def test_choice_c_is_the_highest_strike_within_a_quarter_of_the_premium():
    out = F.floors_for({**PUT, "premium_received": 8.8}, _legs(), close=104.0, support=None)
    c = [x for x in out["choices"] if "(c)" in x["why_this_strike"]]
    assert c and c[0]["floor_strike"] == 80.0 and c[0]["cost_ask"] <= 0.25 * 8.8


def test_the_same_strike_chosen_twice_is_one_row_with_both_reasons():
    out = F.floors_for(PUT, _legs(), close=104.0, support=86.0)
    assert [c["floor_strike"] for c in out["choices"]].count(85.0) == 1
    c = [x for x in out["choices"] if x["floor_strike"] == 85.0][0]
    assert "(a)" in c["why_this_strike"] and "(b)" in c["why_this_strike"]


def test_close_outright_is_a_row_and_a_floor_under_the_gap_price_says_it_removes_nothing():
    out = F.floors_for(PUT, _legs(), close=120.0, support=71.0)
    assert out["close_outright"]["buy_back_ask"] == 10.2 and out["close_outright"]["realised_pnl_usd"] == round((8 - 10.2) * 200)
    low = [c for c in out["choices"] if c["floor_strike"] == 70.0][0]      # −35% of 120 is 78: a 70 floor is untouched
    assert low["loss_removed_at_-35%_usd"] <= 0 and low["cost_per_usd_of_loss_removed"] is None and low["note"]


def test_no_quotes_is_said_not_priced_as_free():
    out = F.floors_for(PUT, [{"strike": 90, "bid": None, "ask": None}], close=104.0, support=91.0)
    assert out["choices"] == [] and any("no two-sided" in n for n in out["notes"])


def test_timing_ready_on_green_wait_on_red_and_do_it_today_inside_the_deadline():
    t = date(2026, 12, 11)
    assert F.timing(green=True, earnings_on=date(2027, 2, 23), today=t)["status"] == "ready"
    assert F.timing(green=False, earnings_on=date(2027, 2, 23), today=t)["status"] == "wait"
    d = F.timing(green=False, earnings_on=date(2026, 12, 23), today=t)
    assert d["status"] == "do it today" and d["deadline"] and d["sessions_to_earnings"] == 8


def _ev(on, estimated=True, verified=True):
    e = SimpleNamespace(kind="earnings", on=on, estimated=estimated, source="estimated_from_last_report")
    return SimpleNamespace(events=[e] if on else [], verified=verified, gaps=[] if verified else ["earnings store unreachable"])


def test_scan_lists_only_puts_with_earnings_inside_and_names_what_it_could_not_check():
    rows = [
        {"symbol": "AAA", "expiry": "2027-03-19", "strike": 100, "qty": -2, "dte": 98, "premium_received": 8.0, "structure": "naked"},
        {"symbol": "BBB", "expiry": "2027-01-15", "strike": 50, "qty": -1, "dte": 35, "premium_received": 2.0, "structure": "naked"},
        {"symbol": "CCC", "expiry": "2027-03-19", "strike": 60, "qty": -1, "dte": 98, "premium_received": 2.0, "structure": "naked"},
        {"symbol": "DDD", "expiry": "2027-03-19", "strike": 60, "qty": -1, "dte": 98, "premium_received": 2.0,
         "structure": "credit_spread", "long_strike": 50},
        {"symbol": "SPY", "expiry": "2027-03-19", "strike": 600, "qty": -1, "dte": 98, "premium_received": 9.0, "structure": "naked"},
    ]
    ev = {"AAA": _ev(date(2027, 2, 23)), "BBB": _ev(None), "CCC": _ev(None, verified=False), "DDD": _ev(date(2027, 2, 20))}
    idx = pd.bdate_range("2026-08-01", periods=90)
    df = pd.DataFrame({"close": [110.0] * 60 + [91.0] + [103.0] * 28 + [104.0]}, index=idx)
    legs = [{**q, "expiry": "2027-03-19"} for q in _legs()] + [{"strike": 85, "bid": 1, "ask": 2, "expiry": "2027-02-19"}]
    out = F.scan("x", "", rows=rows, events=lambda s, e: ev[s], bars=lambda s: df,
                 chain=lambda s, dte, lo, hi: (legs, None, "IBKR"), today=date(2026, 12, 11))
    assert [r["symbol"] for r in out["rows"]] == ["AAA", "DDD"] and out["placed_orders"] == 0
    a = out["rows"][0]
    assert a["quote_source"] == "IBKR"
    assert a["status"] == "priced" and a["earnings"]["estimated"] and a["timing"]["status"] == "ready"
    assert {c["floor_strike"] for c in a["choices"]} == {90.0, 85.0, 75.0}
    assert out["rows"][1]["already_floored_at"] == 50
    n = out["not_listed"]
    assert n["no_earnings_inside"] == 1 and n["fund"] == 1 and n["earnings_not_checked"] == ["CCC 2027-03-19: earnings store unreachable"]


def test_a_dark_chain_is_not_priced_with_the_reason():
    rows = [{"symbol": "AAA", "expiry": "2027-03-19", "strike": 100, "qty": -1, "dte": 98, "premium_received": 8.0, "structure": "naked"}]
    idx = pd.bdate_range("2026-08-01", periods=90)
    df = pd.DataFrame({"close": [100.0] * 90}, index=idx)
    out = F.scan("x", "", rows=rows, events=lambda s, e: _ev(date(2027, 2, 23)), bars=lambda s: df,
                 chain=lambda s, dte, lo, hi: ([], "IBKR SESSION DOWN: stream never warmed", None), today=date(2026, 12, 11))
    assert out["rows"][0]["status"].startswith("NOT PRICED") and "stream never warmed" in out["rows"][0]["status"]


def test_a_failing_follow_up_is_named_and_returns_1(monkeypatch, capsys):
    from tradepro_strategies.cli import put_floors as cli, spread_candidates as sc

    def boom(argv):
        raise RuntimeError("chain down")
    monkeypatch.setattr(cli, "main", boom)
    from tradepro_strategies.cli import put_repair as rep
    ran = []
    monkeypatch.setattr(rep, "main", lambda argv: ran.append(argv) or 0)
    from tradepro_strategies.cli import core_candidates as core
    core_ran = []
    monkeypatch.setattr(core, "main", lambda argv: core_ran.append(argv) or 0)
    from tradepro_strategies.cli import trade_list as tl
    tl_ran = []
    monkeypatch.setattr(tl, "main", lambda argv: tl_ran.append(argv) or 0)
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    assert sc.follow_ups() == 1 and "FOLLOW-UP FAILED — put floors" in capsys.readouterr().out
    assert ran == [["--push"]]                                  # the other list still ran
    monkeypatch.setattr(cli, "main", lambda argv: 0)
    assert sc.follow_ups() == 0
    assert core_ran[-1] == ["--push", "--budget-seconds", "240"]   # last, and on a time budget
    assert tl_ran == [["--push"], ["--push"]]                      # the trade list is built first, off Lambda
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "tradepro-jobs")
    assert sc.follow_ups() == 0 and len(tl_ran) == 2               # Lambda is near its time limit: not built there


def test_the_tool_is_registered_and_the_job_exists():
    import lambda_handler as H
    from tradepro_strategies.mcp import tools as t
    assert "put_floors" in H.JOBS and callable(t.put_floors)


def test_ibkr_first_yahoo_named_and_a_dark_session_is_not_asked_fifteen_times():
    asked = []

    def dark(sym, **kw):
        asked.append(sym)
        return [], {"P": "IBKR SESSION DOWN: chain error: could not read spot — the stream never warmed"}
    yq = [{"strike": 90, "bid": 1.0, "ask": 1.2}]
    F.reset_chain_state()
    for s in ("A", "B", "C", "D"):
        legs, why, src = F.read_chain(s, 30, "P", -0.4, 0.0, ibkr=dark, yahoo=lambda sym, **kw: (yq, "ok"))
        assert legs == yq and src.startswith("YAHOO fallback") and "IBKR" in src
    assert asked == ["A", "B"] and "not asked: IBKR was dark" in src
    F.reset_chain_state()
    ok = [{"strike": 90, "bid": 1.0, "ask": 1.1}]
    assert F.read_chain("A", 30, "P", -0.4, 0.0, ibkr=lambda sym, **kw: (ok, {}), yahoo=None) == (ok, None, "IBKR")
    legs, why, src = F.read_chain("A", 30, "P", -0.4, 0.0, ibkr=lambda sym, **kw: ([], {"P": "IBKR quoted both sides on 0 of 9 legs"}),
                                  yahoo=lambda sym, **kw: ([], "empty"))
    assert legs == [] and src is None and "Yahoo: empty" in why
