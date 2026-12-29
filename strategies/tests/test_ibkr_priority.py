"""First call on the one IBKR session: the live spread run claims it, the intraday harvest stands aside."""
from datetime import datetime, timedelta, timezone

from tradepro_strategies import ibkr_priority as P

NOW = datetime(2026, 12, 29, 18, 5, tzinfo=timezone.utc)


def _claim(minutes, holder="spread-candidates-live"):
    return {"holder": holder, "until_utc": (NOW + timedelta(minutes=minutes)).isoformat()}


def test_a_claim_holds_until_its_end_time_and_not_after():
    assert P.active(_claim(20), NOW) == {"holder": "spread-candidates-live", "until_utc": "2026-12-29T18:25:00+00:00"}
    assert P.active(_claim(-1), NOW) is None
    assert P.active({"value": _claim(20)}, NOW)["holder"] == "spread-candidates-live"      # the settings envelope


def test_a_released_missing_or_unreadable_claim_never_stops_a_harvest():
    for v in (None, {}, "x", {"holder": None, "until_utc": None}, {"holder": "x", "until_utc": "not a time"}):
        assert P.active(v, NOW) is None


def test_a_claim_longer_than_the_limit_is_not_believed():
    assert P.active(_claim(P.MAX_MINUTES + 1), NOW) is None          # a run that died cannot hold the session all day


def test_claim_and_release_write_the_setting_and_never_raise(monkeypatch):
    from tradepro_strategies import income_spreads as I
    wrote = []
    monkeypatch.setattr(I, "_kv_put", lambda base, token, key, value: wrote.append((key, value)))
    assert P.claim("b", "t", "spread-candidates-live", 30, NOW) and P.active(wrote[0][1], NOW)
    assert P.active(wrote[0][1], NOW + timedelta(minutes=31)) is None
    P.release("b", "t", "spread-candidates-live")
    assert wrote[1][0] == P.KEY and P.active(wrote[1][1], NOW) is None

    def boom(*a, **k):
        raise RuntimeError("api down")
    monkeypatch.setattr(I, "_kv_put", boom)
    monkeypatch.setattr(I, "_kv_get", boom)
    assert P.claim("b", "t", "x", 30, NOW) is False and P.held("b", "t", NOW) is None
    P.release("b", "t", "x")
