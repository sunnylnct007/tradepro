"""A fresh chain read that times out is read again without `fresh`."""
import requests

from tradepro_strategies.quant_engine.options import chains_g3 as G


class _Resp:
    def __init__(self, code):
        self.status_code = code


class _Http:
    Timeout = requests.Timeout
    RequestException = requests.RequestException

    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append(dict(params))
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def test_a_504_on_a_fresh_read_is_retried_without_fresh():
    h = _Http([_Resp(504), _Resp(200)])
    r = G._get_chain(h, "u", {"month": "JAN27", "fresh": "true"}, {}, 60, "X")
    assert r.status_code == 200
    assert [("fresh" in c) for c in h.calls] == [True, False]


def test_a_client_timeout_on_a_fresh_read_is_retried_without_fresh():
    h = _Http([requests.Timeout("slow"), _Resp(200)])
    assert G._get_chain(h, "u", {"fresh": "true"}, {}, 60).status_code == 200
    assert len(h.calls) == 2


def test_a_504_without_fresh_is_not_retried():
    h = _Http([_Resp(504)])
    assert G._get_chain(h, "u", {"month": "JAN27"}, {}, 60).status_code == 504
    assert len(h.calls) == 1


def test_other_failures_on_a_fresh_read_are_not_retried():
    h = _Http([_Resp(500)])
    assert G._get_chain(h, "u", {"fresh": "true"}, {}, 60).status_code == 500
    assert len(h.calls) == 1
