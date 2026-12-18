"""Core-building candidates (CORE_CANDIDATES_V1). Every series here is made up."""
from __future__ import annotations

import pathlib
import sys
from datetime import date

import pandas as pd

from tradepro_strategies import core_candidates as C
from tradepro_strategies import spy_regime as S

TODAY = date(2026, 12, 18)


def up(n=260, start=100.0, step=0.3):
    return [start + i * step for i in range(n)]


def down(n=260):
    return [200.0 - i * 0.3 for i in range(n)]


def test_rsi_is_low_after_two_falls_and_high_after_two_rises():
    base = [100 + (i % 2) for i in range(40)]
    assert C.rsi(base + [99.0, 97.0]) < 10
    assert C.rsi(base + [103.0, 105.0]) > 90
    assert C.rsi([1.0, 2.0]) is None


def test_only_names_above_both_averages_with_a_sector_fund_above_its_own_are_listed():
    closes = {"UPA": up(), "DOWN": down(), "SHORT": up(50), "WEAKSEC": up(), "NOFUND": up()}
    last = {k: "2026-12-17" for k in closes}
    out = C.build(closes, last, etf_of={"UPA": "XLK", "DOWN": "XLK", "SHORT": "XLK", "WEAKSEC": "XLE"},
                  etf_above_50d={"XLK": True, "XLE": False}, today=TODAY)
    assert [r["symbol"] for r in out["rows"]] == ["UPA"]
    c = out["counts"]
    assert (c["not_in_uptrend"], c["short_history"], c["sector_fund_below_50d"], c["sector_fund_unknown"]) == (1, 1, 1, 1)
    assert out["placed_orders"] == 0 and "not a tested edge" in out["what_is_tested"]["order"]


def test_over_cap_names_and_held_names_are_shown_apart_not_listed():
    closes = {"CHIP": up(), "HELD": up(), "NEW": up()}
    out = C.build(closes, {k: "2026-12-17" for k in closes}, etf_of={k: "XLK" for k in closes},
                  etf_above_50d={"XLK": True}, over_cap={"CHIP": "chips"}, held={"held"}, today=TODAY)
    assert [r["symbol"] for r in out["rows"]] == ["NEW"]
    assert out["left_out_over_cap"] == [{"symbol": "CHIP", "segment": "chips"}]
    assert out["already_held_and_in_uptrend"] == ["HELD"] and "1 more left out" in out["headline"]


def test_at_most_three_per_sector_fund_strongest_six_months_first():
    closes = {f"T{i}": up(step=0.1 * (i + 1)) for i in range(5)}
    out = C.build(closes, {k: "2026-12-17" for k in closes}, etf_of={k: "XLK" for k in closes},
                  etf_above_50d={"XLK": True}, today=TODAY)
    assert [r["symbol"] for r in out["rows"]] == ["T4", "T3", "T2"] and out["counts"]["over_sector_limit"] == 2


def test_flags_dip_earnings_unchecked_earnings_and_a_bar_behind():
    dip = up() + [176.5, 175.5]
    closes = {"DIP": dip[-260:], "EARN": up(), "BLIND": up(step=0.2)}
    assert C.trend_row(closes["DIP"])["above_50d"]
    earn = {"DIP": {"on": None, "checked": True}, "EARN": {"on": "2026-12-23", "checked": True},
            "BLIND": {"on": None, "checked": False}}
    out = C.build(closes, {"DIP": "2026-12-17", "EARN": "2026-12-17", "BLIND": "2026-12-16"},
                  etf_of={"DIP": "XLK", "EARN": "XLF", "BLIND": "XLV"},
                  etf_above_50d={"XLK": True, "XLF": True, "XLV": True}, earnings_for=earn.get, today=TODAY)
    f = {r["symbol"]: " | ".join(r["flags"]) for r in out["rows"]}
    assert "dip: 2-day RSI" in f["DIP"] and "not a tested edge" in f["DIP"]
    assert "earnings on 2026-12-23" in f["EARN"]
    assert "NOT checked" in f["BLIND"] and "behind the list's date" in f["BLIND"]
    far = C.build({"EARN": up()}, {"EARN": "2026-12-17"}, etf_of={"EARN": "XLF"}, etf_above_50d={"XLF": True},
                  earnings_for=lambda s: {"on": "2027-02-01", "checked": True}, today=TODAY)
    assert far["rows"][0]["earnings"]["within_10_sessions"] is False and far["rows"][0]["flags"] == []


def test_names_not_read_inside_the_budget_are_named():
    t = iter([0, 0, 1000])
    df = pd.DataFrame({"close": up(600), "high": [x + 1 for x in up(600)], "low": [x - 1 for x in up(600)]},
                      index=pd.date_range("2024-01-01", periods=600, freq="B"))

    import tradepro_strategies.momentum_rotation as MR
    import tradepro_strategies.universe as U
    orig = (MR.load_universe, U.load_universe)
    MR.load_universe = lambda: (["AAA", "BBB"], {"AAA": "Information Technology", "BBB": "Information Technology"})
    U.load_universe = lambda **k: {"symbols": []}
    try:
        out = C.scan("http://127.0.0.1:9", None, budget_seconds=10, loader=lambda s, d: df, clock=lambda: next(t, 2000))
    finally:
        MR.load_universe, U.load_universe = orig
    assert out["not_read"] == ["BBB"] and "NOT READ" in out["headline"]
    assert "live book not read" in out["market_state"].get("book_note", "")


def test_market_state_matches_the_study_definition():
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backtests" / "studies"))
    import random

    import regime_conditioning_v1 as RC
    random.seed(7)
    c, h, l = [100.0], [101.0], [99.0]
    for _ in range(900):
        x = c[-1] * (1 + random.gauss(0.0004, 0.012))
        c.append(x); h.append(x * 1.006); l.append(x * 0.994)
    d = list(range(len(c)))
    ref = RC.build_regimes((c, h, l, c, d))
    for i in (600, 750, 900):
        assert S.state_at(c, h, l, i) == ref[i]
    frame = pd.DataFrame({"close": c, "high": h, "low": l}, index=pd.date_range("2023-01-02", periods=len(c), freq="B"))
    out = S.today(frame)
    assert out["available"] and (out["volatility"], out["trend"]) == ref[900]
    assert out["swing_lead_state"] == (ref[900] == ("med", "trend"))
    assert S.today(frame.tail(100))["available"] is False


def test_the_tool_the_job_and_the_follow_up_exist():
    import lambda_handler as H
    from tradepro_strategies.mcp import tools as t
    src = (pathlib.Path(t.__file__).parent / "server.py").read_text()
    assert "core_candidates" in H.JOBS and callable(t.core_candidates) and '@instrumented("core_candidates")' in src
    hook = (pathlib.Path(t.__file__).parents[1] / "cli" / "spread_candidates.py").read_text()
    assert "tradepro_strategies.cli.core_candidates" in hook
