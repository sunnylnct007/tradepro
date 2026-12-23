"""MCP tools over the IBKR headline store: read one name, read the job's
status, and leave a read request (refused inside the US session window)."""
from datetime import datetime, timezone

from tradepro_strategies.mcp import tools as T

STATUS = {"request": "pending", "requestedAtUtc": "2026-12-22T09:04:14+00:00", "requestLivesMinutes": 20,
          "lastRun": {"finishedAtUtc": "2026-12-22T09:00:00+00:00", "ok": True,
                      "detail": "stored: 2 names, 9 headlines", "names": 2, "headlines": 9}}


def test_headlines_for_a_name(monkeypatch):
    seen = {}

    def get(path, params=None, **k):
        if "news-scores" in path:
            return {"ok": True, "items": []}
        seen["path"], seen["params"] = path, params
        return {"ok": True, "route": "gateway", "account": "PAPER", "readAtUtc": "2026-12-22T12:30:04+00:00",
                "note": "read over the Gateway",
                "items": [{"id": "DJ-N$1", "sourceCode": "DJ-N", "provider": "Dow Jones", "headline": "H1",
                           "publishedAt": "2026-12-21T21:12:00+00:00", "link": None}]}
    monkeypatch.setattr(T, "_get", get)
    r = T.get_ibkr_headlines(" abc ", limit=500)
    assert seen == {"path": "/api/integrations/ibkr/news/ABC", "params": {"limit": 100}}
    assert r["ok"] and r["route"] == "gateway" and r["read_at_utc"].startswith("2026-12-22T12:30")
    assert r["count"] == 1 and r["items"][0]["headline"] == "H1" and r["items"][0]["source"] == "Dow Jones"
    assert r["items"][0]["_source"] == "live://ibkr/headlines/ABC/items[0]"


def test_a_failed_read_is_not_an_empty_list(monkeypatch):
    monkeypatch.setattr(T, "_get", lambda *a, **k: {"ok": False, "reason": "never read", "items": []})
    r = T.get_ibkr_headlines("ABC")
    assert r["ok"] is False and "never read" in r["error"] and "NOT 'no news'" in r["error"]
    assert T.get_ibkr_headlines("")["ok"] is False


def test_status(monkeypatch):
    monkeypatch.setattr(T, "_get", lambda *a, **k: STATUS)
    r = T.get_ibkr_news_read_status()
    assert r["request"] == "pending" and r["last_run"]["headlines"] == 9 and r["last_run"]["ok"] is True


def test_request_is_refused_inside_the_us_session(monkeypatch):
    monkeypatch.setattr(T, "_post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not post")))
    r = T.request_ibkr_news_read(datetime(2026, 12, 22, 15, 0, tzinfo=timezone.utc))   # Tuesday, session open
    assert r["ok"] is False and r["requested"] is False and "too close to the US open" in r["error"]


def test_request_outside_the_session_leaves_a_request(monkeypatch):
    posted = []
    monkeypatch.setattr(T, "_post", lambda path, *a, **k: posted.append(path) or STATUS)
    r = T.request_ibkr_news_read(datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc))
    assert posted == ["/api/integrations/ibkr/news-read/request"]
    assert r["ok"] and r["requested"] and r["request"] == "pending"
    # mid-session, away from the open and the close, a short read may be requested
    assert T.request_ibkr_news_read(datetime(2026, 12, 22, 16, 15, tzinfo=timezone.utc))["requested"]
    # a weekend is never blocked
    assert T.request_ibkr_news_read(datetime(2026, 12, 19, 15, 0, tzinfo=timezone.utc))["requested"]
