"""Parked candidate feeds (Nov 2026 review, "cut or park"): off by CONFIG,
revived by a settings change, and the forward record keeps accruing."""
from tradepro_strategies import parked as P
from tradepro_strategies.cli import candidates_digest as D


def test_post_earnings_puts_is_parked_by_default_and_keeps_its_forward_record():
    e = P.resolve("post_earnings_puts", None)
    assert e and e["since"] == "2026-11-29" and e["keep_forward_record"] is True
    assert "does not license funding" in e["reason"]


def test_a_null_kv_entry_revives_it_and_a_kv_entry_can_park_any_feed():
    assert P.resolve("post_earnings_puts", {"post_earnings_puts": None}) is None
    assert P.resolve("wheel", {}) is None
    w = P.resolve("wheel", {"wheel": {"since": "2026-12-01", "reason": "owner"}})
    assert w["reason"] == "owner"
    stop = P.resolve("post_earnings_puts", {"post_earnings_puts": {"keep_forward_record": False}})
    assert stop["keep_forward_record"] is False and stop["since"] == "2026-11-29"   # defaults kept


def test_an_unreadable_switch_keeps_a_default_parked_feed_parked(monkeypatch):
    import tradepro_strategies.income_spreads as I
    monkeypatch.setattr(I, "_kv_get", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    assert P.parked("post_earnings_puts", "http://x", "t") is not None


def test_the_marker_carries_no_candidates_and_says_why():
    m = P.marker("post_earnings_puts", P.DEFAULTS["post_earnings_puts"])
    assert m["parked"] and m["candidates"] == [] and m["candidates_v2"] == []
    assert m["parked_reason"] and m["revive"]


def test_the_digest_leaves_a_parked_feed_out_without_a_problem_line(monkeypatch):
    import requests

    class R:
        status_code = 200
        def __init__(self, a): self.a = a
        def json(self): return {"artifact": self.a}

    def get(url, **k):
        if "post_earnings_puts" in url:
            return R(P.marker("post_earnings_puts", P.DEFAULTS["post_earnings_puts"]))
        return R({"candidates_v2": []})
    monkeypatch.setattr(requests, "get", get)
    rows, problems = D.gather("http://x", None)
    assert rows == [] and not any(p.startswith("Puts") for p in problems)
