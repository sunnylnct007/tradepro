"""A projected earnings date is stored and shown as an estimate, never as confirmed."""
from __future__ import annotations

from datetime import date

from tradepro_strategies import desk_verdict as D
from tradepro_strategies import events as E
from tradepro_strategies.cli import earnings_fill_next as F

TODAY = date(2026, 12, 21)


def test_next_date_is_the_first_one_ahead_inside_the_horizon():
    assert F.next_date({"Earnings Date": [date(2027, 2, 3), date(2027, 2, 8)]}, TODAY) == date(2027, 2, 3)
    assert F.next_date({"Earnings Date": [date(2026, 10, 27)]}, TODAY) is None           # already past
    assert F.next_date({"Earnings Date": [date(2027, 9, 1)]}, TODAY) is None             # beyond the horizon
    assert F.next_date({}, TODAY) is None and F.next_date(None, TODAY) is None


def test_a_name_with_an_upcoming_row_is_left_alone():
    assert F.has_upcoming([{"report_date": "2027-01-27T00:00:00"}], TODAY)
    assert not F.has_upcoming([{"report_date": "2026-10-28T00:00:00"}], TODAY)


def test_a_projected_row_is_an_estimate_everywhere():
    assert E.is_estimate_source("yahoo_estimate") and not E.is_estimate_source("finnhub_bulk") and not E.is_estimate_source(None)
    rows = [{"report_date": "2026-10-27", "source": "finnhub_bulk"}, {"report_date": "2027-02-03", "source": F.SOURCE}]
    got = D.earnings_dates(rows, "2026-12-18")
    assert got["next"] == "2027-02-03" and got["next_estimated"] and "ESTIMATE" in got["note"]
    sure = D.earnings_dates([rows[0], {"report_date": "2027-02-03", "source": "finnhub_bulk"}], "2026-12-18")
    assert sure["next"] == "2027-02-03" and not sure["next_estimated"]


def test_the_events_window_marks_it_estimated():
    data = {"events": [{"report_date": "2027-02-03T00:00:00", "session": None, "source": F.SOURCE, "uploaded_at": "2026-12-21T12:00:00Z"}],
            "store": {"totalRows": 5000, "symbols": 900, "lastUploadUtc": "2026-12-21T05:00:00Z"}}

    def fetch(path, params):
        return data if path.startswith("/api/earnings-calendar/") else {"catalysts": []}
    w = E.events_between("GOOGL", date(2026, 12, 21), date(2027, 2, 28), api_base="http://x", fetch=fetch, include_market=False)
    e = [x for x in w.events if x.kind == "earnings"]
    assert len(e) == 1 and e[0].estimated and "(estimated)" in e[0].short() and e[0].source == F.SOURCE
