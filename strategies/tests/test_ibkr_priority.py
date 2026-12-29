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


class _Resp:
    def __init__(self, code):
        self.status_code = code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def test_the_first_claim_creates_the_setting_because_put_only_updates_one_that_exists(monkeypatch):
    """29 Dec 2026: every claim was lost. PUT answered 404 for the new key and the error was swallowed."""
    import requests
    store, calls = {}, []

    def put(url, json=None, **kw):
        calls.append("PUT")
        if P.KEY not in store:
            return _Resp(404)
        store[P.KEY] = json
        return _Resp(200)

    def post(url, json=None, **kw):
        calls.append("POST")
        assert json["key"] == P.KEY and url.endswith("/api/settings-kv/")
        store[P.KEY] = json["value"]
        return _Resp(200)

    monkeypatch.setattr(requests, "put", put)
    monkeypatch.setattr(requests, "post", post)
    assert P.claim("http://b", "t", "spread-candidates-live", 30, NOW) and calls == ["PUT", "POST"]
    assert P.active(store[P.KEY], NOW)["holder"] == "spread-candidates-live"
    assert P.active(store[P.KEY], NOW + timedelta(minutes=31)) is None
    assert P.release("http://b", "t", "spread-candidates-live") and calls[2:] == ["PUT"]
    assert P.active(store[P.KEY], NOW) is None


def test_a_claim_that_cannot_be_written_says_so_and_never_raises(monkeypatch):
    import requests
    from tradepro_strategies import income_spreads as I

    def boom(*a, **k):
        raise RuntimeError("api down")
    monkeypatch.setattr(requests, "put", boom)
    monkeypatch.setattr(I, "_kv_get", boom)
    assert P.claim("b", "t", "x", 30, NOW) is False and P.release("b", "t", "x") is False
    assert P.held("b", "t", NOW) is None
