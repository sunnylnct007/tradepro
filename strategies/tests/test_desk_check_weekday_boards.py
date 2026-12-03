"""The rotation tick runs weekdays only (3 Dec 2026); its board must not read
stale at the weekend."""
from datetime import datetime, timezone

from tradepro_strategies.cli import desk_check as D


def test_friday_close_to_sunday_evening_is_hours_not_days():
    now = datetime(2026, 12, 6, 21, 45, tzinfo=timezone.utc)          # Sunday
    h = D._weekday_hours_since("2026-12-04T21:45:00Z", now=now)        # Friday's last run
    assert 2.0 < h < 2.5
    assert h < D.BOARDS["momentum_rotation"][1]


def test_a_missed_weekday_still_reads_stale():
    now = datetime(2026, 12, 8, 21, 45, tzinfo=timezone.utc)          # Tuesday
    assert D._weekday_hours_since("2026-12-04T21:45:00Z", now=now) > 24
