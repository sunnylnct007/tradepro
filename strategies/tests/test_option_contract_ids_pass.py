"""LIVE_QUOTES_FAST_READ_V1 Part A, step 4: after the nightly capture every owner name's
option contract IDs are confirmed, paced, and a stopped run can be continued."""
from __future__ import annotations

import os

from tradepro_strategies.cli import option_chain_capture as C


def _reply(legs=3, store=0, secdef=3, error=None):
    return {"legs": [{"conId": i} for i in range(legs)], "contractsFromStore": store, "secdefCalls": secdef, "error": error}


def test_every_name_is_asked_for_both_sides_at_both_expiries():
    asked = []

    def ask(sym, right, dte):
        asked.append((sym, right, dte))
        return _reply(store=2, secdef=1)

    r = C.resolve_contracts_pass(["AAA", "BBB"], ask=ask, sleep=lambda s: None)
    assert asked == [(s, right, d) for s in ("AAA", "BBB") for right in "PC" for d in C.CONTRACT_DTES]
    assert (r["requests"], r["contracts"], r["from_store"], r["secdef_calls"]) == (8, 24, 16, 8)
    assert r["failed"] == {} and r["not_asked"] == []


def test_a_name_with_no_contract_is_named_with_ibkrs_reason_and_the_rest_go_on():
    def ask(sym, right, dte):
        return _reply(legs=0, error="AAA has no listed option chain") if sym == "AAA" else _reply()

    r = C.resolve_contracts_pass(["AAA", "BBB"], ask=ask, sleep=lambda s: None)
    assert "no listed option chain" in r["failed"]["AAA"]
    assert "BBB" not in r["failed"]


def test_too_many_requests_waits_once_then_stops_and_names_what_was_not_asked():
    waits = []

    def ask(sym, right, dte):
        return _reply(legs=0, error="secdef/search failed: Too Many Requests") if sym != "AAA" else _reply()

    r = C.resolve_contracts_pass(["AAA", "BBB", "CCC"], ask=ask, sleep=waits.append)
    assert waits.count(C.CONTRACT_RATE_WAIT_S) == 1
    assert r["rate_limited"] == 2
    assert "stopped" in r["failed"]["BBB"]
    assert r["not_asked"] == ["CCC"]


def test_the_time_budget_leaves_the_remaining_names_for_the_next_run():
    t = iter(range(0, 10_000, 100))
    r = C.resolve_contracts_pass(["AAA", "BBB", "CCC"], ask=lambda *a: _reply(), sleep=lambda s: None,
                                 clock=lambda: next(t), budget_s=250)
    assert r["not_asked"] == ["CCC"]


def test_outside_the_cloud_image_nothing_is_asked(monkeypatch):
    monkeypatch.setenv("JOBS_COMMIT", "unknown")
    monkeypatch.setattr(C, "resolve_contracts_pass", lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked")))
    assert C.confirm_contract_ids() == 0


def test_the_capture_asks_ibkr_afresh_and_other_callers_do_not(monkeypatch):
    seen = {}
    monkeypatch.delenv("TRADEPRO_CHAIN_FRESH", raising=False)
    monkeypatch.setattr(C, "_capture", lambda: (seen.setdefault("fresh", os.environ.get("TRADEPRO_CHAIN_FRESH")), False)[0:0] or (2, False))
    assert C.main() == 2
    assert seen["fresh"] == "1"
    assert "TRADEPRO_CHAIN_FRESH" not in os.environ
