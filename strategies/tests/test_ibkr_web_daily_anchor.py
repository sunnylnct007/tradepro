"""A backfill of a past month keeps the month's last session (26 Dec 2026).

Measured on ANT: a daily window ending 1 Dec 00:00 UTC, anchored there, came
back without 30 Nov. The daily anchor is now one day past the window's end.
"""
from datetime import datetime, timedelta, timezone

from tradepro_strategies.bar_cache.providers.ibkr_web_provider import IBKRWebProvider, _anchor

END = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _bar(day: int) -> dict:
    t = int(datetime(2026, 11, day, 14, 30, tzinfo=timezone.utc).timestamp() * 1000)
    return {"t": t, "o": 1.0, "h": 2.0, "l": 0.5, "c": 1.5, "v": 100}


def test_daily_anchor_is_a_day_past_the_window_end():
    assert _anchor(END, "1d") == END + timedelta(days=1)


def test_intraday_anchor_is_the_window_end():
    assert _anchor(END, "5m") == END


def test_a_past_month_asks_ibkr_from_the_day_after_and_keeps_its_last_session():
    seen = []

    def get(url, headers, timeout):
        seen.append(url)
        # the bar of 1 Dec is outside the window and must be cut by the caller
        return 200, {"ok": True, "conid": 1, "bars": [_bar(27), _bar(30),
                     {**_bar(30), "t": _bar(30)["t"] + 86_400_000}]}

    df, _ = IBKRWebProvider(base="http://x", token="t", _get=get).fetch(
        "ANT", "us_etf", "1d", datetime(2026, 11, 1, tzinfo=timezone.utc), END)
    assert "startTime=20261202-00:00:00" in seen[0]
    assert [d.day for d in df.index] == [27, 30]
