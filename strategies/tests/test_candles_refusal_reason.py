"""A candles request the store cannot serve comes back with the API's reason
(10 Dec 2026: weekly and Yahoo requests read as 'HTTP 500' — an outage)."""
import requests

from tradepro_strategies.mcp import tools


class _Resp:
    status_code = 400

    def json(self):
        return {"ok": False, "error": "interval '1wk' is not served by the bar store (1m, 5m, 15m, 30m, 1h, 1d)"}


def test_the_refusal_reason_reaches_the_caller(monkeypatch):
    def boom(*a, **k):
        raise requests.HTTPError("400 Client Error", response=_Resp())
    monkeypatch.setattr(tools, "_get", boom)
    out = tools.get_candles("SPY", "2026-01-01", interval="1wk")
    assert out.get("ok") is False and "not served by the bar store" in str(out)
