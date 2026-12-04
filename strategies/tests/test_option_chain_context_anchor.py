"""get_option_chain_context: a past anchor_date reads the chain AS CAPTURED then."""
import datetime as dt

from tradepro_strategies.cli import preearnings_watch as W
from tradepro_strategies.mcp import tools as T


class _R:
    status_code = 200

    def __init__(self, body):
        self._b = body

    def json(self):
        return self._b


def _legs(day, spot):
    exp = (dt.date.fromisoformat(day) + dt.timedelta(days=30)).isoformat()
    return [{"capture_date": day, "expiry": exp, "strike": spot, "right": r, "bid": 4.0, "ask": 4.2,
             "iv": 0.3, "delta": d, "open_interest": 10, "spot": spot} for r, d in (("P", -0.5), ("C", 0.5))]


def test_past_anchor_reads_that_days_capture(monkeypatch):
    today = dt.date.today()
    old, new = (today - dt.timedelta(days=20)).isoformat(), today.isoformat()
    asked = {}

    def fake_get(url, headers=None, params=None, timeout=None):
        asked["days"] = params["days"]
        return _R({"quotes": _legs(new, 200.0) + _legs(old, 150.0)})

    import requests
    monkeypatch.setattr(requests, "get", fake_get)
    monkeypatch.setattr(W, "_confirmed_print", lambda *a: [])
    out = T.get_option_chain_context("XYZ", anchor_date=old)
    assert out["capture_date"] == old and out["spot"] == 150.0
    assert asked["days"] >= 20 and out["anchor_meaning"].startswith("chain as captured")
    latest = T.get_option_chain_context("XYZ")
    assert latest["capture_date"] == new and asked["days"] == 4


def test_bad_anchor_is_refused_not_ignored():
    assert "error" in T.get_option_chain_context("XYZ", anchor_date="last tuesday")
