"""An intraday backfill starts each symbol at its listing (4 Dec 2026).

A 2016-2024 5m backfill asked a name listed in Dec 2018 for Jan 2016 first;
the failed first month made the store skip every month up to its existing
history, so the years it DID trade were never fetched."""
from datetime import UTC, datetime
from types import SimpleNamespace

import pandas as pd

from tradepro_strategies.cli.bar_cache_harvest import listing_start

FROM = datetime(2016, 1, 1, tzinfo=UTC)


class FakeStore:
    def __init__(self, first_day: str | None):
        self.first = pd.Timestamp(first_day) if first_day else None

    def stored_partitions(self, sym, asset, res):
        return [] if self.first is None else [f"{self.first.year}-{self.first.month:02d}", "2026-12"]

    def get(self, **kw):
        idx = pd.DatetimeIndex([self.first, self.first + pd.Timedelta(days=3)])
        return SimpleNamespace(df=pd.DataFrame({"close": [1.0, 2.0]}, index=idx))


def test_a_name_listed_after_from_starts_at_its_first_daily_bar():
    assert listing_start(FakeStore("2018-12-07"), "X", "us_etf", "5m", FROM) == datetime(2018, 12, 7, tzinfo=UTC)


def test_a_name_listed_before_from_keeps_from():
    assert listing_start(FakeStore("2006-01-03"), "X", "us_etf", "5m", FROM) == FROM


def test_daily_backfills_are_untouched():
    assert listing_start(FakeStore("2018-12-07"), "X", "us_etf", "1d", FROM) == FROM


def test_no_daily_history_keeps_from():
    assert listing_start(FakeStore(None), "X", "us_etf", "5m", FROM) == FROM


def test_a_store_error_keeps_from():
    class Broken(FakeStore):
        def stored_partitions(self, *a):
            raise OSError("s3 down")
    assert listing_start(Broken("2018-12-07"), "X", "us_etf", "5m", FROM) == FROM
