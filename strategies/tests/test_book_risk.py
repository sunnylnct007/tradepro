"""Daily book risk check (BOOK_RISK_V1). Every position here is made up."""
from __future__ import annotations

from datetime import date

from tradepro_strategies import book_risk as B
from tradepro_strategies.stress_test import leg_pnl

TODAY = date(2026, 12, 18)
ETF = {"chips": "SMH", "tech": "QQQ"}


def stock(sym, qty, spot, seg):
    return {"contract": sym, "symbol": sym, "kind": "stock", "qty": qty, "spot": spot, "segment": seg,
            "is_hedge": False, "delta_usd": qty * spot, "gamma_usd_per_1pct": 0.0, "iv": None,
            "strike": None, "expiry": None}


def opt(sym, kind, qty, strike, spot, seg, iv=0.6, delta=0.4, expiry="2027-02-19", hedge=False):
    sign = -1 if kind == "put" else 1
    return {"contract": f"{sym} {expiry} {kind[0].upper()}{strike:g}", "symbol": sym, "kind": kind, "qty": qty,
            "spot": spot, "segment": seg, "is_hedge": hedge, "delta_usd": qty * sign * delta * 100 * spot,
            "gamma_usd_per_1pct": 0.0, "iv": iv, "strike": strike, "expiry": expiry}


def book(legs, cap=45.0):
    segs = {}
    for l in legs:
        d = segs.setdefault(l["segment"], {"segment": l["segment"], "long_usd": 0.0, "hedge_usd": 0.0})
        d["hedge_usd" if l["is_hedge"] else "long_usd"] += l["delta_usd"]
    gross = sum(d["long_usd"] for d in segs.values() if d["long_usd"] > 0)
    rows = [{**d, "net_usd": d["long_usd"] + d["hedge_usd"], "gamma_usd_per_1pct": 0.0, "gamma_unknown_legs": 0,
             "share_of_gross_long_pct": d["long_usd"] / gross * 100, "over_cap": d["long_usd"] / gross * 100 > cap}
            for d in segs.values()]
    return {"legs": legs, "segments": rows, "cap_pct": cap}


LEGS = [stock("AAA", 1000, 100.0, "chips"), opt("AAA", "call", -5, 110, 100.0, "chips"),
        opt("BBB", "put", -4, 190, 200.0, "chips"), opt("BBB", "put", 4, 170, 200.0, "chips"),
        stock("CCC", 200, 300.0, "tech"), stock("DDD", 100, 50.0, "staples")]
KW = dict(nav_usd=250_000.0, floor_gbp=170_000.0, gbp_per_usd=0.75, segment_to_etf=ETF, today=TODAY)


def test_raising_volatility_costs_a_short_option_and_leaves_shares_alone():
    put = opt("BBB", "put", -1, 190, 200.0, "chips")
    calm, _ = leg_pnl(put, -10, TODAY, 1.0)
    stressed, _ = leg_pnl(put, -10, TODAY, 1.5)
    assert stressed < calm < 0
    assert leg_pnl(stock("AAA", 10, 100.0, "chips"), -10, TODAY, 1.5)[0] == -100.0


def test_daily_risk_uses_option_volatility_for_the_shares_and_lists_a_name_without_any():
    d = B.daily_risk(book(LEGS), vols={"CCC": 0.30})
    segs = {s["segment"]: s for s in d["segments"]}
    assert set(segs) == {"chips", "tech"}
    assert [g["symbol"] for g in d["gaps"]] == ["DDD"]
    aaa = next(n for n in segs["chips"]["names"] if n["symbol"] == "AAA")
    assert aaa["vol_source"] == "implied" and aaa["net_delta_usd"] == 100_000 - 5 * 0.4 * 100 * 100
    assert segs["tech"]["names"][0]["vol_source"] == "realised"
    assert round(sum(s["share_of_daily_risk_pct"] for s in d["segments"])) == 100


def test_scenarios_move_each_segment_by_its_own_fund_and_test_the_floor():
    rows = {r["scenario"]: r for r in B.scenario_table(book(LEGS), **KW)}
    seg = {s["segment"]: s for s in rows["semis_down_15"]["by_segment"]}
    assert seg["chips"]["move_pct"] == -15 and seg["tech"]["move_pct"] == -7 and seg["staples"]["move_pct"] == 0
    assert seg["tech"]["pnl_usd"] == -4200
    assert rows["like_2022"]["by_segment"][2]["move_pct"] == -10
    assert rows["semis_down_7"]["breaches_floor"] is False and rows["like_2022"]["breaches_floor"] is True
    assert rows["rally"]["pnl_usd"] > 0
    assert rows["semis_down_25"]["nlv_after_gbp"] == round(rows["semis_down_25"]["nlv_after_usd"] * 0.75)


def test_the_breach_point_sits_on_the_floor():
    ex = book(LEGS)
    b = B.breach(ex, shape=B.DEFAULT_SCENARIOS["semis_down_7"], **KW)
    assert b["found"] and b["moves"]["SMH"] < 0
    after, _ = B._nav_after(ex, B.scaled(B.DEFAULT_SCENARIOS["semis_down_7"], b["scale"]), 250_000.0,
                            segment_to_etf=ETF, today=TODAY)
    assert abs(after - 170_000 / 0.75) < 150
    assert B.breach(ex, shape=B.DEFAULT_SCENARIOS["semis_down_7"], **{**KW, "nav_usd": 5_000_000.0})["found"] is False
    assert B.breach(ex, shape=B.DEFAULT_SCENARIOS["semis_down_7"], **{**KW, "nav_usd": None})["available"] is False


def test_shares_are_offered_with_their_calls_and_a_spread_as_one_unit():
    us = {(u["symbol"], u["what"]): u for u in B.units(book(LEGS))}
    assert len(us[("AAA", "shares and the calls written against them")]["legs"]) == 2
    assert len(us[("BBB", "puts expiring 2027-02-19")]["legs"]) == 2


def test_hedges_are_never_offered_as_trims():
    legs = LEGS + [opt("QQQ", "put", 2, 500, 520.0, "tech", hedge=True)]
    assert all(u["symbol"] != "QQQ" for u in B.units(book(legs)))


def test_trims_take_the_put_books_close_first_and_stop_when_the_floor_holds():
    ex = book(LEGS)
    target = B.DEFAULT_SCENARIOS["like_2022"]
    put_contract = LEGS[2]["contract"].upper()
    t = B.trims(ex, target=target, policy_of={put_contract: "CLOSE"},
                unrealised_of={l["contract"].upper(): -500.0 for l in LEGS}, **KW)
    assert t["needed"] and t["trims"][0]["symbol"] == "BBB" and t["trims"][0]["why_here"].startswith("the put book")
    assert t["restores_floor"] and t["trims"][-1]["target_nlv_after_gbp"] >= 170_000
    assert t["placed_orders"] == 0
    calm = B.trims(ex, target=B.DEFAULT_SCENARIOS["rally"], **KW)
    assert calm["needed"] is False and calm["trims"] == []


def test_a_unit_that_books_a_gain_ranks_before_one_that_books_a_loss():
    ex = book([stock("AAA", 1000, 100.0, "chips"), stock("EEE", 1000, 100.0, "chips")])
    t = B.trims(ex, target=B.DEFAULT_SCENARIOS["like_2022"], unrealised_of={"AAA": -9000.0, "EEE": 2000.0},
                **{**KW, "nav_usd": 230_000.0})
    assert [c["symbol"] for c in t["ranked"]] == ["EEE", "AAA"]


def test_removing_legs_rebuilds_the_segment_totals():
    ex = B.without(book(LEGS), {"CCC"})
    assert {s["segment"] for s in ex["segments"]} == {"chips", "staples"}
    assert all(l["contract"] != "CCC" for l in ex["legs"])


def test_the_whole_check_reports_after_trims_and_names_unmapped_segments():
    out = B.book_risk(book(LEGS), vols={"CCC": 0.3}, **KW)
    assert out["version"] == "BOOK_RISK_V1" and out["placed_orders"] == 0
    assert "below the floor" in out["headline"]
    assert out["scenarios_after_trims"] is not None
    before = {r["scenario"]: r for r in out["scenarios"]}[out["trim_target"]]
    after = {r["scenario"]: r for r in out["scenarios_after_trims"]}[out["trim_target"]]
    assert before["breaches_floor"] and after["nlv_after_gbp"] > before["nlv_after_gbp"]
    assert any("staples" in g for g in out["gaps"])
    blind = B.book_risk(book(LEGS), **{**KW, "floor_gbp": None})
    assert blind["headline"].startswith("Floor test not run")


# ── gathering and the MCP tool ──────────────────────────────────────────

def test_a_sector_label_segment_moves_with_its_sector_fund():
    from tradepro_strategies import book_risk_run as R
    ex = {"segments": [{"segment": "Technology"}, {"segment": "chips"}, {"segment": "Odd Label"}]}
    assert R.segment_etfs(ex, {"chips": "SMH"}) == {"chips": "SMH", "Technology": "XLK"}


def test_the_run_reads_settings_and_uses_realised_volatility_only_where_no_option_gives_one(monkeypatch):
    from tradepro_strategies import book_risk_run as R
    monkeypatch.setattr(R, "_kv", lambda base, token, key: (
        {"account_floor_gbp": 170_000, "segment_hedge_etf": ETF} if key == "risk_guardrails"
        else {"fx_gbp_per_usd_fallback": 0.75}))
    asked = []
    art = {"exposure": book(LEGS), "nav_usd": 250_000.0, "nav_source": "test",
           "put_book": {"rows": [{"contract": LEGS[2]["contract"], "policy": "CLOSE"}]},
           "equity": [{"symbol": "AAA", "unrealised": 100.0}]}
    out = R.run(art, "http://api.test", None, vol_for=lambda s: asked.append(s) or 0.25)
    assert sorted(asked) == ["CCC", "DDD"]
    assert out["floor_gbp"] == 170_000 and out["inputs"]["scenarios_source"] == "built-in defaults"
    assert out["daily_risk"]["gaps"] == []
    assert R.run({"exposure": {}}, "http://api.test", None)["error"]


def test_the_tool_is_registered_and_computes_when_the_publish_has_no_block(monkeypatch):
    import pathlib

    from tradepro_strategies import book_risk_run as R
    from tradepro_strategies.mcp import tools as T
    src = (pathlib.Path(T.__file__).parent / "server.py").read_text()
    assert '@instrumented("book_risk")' in src
    art = {"report_date": "2000-01-03", "exposure": book(LEGS), "nav_usd": 250_000.0}
    monkeypatch.setattr(T, "_get", lambda path, *a, **k: {"artifact": art})
    monkeypatch.setattr(R, "run", lambda a, base, token, **k: {"headline": "2 of 5 scenarios", "version": "BOOK_RISK_V1"})
    out = T.book_risk()
    assert list(out)[0] == "headline" and out["headline"].startswith("STALE") and out["headline"].endswith("2 of 5 scenarios")
    assert out["ok"] is True and out["placed_orders"] == 0 and out["_source"].startswith("computed now")
    art["book_risk"] = {"headline": "published", "version": "BOOK_RISK_V1"}
    assert T.book_risk()["_source"].endswith("#book_risk")


def test_the_floor_is_an_owner_input_dated_and_logged():
    import pytest

    from tradepro_strategies import owner_inputs as OI
    store = {"risk_guardrails": {"account_floor_gbp": 1.0, "other": "kept"}}
    out = OI.apply("account_floor_gbp", "1000", reason="owner said so", read=store.get,
                   write=store.__setitem__, today=date(2026, 12, 18))
    assert store["risk_guardrails"] == {"account_floor_gbp": 1000.0, "other": "kept", "account_floor_as_of": "2026-12-18"}
    assert out["changed"]["old"] == 1.0 and store[OI.LOG_KEY]["entries"][-1]["field"] == "account_floor_gbp"
    with pytest.raises(OI.OwnerInputError):
        OI.validate("account_floor_gbp", 0, "x", None)


def test_a_newer_owner_recorded_account_value_replaces_the_published_one():
    from tradepro_strategies import book_risk_run as R
    art = {"nav_usd": 100.0, "as_of_utc": "2026-12-16T13:30:00+00:00", "nav_source": "published"}
    assert R.account_value(art, {"account_value_usd": 250.0, "account_value_as_of": "2026-12-18"})[0] == 250.0
    assert "newer than the published book" in R.account_value(art, {"account_value_usd": 250.0, "account_value_as_of": "2026-12-18"})[1]
    assert R.account_value(art, {"account_value_usd": 250.0, "account_value_as_of": "2026-12-09"}) == (100.0, "published")
    assert R.account_value(art, {}) == (100.0, "published")
    assert R.account_value({}, {})[0] is None
