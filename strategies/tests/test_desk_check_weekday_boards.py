"""The rotation tick runs weekdays only, 09:00–16:45 New York (3 Dec 2026).
Its board is late only for runs that were due."""
from datetime import datetime, timezone

from tradepro_strategies.cli import desk_check as D

LIMIT = D.BOARDS["momentum_rotation"][1]
FRIDAY_LAST_RUN = "2026-12-04T21:45:00Z"


def test_friday_close_to_sunday_evening_is_not_stale():
    now = datetime(2026, 12, 6, 21, 45, tzinfo=timezone.utc)          # Sunday
    assert D._lane_hours_since(FRIDAY_LAST_RUN, now=now) == 0


def test_monday_before_the_lanes_first_run_is_not_stale():
    # 7 Dec 2026, 08:53 UTC: the banner read "11h old — DO NOT TRADE" over a
    # board that was as fresh as it could be.
    now = datetime(2026, 12, 7, 8, 53, tzinfo=timezone.utc)
    assert D._lane_hours_since(FRIDAY_LAST_RUN, now=now) == 0


def test_a_lane_that_stops_at_the_open_reads_stale_within_the_session():
    now = datetime(2026, 12, 7, 20, 30, tzinfo=timezone.utc)          # Monday 15:30 New York
    h = D._lane_hours_since(FRIDAY_LAST_RUN, now=now)
    assert 6.4 < h < 6.6 and h > LIMIT


def test_a_missed_weekday_still_reads_stale_the_next_morning():
    now = datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc)            # Tuesday, before the open
    assert D._lane_hours_since(FRIDAY_LAST_RUN, now=now) > LIMIT


def test_a_board_refreshed_in_the_session_counts_from_that_refresh():
    now = datetime(2026, 12, 7, 20, 0, tzinfo=timezone.utc)
    assert 0.9 < D._lane_hours_since("2026-12-07T19:00:00Z", now=now) < 1.1


# --- a board whose lane has not had its first run (19 Dec 2026) ---

def test_a_board_added_on_saturday_is_not_a_fault_before_mondays_open():
    now = datetime(2026, 12, 19, 21, 0, tzinfo=timezone.utc)          # Saturday
    c = D._never_published("desk-verdict-orders", "Desk verdicts (paper orders)", 6, now=now)
    assert c.status == D.OK and "nothing published yet" in c.detail


def test_the_same_board_still_missing_after_mondays_session_is_broken():
    now = datetime(2026, 12, 22, 8, 0, tzinfo=timezone.utc)           # Tuesday, before the open
    c = D._never_published("desk-verdict-orders", "Desk verdicts (paper orders)", 6, now=now)
    assert c.status == D.BROKEN and "never published" in c.detail


def test_a_404_on_a_board_with_no_start_date_stays_unknown():
    assert D._never_published("wheel", "Wheel (put selling)", 30) is None
