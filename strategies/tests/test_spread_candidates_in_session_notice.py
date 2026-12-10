"""The candidate list is built at the close. Read during the next session it
must say so first (10 Dec 2026: on a −2.6% day an agent took the 9 Dec closes
as the price; the reply's freshness line read as 'current')."""
from datetime import datetime, timezone

from tradepro_strategies.spread_candidates import in_session_notice


def _utc(h, m=0, day=10):
    return datetime(2026, 12, day, h, m, tzinfo=timezone.utc)


def test_in_the_session_the_reply_says_the_prices_are_the_close_and_how_far_the_market_moved():
    n = in_session_notice("2026-12-09", _utc(19, 20), market_move={"pct": -2.62, "as_of": "2026-12-10T18:40:00+00:00"})
    assert n["us_session_open"] is True and n["prices_are_from"] == "2026-12-09 close"
    assert "NOT now" in n["read_this_first"] and "SPY is -2.6%" in n["read_this_first"]
    assert "spread_recheck" in n["read_this_first"]


def test_without_a_market_move_the_notice_still_stands():
    n = in_session_notice("2026-12-09", _utc(15, 0))
    assert n and "SPY" not in n["read_this_first"]


def test_before_the_open_the_close_is_the_latest_price_and_nothing_is_added():
    assert in_session_notice("2026-12-09", _utc(12, 0)) is None


def test_after_the_close_and_before_the_rebuild_the_list_is_a_session_behind():
    n = in_session_notice("2026-12-09", _utc(21, 30))
    assert n["us_session_open"] is False and "not been rebuilt" in n["read_this_first"]
    assert in_session_notice("2026-12-10", _utc(23, 30)) is None      # rebuilt for today's close


def test_a_weekend_adds_nothing():
    assert in_session_notice("2026-12-11", _utc(16, 0, day=12)) is None
