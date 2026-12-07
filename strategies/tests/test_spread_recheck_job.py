"""The UI can ask the Lambda to re-price one spread. Only a ticker, a side, a
date and two ordered strikes may get through; a bad request is an answer."""
import importlib.util
import pathlib
import sys

import pytest


@pytest.fixture(scope="module")
def H():
    path = pathlib.Path(__file__).resolve().parents[1] / "lambda_handler.py"
    spec = importlib.util.spec_from_file_location("lambda_handler_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("event, reason", [
    ({"symbol": "AAA; ls", "side": "P", "expiry": "2027-01-15", "short_strike": 100, "long_strike": 90}, "not a ticker"),
    ({"symbol": "AAA", "side": "X", "expiry": "2027-01-15", "short_strike": 100, "long_strike": 90}, "side must be P or C"),
    ({"symbol": "AAA", "side": "P", "expiry": "soon", "short_strike": 100, "long_strike": 90}, "expiry must be"),
    ({"symbol": "AAA", "side": "P", "expiry": "2027-01-15", "short_strike": 90, "long_strike": 100}, "long strike is below"),
    ({"symbol": "AAA", "side": "C", "expiry": "2027-01-15", "short_strike": 100, "long_strike": 90}, "long strike is below"),
    ({"symbol": "AAA", "side": "P", "expiry": "2027-01-15", "short_strike": "x", "long_strike": 90}, "expiry must be"),
])
def test_a_malformed_request_is_answered_not_run(H, event, reason):
    out = H.spread_recheck_job(event)
    assert out["ok"] is False and reason in out["error"]


def test_a_good_request_reaches_the_recheck_with_normalised_values(H, monkeypatch):
    seen = {}
    from tradepro_strategies import spread_candidates as C
    from tradepro_strategies.cli import push_to_api
    monkeypatch.setattr(push_to_api, "load_credentials", lambda: ("http://x", "t"))
    monkeypatch.setattr(C, "recheck", lambda base, token, **kw: seen.update(kw) or {"verdict": "PASSES"})
    out = H.spread_recheck_job({"job": "spread_recheck", "symbol": " aaa ", "side": "put", "expiry": "2027-01-15",
                                "short_strike": "100", "long_strike": 90})
    assert out == {"ok": True, "verdict": "PASSES"}
    assert seen == {"symbol": "AAA", "side": "P", "expiry": "2027-01-15", "short_strike": 100.0, "long_strike": 90.0}
