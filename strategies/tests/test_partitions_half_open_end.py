"""The month list follows the store's half-open [start, end) range (30 Nov 2026).

On the last day of a month the harvest asks for end = next month's 1st 00:00
(``--to today`` + 1 day). Counting that instant as inside the range made every
run fetch a month that cannot hold a bar yet; on 30 Nov the 5-minute runs
spent hours on it, filled the Fargate vCPU limit, and the daily harvest was
refused a slot.
"""
from datetime import UTC, datetime

from tradepro_strategies.bar_cache import BarStore
from tradepro_strategies.bar_cache.asset_classes import UsEtfPlugin

P = UsEtfPlugin()


def _months(start, end):
    return BarStore._partitions_in_range(P, start, end)


def test_last_day_of_the_month_does_not_reach_into_next_month():
    assert _months(datetime(2026, 11, 28, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC)) == ["2026-11"]


def test_a_range_ending_inside_a_month_still_includes_it():
    assert _months(datetime(2026, 11, 28, tzinfo=UTC), datetime(2026, 12, 2, tzinfo=UTC)) == ["2026-11", "2026-12"]


def test_year_end_boundary():
    assert _months(datetime(2026, 12, 30, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)) == ["2026-12"]


def test_an_empty_range_has_no_months():
    t = datetime(2026, 12, 1, tzinfo=UTC)
    assert _months(t, t) == []
