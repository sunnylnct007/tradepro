"""The pre-trade check warns and never places. Every holding here is invented."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest

from tradepro_strategies import pre_trade as P

TODAY = date(2026, 12, 16)
SESS = [d for d in (date(2026, 12, 1) + timedelta(days=i) for i in range(30)) if d.weekday() < 5 and d != date(2026, 12, 25)]


def leg(sym, kind, qty, expiry=None, strike=None, delta_usd=0.0, spot=100.0):
    return {"symbol": sym, "kind": kind, "qty": float(qty), "expiry": expiry, "strike": strike, "delta_usd": delta_usd, "spot": spot}


def run(text, legs=(), done=(), earnings=None, verified=True, report="2026-12-15", price=100.0, **kw):
    art = {"report_date": report, "nav_usd": 100_000.0, "put_limits": kw.pop("limits", {"new_puts_allowed": True}),
           "exposure": {"legs": list(legs), "gaps": kw.pop("gaps", []), "segments": kw.pop("segments", [])}}

    def ev(sym, end):
        on = (earnings or {}).get(sym)
        return {"verified": verified, "gaps": [] if verified else ["store unreachable"],
                "events": [{"kind": "earnings", "on": on, "scope": sym}] if on and on <= end.isoformat() else []}
    return P.evaluate(P.parse(text), art=art, done=[P.parse(d) for d in done], today=TODAY, sessions=SESS,
                      events_for=ev, price=price, price_source="test", **kw)


def status(out, check):
    return [r["status"] for r in out["checks"] if r["check"] == check]


def test_selling_shares_that_cover_a_call_is_a_stop():
    book = [leg("MU", "stock", 100), leg("MU", "call", -1, "2027-02-19", 120.0)]
    o = run("SELL 25 MU", book)
    assert o["verdict"] == "STOP" and "75 shares against 1 short call" in o["summary"] and "25 shares short" in o["summary"]
    assert run("SELL 25 MU", [leg("MU", "stock", 125), book[1]])["verdict"] == "CLEAR"


def test_trades_already_made_today_count():
    book = [leg("MU", "stock", 125), leg("MU", "call", -1, "2027-02-19", 120.0)]
    assert run("SELL 25 MU", book)["verdict"] == "CLEAR"
    assert run("SELL 25 MU", book, done=["SELL 25 MU"])["verdict"] == "STOP"
    assert run("SELL 25 MU", book, done=["BUY 1 MU 2027-02-19 120C"])["verdict"] == "CLEAR"     # the call was bought back
    assert "NOT included" in run("SELL 25 MU", book)["book_note"]


def test_a_bought_call_covers_only_an_expiry_up_to_its_own():
    short = leg("AMD", "call", -1, "2027-01-15", 120.0)
    assert status(run("SELL 50 AMD", [leg("AMD", "stock", 50), short, leg("AMD", "call", 1, "2027-01-15", 140.0)]), "coverage") == ["CLEAR"]
    assert status(run("SELL 1 AMD", [leg("AMD", "stock", 100), short, leg("AMD", "call", 1, "2026-12-18", 140.0)]), "coverage") == ["STOP"]
    # selling the bought leg of a call spread uncovers the sold one
    assert status(run("SELL 1 AMD 2027-01-15 140C", [short, leg("AMD", "call", 1, "2027-01-15", 140.0)]), "coverage") == ["STOP"]


def test_a_new_call_needs_shares():
    assert status(run("SELL 2 ORCL 2027-01-15 130C", [leg("ORCL", "stock", 100)]), "coverage") == ["STOP"]
    assert status(run("SELL 1 ORCL 2027-01-15 130C", [leg("ORCL", "stock", 100)]), "coverage") == ["CLEAR"]
    assert status(run("SELL 1 ORCL 2027-01-15 130C/140C"), "coverage") == ["CLEAR"]


def test_shorting_a_name_with_short_puts_before_its_leader_reports():
    o = run("SELL 20 STX", [leg("STX", "put", -1, "2027-01-15", 90.0)], earnings={"MU": "2026-12-17"})
    assert o["verdict"] == "STOP" and status(o, "short") == ["STOP"]
    assert any("MU (leads the group) reports on 2026-12-17" in r["why"] for r in o["checks"])
    assert status(run("SELL 20 STX"), "short") == ["CAUTION"]


def test_the_earnings_rule_is_for_new_positions():
    e = {"MU": "2026-12-17"}
    assert run("SELL 10 MU", [leg("MU", "stock", 50)], earnings=e)["verdict"] == "CLEAR"        # a trim
    assert run("BUY 10 MU", [leg("MU", "stock", 50)], earnings=e)["verdict"] == "STOP"
    assert status(run("BUY 10 MU", earnings={"MU": "2026-12-21"}), "earnings") == ["CLEAR"]     # third session out


def test_options_across_earnings_follow_the_owners_rule():
    e = {"CAT": "2027-01-05"}
    assert status(run("SELL 1 CAT 2027-01-15 90P", earnings=e), "earnings") == ["STOP"]         # single put: never
    assert status(run("SELL 1 CAT 2027-01-15 90P/85P", earnings=e), "earnings") == ["CAUTION"]  # spread: a warning
    assert status(run("SELL 1 CAT 2027-01-15 110C", [leg("CAT", "stock", 100)], earnings=e), "earnings") == ["CAUTION"]


def test_what_cannot_be_read_is_never_a_pass():
    assert run("BUY 10 ORCL", verified=False)["verdict"] == "CANNOT TELL"
    old = run("SELL 10 ORCL", [leg("ORCL", "stock", 50)], report="2026-12-11")
    assert old["verdict"] == "CANNOT TELL" and "2026-12-11" in old["summary"]
    assert run("SELL 10 ORCL", [leg("ORCL", "stock", 50)], gaps=["ORCL 270115C00130000: no delta"])["verdict"] == "CANNOT TELL"
    assert status(run("BUY 10 ORCL", price=None), "group exposure") == ["CANNOT TELL"]


def test_limits_and_crowding_warn_but_do_not_stop():
    o = run("SELL 1 AMD 2027-01-15 90P", [leg("NVDA", "stock", 280, delta_usd=28_000)],
            limits={"new_puts_allowed": False, "detail": "over your short-put limits"})
    assert o["verdict"] == "CAUTION" and status(o, "put limits") == ["CAUTION"] and status(o, "group exposure") == ["CAUTION"]
    assert "28% to 31%" in next(r["why"] for r in o["checks"] if r["check"] == "group exposure")
    assert status(run("BUY 10 AMD"), "group exposure") == ["CLEAR"]


def test_adding_to_a_sector_over_its_cap_warns():
    seg = [{"segment": "chips", "names": ["NVDA"], "share_of_gross_long_pct": 60.0, "over_cap": True}]
    o = run("BUY 10 NVDA", segments=seg)
    assert o["verdict"] == "CAUTION" and "60% of your long exposure" in o["summary"]
    assert status(run("SELL 10 NVDA", [leg("NVDA", "stock", 50)], segments=seg), "sector cap") == []
    assert status(run("SELL 1 NVDA 2027-01-15 90P/85P", segments=seg), "sector cap") == ["CAUTION"]


def test_selling_over_a_third_in_a_day_warns_and_counts_earlier_sales():
    book = [leg("ABC", "stock", 90)]
    assert status(run("SELL 30 ABC", book), "trim size") == ["CLEAR"]
    o = run("SELL 30 ABC", book, done=["SELL 10 ABC"])
    assert o["verdict"] == "CAUTION" and "40 of the 90 shares" in o["summary"] and "33% at a time" in o["summary"]
    assert status(run("BUY 30 ABC", book), "trim size") == []
    assert status(run("SELL 30 ABC"), "trim size") == []                                    # nothing held: the short check speaks


def test_size_at_the_stop():
    assert status(run("BUY 100 ORCL", stop=95.0), "size") == ["CLEAR"]        # $500 = £395
    assert status(run("BUY 100 ORCL", stop=90.0), "size") == ["CAUTION"]
    assert "wrong side" in next(r["why"] for r in run("BUY 100 ORCL", stop=105.0)["checks"] if r["check"] == "size")


@pytest.mark.parametrize("bad", ["", "SELL MU", "TRIM 25 MU", "SELL 0 MU", "SELL 1 MU 900C", "SELL 1 MU 2027-02-19 900C/950P", "SELL 1 MU 2027-13-40 900C"])
def test_an_unclear_trade_is_refused(bad):
    with pytest.raises(ValueError):
        P.parse(bad)


def test_the_mcp_tool_never_turns_an_error_into_a_pass(monkeypatch):
    from tradepro_strategies.mcp import tools as T
    monkeypatch.setattr(P, "check", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("API down")))
    o = T.pre_trade_check("SELL 25 MU")
    assert o["verdict"] == "CANNOT TELL" and o["placed_orders"] == 0
    assert '@instrumented("pre_trade_check")' in (Path(T.__file__).parent / "server.py").read_text()


# ── December 2026 gates (docs/LIVE_BOOK_LESSONS_2026_12.md) ────────────────────

def desk(trend, verdict="WAIT", reason="no setup", highs=(110.0,), high3=112.0, close=100.0):
    return {"verdict": verdict, "reason": reason, "close": close, "verify": {"trend": trend},
            "evidence": {"daily_swing_highs": [{"price": h} for h in highs], "range_3m": {"high": high3}}}


def test_a_stock_purchase_in_a_daily_downtrend_is_a_stop():
    o = run("BUY 10 ORCL", desk=desk("Down", "NO", "daily downtrend: highs 120.00 → 110.00, lows 100.00 → 95.00"))
    assert o["verdict"] == "STOP" and o["stop_is_final"] and "no purchase in a daily downtrend" in o["summary"]
    assert status(run("BUY 10 ORCL", desk=desk("Mixed")), "daily structure") == ["CLEAR"]
    assert status(run("BUY 10 ORCL", desk={"error": "bars not read"}), "daily structure") == ["CANNOT TELL"]
    assert status(run("SELL 10 ORCL", [leg("ORCL", "stock", 100)], desk=desk("Down")), "daily structure") == []


def test_a_short_call_in_a_daily_uptrend_is_a_stop_unless_at_resistance_and_covered_by_shares():
    spread, shares = "SELL 1 MU 2027-02-19 120C/130C", [leg("MU", "stock", 100)]
    far = run(spread, shares, desk=desk("Up"), price=100.0)                      # 100 is 9% below 110: not at resistance
    assert status(far, "daily structure") == ["STOP"] and "caps the upside" in far["summary"]
    assert status(run(spread, shares, desk=desk("Up"), price=109.0), "daily structure") == ["CLEAR"]
    bare = run(spread, [], desk=desk("Up"), price=109.0)                          # the bought call is not cover here
    assert status(bare, "daily structure") == ["STOP"] and "do not cover" in bare["summary"]
    assert status(run(spread, shares, desk=desk("Up"), price=113.0), "daily structure") == ["STOP"]      # above the high: a breakout
    assert status(run(spread, shares, desk=desk("Mixed"), price=100.0), "daily structure") == ["CLEAR"]
    assert status(run(spread, shares, desk=desk("Up"), price=109.0, report="2026-11-01"), "daily structure") == ["CANNOT TELL"]


def test_a_report_in_the_last_five_sessions_is_a_caution():
    def back(on, verified=True):
        return lambda sym, start: {"verified": verified, "gaps": [] if verified else ["store unreachable"],
                                   "events": [{"kind": "earnings", "on": on, "scope": sym}] if on else []}
    o = run("BUY 10 ORCL", events_back=back("2026-12-15"))
    assert "CAUTION" in status(o, "earnings") and "reported on 2026-12-15, 1 session(s) ago" in o["summary"]
    assert "earnings reaction, not a dip" in o["summary"]
    assert status(run("BUY 10 ORCL", events_back=back("2026-12-01")), "earnings") == ["CLEAR", "CLEAR"]   # 11 sessions ago
    assert "CANNOT TELL" in status(run("BUY 10 ORCL", events_back=back(None, verified=False)), "earnings")
    assert "CAUTION" not in status(run("SELL 10 ORCL", [leg("ORCL", "stock", 100)], events_back=back("2026-12-15")), "earnings")


def test_purpose_is_required_for_a_trade_that_opens():
    o = run("BUY 10 ORCL", purpose="")
    assert o["verdict"] == "CANNOT TELL" and "purpose=hedge" in o["summary"]
    assert status(run("SELL 10 ORCL", [leg("ORCL", "stock", 100)], purpose=""), "purpose") == []
    assert status(run("BUY 10 ORCL"), "purpose") == []                               # not asked: the old callers


def test_a_hedge_is_a_bought_put_structure_on_a_green_day():
    green, red, crash = ({"symbol": "SPY", "change_pct": x} for x in (0.4, -0.6, -2.3))
    assert status(run("BUY 1 SPY 2027-02-19 600P", purpose="hedge", index=green), "purpose") == ["CLEAR"]
    assert status(run("BUY 1 SPY 2027-02-19 600P/560P", purpose="hedge", index=green), "purpose") == ["CLEAR"]
    assert status(run("BUY 1 SPY 2027-02-19 600P", purpose="hedge", index=red), "purpose") == ["CAUTION"]
    o = run("BUY 1 SPY 2027-02-19 600P", purpose="hedge", index=crash)
    assert status(o, "purpose") == ["STOP"] and "No new hedge after a -2% day" in o["summary"]
    assert status(run("BUY 1 SPY 2027-02-19 600P", purpose="hedge"), "purpose") == ["CANNOT TELL"]
    for not_a_hedge in ("SELL 1 SPY 2027-02-19 700C/720C", "SELL 1 SPY 2027-02-19 600P/560P", "BUY 1 SPY 2027-02-19 700C", "BUY 10 SPY"):
        assert status(run(not_a_hedge, purpose="hedge", index=green), "purpose") == ["STOP"], not_a_hedge


def test_a_bet_needs_a_desk_buy_or_a_passing_spread_check():
    assert status(run("BUY 10 ORCL", purpose="bet", desk=desk("Up", "BUY", "uptrend pullback")), "purpose") == ["CLEAR"]
    o = run("BUY 10 ORCL", purpose="bet", desk=desk("Mixed", "WAIT", "too extended"))
    assert status(o, "purpose") == ["STOP"] and "The desk says WAIT: too extended" in o["summary"]
    assert status(run("BUY 10 ORCL", purpose="bet", desk={"error": "not read"}), "purpose") == ["CANNOT TELL"]
    put_credit = "SELL 1 AMD 2027-01-15 400P/380P"
    assert status(run(put_credit, purpose="bet", spread={"ok": True, "verdict": "PASS"}), "purpose") == ["CLEAR"]
    f = run(put_credit, purpose="bet", spread={"ok": True, "verdict": "FAIL", "reasons": ["credit is 8% of width"]})
    assert status(f, "purpose") == ["STOP"] and "credit is 8% of width" in f["summary"]
    assert status(run(put_credit, purpose="bet"), "purpose") == ["CANNOT TELL"]
    assert status(run("BUY 1 AMD 2027-01-15 400P", purpose="bet"), "purpose") == ["CAUTION"]


def test_only_a_stop_with_a_reason_is_logged_as_an_override():
    stop = run("BUY 10 ORCL", desk=desk("Down", "NO", "daily downtrend"))
    log, block = P.override_log([{"on": "2026-12-02", "trade": "X", "reason": "r"}, {"on": "2026-11-30", "trade": "Y", "reason": "r"}],
                                stop, "  earnings were   good ", TODAY)
    assert block["overrides_this_month"] == 2 and block["override_logged"]["reason"] == "earnings were good"
    assert log[-1]["on"] == "2026-12-16" and log[-1]["trade"] == "BUY 10 ORCL" and log[-1]["stops"]
    log2, b2 = P.override_log([], stop, "", TODAY)
    assert log2 == [] and b2 == {"overrides_this_month": 0}
    log3, b3 = P.override_log([], run("BUY 10 ORCL"), "a reason", TODAY)
    assert log3 == [] and "nothing to override" in b3["override_not_logged"]


def test_the_module_cannot_place_orders():
    src = Path(P.__file__).read_text()
    assert "/api/oms" not in src and "requests.post" not in src and "requests.put" not in src
    log = (Path(P.__file__).parent / "pre_trade_overrides.py").read_text()          # writes one settings key, nothing else
    assert "/api/oms" not in log and "/integrations/" not in log and log.count("/api/") == log.count("/api/settings-kv") == 3
