"""Option quotes are dated by trading session and a stalled run stops.

15 Dec 2026: the Mac slept mid-capture, the 3 h ceiling ran on a clock that
stops during sleep, and the run finished at 13:36 UTC the next day. Separately,
every row written after midnight UTC was stamped a day late."""
from datetime import date, datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from tradepro_strategies.cli import option_chain_capture as C


@pytest.fixture(autouse=True)
def api_is_up(monkeypatch):
    """main() waits for the desk API first; tests have no network."""
    monkeypatch.setattr(C, "api_reachable", lambda: True)


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


@pytest.mark.parametrize("now,session", [
    (utc(2026, 12, 11, 22, 15), date(2026, 12, 11)),   # Friday evening
    (utc(2026, 12, 12, 0, 30), date(2026, 12, 11)),    # same run, past midnight UTC
    (utc(2026, 12, 12, 15, 0), date(2026, 12, 11)),    # Saturday
    (utc(2026, 12, 14, 7, 0), date(2026, 12, 11)),     # Monday 02:00 New York
    (utc(2026, 12, 16, 23, 0), date(2026, 12, 16)),
    (utc(2026, 11, 26, 23, 0), date(2026, 11, 25)),    # Thanksgiving
])
def test_the_session_a_quote_belongs_to(now, session):
    assert C.quote_session_date(now) == session


def test_a_run_past_its_ceiling_stops_on_wall_time():
    with patch.object(C, "_in_capture_window", lambda: (True, "x")):
        assert C.stop_reason(0, now_wall=C.MAX_RUN_S - 1) is None
        assert "DEADLINE" in C.stop_reason(0, now_wall=15 * 3600)


def test_a_run_that_outlives_the_window_stops_unless_forced():
    with patch.object(C, "_in_capture_window", lambda: (False, "2026-12-16 08:10 ET")):
        assert "WINDOW CLOSED" in C.stop_reason(0, now_wall=60)
        assert C.stop_reason(0, now_wall=60, force=True) is None


def test_the_walk_itself_stops_when_the_window_closes():
    """Through main(), not the helper: the second name must never be fetched."""
    asked = []
    windows = iter([(True, "start"), (True, "first"), (False, "2026-12-16 08:10 ET")])

    def fetch(sym, **_kw):
        asked.append(sym)
        return ([{"symbol": sym, "expiry": "2027-01-15", "strike": 1.0, "right": "P",
                  "bid": 1, "ask": 2, "openInterest": 5, "spot": 1.0}], "ok",
                {"ibkr": "P", "yahoo": "", "why": {}})

    with patch.object(C, "_in_capture_window", lambda: next(windows)), \
         patch.object(C, "capture_symbol_ibkr_first", fetch), \
         patch.object(C, "_post_rows", len), \
         patch("time.sleep", lambda *_: None), \
         patch("sys.argv", ["x", "--symbols", "AAA,BBB", "--pace", "0"]):
        assert C.main() == 1
    assert asked == ["AAA"]


def test_the_session_is_sent_with_the_rows():
    ok = MagicMock(status_code=200)
    ok.json.return_value = {"upserted": 1}
    with patch("requests.post", return_value=ok) as post, \
         patch("tradepro_strategies.cli.push_to_api.load_credentials", lambda: ("http://x", "t")), \
         patch.object(C, "quote_session_date", lambda: date(2026, 12, 11)):
        assert C._post_rows([{"symbol": "A"}]) == 1
    assert post.call_args.kwargs["json"]["captureDate"] == "2026-12-11"
