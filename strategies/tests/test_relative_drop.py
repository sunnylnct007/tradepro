"""RELATIVE_DROP_BOOK_V1 — the paper book's rule, on synthetic bars."""
from __future__ import annotations

import ast
import pathlib

import numpy as np
import pandas as pd

from tradepro_strategies import relative_drop as RD

N = 300
DATES = pd.bdate_range(end="2027-01-29", periods=N)


def _spy(falling=True):
    return pd.Series(np.linspace(700, 600, N) if falling else np.linspace(600, 700, N), index=DATES)


def _flat(v=100.0):
    return pd.DataFrame({"open": np.full(N, v), "close": np.full(N, v), "volume": 1e6}, index=DATES)


def _dropper(at: int, to: float = 88.0):
    f = _flat()
    f.iloc[at:, f.columns.get_loc("open")] = to
    f.iloc[at:, f.columns.get_loc("close")] = to
    return f


def _start(i):
    return str(DATES[i].date())


def test_signal_buys_next_open_and_sells_the_tenth_close():
    at = N - 20
    f = _dropper(at)
    f.iloc[at + 1, 0] = 90.0                        # the next open
    f.iloc[at + 10, 1] = 99.0                       # 10th close, entry session = 1st
    b = RD.run({"AAA": f, "BBB": _flat()}, _spy(), _start(at))
    t, = b["closed_recent"]
    assert (t["signal_date"], t["entry_date"], t["exit_date"]) == tuple(_start(k) for k in (at, at + 1, at + 10))
    assert t["sessions_held"] == 10 and abs(t["pct"] - (99 / 90 - 1 - RD.COST) * 100) < 1e-2
    assert abs(t["excess_pct"] - (t["pct"] - 100 * (99 / 90 - 1) / 2)) < 1e-2     # less the universe's average


def test_silent_while_spy_is_above_its_200_day():
    b = RD.run({"AAA": _dropper(N - 20)}, _spy(falling=False), _start(N - 25))
    assert b["market_condition_met"] is False and b["record"]["trades"] == 0 and not b["open"]


def test_last_session_signal_waits_and_a_short_trade_stays_open():
    b = RD.run({"AAA": _dropper(N - 1), "BBB": _dropper(N - 5)}, _spy(), _start(N - 10))
    assert [w["symbol"] for w in b["buy_at_next_open_on_paper"]] == ["AAA"]
    assert [o["symbol"] for o in b["open"]] == ["BBB"] and b["record"]["trades"] == 0


def test_nothing_before_the_start_date_is_counted():
    b = RD.run({"AAA": _dropper(N - 20)}, _spy(), _start(N - 19))
    assert b["record"]["trades"] == 0 and not b["open"]


def test_a_corrupt_move_is_dropped_and_named():
    at = N - 20
    f = _dropper(at)
    f.iloc[at + 3, 1] = 400.0
    b = RD.run({"AAA": f}, _spy(), _start(at))
    assert b["record"]["trades"] == 0 and "AAA" in b["dropped"][0]


def test_marks():
    r = {"trades": 100, "signal_months": 6, "avg_pct": 1.0, "avg_excess_pct": 0.59}
    assert RD.verdict(r) == "PASS"
    assert RD.verdict({**r, "avg_excess_pct": 0.0}) == "FAIL"
    assert RD.verdict({**r, "avg_pct": -0.1}).startswith("below the mark")
    assert RD.verdict({**r, "signal_months": 5}).startswith("too few")
    assert RD.START == "2026-12-16"


def test_it_cannot_place_an_order():
    tree = ast.parse(pathlib.Path(RD.__file__).read_text())
    mods = {getattr(n, "module", None) or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    mods |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(k in m for m in mods for k in ("oms", "broker", "paper", "requests"))


def test_each_book_says_which_spy_closes_its_200_day_test_reads():
    # 29 Dec 2026: SPY 736.27 was below the unadjusted average (737.77) and above the
    # dividend-adjusted one (735.96). Each book follows its own study and says so.
    from tradepro_strategies import relative_drop as RD
    from tradepro_strategies.signals import sector_washout as W
    assert "dividends" in RD.SPY_SERIES and "not dividends" in W.SPY_SERIES and RD.SPY_SERIES != W.SPY_SERIES
    idx = pd.bdate_range("2024-01-01", periods=420)
    spy = pd.Series(np.linspace(100, 140, 420), index=idx)
    f = pd.DataFrame({"open": spy.values, "close": spy.values, "volume": 1e6}, index=idx)
    out = RD.run({"AAA": f}, spy, start=str(idx[300].date()))
    assert out["spy_series"] == RD.SPY_SERIES and out["spy_close"] == 140.0
    assert out["spy_200d_average"] == round(float(spy.rolling(200).mean().iloc[-1]), 2)
