"""Readiness must test decisions, not file arrival (owner, 24 Dec 2026)."""
from tradepro_strategies import desk_decisions as DD

SESSION = "2026-12-24"
WHY = "30-minute bars: 4 of 5 sessions to 2026-12-24 are complete in the 5-minute store"


def _verdicts(blind=0, rated=26):
    rows = [{"symbol": f"N{i}", "verdict": "NO", "reason": "daily downtrend"} for i in range(rated)]
    rows += [{"symbol": f"B{i}", "verdict": "CANNOT TELL", "reason": WHY} for i in range(blind)]
    return {"bars_as_of": SESSION, "rows": rows}


def _live(status="live", day=SESSION):
    return {"status": status, "session": day, "as_of_utc": f"{day}T15:31:29+00:00",
            "headline": "no live prices at 15:31 UTC: IBKR served no in-session price for the share" if status != "live" else "live: 12 spreads pass"}


def _run(**kw):
    base = dict(verdicts=_verdicts(), live=_live(), levels={}, watch=None, range_of=lambda s: None)
    return {r["key"]: r for r in DD.checks(**{**base, **kw})}


def test_replaying_24_dec_is_red_for_names_rated_and_live_scan_priced():
    out = _run(verdicts=_verdicts(blind=36), live=_live("no live prices"))
    assert out["names_rated"]["status"] == DD.RED and "36 of 62" in out["names_rated"]["reason"]
    assert "36 × 30-minute bars" in out["names_rated"]["reason"] and "B0" in out["names_rated"]["names"]
    assert out["live_scan_priced"]["status"] == DD.RED and "no live prices" in out["live_scan_priced"]["reason"]
    ready, text = DD.headline(list(out.values()))
    assert not ready and text.startswith("NOT READY: Names rated") and "Live scan priced" in text


def test_a_clean_night_is_ready_and_says_what_it_saw():
    rows = list(_run().values())
    assert DD.headline(rows) == (True, "desk checks pass")
    assert "all 26 desk names rated" in rows[0]["reason"]


def test_a_scan_from_an_earlier_session_is_red_and_a_missing_list_is_not_a_pass():
    assert _run(live=_live(day="2026-12-23"))["live_scan_priced"]["status"] == DD.RED
    out = _run(verdicts=None, live=None)
    assert out["names_rated"]["status"] == out["live_scan_priced"]["status"] == DD.UNKNOWN
    assert DD.headline(list(out.values()))[0] is False


def test_a_level_reached_in_the_session_that_is_still_active_is_red():
    levels = {"a": {"symbol": "JNJ", "op": ">=", "level": 256, "status": "active", "set_on": "2026-12-20"},
              "b": {"symbol": "AAPL", "op": "<=", "level": 335, "status": "active", "set_on": "2026-12-20"},
              "c": {"symbol": "OLD", "op": ">=", "level": 1, "status": "fired"}}
    watch = {"last_checked_utc": f"{SESSION}T17:45:00+00:00", "checked_ids": ["a", "b"], "no_quote": []}
    bars = {"JNJ": {"date": SESSION, "high": 256.6, "low": 254.0}, "AAPL": {"date": SESSION, "high": 346.0, "low": 336.0}}
    out = _run(levels=levels, watch=watch, range_of=bars.get)["levels_checked"]
    assert out["status"] == DD.RED and out["names"] == ["JNJ"] and "JNJ >= 256" in out["reason"]
    bars["JNJ"]["high"] = 255.0
    assert _run(levels=levels, watch=watch, range_of=bars.get)["levels_checked"]["status"] == DD.OK


def test_levels_the_watcher_did_not_check_in_the_session_are_red():
    levels = {"a": {"symbol": "JNJ", "op": ">=", "level": 300, "status": "active", "set_on": "2026-12-20"}}
    bars = {"JNJ": {"date": SESSION, "high": 256.6, "low": 254.0}}
    stale = _run(levels=levels, watch={"last_checked_utc": "2026-12-23T20:45:00+00:00"}, range_of=bars.get)["levels_checked"]
    assert stale["status"] == DD.RED and "were not checked in the 2026-12-24 session" in stale["reason"]
    never = _run(levels=levels, watch=None, range_of=bars.get)["levels_checked"]
    assert never["status"] == DD.UNKNOWN and "has not recorded a check yet" in never["reason"]
    no_bar = _run(levels=levels, watch={"last_checked_utc": f"{SESSION}T17:45:00+00:00", "checked_ids": ["a"]},
                  range_of=lambda s: None)["levels_checked"]
    assert no_bar["status"] == DD.UNKNOWN


def test_positions_match_is_not_built_and_does_not_count_as_red_or_as_a_pass():
    row = _run()["positions_match"]
    assert row["status"] == DD.NOT_BUILT and "owner" in row["reason"]


def test_the_email_goes_only_when_a_check_is_red(monkeypatch):
    from tradepro_strategies.cli import desk_decisions as C
    from tradepro_strategies.cli import income_spreads, push_to_api
    monkeypatch.setattr(push_to_api, "load_credentials", lambda: ("http://x", "t"))
    monkeypatch.setattr(income_spreads, "_publish", lambda *a, **k: 0)
    sent = []
    for blind in (0, 36):
        rows = DD.checks(verdicts=_verdicts(blind=blind), live=_live(), levels={}, watch=None, range_of=lambda s: None)
        ready, text = DD.headline(rows)
        monkeypatch.setattr(DD, "read", lambda b, t, rows=rows, ready=ready, text=text: {"ready": ready, "headline": text, "checks": rows})
        assert C.main(["--push"], send=lambda s, b: sent.append(s)) == 0
    assert sent == ["[TradePro] NOT READY — Names rated"]


def test_the_nightly_desk_check_carries_the_same_checks_and_its_verdict_names_them():
    from tradepro_strategies.cli import desk_check as K
    rows = DD.checks(verdicts=_verdicts(blind=36), live=_live(), levels={}, watch=None, range_of=lambda s: None)
    out = K.check_decisions("http://x", "t", read=lambda b, t: {"checks": rows})
    assert [(c.lane, c.status) for c in out] == [("Decision · Names rated", K.BROKEN), ("Decision · Live scan priced", K.OK),
                                                 ("Decision · Levels checked", K.OK)]
    assert K.verdict_of(out).startswith("NOT READY — Names rated")
