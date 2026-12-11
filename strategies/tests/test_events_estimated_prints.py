"""A long-dated option always contains a quarterly print (11 Dec 2026).

Seven live puts of 70–98 days showed "no earnings inside": the events read
asked the calendar 45 days ahead whatever the window, and the provider only
publishes dates a few weeks out. No date on the calendar is not no earnings.
"""
from __future__ import annotations

from datetime import date

from tradepro_strategies import events as E


def _rows(*days):
    return [{"report_date": d, "source": "finnhub_bulk", "uploaded_at": "2099-01-01"} for d in days]


def test_a_window_past_the_last_calendar_date_gets_a_labelled_quarterly_estimate():
    out = E.estimated_prints("AAA", _rows("2026-11-24"), date(2026, 12, 11), date(2027, 3, 19))
    assert [e.on for e in out] == [date(2027, 2, 23)]
    e = out[0]
    assert e.estimated and e.kind == "earnings" and e.source == "estimated_from_last_report"
    assert e.short().endswith("(estimated)") and e.to_dict()["estimated"] is True
    assert "2026-11-24" in e.title


def test_a_short_window_and_a_name_with_no_report_get_nothing():
    assert E.estimated_prints("AAA", _rows("2026-11-24"), date(2026, 12, 11), date(2027, 1, 15)) == []
    assert E.estimated_prints("SPY", [], date(2026, 12, 11), date(2027, 12, 11)) == []


def test_a_year_long_window_gets_one_per_quarter():
    out = E.estimated_prints("AAA", _rows("2026-08-20", "2026-11-24"), date(2026, 12, 11), date(2027, 12, 17))
    assert len(out) == 4 and all(e.estimated for e in out)


def test_the_window_asks_the_calendar_to_its_end_and_merges_without_doubling():
    asked = {}

    def fetch(path, params):
        if path.startswith("/api/earnings-calendar/"):
            asked.update(params)
            return {"store": {"totalRows": 5000, "lastUploadUtc": "2099-01-01T00:00:00Z"},
                    "events": _rows("2026-11-24", "2027-02-25")}
        if "today-setups" in path:
            return None
        return {"catalysts": []}
    w = E.events_between("AAA", date.today(), date(2027, 6, 18), api_base="x", fetch=fetch, include_market=False)
    earn = [e for e in w.events if e.kind == "earnings"]
    assert asked["ahead"] >= (date(2027, 6, 18) - date.today()).days and asked["back"] == E.ESTIMATE_LOOKBACK_DAYS
    assert [(e.on, e.estimated) for e in earn] == [(date(2027, 2, 25), False), (date(2027, 5, 27), True)]
