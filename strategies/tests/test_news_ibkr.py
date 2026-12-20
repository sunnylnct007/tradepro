"""NEWS_IBKR_V1: IBKR is the main headline source; Finnhub fills in only when
IBKR fails and says so; a failed read is never a quiet day."""
from __future__ import annotations

from unittest.mock import MagicMock

from tradepro_strategies import news
from tradepro_strategies.news import NewsItem, dedupe


def _n(title, at, feed=None, pub=None, code=None):
    return NewsItem(title=title, publisher=pub, link=None, published_at=at, thumbnail=None, source_code=code, feed=feed)


def _api(monkeypatch, payload, status=200):
    resp = MagicMock(status_code=status)
    resp.json.return_value = payload
    get = MagicMock(return_value=resp)
    monkeypatch.setattr("requests.get", get)
    monkeypatch.setattr(news, "_api_base_and_token", lambda: ("http://api.test", "tok"))
    return get


def test_ibkr_is_read_first_and_keeps_id_source_code_and_time(monkeypatch):
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    get = _api(monkeypatch, {"ok": True, "items": [
        {"id": "DJ-N$1", "sourceCode": "DJ-N", "provider": "Dow Jones", "headline": "Widget Co raises guidance",
         "publishedAt": now, "symbol": "XYZ", "link": None}]})
    monkeypatch.setattr(news, "_finnhub", lambda s, l, a: (_ for _ in ()).throw(AssertionError("Finnhub must not be asked")))
    r = news.read_news("xyz")
    assert get.call_args.args[0] == "http://api.test/api/integrations/ibkr/news/XYZ"
    assert r.source == "ibkr" and not r.errors and r.note is None
    it = r.items[0]
    assert (it.id, it.source_code, it.feed, it.published_at) == ("DJ-N$1", "DJ-N", "ibkr", now)
    assert it.to_dict()["source_label"] == "IBKR · Dow Jones" and r.label == "IBKR · Dow Jones"


def test_a_503_is_a_failure_with_the_reason_and_finnhub_fills_in_and_says_so(monkeypatch):
    _api(monkeypatch, {"ok": False, "reason": "IBKR answered HTTP 503 (Service Unavailable)", "items": []})
    monkeypatch.setattr(news, "_finnhub", lambda s, l, a: ([_n("Widget Co raises guidance", "2026-12-21T15:00:00+00:00", pub="Reuters")], None))
    r = news.read_news("XYZ")
    assert r.source == "finnhub" and r.items[0].feed == "finnhub"
    assert r.errors == ["ibkr: IBKR answered HTTP 503 (Service Unavailable)"]
    assert "IBKR news could not be read" in r.note and "503" in r.note and r.note.endswith("headlines are from Finnhub")
    assert r.items[0].to_dict()["source_label"] == "Finnhub" and r.label == "Finnhub"


def test_every_source_down_is_not_a_quiet_day(monkeypatch):
    _api(monkeypatch, {"ok": False, "reason": "IBKR answered HTTP 503", "items": []})
    monkeypatch.setattr(news, "_finnhub", lambda s, l, a: ([], "finnhub via api: HTTP 502"))
    monkeypatch.setattr(news, "_fetch_yahoo", lambda s, l, a: ([], "yahoo: down"))
    r = news.read_news("XYZ")
    assert r.failed and r.errors[0].startswith("ibkr: IBKR answered HTTP 503")
    from tradepro_strategies.mcp import tools
    out = tools.get_news_with_sentiment("XYZ")
    assert out["ok"] is False and "NOT 'no news'" in out["error"]


def test_the_api_itself_failing_is_a_reason_too(monkeypatch):
    _api(monkeypatch, {}, status=502)
    assert news._ibkr("XYZ", 8, 14) == ([], "ibkr via api: HTTP 502")


def test_index_and_london_tickers_are_not_asked_of_ibkr(monkeypatch):
    get = _api(monkeypatch, {"ok": True, "items": []})
    assert news._ibkr("^GSPC", 8, 14) == ([], None) and news._ibkr("VUSA.L", 8, 14) == ([], None)
    assert not get.called


def test_dedupe_same_headline_within_ten_minutes_keeps_the_first():
    a = _n("Widget Co. raises guidance", "2026-12-21T15:00:00+00:00", feed="ibkr")
    b = _n("WIDGET CO RAISES GUIDANCE", "2026-12-21T15:09:00+00:00", feed="finnhub")
    c = _n("Widget Co raises guidance", "2026-12-21T15:30:00+00:00", feed="finnhub")   # 30 minutes on: a new item
    d = _n("Something else", "2026-12-21T15:01:00+00:00", feed="finnhub")
    out = dedupe([a, b, c, d])
    assert out == [a, c, d] and out[0].feed == "ibkr"


def test_dedupe_undated_twins_match_but_dated_and_undated_do_not():
    a, b = _n("Same words", None), _n("Same words", None)
    c = _n("Same words", "2026-12-21T15:00:00+00:00")
    assert dedupe([a, b, c]) == [a, c]


def test_market_news_briefing_reads_the_ibkr_column(monkeypatch):
    from tradepro_strategies.mcp import tools
    seen = {}

    def fake(path, params=None):
        seen["path"], seen["params"] = path, params
        return {"ok": True, "title": "Broad advance", "text": "Stocks rose.", "provider": "Briefing.com General Market Columns",
                "sourceCode": "BRFG", "publishedAt": None}
    monkeypatch.setattr(tools, "_get", fake)
    out = tools.get_market_news("briefing")
    assert seen["path"] == "/api/integrations/ibkr/market-news" and seen["params"]["category"] == "briefing"
    assert out["ok"] and out["text"] == "Stocks rose." and out["source_label"].startswith("IBKR · Briefing.com")
    assert "no time" in out["note"]


def test_market_news_briefing_503_is_not_ok(monkeypatch):
    from tradepro_strategies.mcp import tools
    monkeypatch.setattr(tools, "_get", lambda path, params=None: {"ok": False, "reason": "IBKR answered HTTP 503 (Service Unavailable)"})
    out = tools.get_market_news("briefing")
    assert out["ok"] is False and "503" in out["error"] and "NOT 'no news'" in out["error"]


def test_market_news_general_still_reads_finnhub(monkeypatch):
    from tradepro_strategies.mcp import tools
    seen = {}
    monkeypatch.setattr(tools, "_get", lambda path, params=None: (seen.setdefault("path", path), {"items": []})[1])
    assert tools.get_market_news("general")["ok"] and seen["path"] == "/api/integrations/finnhub/market-news"


def test_the_desk_news_fact_names_the_source():
    from tradepro_strategies.desk_verdict import news_fact
    f = news_fact([{"title": "T", "published_at": "2026-12-21T15:00:00+00:00", "source_label": "IBKR · Reuters News"}], "2026-12-18",
                  source="IBKR · Reuters News", source_note=None)
    assert f["source"] == "IBKR · Reuters News" and f["top"]["source_label"] == "IBKR · Reuters News" and f["count"] == 1
    assert "source" not in news_fact([], "2026-12-18")


def test_the_retest_row_states_a_failure_and_a_success():
    from tradepro_strategies.cli.news_ibkr_retest import row_for
    assert row_for({"ok": False, "httpStatus": 503, "reason": "IBKR answered HTTP 503"}) == ("HTTP 503", "0", "", "FAILED: IBKR answered HTTP 503")
    ok = row_for({"ok": True, "httpStatus": 200, "items": [
        {"sourceCode": "DJ-N", "publishedAt": "2026-12-21T15:00:00+00:00"}, {"sourceCode": "BZ", "publishedAt": "2026-12-21T16:00:00+00:00"}]})
    assert ok == ("HTTP 200", "2", "BZ, DJ-N", "2026-12-21T16:00:00+00:00")
