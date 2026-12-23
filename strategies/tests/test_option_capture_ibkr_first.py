"""The nightly option capture takes IBKR first and Yahoo only as the fallback.

Owner, 5 Dec 2026: "I need our data to be robust and Yahoo only as fallback".
36 of 46 spread candidates were priced off Yahoo because this lane, built when
IBKR served no option field, had never been switched. No network here.
"""
from types import SimpleNamespace as NS

from tradepro_strategies.cli import option_chain_capture as C


def _chain(n_two_sided: int, n_one_sided: int = 0, right: str = "P"):
    q = [NS(strike=100.0 - i, bid=1.0, ask=1.2, iv=0.3, open_interest=10, delta=-0.2) for i in range(n_two_sided)]
    q += [NS(strike=50.0 - i, bid=0.0, ask=0.4, iv=0.5, open_interest=None, delta=-0.02) for i in range(n_one_sided)]
    return NS(symbol="X", spot=100.0, expiry="2027-01-15", puts=q if right == "P" else [], calls=q if right == "C" else [])


def _yahoo(symbol, *, target_dte, rights):
    return [{"symbol": symbol, "right": r, "strike": 95.0, "bid": 1.0, "ask": 1.1, "source": "yfinance_chain"}
            for r in rights], "ok"


def test_a_usable_ibkr_chain_never_touches_yahoo():
    called = []
    ibkr = lambda s, *, target_dte, rights: C.capture_symbol_ibkr(  # noqa: E731
        s, target_dte=target_dte, rights=rights, fetch=lambda sym, **kw: _chain(12, right=kw["right"]))
    rows, status, src = C.capture_symbol_ibkr_first(
        "X", target_dte=35, rights="PC", ibkr=ibkr, yahoo=lambda *a, **k: called.append(1) or ([], "empty"))
    assert status == "ok" and not called
    assert src == {"ibkr": "PC", "yahoo": "", "why": {}}
    assert {r["source"] for r in rows} == {"g3_chain"}
    assert rows[0]["delta"] == -0.2            # IBKR's own greek, not a model


def test_the_strike_window_is_asked_per_right():
    seen = {}
    def fetch(sym, **kw):
        seen[kw["right"]] = (kw["min_pct"], kw["max_pct"], kw["max_strikes"])
        return _chain(12, right=kw["right"])
    C.capture_symbol_ibkr("X", target_dte=35, rights="PC", fetch=fetch)
    assert seen == {"P": (-0.27, 0.05, 40), "C": (-0.05, 0.27, 40)}


def test_only_the_right_ibkr_cannot_serve_falls_back_and_says_why():
    def fetch(sym, **kw):
        return _chain(12, right="P") if kw["right"] == "P" else _chain(2, 5, right="C")
    ibkr = lambda s, *, target_dte, rights: C.capture_symbol_ibkr(s, target_dte=target_dte, rights=rights, fetch=fetch)  # noqa: E731
    rows, status, src = C.capture_symbol_ibkr_first("X", target_dte=35, rights="PC", ibkr=ibkr, yahoo=_yahoo)
    assert status == "ok" and src["ibkr"] == "P" and src["yahoo"] == "C"
    assert "2 of 7 legs" in src["why"]["C"]
    assert {(r["right"], r["source"]) for r in rows} == {("P", "g3_chain"), ("C", "yfinance_chain")}


def test_no_ibkr_chain_falls_back_whole_and_a_yahoo_rate_limit_still_reaches_the_caller():
    ibkr = lambda s, *, target_dte, rights: C.capture_symbol_ibkr(s, target_dte=target_dte, rights=rights, fetch=lambda *a, **k: None)  # noqa: E731
    rows, status, src = C.capture_symbol_ibkr_first("X", target_dte=35, rights="P", ibkr=ibkr, yahoo=_yahoo)
    assert status == "ok" and src["ibkr"] == "" and src["yahoo"] == "P"
    assert src["why"]["P"] == "IBKR returned no chain: no reason given"
    rows, status, _ = C.capture_symbol_ibkr_first("X", target_dte=35, rights="P", ibkr=ibkr,
                                                  yahoo=lambda *a, **k: ([], "rate_limited"))
    assert rows == [] and status == "rate_limited"


def test_an_ibkr_exception_is_a_reason_not_a_crash():
    def boom(*a, **k):
        raise TimeoutError("read timed out")
    rows, why = C.capture_symbol_ibkr("X", target_dte=35, rights="P", fetch=boom)
    assert rows == [] and "read timed out" in why["P"]


def test_a_session_failure_is_named_and_retried_once_after_a_wait(monkeypatch):
    from tradepro_strategies.quant_engine.options import chains_g3 as G
    monkeypatch.setattr(C, "_session_waits", 0)
    calls, waits = [], []

    def down(symbol, **k):
        calls.append(symbol)
        G.LAST_FAIL[symbol] = "months unavailable: IBKR auth backing off after a recent failure (cooldown)"
        return None
    rows, why = C.capture_symbol_ibkr("X", target_dte=35, rights="P", fetch=down, wait=waits.append)
    assert rows == [] and why["P"].startswith("IBKR SESSION DOWN: months unavailable")
    assert len(calls) == 2 and waits == [C.SESSION_WAIT_S]


def test_a_name_without_a_chain_is_not_retried_and_carries_ibkrs_reason(monkeypatch):
    from tradepro_strategies.quant_engine.options import chains_g3 as G
    monkeypatch.setattr(C, "_session_waits", 0)
    calls, waits = [], []

    def none(symbol, **k):
        calls.append(symbol)
        G.LAST_FAIL[symbol] = "months unavailable: none listed"
        return None
    _, why = C.capture_symbol_ibkr("X", target_dte=35, rights="P", fetch=none, wait=waits.append)
    assert why["P"] == "IBKR returned no chain: months unavailable: none listed" and len(calls) == 1 and waits == []


def test_the_run_stops_waiting_after_its_limit(monkeypatch):
    from tradepro_strategies.quant_engine.options import chains_g3 as G
    monkeypatch.setattr(C, "_session_waits", C.MAX_SESSION_WAITS)
    waits = []

    def down(symbol, **k):
        G.LAST_FAIL[symbol] = "chain error: stream never warmed"
        return None
    C.capture_symbol_ibkr("X", target_dte=35, rights="P", fetch=down, wait=waits.append)
    assert waits == []


def _leg(expiry):
    return {"symbol": "X", "expiry": expiry, "strike": 100.0, "right": "P", "bid": 1.0, "ask": 1.1}


def test_the_second_pass_stores_only_an_expiry_the_name_does_not_hold():
    served = {"A": [_leg("2027-01-02")], "B": [_leg("2027-01-15")], "D": []}
    asked, posted = [], []

    def capture(sym, *, target_dte, rights, prefer_monthly):
        asked.append((sym, target_dte, prefer_monthly))
        return served[sym], {}
    out = C.second_expiry_pass(["A", "B", "D"], {"A": {"2027-01-15"}, "B": {"2027-01-15"}, "D": {"2027-01-15"}},
                               capture=capture, post=lambda rows: posted.append(rows) or len(rows))
    assert out == {"asked": 3, "added": 1, "same_expiry": 1, "none": 1, "legs": 1, "stopped_at_budget": False}
    assert posted == [[_leg("2027-01-02")]] and asked[0] == ("A", C.EXTRA_DTES[0], False)


def test_the_second_pass_stops_at_its_budget_and_a_failure_does_not_stop_it():
    ticks = iter([0, 0, 10, 2000, 2000])

    def capture(sym, **k):
        if sym == "A":
            raise RuntimeError("boom")
        return [_leg("2027-01-02")], {}
    out = C.second_expiry_pass(["A", "B", "Z"], {}, capture=capture, post=len, clock=lambda: next(ticks), budget_s=1500)
    assert out["asked"] == 2 and out["added"] == 1 and out["stopped_at_budget"] is True


# ── every captured name holds an expiry the spread list can use (Fix B) ───

def test_a_name_holding_only_a_far_expiry_is_asked_again_and_only_window_rows_are_stored():
    from datetime import date
    session = date(2026, 12, 21)
    held = {"OK": {"2027-01-29"}, "FAR": {"2027-03-19"}, "STILL": {"2027-03-19"}, "ERR": {"2026-12-24"}}
    served = {("FAR", 35): [_leg("2027-03-19")], ("FAR", 21): [_leg("2027-01-15"), _leg("2027-03-19")], ("STILL", 35): [], ("STILL", 21): []}
    asked, posted = [], []

    def capture(sym, *, target_dte, rights, prefer_monthly):
        asked.append((sym, target_dte, prefer_monthly))
        if sym == "ERR":
            raise RuntimeError("boom")
        return served[(sym, target_dte)], {}
    out = C.usable_expiry_pass(held, session, capture=capture, post=lambda rows: posted.append(rows) or len(rows))
    assert out["lacking"] == ["FAR", "STILL", "ERR"] and out["fixed"] == ["FAR"] and out["legs"] == 1
    assert out["no_expiry"] == {"STILL": ["2027-03-19"], "ERR": ["2026-12-24"]}
    assert posted == [[_leg("2027-01-15")]] and ("OK", 35, False) not in asked
    assert asked[:2] == [("FAR", 35, False), ("FAR", 21, False)] and "2027-01-15" in held["FAR"]


def test_the_usable_window_is_14_to_60_days_and_the_pass_names_what_it_could_not_ask():
    from datetime import date
    session = date(2026, 12, 21)
    assert C.lacks_usable_expiry({"2027-01-03", "2027-02-20"}, session)          # 13 and 61 days
    assert not C.lacks_usable_expiry({"2027-01-04"}, session) and not C.lacks_usable_expiry({"2027-02-19"}, session)
    assert C.lacks_usable_expiry(set(), session)
    ticks = iter([0, 0, 2000])
    out = C.usable_expiry_pass({"A": {"2027-03-19"}, "B": set()}, session, capture=lambda *a, **k: ([], {}), post=len,
                               clock=lambda: next(ticks), budget_s=900)
    assert out["not_asked"] == ["B"] and set(out["no_expiry"]) == {"A", "B"}


def test_the_second_pass_records_the_expiry_it_added():
    held = {"A": {"2027-03-19"}}
    C.second_expiry_pass(["A"], held, capture=lambda sym, **k: ([_leg("2027-01-15")], {}), post=len)
    assert held["A"] == {"2027-03-19", "2027-01-15"}
