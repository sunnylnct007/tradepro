"""Covered-call manager (review item 4). Synthetic book."""
from datetime import date

from tradepro_strategies.covered_calls import Lot, assess_call, covered_calls, into_strength, propose_call, settings

TODAY = date(2026, 11, 28)
S = settings({"covered_call": {"min_premium_pct_per_month": 2.0, "delta": [0.20, 0.30]}})


def _legs():
    return [{"strike": 105.0, "bid": 4.9, "ask": 5.1, "delta": 0.35}, {"strike": 110.0, "bid": 3.3, "ask": 3.5, "delta": 0.28},
            {"strike": 115.0, "bid": 1.1, "ask": 1.3, "delta": 0.20}, {"strike": 125.0, "bid": 0.3, "ask": 0.5, "delta": 0.08}]


def test_into_strength_needs_both_up_and_above_vwap():
    assert into_strength({"day_pct": 1.2, "above_vwap": True, "vwap": 99.5})[0] is True
    assert into_strength({"day_pct": 1.2, "above_vwap": False, "vwap": 101})[0] is False
    assert into_strength(None)[0] is False
    closed = into_strength({"day_pct": 1.2, "above_vwap": True, "vwap": 99.5, "live": False, "session": "2026-11-27"})
    assert closed[0] is False and "market closed — last session 2026-11-27" in closed[1]


def test_proposal_picks_the_0_30_delta_call_in_the_band_and_states_the_cap_vs_basis():
    lot = Lot("AAA", 800, cost_basis=130.0, spot=100.0)
    p = propose_call(lot, expiry="2027-01-15", legs=_legs(), intraday={"day_pct": 1.0, "above_vwap": True, "vwap": 99}, events={"events": []},
                     cap_pref=None, s=S, today=TODAY)
    assert p["status"] == "PROPOSE" and p["strike"] == 110.0 and p["delta"] == 0.28
    assert p["keep_free_shares"] == 320 and p["contracts_sellable"] == 4            # 800 − max(300, 40%) = 480 → 4 contracts
    assert "BELOW the 130.00 cost basis" in " ".join(p["why"]) and p["ticket"].startswith("SELL 4 × AAA 2027-01-15 110C")


def test_wait_when_not_into_strength_and_block_when_premium_too_thin():
    lot = Lot("AAA", 400, cost_basis=90.0, spot=100.0)
    w = propose_call(lot, expiry="2027-01-15", legs=_legs(), intraday={"day_pct": -0.8, "above_vwap": False, "vwap": 101}, events=None,
                     cap_pref=None, s=S, today=TODAY)
    assert w["status"] == "WAIT" and "wait for strength" in w["why"][-1]
    thin = [dict(l, bid=0.2, ask=0.3) for l in _legs()]
    b = propose_call(lot, expiry="2027-01-15", legs=thin, intraday={"day_pct": 1.0, "above_vwap": True, "vwap": 99}, events=None,
                     cap_pref=None, s=S, today=TODAY)
    assert b["status"] == "BLOCKED" and "not worth the cap" in b["why"][-1]


def test_owner_cap_preference_and_small_lots():
    lot = Lot("AAA", 400, cost_basis=90.0, spot=100.0)
    c = propose_call(lot, expiry="2027-01-15", legs=_legs(), intraday={"day_pct": 1.0, "above_vwap": True}, events=None,
                     cap_pref=118.0, s=S, today=TODAY)
    assert c["status"] == "BLOCKED" and "owner's cap 118" in c["why"][-1]
    small = propose_call(Lot("BBB", 90, cost_basis=None, spot=50.0), expiry="2027-01-15", legs=_legs(), intraday=None, events=None,
                         cap_pref=None, s=S, today=TODAY)
    assert small["status"] == "NONE"


def test_roll_flags_are_flags_and_the_roll_down_needs_the_fall():
    s = S
    up = assess_call({"strike": 100.0, "credit": 4.0, "mark": 6.0, "delta": 0.55}, spot=98.0, s=s)
    assert up["flag"] == "CALL TESTED" and "delta 0.55" in up["why"] and "not an instruction" in up["why"]
    near = assess_call({"strike": 100.0, "credit": 4.0, "mark": 3.0, "delta": 0.40}, spot=97.0, s=s)
    assert near["flag"] == "CALL TESTED" and "within 5.0% of the 100 strike" in near["why"]
    call = {"strike": 120.0, "credit": 4.0, "mark": 1.5, "delta": 0.12}
    down = assess_call(call, spot=90.0, s=s, fall_pct=14.0)
    assert down["flag"] == "ROLL-DOWN CANDIDATE" and down["captured_pct"] == 62.5 and "14% below its 30-session high" in down["why"]
    # 7 Dec 2026: a call that had only decayed with time read "buy it back"
    decayed = assess_call(call, spot=100.0, s=s, fall_pct=3.0)
    assert decayed["flag"] == "HOLD" and "only 3% below" in decayed["why"]
    unmeasured = assess_call(call, spot=90.0, s=s)
    assert unmeasured["flag"] == "HOLD" and "could not be measured" in unmeasured["why"]
    hold = assess_call({"strike": 120.0, "credit": 4.0, "mark": 3.2, "delta": 0.25}, spot=100.0, s=s)
    assert hold["flag"] == "HOLD"


def test_end_to_end_counts_cover_and_never_places():
    equity = [{"symbol": "AAA", "qty": 800}, {"symbol": "BBB", "qty": 200}]
    calls = [{"symbol": "AAA", "contract": "AAA 270115C00120000", "expiry": "2027-01-15", "strike": 120.0, "qty": -3, "credit": 4.0, "mark": 1.5, "dte": 48}]
    out = covered_calls(equity, calls, kv={"covered_call": {"min_premium_pct_per_month": 2.0}}, spots={"AAA": 100.0, "BBB": 50.0},
                        cost_basis={"AAA": 130.0, "BBB": 40.0}, intraday_for=lambda s: {"day_pct": 1.0, "above_vwap": True, "vwap": 99},
                        legs_for=lambda s, e: _legs(), expiry_for=lambda s: ("2027-01-15", {"events": []}), today=TODAY,
                        fall_for=lambda sym, n: 12.0)
    aaa = next(l for l in out["lots"] if l["symbol"] == "AAA")
    assert aaa["covered_shares"] == 300 and aaa["uncovered_shares"] == 500
    assert out["rolls"][0]["flag"] == "ROLL-DOWN CANDIDATE"
    assert out["counts"]["PROPOSE"] >= 1 and out["placed_orders"] == 0


def test_the_module_cannot_place_orders():
    import inspect
    import tradepro_strategies.covered_calls as M
    src = inspect.getsource(M)
    assert "oms/orders" not in src and "requests." not in src


def test_live_risk_attaches_covered_calls_and_mcp_serves_it(monkeypatch):
    from tradepro_strategies.cli import live_risk as L
    import tradepro_strategies.income_spreads as I
    monkeypatch.setattr(I, "_kv_get", lambda b, t, k: {"covered_call": {"min_premium_pct_per_month": 2.0}})
    monkeypatch.setattr(I, "_expiries", lambda b, t, s: ["2027-01-15", "2027-02-19"])
    # The expiries above are fixed dates, so the clock is too: on the real
    # calendar the January expiry fell under the 25-day minimum on 22 Dec 2026
    # and this test began to fail for every branch.
    import tradepro_strategies.covered_calls as M
    class _Day(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 10)
    monkeypatch.setattr(L, "date", _Day)
    monkeypatch.setattr(M, "date", _Day)
    monkeypatch.setattr(L, "_spots", lambda syms: {s: 100.0 for s in syms})
    import tradepro_strategies.events as E
    class _W:
        def to_dict(self): return {"events": [], "verified": True, "gaps": []}
    monkeypatch.setattr(E, "window_for_contract", lambda sym, exp, api_base: _W())
    class _R:
        status_code = 200
        def json(self): return {"legs": _legs_with_right()}
    monkeypatch.setattr(L.requests, "get", lambda *a, **k: _R())
    import tradepro_strategies.daily_bars as D
    monkeypatch.setattr(D, "load_bars", lambda *a, **k: None)      # no intraday read → WAIT, named
    out = L._covered_calls_for([{"symbol": "AAA", "qty": 800}], [], [{"symbol": "AAA", "quantity": 800, "costBasisPrice": 130.0}], "http://x", "t")
    assert out["version"] == "COVERED_CALLS_V1"
    p = out["proposals"][0]
    assert p["status"] == "WAIT" and p["strike"] == 110.0 and "no intraday read" in p["why"][-1]
    import pathlib
    from tradepro_strategies.mcp import tools as T
    src = (pathlib.Path(T.__file__).parent / "server.py").read_text()
    assert '@instrumented("covered_calls")' in src
    monkeypatch.setattr(T, "_get", lambda path, **k: {"artifact": {"covered_calls": {"counts": {}}}})
    assert T.covered_calls()["ok"] is True and T.covered_calls()["placed_orders"] == 0


def _legs_with_right():
    return [dict(l, right="C") for l in _legs()]


def test_a_call_spread_leg_gets_no_covered_call_advice_and_uses_no_shares():
    from tradepro_strategies import covered_calls as CC
    equity = [{"symbol": "AAA", "qty": 100}]
    calls = [{"symbol": "AAA", "contract": "AAA C", "strike": 420.0, "expiry": "2027-01-15", "dte": 40, "qty": -1,
              "credit": 5.0, "mark": 1.0, "delta": 0.7, "structure": "call_spread", "long_strike": 440.0, "spread_qty": 1.0}]
    out = CC.covered_calls(equity, calls, kv={}, spots={"AAA": 430.0}, cost_basis={}, intraday_for=None, legs_for=None, expiry_for=None)
    leg = out["calls"][0]
    assert leg["flag"] == "SPREAD LEG" and "420/440 call spread" in leg["why"] and leg["covered_by_shares"] is False
    assert out["rolls"] == [] and out["lots"][0]["covered_shares"] == 0


def test_a_failed_expiry_lookup_is_not_reported_as_no_monthly(monkeypatch):
    from datetime import date as _d
    from tradepro_strategies.cli import live_risk as L
    import tradepro_strategies.events as E
    import tradepro_strategies.income_spreads as I
    import tradepro_strategies.trade_fit as F

    class _Today(_d):
        @classmethod
        def today(cls): return cls(2026, 12, 16)

    class _W:
        def to_dict(self): return {"events": []}

    class _Dark:
        status_code = 503
        def json(self): return {}
    monkeypatch.setattr(L, "date", _Today)
    monkeypatch.setattr(I, "_kv_get", lambda b, t, k: {})
    monkeypatch.setattr(I, "_expiries", lambda b, t, s: [])          # the feed is dark
    monkeypatch.setattr(L, "_spots", lambda syms: {s: 100.0 for s in syms})
    monkeypatch.setattr(E, "window_for_contract", lambda sym, exp, api_base: _W())
    monkeypatch.setattr(F, "intraday_read", lambda sym: None)
    monkeypatch.setattr(L.requests, "get", lambda *a, **k: _Dark())
    p = L._covered_calls_for([{"symbol": "AAA", "qty": 100}], [], [], "http://x", "t")["proposals"][0]
    assert p["expiry"] == "2027-01-15" and p["status"] == "BLOCKED"
    assert "no quoted call legs" in p["why"][-1] and "no monthly expiry" not in " ".join(p["why"])
