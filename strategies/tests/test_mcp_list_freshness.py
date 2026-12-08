"""Every list tool says how old its list is (4 Dec 2026).

An agent read the swing and momentum lists from 14 Nov as if they were
today's. Both strategies had been stopped that day, and the response gave
no sign of it.
"""
from tradepro_strategies.mcp import tools as t

RETIRED = {"universe": "swing", "label": "latest", "stale": True, "ageSessions": 14, "retired": True,
           "status": "strategy stopped — list not published. Swing was stopped by the owner on 14 Nov 2026.",
           "freshness": {"note": "RETIRED, not today's list."}, "artifact": None}


def test_retired_list_leads_with_stale_and_no_candidates(monkeypatch):
    monkeypatch.setattr(t, "_get", lambda path, **kw: dict(RETIRED))
    for fn in (t.get_swing_candidates, t.get_momentum_candidates):
        r = fn()
        assert list(r)[0] == "stale" and r["stale"] is True
        assert r["age_sessions"] == 14 and r["retired"] is True
        assert "stopped" in r["status"] and r["artifact"] is None


def test_old_api_without_the_field_is_unknown_not_fresh():
    f = t._freshness({"asOfUtc": "2026-11-14T06:40:19Z", "artifact": {}})
    assert f["stale"] is None and "did not report" in f["freshness_note"]


def test_intraday_setups_keeps_symbol_list_and_list_verdict_apart(monkeypatch):
    env = {"stale": False, "ageSessions": 0, "freshness": {"note": "current"},
           "artifact": {"as_of_bar": "x", "stale": ["AAA"], "missing": []}}
    monkeypatch.setattr(t, "_get", lambda path, **kw: env)
    r = t.get_intraday_setups()
    assert r["stale"] is False and r["age_sessions"] == 0
    assert r["stale_symbols"] == ["AAA"]


def test_income_scan_latest_carries_freshness(monkeypatch):
    env = {"asOfUtc": "2026-12-02T14:00:00Z", "stale": True, "ageSessions": 1,
           "freshness": {"note": "STALE: covers 2026-12-02"}, "artifact": {"as_of_utc": "x", "candidates": []}}
    monkeypatch.setattr(t, "_get", lambda path, **kw: env)
    r = t.income_scan("latest")
    assert r["stale"] is True and r["age_sessions"] == 1 and r["freshness_note"].startswith("STALE")


def test_market_movers_names_what_it_left_out(monkeypatch):
    env = {"asOfUtc": "2026-12-08T16:00:00Z", "stale": False, "ageSessions": 0, "freshness": {},
           "artifact": {"session": "2026-12-08", "prev_close_date": "2026-12-07", "scanned": 5, "ranked": 3,
                        "no_bars": ["NB"], "behind": [], "stale_prev_close": [{"symbol": "OLD", "prev_close_date": "2026-11-09"}],
                        "gainers": [{"symbol": "A", "chg_pct": 2.0}, {"symbol": "B", "chg_pct": 1.0}],
                        "losers": [{"symbol": "C", "chg_pct": -1.0}]}}
    monkeypatch.setattr(t, "_get", lambda path, **kw: env)
    r = t.get_market_movers(limit=1)
    assert r["stale"] is False and r["prev_close_date"] == "2026-12-07"
    assert r["not_ranked"] == {"no_bars": ["NB"], "behind": [], "stale_prev_close": [{"symbol": "OLD", "prev_close_date": "2026-11-09"}]}
    assert [g["symbol"] for g in r["gainers"]] == ["A"] and r["placed_orders"] == 0
