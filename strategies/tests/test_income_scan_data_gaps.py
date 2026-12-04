"""A missing input is not a failed rule (owner spec P0, 4 Dec 2026).

The 13:59 UK scan on 4 Dec returned 0 of 25: nine names "could not read spot /
option quotes cold", nine "no monthly expiry (listed: )" with an empty list.
Every one of those was a missing INPUT reported as a gate fail."""
from datetime import datetime, timezone
from unittest import mock

from tradepro_strategies import income_spreads as S


def _rows():
    return [
        {"symbol": "AAA", "rejected": ["stale_quote: no quoted put legs for the expiry"]},
        {"symbol": "BBB", "rejected": ["no_expiry: no monthly expiry 25–60 days out (listed: )"]},
        {"symbol": "CCC", "rejected": ["data_error: the option month list came back empty after 3 tries"]},
        {"symbol": "DDD", "rejected": ["below_200dma: close 90 < 100"]},
        {"symbol": "EEE", "rejected": ["no_expiry: no monthly expiry 25–60 days out (listed: 2027-03-19)"]},
        {"symbol": "FFF", "rejected": ["earnings_inside_expiry: reports 2027-01-20", "stale_quote: cold"]},
        {"symbol": "GGG", "rejected": []},
    ]


def test_data_gaps_are_retry_later_and_gate_fails_stay_rejected():
    gate, retry, cov = S.classify_data_gaps(_rows())
    assert [r["symbol"] for r in retry] == ["AAA", "BBB", "CCC"]
    # a real rule fail wins even when a data gap sits beside it
    assert [r["symbol"] for r in gate] == ["DDD", "EEE", "FFF"]
    assert cov == {"names": 7, "passed": 1, "gate_rejected": 3, "retry_later": 3,
                   "inputs_read": 4, "inputs_read_pct": 57.1}


def test_a_listed_expiry_outside_the_window_is_a_real_gate_fail():
    assert not S.is_data_gap("no_expiry: no monthly expiry 25–60 days out (listed: 2027-03-19)")
    assert S.is_data_gap("no_expiry: no monthly expiry 25–60 days out (listed: )")


def test_only_transport_errors_count_as_data_gaps():
    assert S.is_data_gap("error: Read timed out")
    assert S.is_data_gap("error: 502 Bad Gateway")
    assert not S.is_data_gap("error: KeyError 'close'")


def test_empty_month_list_is_retried_before_giving_up():
    calls = []

    class R:
        def __init__(self, months):
            self.status_code, self._m = 200, months

        def json(self):
            return {"months": self._m}

    answers = [R([]), R([]), R(["MAR27"])]

    def fake_get(*a, **k):
        calls.append(1)
        return answers[len(calls) - 1]

    with mock.patch("requests.get", fake_get), mock.patch("time.sleep"):
        out = S._expiries("http://x", "", "AAA")
    assert len(calls) == 3 and out == ["2027-03-19"]


def test_empty_month_list_after_all_tries_returns_empty():
    class R:
        status_code = 200

        def json(self):
            return {"months": []}

    with mock.patch("requests.get", lambda *a, **k: R()), mock.patch("time.sleep"):
        assert S._expiries("http://x", "", "AAA", tries=3) == []


def test_session_state_before_the_open_and_during():
    # Fri 4 Dec 2026: 13:59 UTC = 08:59 ET (pre-open), 15:00 UTC = 10:00 ET (open, 30 min in)
    pre = S.us_session_state(datetime(2026, 12, 4, 13, 59, tzinfo=timezone.utc))
    assert pre["state"] == "pre_open" and pre["minutes_since_open"] is None
    live = S.us_session_state(datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc))
    assert live == {"state": "open", "minutes_since_open": 30, "et": "2026-12-04T10:00-05:00"}
    shut = S.us_session_state(datetime(2026, 12, 5, 15, 0, tzinfo=timezone.utc))  # Saturday
    assert shut["state"] == "closed_day"
