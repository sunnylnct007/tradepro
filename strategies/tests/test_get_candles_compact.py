"""get_candles size controls (2 Dec 2026): five years of daily rows came back
as 250-330 KB per call, which no agent context can hold."""
import json

import pandas as pd
import pytest

from tradepro_strategies.mcp import tools as t


def _bars(n, split_at=None):
    out = []
    for i in range(n):
        c = 100.0 + i
        adj = c / 2 if split_at is not None and i < split_at else c   # a 2:1 split
        d = (pd.Timestamp("2021-01-04") + pd.Timedelta(days=i)).strftime("%Y-%m-%dT14:30:00Z")
        out.append({"timestamp": d, "open": c - 1, "high": c + 2, "low": c - 2, "close": c,
                    "adjustedClose": None, "volume": 1000 + i, "adjOrClose": adj})
    return out


@pytest.fixture
def api(monkeypatch):
    holder = {}
    monkeypatch.setattr(t, "_get", lambda path, params=None: {"candles": holder["bars"]})
    return holder


def test_rows_are_unchanged_below_the_cap(api):
    api["bars"] = _bars(10)
    r = t.get_candles("X", "2021-01-01")
    assert r["count"] == 10 and r["candles"] == api["bars"] and "truncated_from" not in r


def test_the_cap_keeps_the_last_bars_and_says_so(api):
    api["bars"] = _bars(1500)
    r = t.get_candles("X", "2021-01-01", max_bars=100)
    assert r["count"] == 100 and r["truncated_from"] == 1500
    assert r["candles"][-1] == api["bars"][-1]
    assert t.get_candles("X", "2021-01-01", max_bars=0)["count"] == 1500


def test_columnar_with_indicators_over_five_years_is_small(api):
    api["bars"] = _bars(1500)
    r = t.get_candles("X", "2021-01-01", fields="t,c", indicators="ema20,ema200,rsi14,atr14", max_bars=60)
    cols = r["columns"]
    assert set(cols) == {"t", "c", "ema20", "ema200", "rsi14", "atr14"}
    assert all(len(v) == 60 for v in cols.values())
    assert len(json.dumps(r)) < 10_000
    # warmed up over the WHOLE series, not the kept 60 bars
    closes = pd.Series([b["close"] for b in api["bars"]])
    assert cols["ema200"][-1] == round(float(closes.ewm(span=200, adjust=False).mean().iloc[-1]), 4)
    assert cols["t"][-1] == api["bars"][-1]["timestamp"][:10]


def test_adjusted_divides_pre_split_prices(api):
    api["bars"] = _bars(4, split_at=2)
    r = t.get_candles("X", "2021-01-01", format="columnar", fields="c,h", adjusted=True)
    assert r["columns"]["c"] == [50.0, 50.5, 102.0, 103.0]
    assert r["columns"]["h"][0] == 51.0


def test_unknown_names_are_refused_not_ignored(api):
    api["bars"] = _bars(3)
    assert t.get_candles("X", "2021-01-01", indicators="macd")["ok"] is False
    assert t.get_candles("X", "2021-01-01", format="columnar", fields="close")["ok"] is False
