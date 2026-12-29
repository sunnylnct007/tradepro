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


# ── taking turns (29 Dec 2026: the paper spread book ran into the 14:30 spread run) ──


def _waiter(monkeypatch, claims):
    """`claims` is what `held` answers on each look; time moves only when the waiter sleeps."""
    t = [NOW]
    looks = iter(claims)
    monkeypatch.setattr(P, "held", lambda base, token, now=None: next(looks))
    naps = []

    def sleep(s):
        naps.append(s)
        t[0] += timedelta(seconds=s)
    return (lambda me, max_wait_s: P.wait_until_free("b", "t", me, max_wait_s=max_wait_s, sleep=sleep, clock=lambda: t[0])), naps


def test_a_job_waits_for_another_jobs_claim_to_end_and_then_goes():
    import pytest
    mp = pytest.MonkeyPatch()
    try:
        other = {"holder": "spread-candidates-live", "until_utc": "2026-12-29T18:30:00+00:00"}
        wait, naps = _waiter(mp, [other, other, None])
        assert wait("paper-spread-book", 1200) is None and naps == [30, 30]
        wait, naps = _waiter(mp, [{"holder": "paper-spread-book", "until_utc": "x"}])
        assert wait("paper-spread-book", 1200) is None and not naps            # one's own claim never blocks
        wait, naps = _waiter(mp, [other] * 10)
        assert wait("paper-spread-book", 90) == other and naps == [30, 30, 30]  # the wait ran out: go ahead, and say so
    finally:
        mp.undo()


def test_the_paper_spread_book_waits_its_turn_claims_the_session_and_always_releases(monkeypatch):
    from tradepro_strategies.cli import paper_spread_book as C
    events = []
    monkeypatch.setattr(P, "claim", lambda base, token, holder, minutes, now=None: events.append(("claim", holder)) or True)
    monkeypatch.setattr(P, "release", lambda base, token, holder: events.append(("release", holder)) or True)
    in_slot = {"open": True, "close_utc": (NOW + timedelta(minutes=60)).isoformat()}
    monkeypatch.setattr(C, "session_now", lambda now: in_slot)

    def run(api, now, force_slot=False):
        events.append(("run", now))
        raise RuntimeError("chain read failed")

    monkeypatch.setattr(C, "run", run)
    later = NOW + timedelta(minutes=12)
    try:
        C.run_in_turn(None, "b", "t", NOW, force_slot=False, push=True,
                      wait=lambda base, token, me, max_wait_s: events.append(("wait", me)), clock=lambda: later)
    except RuntimeError:
        pass
    assert events == [("wait", "paper-spread-book"), ("claim", "paper-spread-book"), ("run", later), ("release", "paper-spread-book")]

    # outside its slot, or without --push, it neither waits nor claims
    events.clear()
    monkeypatch.setattr(C, "run", lambda api, now, force_slot=False: (0, "not this session's run slot"))
    monkeypatch.setattr(C, "session_now", lambda now: {"open": True, "close_utc": (NOW + timedelta(hours=4)).isoformat()})
    assert C.run_in_turn(None, "b", "t", NOW, force_slot=False, push=True)[1].startswith("not this session")
    monkeypatch.setattr(C, "session_now", lambda now: in_slot)
    C.run_in_turn(None, "b", "t", NOW, force_slot=False, push=False)
    assert events == []
