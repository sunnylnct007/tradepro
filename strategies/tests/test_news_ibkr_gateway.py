"""NEWS_IBKR_V1 route B: headlines read over the Gateway before the open.

The Gateway and the Web API share the paper login, so the job may only take it
outside the US session, must always hand it back, and stored headlines must
never hide what happened after they were read."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tradepro_strategies import news
from tradepro_strategies.cli import news_ibkr_gateway as gw
from tradepro_strategies.news import NewsItem


def _utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def test_the_login_is_not_taken_inside_the_us_session_window():
    # Tuesday 22 Dec 2026, New York on winter time: open 14:30 UTC, close 21:00 UTC.
    assert gw.session_block(_utc(2026, 12, 22, 12, 30)) is None            # the scheduled read
    assert gw.session_block(_utc(2026, 12, 22, 13, 44)) is None
    assert "13:45-21:10 UTC" in gw.session_block(_utc(2026, 12, 22, 13, 45))
    assert gw.session_block(_utc(2026, 12, 22, 20, 59)) is not None
    assert gw.session_block(_utc(2026, 12, 22, 21, 10)) is None
    assert gw.session_block(_utc(2026, 12, 26, 15, 0)) is None              # a Saturday


def test_the_window_follows_new_york_summer_time():
    assert gw.session_block(_utc(2026, 7, 7, 12, 50)) is not None           # open is 13:30 UTC in July
    assert gw.session_block(_utc(2026, 7, 7, 12, 30)) is None


def test_the_metadata_tag_is_stripped_and_the_language_read():
    assert gw.clean_headline("{A:800015:L:en}Widget Co Price Target Cut") == ("Widget Co Price Target Cut", "en")
    assert gw.clean_headline("{A:800008,800015:L:Chinese (Simplified and Traditional)}x")[1].startswith("Chinese")
    assert gw.clean_headline("No tag here") == ("No tag here", None)
    assert gw.is_english("en") and gw.is_english(None) and not gw.is_english("Chinese (Simplified)")


def test_parts_collapse_other_languages_drop_and_times_are_utc():
    rows = [
        {"id": "DJ-N$3", "provider_code": "DJ-N", "headline": "{A:1:L:en}Insider Review For Week -3-", "time": "2026-12-21 12:14:00.0"},
        {"id": "DJ-N$2", "provider_code": "DJ-N", "headline": "{A:1:L:en}Insider Review For Week -2-", "time": "2026-12-21 12:13:00.0"},
        {"id": "DJ-N$1", "provider_code": "DJ-N", "headline": "{A:1:L:en}Insider Review For Week", "time": "2026-12-21 12:13:00.0"},
        {"id": "DJ-N$9", "provider_code": "DJ-N", "headline": "{A:1:L:Chinese (Simplified)}x", "time": "2026-12-21 18:14:00.0"},
        {"id": "BRFG$1", "provider_code": "BRFG", "headline": "{A:1:L:en}Widget Co cut to Hold", "time": "2026-12-21 14:55:00.0"},
        {"id": None, "provider_code": "BRFG", "headline": "no id", "time": "2026-12-21 14:55:00.0"},
    ]
    out = gw.shape_items(rows, {"DJ-N": "Dow Jones Global Equity Trader", "BRFG": "Briefing.com"})
    assert [(o["id"], o["headline"]) for o in out] == [
        ("BRFG$1", "Widget Co cut to Hold"), ("DJ-N$3", "Insider Review For Week")]
    assert out[0]["published_at"] == "2026-12-21T14:55:00+00:00"
    assert out[1]["provider"] == "Dow Jones Global Equity Trader"


class _FakeIB:
    """Enough of ib_insync.IB for the connect loop."""
    def __init__(self, script):
        self.script, self.disconnected = script, False
        self.client = SimpleNamespace(connectAsync=lambda *a: "connect", getAccounts=lambda: script.get("accounts", ["DU1"]))

    def run(self, what):
        if hasattr(what, "close"):
            what.close()
            what = "providers"
        r = self.script[what]
        if isinstance(r, Exception):
            raise r
        return r

    def sleep(self, _):
        pass

    def reqNewsProvidersAsync(self):
        async def _c():
            return None
        return _c()

    def disconnect(self):
        self.disconnected = True


def test_the_gateway_is_retried_until_it_lists_providers():
    scripts = [{"connect": ConnectionRefusedError("refused")},
               {"connect": None, "providers": []},
               {"connect": None, "providers": [SimpleNamespace(code="DJ-N", name="Dow Jones")]}]
    made = []
    def make():
        made.append(_FakeIB(scripts[len(made)]))
        return made[-1]
    waits = []
    ib, providers, why = gw.connect_with_retry(make, "h", 1, attempts=5, wait_s=30, sleep=waits.append)
    assert why is None and ib is made[2] and providers[0].code == "DJ-N"
    assert waits == [30, 30] and made[0].disconnected and made[1].disconnected


def test_a_gateway_that_never_answers_fails_with_the_reason():
    ib, providers, why = gw.connect_with_retry(lambda: _FakeIB({"connect": ConnectionRefusedError("refused")}),
                                               "h", 1, attempts=2, wait_s=0, sleep=lambda s: None)
    assert ib is None and providers == [] and "after 2 attempts" in why and "ConnectionRefusedError" in why


def test_a_gateway_signed_in_to_a_live_account_is_refused_without_a_retry():
    made = []
    def make():
        made.append(_FakeIB({"connect": None, "accounts": ["U1234567"], "providers": [1]}))
        return made[-1]
    ib, _, why = gw.connect_with_retry(make, "h", 1, attempts=5, wait_s=0, sleep=lambda s: None)
    assert ib is None and "non-paper" in why and len(made) == 1 and made[0].disconnected


def _run_main(monkeypatch, pause_json, connect, in_window=False, gateway_up=True, ibc=False, start_fails=None):
    posts = []
    def post(url, **kw):
        posts.append(url.rsplit("/api/", 1)[1])
        r = MagicMock(status_code=200, text="")
        r.json.return_value = pause_json if url.endswith("/pause") else {}
        return r
    monkeypatch.setattr("requests.post", post)
    monkeypatch.setattr("tradepro_strategies.cli.push_to_api.load_credentials", lambda: ("http://api.test", "tok"))
    monkeypatch.setattr(gw, "session_block", lambda now: "the US session window is open" if in_window else None)
    monkeypatch.setattr(gw, "connect_with_retry", connect)
    monkeypatch.setattr(gw, "port_open", lambda h, p, **k: gateway_up)
    monkeypatch.setattr(gw, "ibc_start_script", lambda: "/ibc/start.sh" if ibc else None)
    monkeypatch.setattr(gw, "start_gateway", lambda script: posts.append("GATEWAY START") or start_fails)
    monkeypatch.setattr(gw, "stop_gateway", lambda: posts.append("GATEWAY STOP"))
    # main() only passes IB to connect_with_retry, which is replaced here: the
    # tests must not depend on ib_insync being installed, nor on an event loop.
    monkeypatch.setitem(sys.modules, "ib_insync", SimpleNamespace(IB=object))
    return posts


def test_the_login_is_handed_back_when_the_gateway_fails(monkeypatch, capsys):
    posts = _run_main(monkeypatch, {"pausedUntilUtc": "2026-12-22T12:42:00Z"},
                      lambda *a, **k: (None, [], "the Gateway could not be read after 8 attempts: refused"))
    assert gw.main(["XYZ"]) == 1
    assert posts == ["integrations/ibkr/pause", "integrations/ibkr/resume", "ingest/ibkr-news-run"]
    assert "Nothing was stored" in capsys.readouterr().out


def test_without_a_timed_pause_nothing_is_read_and_the_pause_is_cleared(monkeypatch, capsys):
    posts = _run_main(monkeypatch, {"paused": True},
                      lambda *a, **k: (_ for _ in ()).throw(AssertionError("the Gateway must not be touched")))
    assert gw.main(["XYZ"]) == 1
    assert posts == ["integrations/ibkr/pause", "integrations/ibkr/resume", "ingest/ibkr-news-run"]
    assert "did not grant a timed pause" in capsys.readouterr().out


def test_inside_the_session_window_nothing_is_paused(monkeypatch, capsys):
    posts = _run_main(monkeypatch, {}, None, in_window=True)
    assert gw.main(["XYZ"]) == 3 and posts == ["ingest/ibkr-news-run"]   # the outcome is reported, nothing else
    assert "NOT RUN" in capsys.readouterr().out


def test_a_successful_read_is_stored_after_the_login_is_handed_back(monkeypatch):
    ib = MagicMock()
    posts = _run_main(monkeypatch, {"pausedUntilUtc": "2026-12-22T12:42:00Z"},
                      lambda *a, **k: (ib, [SimpleNamespace(code="DJ-N", name="Dow Jones")], None))
    monkeypatch.setattr(gw, "read_names", lambda ib, p, syms, n: ([{"symbol": "XYZ", "items": []}], ["ABC: no contract"]))
    assert gw.main(["XYZ", "ABC"]) == 4            # stored, with one name failed
    assert posts == ["integrations/ibkr/pause", "integrations/ibkr/resume", "ingest/ibkr-news", "ingest/ibkr-news-run"]
    ib.disconnect.assert_called()
    assert gw._COUNTS == {"names": 1, "headlines": 0} and "1 names failed (ABC)" in gw._LINES[-1]


@pytest.mark.parametrize("state,runs", [("pending", True), ("none", False), ("expired", False)])
def test_the_poll_runs_only_for_a_pending_request(monkeypatch, state, runs):
    posts = _run_main(monkeypatch, {}, None, in_window=True)
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"request": state}
    monkeypatch.setattr("requests.get", MagicMock(return_value=resp))
    code = gw.main(["--if-requested"])
    assert (code, posts) == ((3, ["ingest/ibkr-news-run"]) if runs else (0, []))


def test_a_poll_that_cannot_reach_the_api_does_nothing(monkeypatch):
    posts = _run_main(monkeypatch, {}, None)
    monkeypatch.setattr("requests.get", MagicMock(side_effect=OSError("down")))
    assert gw.main(["--if-requested"]) == 0 and posts == []


# ── the read side: stored headlines never hide what came after them ──────────

def _item(title, at, feed=None):
    return NewsItem(title=title, publisher="Dow Jones" if feed is None else "Wire", link=None,
                    published_at=at.isoformat(), thumbnail=None, feed=feed)


def _gateway_api(monkeypatch, read_at, items):
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"ok": True, "route": "gateway", "readAtUtc": read_at.isoformat(), "items": [
        {"id": f"DJ-N${n}", "sourceCode": "DJ-N", "provider": "Dow Jones", "headline": t, "publishedAt": at.isoformat()}
        for n, (t, at) in enumerate(items)]}
    monkeypatch.setattr("requests.get", MagicMock(return_value=resp))
    monkeypatch.setattr(news, "_api_base_and_token", lambda: ("http://api.test", "tok"))


def test_headlines_after_the_gateway_read_come_from_finnhub_and_the_note_says_so(monkeypatch):
    now = datetime.now(timezone.utc)
    read_at = now - timedelta(hours=5)
    _gateway_api(monkeypatch, read_at, [("Widget Co rated Buy", read_at - timedelta(hours=1))])
    monkeypatch.setattr(news, "_finnhub", lambda s, l, a: ([
        _item("Widget Co halts production", now - timedelta(hours=1)),
        _item("Old story", read_at - timedelta(hours=3))], None))
    r = news.read_news("XYZ")
    assert [i.title for i in r.items] == ["Widget Co halts production", "Widget Co rated Buy"]
    assert [i.feed for i in r.items] == ["finnhub", "ibkr"]
    assert r.source == "ibkr" and "read over the Gateway at" in r.note and "1 later headline from Finnhub" in r.note
    assert r.label == "IBKR · Dow Jones + Finnhub"


def test_when_finnhub_cannot_be_read_the_note_says_later_news_is_unknown(monkeypatch):
    now = datetime.now(timezone.utc)
    _gateway_api(monkeypatch, now - timedelta(hours=5), [("Widget Co rated Buy", now - timedelta(hours=6))])
    monkeypatch.setattr(news, "_finnhub", lambda s, l, a: ([], "finnhub via api: HTTP 500"))
    r = news.read_news("XYZ")
    assert len(r.items) == 1 and "anything later could not be read" in r.note
    assert "finnhub via api: HTTP 500" in r.errors


def test_a_web_api_read_carries_no_gateway_note(monkeypatch):
    now = datetime.now(timezone.utc)
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"ok": True, "route": "web_api", "items": [
        {"id": "1", "sourceCode": "DJ-N", "provider": "Dow Jones", "headline": "x", "publishedAt": now.isoformat()}]}
    monkeypatch.setattr("requests.get", MagicMock(return_value=resp))
    monkeypatch.setattr(news, "_api_base_and_token", lambda: ("http://api.test", "tok"))
    monkeypatch.setattr(news, "_finnhub", lambda s, l, a: (_ for _ in ()).throw(AssertionError("not asked")))
    assert news.read_news("XYZ").note is None


def test_the_gateway_client_asks_for_news_only():
    """The handshake is the raw one and the module requests nothing that
    reads the book or sends an order."""
    import inspect
    src = inspect.getsource(gw)
    code = src.split('"""', 2)[2]
    for banned in ("placeOrder", "cancelOrder", "reqPositions", "reqAccount", "reqOpenOrders", "ib.connect("):
        assert banned not in code, banned
    assert gw.CLIENT_ID == 19


def test_with_no_gateway_running_the_api_is_not_asked_to_stand_down(monkeypatch, capsys):
    posts = _run_main(monkeypatch, {"pausedUntilUtc": "x"}, None, gateway_up=False)
    assert gw.main(["XYZ"]) == 5 and posts == ["ingest/ibkr-news-run"]
    assert "not running" in capsys.readouterr().out


def test_a_closed_port_reads_as_closed():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    assert gw.port_open("127.0.0.1", port, timeout=1) is False


def test_with_ibc_the_gateway_is_started_after_the_pause_and_closed_before_the_resume(monkeypatch):
    ib = MagicMock()
    posts = _run_main(monkeypatch, {"pausedUntilUtc": "2026-12-22T12:42:00Z"},
                      lambda *a, **k: (ib, [SimpleNamespace(code="DJ-N", name="Dow Jones")], None),
                      gateway_up=False, ibc=True)
    monkeypatch.setattr(gw, "read_names", lambda ib, p, syms, n: ([{"symbol": "XYZ", "items": []}], []))
    assert gw.main(["XYZ"]) == 0
    assert posts == ["integrations/ibkr/pause", "GATEWAY START", "GATEWAY STOP", "integrations/ibkr/resume",
                     "ingest/ibkr-news", "ingest/ibkr-news-run"]


def test_a_gateway_the_owner_started_is_not_closed(monkeypatch):
    ib = MagicMock()
    posts = _run_main(monkeypatch, {"pausedUntilUtc": "x"},
                      lambda *a, **k: (ib, [SimpleNamespace(code="DJ-N", name="Dow Jones")], None),
                      gateway_up=True, ibc=True)
    monkeypatch.setattr(gw, "read_names", lambda ib, p, syms, n: ([{"symbol": "XYZ", "items": []}], []))
    assert gw.main(["XYZ"]) == 0
    assert "GATEWAY START" not in posts and "GATEWAY STOP" not in posts


def test_a_gateway_started_here_is_closed_even_when_the_read_fails(monkeypatch):
    posts = _run_main(monkeypatch, {"pausedUntilUtc": "x"},
                      lambda *a, **k: (None, [], "the Gateway could not be read after 8 attempts"),
                      gateway_up=False, ibc=True)
    assert gw.main(["XYZ"]) == 1
    assert posts == ["integrations/ibkr/pause", "GATEWAY START", "GATEWAY STOP", "integrations/ibkr/resume",
                     "ingest/ibkr-news-run"]


def test_a_failed_ibc_start_hands_the_login_back_without_a_stop(monkeypatch, capsys):
    posts = _run_main(monkeypatch, {"pausedUntilUtc": "x"}, None, gateway_up=False, ibc=True,
                      start_fails="PermissionError: denied")
    assert gw.main(["XYZ"]) == 1
    assert posts == ["integrations/ibkr/pause", "GATEWAY START", "integrations/ibkr/resume", "ingest/ibkr-news-run"]
    assert "could not be started through IBC" in capsys.readouterr().out


def test_ibc_is_found_only_when_its_start_script_is_executable(monkeypatch, tmp_path):
    monkeypatch.setenv("TRADEPRO_IBC_DIR", str(tmp_path))
    assert gw.ibc_start_script() is None
    script = tmp_path / "gatewaystartmacos.sh"
    script.write_text("#!/bin/sh\n")
    assert gw.ibc_start_script() is None
    script.chmod(0o700)
    assert gw.ibc_start_script() == script


def test_stop_says_so_when_ibc_cannot_be_reached(monkeypatch):
    monkeypatch.setattr(gw, "IBC_COMMAND_PORT", 1)        # nothing listens on port 1
    assert "could not be told to close" in gw.stop_gateway(wait_s=0)


def test_the_reported_outcome_is_the_verdict_not_the_clean_up():
    lines = ["API stood down until x", "FAILED: the Gateway could not be read. Nothing was stored.",
             "Gateway closed", "API resumed (HTTP 200)"]
    assert gw.outcome_line(lines).startswith("FAILED")
    assert gw.outcome_line(["providers (8): A", "API resumed (HTTP 200)", "  failed ABC: x", "stored: 4 names, 90 headlines"]).startswith("stored")
    assert gw.outcome_line([]) == "no output"


# ── catch-up: a scheduled read the Mac missed is run later the same day ──────

def _local(h, m, day=22):
    return datetime(2026, 12, day, h, m, tzinfo=timezone.utc)      # Tuesday 22 Dec; UK winter time = UTC


def _st(finished=None, ok=None):
    return {"request": "none", "lastRun": None if finished is None else {"finishedAtUtc": finished.isoformat(), "ok": ok}}


def test_a_missed_read_is_due_after_the_margin_on_a_weekday():
    yesterday_ok = _st(_local(12, 31, day=21), True)
    assert gw.catch_up_due(yesterday_ok, _local(12, 44)) is False        # the 12:30 read may still be running
    assert gw.catch_up_due(yesterday_ok, _local(12, 45)) is True
    assert gw.catch_up_due(yesterday_ok, _local(21, 12)) is True         # after the close, if it could not run before
    assert gw.catch_up_due(_st(), _local(13, 0)) is True                 # nothing ever reported
    assert gw.catch_up_due(yesterday_ok, _local(13, 0, day=26)) is False  # Saturday


def test_a_read_that_succeeded_today_is_not_repeated():
    assert gw.catch_up_due(_st(_local(9, 3), True), _local(13, 0)) is False
    assert gw.catch_up_due(_st(_local(12, 31), True), _local(23, 0)) is False


def test_a_failing_read_is_retried_after_the_gap_not_every_two_minutes():
    failed = _st(_local(12, 34), False)
    assert gw.catch_up_due(failed, _local(12, 50)) is False
    assert gw.catch_up_due(failed, _local(13, 18)) is False
    assert gw.catch_up_due(failed, _local(13, 19)) is True


def _poll(monkeypatch, status, in_window):
    posts = _run_main(monkeypatch, {"pausedUntilUtc": "x"}, lambda *a, **k: (None, [], "refused"), in_window=in_window)
    monkeypatch.setattr(gw, "_status", lambda: status)
    monkeypatch.setattr(gw, "catch_up_due", lambda st, now, due, gap: True)
    return posts


def test_a_catch_up_run_says_so_in_its_outcome(monkeypatch):
    posts = _poll(monkeypatch, _st(), in_window=False)
    sent = []
    real = gw._report
    monkeypatch.setattr(gw, "_report", lambda code, line: sent.append(line) or real(code, line))
    assert gw.main(["--if-requested", "--catch-up", "XYZ"]) == 1
    assert posts[0] == "integrations/ibkr/pause" and posts[-1] == "ingest/ibkr-news-run"
    assert sent[0].startswith("FAILED") and sent[0].endswith("(catch-up for the missed scheduled read)")


def test_inside_the_session_a_catch_up_waits_without_reporting(monkeypatch):
    posts = _poll(monkeypatch, _st(), in_window=True)
    assert gw.main(["--if-requested", "--catch-up", "XYZ"]) == 0 and posts == []


def test_without_the_flag_the_poll_does_not_catch_up(monkeypatch):
    posts = _poll(monkeypatch, _st(), in_window=False)
    assert gw.main(["--if-requested", "XYZ"]) == 0 and posts == []


def test_a_second_read_does_not_start_while_one_is_running(monkeypatch, capsys):
    posts = _poll(monkeypatch, {"request": "pending"}, in_window=False)
    with gw.single_run() as mine:
        assert mine
        assert gw.main(["--if-requested", "XYZ"]) == 0 and posts == []      # the poll leaves it alone
        assert gw.main(["XYZ"]) == 6 and posts == []                        # a run by hand is told why
    assert "another Gateway news read is running" in capsys.readouterr().out
    assert gw.main(["--if-requested", "XYZ"]) == 1                          # free again


def test_mid_session_read_only_away_from_the_open_the_close_and_busy_times():
    """Owner, 23 Dec 2026: the API may be interrupted for a short while to
    fetch news mid-session. Never near the open or the close."""
    from datetime import datetime, timezone
    from tradepro_strategies.cli import news_ibkr_gateway as G
    at = lambda h, m: datetime(2026, 12, 22, h, m, tzinfo=timezone.utc)   # a Tuesday; US session 14:30-21:00 UTC
    assert G.read_block(at(12, 30)) is None and G.read_block(at(12, 30), intraday=True) is None
    assert G.read_block(at(16, 15)) is not None                      # without the flag the session stays shut
    assert G.read_block(at(16, 15), intraday=True) is None
    assert G.read_block(at(17, 30), intraday=True) is None and G.read_block(at(19, 15), intraday=True) is None
    for h, m in [(13, 50), (14, 30), (15, 0), (15, 10), (20, 20), (21, 5)]:   # around the open and the close
        assert G.read_block(at(h, m), intraday=True) is not None, (h, m)
    for h, m in [(17, 51), (17, 55), (18, 9)]:                        # 10:00 and 13:00 New York
        assert "timed job" in G.read_block(at(h, m), intraday=True), (h, m)
    assert G.read_block(at(18, 11), intraday=True) is None
    assert G.read_block(datetime(2026, 12, 19, 16, 0, tzinfo=timezone.utc)) is None   # Saturday
    assert G.INTRADAY_LEASE_MIN <= 6
