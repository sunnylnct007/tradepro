"""The reviewing agent's surface (owner, 28 Nov 2026: "ensure the update
functionality is available to claude for review").

1. Every review capability is REGISTERED on the remote read-only server —
   built for real, not grepped: on 28 Nov a rebase dropped trade_fit's
   @mcp.tool() and a source grep test still passed.
2. The one remote write (set_owner_input) accepts only the display-only owner
   inputs, needs a reason, dates them and logs every change.
"""
from datetime import date, datetime, timezone

import pytest

from tradepro_strategies import owner_inputs as OI

REVIEW_TOOLS = {
    "live_book_exposure", "events_for_contract", "earnings_moves", "put_book", "income_scan",
    "fomc_stress", "covered_calls", "trade_fit", "owner_inputs", "set_owner_input", "daily_pack", "income_monitor",
    "price_levels", "levels_board", "book_risk",
}


@pytest.fixture(scope="module")
def remote_tools():
    from tradepro_strategies.mcp.server import build_server
    return {t.name for t in build_server(read_only=True)._tool_manager.list_tools()}


def test_every_review_capability_is_registered_on_the_remote_surface(remote_tools):
    missing = REVIEW_TOOLS - remote_tools
    assert not missing, f"not callable by the reviewing agent: {sorted(missing)}"


def test_the_remote_surface_still_strips_every_trading_write(remote_tools):
    from tradepro_strategies.mcp.server import MUTATING_TOOLS
    assert not (MUTATING_TOOLS & remote_tools)
    writes = {n for n in remote_tools if n.startswith(("set_", "update_", "apply_", "approve_", "place_", "close_", "flatten_"))}
    assert writes == {"set_owner_input"}


class _KV:
    def __init__(self, init=None):
        self.d = dict(init or {})

    def read(self, k):
        return self.d.get(k)

    def write(self, k, v):
        self.d[k] = v


NOW = datetime(2026, 11, 28, 22, 0, tzinfo=timezone.utc)


def test_cash_is_written_dated_and_logged_without_touching_the_rest():
    kv = _KV({"risk_guardrails": {"cash_reserve_usd": 50_000, "sector_cap_pct": 45}})
    out = OI.apply("cash_available_usd", "120000", reason="from the IBKR cash screen", read=kv.read, write=kv.write,
                   today=date(2026, 11, 28), now=NOW)
    rg = kv.d["risk_guardrails"]
    assert rg["cash_available_usd"] == 120000.0 and rg["cash_available_as_of"] == "2026-11-28"
    assert rg["cash_reserve_usd"] == 50_000 and rg["sector_cap_pct"] == 45          # nothing else changed
    e = kv.d[OI.LOG_KEY]["entries"][-1]
    assert e["old"] is None and e["new"] == 120000.0 and e["reason"] == "from the IBKR cash screen" and e["via"] == "mcp"
    assert out["placed_orders"] == 0


def test_put_override_set_and_clear():
    kv = _KV()
    OI.apply("put_override", "accept", reason="taking assignment", contract="nnn 261218p00205000",
             read=kv.read, write=kv.write, today=date(2026, 11, 28), now=NOW)
    assert kv.d["put_overrides"]["NNN 261218P00205000"]["decision"] == "ACCEPT"
    OI.apply("put_override", "CLEAR", reason="changed my mind", contract="NNN 261218P00205000",
             read=kv.read, write=kv.write, today=date(2026, 11, 29), now=NOW)
    assert kv.d["put_overrides"] == {} and len(kv.d[OI.LOG_KEY]["entries"]) == 2


@pytest.mark.parametrize("field,value,reason,contract,msg", [
    ("income_engine.index_scan_enabled", True, "x", None, "not an owner input"),
    ("cash_available_usd", 1000, "  ", None, "reason is required"),
    ("cash_available_usd", -5, "x", None, "cannot be negative"),
    ("cash_available_usd", "lots", "x", None, "must be a number"),
    ("fomc_hike_odds_pct", 140, "x", None, "between 0 and 100"),
    ("put_override", "SELL", "x", "AAA", "must be one of"),
    ("put_override", "ACCEPT", "x", None, "needs the contract"),
])
def test_refusals_name_the_reason(field, value, reason, contract, msg):
    kv = _KV()
    with pytest.raises(OI.OwnerInputError, match=msg):
        OI.apply(field, value, reason=reason, contract=contract, read=kv.read, write=kv.write)
    assert kv.d == {}                                                              # nothing written


def test_the_module_cannot_place_orders():
    import inspect
    src = inspect.getsource(OI)
    for word in ("place_order", "/orders", "submit", "requests."):
        assert word not in src


def test_mcp_set_owner_input_round_trip(monkeypatch):
    from tradepro_strategies.mcp import tools as T
    store = {"risk_guardrails": {"cash_reserve_usd": 1}}
    monkeypatch.setattr(T, "_kv_value", lambda k: store.get(k))
    monkeypatch.setattr(T, "_kv_store", lambda k, v: store.__setitem__(k, v))
    assert T.set_owner_input("cash_available_usd", 5000, "test")["ok"] is True
    assert store["risk_guardrails"]["cash_available_usd"] == 5000.0
    bad = T.set_owner_input("min_credit_to_width", 0.1, "test")
    assert bad["ok"] is False and "not an owner input" in bad["error"]
    r = T.owner_inputs()
    assert r["ok"] is True and r["cash_available_usd"]["value"] == 5000.0 and r["recent_changes"]


def test_a_missing_block_says_when_the_next_publish_is_due(monkeypatch):
    from datetime import datetime as dt
    from zoneinfo import ZoneInfo
    from tradepro_strategies.mcp import tools as T
    sat = dt(2026, 11, 28, 22, 0, tzinfo=ZoneInfo("Europe/London"))
    assert T._next_live_risk_publish(sat) == "Mon 30 Nov 07:20 London"
    assert T._next_live_risk_publish(dt(2026, 11, 30, 8, 0, tzinfo=ZoneInfo("Europe/London"))) == "Mon 30 Nov 13:30 London"
    monkeypatch.setattr(T, "_get", lambda path, **k: {"artifact": {"as_of_utc": "x"}})
    for fn in (T.covered_calls, T.fomc_stress, T.put_book):
        assert "next live-risk publish" in fn()["error"]


def test_trade_fit_symbol_adds_and_removes_a_watched_name():
    kv = _KV({"trade_fit": {"best_fit_min_score": 70}})
    OI.apply("trade_fit_symbol", "panw", reason="agent found it", read=kv.read, write=kv.write, today=date(2026, 11, 29), now=NOW)
    assert kv.d["trade_fit"]["extra_symbols"] == ["PANW"] and kv.d["trade_fit"]["best_fit_min_score"] == 70
    OI.apply("trade_fit_symbol", "-PANW", reason="done", read=kv.read, write=kv.write, today=date(2026, 11, 30), now=NOW)
    assert kv.d["trade_fit"]["extra_symbols"] == []
    with pytest.raises(OI.OwnerInputError):
        OI.apply("trade_fit_symbol", "not a ticker!", reason="x", read=kv.read, write=kv.write)
