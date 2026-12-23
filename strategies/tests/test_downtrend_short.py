"""downtrend_short — SHADOW_BOOKS_V1_TRADE_LOG.md §5 (variant D3 of TECHNICAL_SHORTS_V1). No orders."""
from __future__ import annotations

import ast
from pathlib import Path

import numpy as np
import pandas as pd

from tradepro_strategies import downtrend_short as DS
from tradepro_strategies.indicators import rsi

DAYS = [str(d.date()) for d in pd.bdate_range("2024-01-01", periods=420)]


def series(tail: list[float]) -> list[float]:
    """A long decline (well under its 200-day), then `tail`."""
    base = list(np.linspace(200, 100, 420 - len(tail)))
    return base + tail


def rally_then(after: list[float]) -> list[float]:
    up = [100 * 1.03 ** k for k in range(1, 9)]             # eight +3% closes: RSI above 70, still under the 200-day
    return series(up + [up[-1] * 0.955] + after)


def test_entry_needs_rsi_back_under_70_below_the_200_day_and_fills_at_the_next_open():
    c = rally_then([120.0, 119.0, 118.0, 117.0])
    r = rsi(pd.Series(c), 14).to_numpy()
    i = next(k for k in range(1, len(c)) if r[k - 1] > 70 > r[k])
    assert c[i] < pd.Series(c).rolling(200).mean().iloc[i]
    o = [x * 1.001 for x in c]
    closed, open_, _ = DS.replay("AAA", DAYS, o, c, start=DAYS[0])
    t = (closed + open_)[0]
    assert t["signal_date"] == DAYS[i] and t["entry_date"] == DAYS[i + 1] and t["entry"] == round(o[i + 1], 2)
    assert t["side"] == "short"


def test_no_entry_above_the_200_day():
    c = list(np.linspace(100, 200, 400)) + [200 * 1.03 ** k for k in range(1, 9)]
    c += [c[-1] * 0.955] + [c[-1] * 0.95] * 11
    closed, open_, _ = DS.replay("AAA", DAYS, c, c, start=DAYS[0])
    assert not closed and not open_


def test_a_fall_is_a_gain_and_the_cover_is_the_open_after_the_exit_close():
    c = rally_then([112.0, 104.0, 96.0, 90.0, 89.0, 88.0])   # falls until RSI is under 50
    closed, _, _ = DS.replay("AAA", DAYS, c, c, start=DAYS[0])
    t = closed[0]
    assert t["exit_why"] == "RSI below 50" and t["pct"] > 0 and t["exit"] < t["entry"]
    j = DAYS.index(t["exit_date"])
    assert rsi(pd.Series(c), 14).iloc[j - 1] < 50 and t["exit"] == round(c[j], 2)


def test_a_close_8_percent_above_entry_stops_it_at_a_loss():
    e = rally_then([])[-1] * 0.93                           # a second fall takes RSI back under 70
    c = rally_then([e, e, e * 1.09, e * 1.09, e * 1.09])
    closed, _, _ = DS.replay("AAA", DAYS, c, c, start=DAYS[0])
    t = closed[0]
    assert t["exit_why"].startswith("stop") and t["pct"] < -8


def test_the_cost_is_ten_basis_points_plus_one_percent_a_year_borrow():
    assert abs(DS._cost("2027-01-04", "2027-01-14") - (0.0010 + 0.01 * 10 / 365)) < 1e-12


def test_nothing_before_the_record_start_and_the_pass_mark_needs_the_count():
    c = rally_then([112.0, 104.0, 96.0, 90.0, 89.0, 88.0])
    assert DS.replay("AAA", DAYS, c, c, start="2099-01-01") == ([], [], [])
    assert DS.verdict([]).startswith("too few (0 of 100 closed trades, 0 of 25 signal dates)")
    rows = [{"symbol": f"S{i}", "signal_date": f"2027-01-{1 + i % 28:02d}", "pct": 0.5 + (i % 5) * 0.1} for i in range(120)]
    assert DS.verdict(rows) == "PASS"
    assert DS.verdict([{**r, "pct": -0.2} for r in rows]) == "FAIL"


def test_it_says_it_failed_its_backtest_and_imports_no_broker():
    f = pd.DataFrame({"open": rally_then([112.0] * 6), "close": rally_then([112.0] * 6), "volume": 1e6},
                     index=pd.to_datetime(DAYS))
    sink: dict = {}
    out = DS.build(lambda s: f, ["AAA"], sink=sink)
    assert out["warning"] == "failed its backtest" and out["placed_orders"] == 0 and "downtrend_short" in sink
    src = Path(DS.__file__).read_text()
    mods = {n.module or "" for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom)}
    assert not [m for m in mods if any(w in m.lower() for w in ("oms", "order", "broker", "execution"))]
