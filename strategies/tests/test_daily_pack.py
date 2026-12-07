"""Daily analysis pack (review item 18). Synthetic blocks only."""
from datetime import date, datetime, timezone

from tradepro_strategies import daily_pack as DP

NOW = datetime(2026, 11, 30, 7, 30, tzinfo=timezone.utc)
SESSION = date(2026, 11, 27)

LIVE = {
    "as_of_utc": "2026-11-30T07:20:00+00:00", "report_date": "2026-11-27",
    "exposure": {"net_usd": 1000, "cap_pct": 45, "flags": ["seg is 60% of gross long exposure, past the 45% cap"],
                 "segments": [{"segment": "seg", "share_of_gross_long_pct": 60.0, "over_cap": True}]},
    "stress": {"scenarios": {"base": {}}, "flags": ["hawkish_shock breaches the floor"], "implied_moves": {"QQQ": 2.1},
               "hike_odds": {"available": False}},
    "put_book": {"rows": [
        {"symbol": "AAA", "contract": "AAA 1", "expiry": "2026-12-18", "strike": 100, "policy": "CLOSE", "policy_reason": "earnings",
         "flags": [{"flag": "EARNINGS_INSIDE", "note": "earnings 2026-12-01 — decide by 2026-11-30"}], "floor": {"support": 90.0}},
        {"symbol": "BBB", "contract": "BBB 1", "expiry": "2026-12-18", "strike": 205, "policy": "REPAIR", "policy_reason": "gap",
         "flags": [{"flag": "EARLY_ASSIGNMENT_LIKELY", "note": "$0.40 left"}],
         "owner": {"decision": "ACCEPT", "label": "OWNER: ACCEPT (28 Nov)"}}],
        "cheap_exits_now": [], "cash_calendar": {"month_at_risk": "2027-01", "month_at_risk_after_plan": None},
        "cash_input": {"value_usd": None}, "owner_overrides": 1},
    "covered_calls": {"lots": [{"symbol": "CCC", "shares": 500}], "calls": [],
                      "rolls": [{"symbol": "CCC", "flag": "ROLL-DOWN CANDIDATE", "why": "50% captured"}],
                      "proposals": [{"symbol": "CCC", "status": "WAIT", "ticket": "SELL 2 × CCC"}]},
}
TF = {"as_of_utc": "2026-11-30T07:21:00+00:00", "symbols": {
    "AAA": {"as_of": "2026-11-27", "tech": {"close": 101, "hv30": 0.4}, "best_fit": None, "setups": [{"setup": "short", "label": "short", "blocked": "a short put is open"}], "banner": "No trade"},
    "SPY": {"as_of": "2026-11-27", "tech": {"close": 600, "hv30": 0.15}, "best_fit": "momentum_long", "setups": [{"setup": "momentum_long", "score": 83}], "banner": "Best fit"},
    "OLD": {"as_of": "2026-11-20", "tech": {}, "setups": []}}}
INC = {"as_of_utc": "2026-11-28T13:45:00+00:00", "candidates": [{"symbol": "QQ", "short_strike": 90}], "rejected": [{}, {}]}
MON = {"published_at_utc": "2026-11-27T22:15:00+00:00", "alerts": [{"kind": "TAKE_PROFIT", "symbol": "QQ", "detail": "50%"}],
       "unmonitored": [{"symbol": "SMH", "note": "4-leg not in the ledger"}], "open_spreads": []}


def _pack(**k):
    args = dict(live=LIVE, trade_fit=TF, income_scan=INC, income_monitor=MON, now=NOW, last_session=SESSION, held_first=["AAA"])
    args.update(k)
    return DP.build_pack(**args)


def test_decisions_rank_the_close_first_and_skip_owner_decided_rows():
    p = _pack()
    assert p["decisions"][0]["source"] == "freshness"              # a stale input (OLD's bars) is said first
    whats = [d["what"] for d in p["decisions"] if d["source"] != "freshness"]
    assert whats[0].startswith("CLOSE AAA")
    assert any("decide AAA" in w for w in whats)
    assert not any(w.startswith("CLOSE BBB") for w in whats)            # owner decided — not re-asked
    assert any("BBB 205P can be assigned any day" in w for w in whats)   # but the assignment risk is still said
    assert any("cash short in 2027-01" in w for w in whats) and any("set or refresh cash" in w for w in whats)


def test_every_trigger_names_its_source():
    p = _pack()
    kinds = {(t["source"], t["kind"]) for t in p["triggers"]}
    assert {("exposure", "SECTOR_CAP"), ("stress", "STRESS"), ("put_book", "CLOSE"), ("put_book", "EARNINGS_INSIDE"),
            ("covered_calls", "ROLL-DOWN CANDIDATE"), ("covered_calls", "CALL_WAIT"), ("income_monitor", "TAKE_PROFIT"),
            ("income_monitor", "UNMONITORED")} <= kinds


def test_held_symbols_come_first_and_stale_bars_are_named():
    p = _pack()
    assert p["symbols"][0]["symbol"] == "AAA" and p["symbols"][0]["held"] is True
    bars = next(f for f in p["freshness"] if f["source"] == "daily bars")
    assert bars["stale"] and "OLD (2026-11-20)" in bars["note"]
    assert p["volatility"]["realised_hv30"] == {"SPY": 0.15} and p["volatility"]["index_implied_moves"] == {"QQQ": 2.1}


def test_a_missing_source_is_said_first_never_filled_in():
    p = _pack(income_scan=None, live=dict(LIVE, covered_calls={"error": "chain unreadable"}))
    notes = " ".join(f.get("note") or "" for f in p["freshness"])
    assert "income scan missing" in notes and "covered_calls: chain unreadable" in notes
    assert p["decisions"][0]["source"] == "freshness"
    assert p["income"]["candidates"] == [] and p["counts"]["stale_sources"] >= 2


def test_positions_carry_effective_cost_policy_stop_and_owner():
    row = _pack()["positions"]["short_puts"][1]
    assert row["policy"] == "REPAIR" and row["owner"]["label"] == "OWNER: ACCEPT (28 Nov)"
    assert _pack()["positions"]["short_puts"][0]["stop"] == 90.0


def test_section_and_symbol_access():
    p = _pack()
    assert DP.section(p, "income")["rejected_count"] == 2
    assert DP.section(p, None, "aaa")["symbol"] == "AAA"
    import pytest
    with pytest.raises(KeyError):
        DP.section(p, "nonsense")


def test_the_pack_places_nothing():
    import inspect
    src = inspect.getsource(DP)
    assert _pack()["placed_orders"] == 0 and "requests" not in src and "/orders" not in src


def test_mcp_daily_pack_serves_sections(monkeypatch):
    from tradepro_strategies.mcp import tools as T
    pack = _pack()
    monkeypatch.setattr(T, "_get", lambda path, **k: {"artifact": pack})
    full = T.daily_pack()
    assert full["ok"] and full["counts"]["short_puts"] == 2 and full["stale_sources"]
    assert T.daily_pack("decisions")["pack"][0]["what"].startswith(("CLOSE", "some inputs"))
    assert T.daily_pack(symbol="SPY")["pack"]["best_fit"] == "momentum_long"
    assert T.daily_pack("bogus")["ok"] is False and T.daily_pack(symbol="ZZZ")["ok"] is False


def test_a_weekend_is_not_staleness_but_a_missed_session_is():
    # Monday 07:30: the Friday scan is from the last session — fresh; a Thursday scan is stale
    p = _pack(income_scan=dict(INC, as_of_utc="2026-11-27T16:30:00+00:00"))
    assert not next(f for f in p["freshness"] if f["source"] == "income scan")["stale"]
    p = _pack(income_scan=dict(INC, as_of_utc="2026-11-25T16:30:00+00:00"))
    f = next(f for f in p["freshness"] if f["source"] == "income scan")
    assert f["stale"] and "before the last session 2026-11-27" in f["note"]


def test_stress_flags_are_one_decision():
    p = _pack(live=dict(LIVE, stress=dict(LIVE["stress"], flags=["a", "b", "c"])))
    s = [d for d in p["decisions"] if d["source"] == "stress"]
    assert len(s) == 1 and "3 stress flag(s)" in s[0]["what"] and s[0]["why"] == "a · b · c"
