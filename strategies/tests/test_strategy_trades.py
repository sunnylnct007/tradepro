"""SHADOW_BOOKS_V1_TRADE_LOG acceptance tests (spec §9) for step 1. Tests 4 and 5
(history is fixed; a re-run adds nothing) are the store's and run on Postgres in
backend/TradePro.Api.Tests/StrategyTrades. Test 8 (rotation) belongs to step 5."""
from __future__ import annotations

import ast
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from tradepro_strategies import shadow_books as SB
from tradepro_strategies import strategy_trades as ST

ROOT = Path(__file__).resolve().parents[1] / "tradepro_strategies"
DAYS = pd.bdate_range("2023-01-02", periods=1000)
SESSION = str(DAYS[900].date())


def frame(seed: int, drift: float = 0.0003) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(drift, 0.012, len(DAYS))))
    o = c * (1 + rng.normal(0, 0.003, len(DAYS)))
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) * 1.006, "low": np.minimum(o, c) * 0.994, "close": c}, index=DAYS)


FRAMES = {"SPY": frame(1), "QQQ": frame(2), "XLK": frame(3, -0.0004), "AAA": frame(4), "ETF1": frame(5)}
EARN = {"AAA": [str(DAYS[840].date()), str(DAYS[903].date())]}


def ctx(frames=None, earn=None) -> ST.Context:
    f = FRAMES if frames is None else frames
    e = EARN if earn is None else earn
    return ST.Context(lambda s: f.get(s), {"AAA": "Information Technology"}.get, lambda s: e.get(s))


# 2 ── V1 unchanged
def test_v1_labels_equal_daily_evaluation_conditions(monkeypatch):
    from tradepro_strategies import daily_evaluation as DE
    monkeypatch.setattr(DE, "_closes", lambda sym, lookback_days=420: FRAMES[sym]["close"] if sym in FRAMES else None)
    for i in (400, 650, 900, 999):
        s = str(DAYS[i].date())
        want, got = DE.conditions(date.fromisoformat(s)), ST.labels("AAA", s, ctx())
        assert (got["market_trend"], got["volatility"], got["day_type"]) == (want["market_trend"], want["volatility"], want["day_type"])
        assert got["sector_selloff"] == ("yes" if want["sectors"]["Information Technology"]["selloff"] else "no")
        assert got["conditions_version"] == "EVALUATION_CONDITIONS_V2"


# 3 ── no look-ahead
def test_changing_any_bar_after_the_signal_session_changes_no_label():
    before = ST.labels("AAA", SESSION, ctx())
    later = {k: v.copy() for k, v in FRAMES.items()}
    for v in later.values():
        v.iloc[901:] = v.iloc[901:] * 3.7
    assert ST.labels("AAA", SESSION, ctx(later)) == before
    assert before["spy_state"] in ("range", "neutral", "trend") and before["spy_vol_third"] in ("low", "medium", "high")
    assert before["atr_third"] in ("low", "medium", "high") and before["atr_pct"] > 0
    assert before["sector_trend"] in ("above", "below") and before["stock_trend"] in ("above", "below")
    assert before["earnings_near"] == "before"                       # a report three sessions after the signal
    # and a bar ON the session does move them: the labels are read from it, not from nothing
    same = {k: v.copy() for k, v in FRAMES.items()}
    same["AAA"].iloc[900] = same["AAA"].iloc[900] * 0.5
    assert ST.labels("AAA", SESSION, ctx(same))["atr_pct"] != before["atr_pct"]


def test_a_missing_input_is_unknown_never_a_guess():
    thin = {"SPY": FRAMES["SPY"].iloc[:150], "AAA": FRAMES["AAA"].iloc[:150]}
    got = ST.labels("AAA", str(DAYS[149].date()), ctx(thin, {}))
    assert {got[k] for k in ST.TEXT_LABELS if k not in ("volatility", "atr_third")} == {"unknown"}
    assert got["atr_pct"] is not None and got["volatility"] in ("calm", "normal", "stressed")
    stale = {**FRAMES, "XLK": FRAMES["XLK"].iloc[:890]}            # the sector fund's bars stop before the session
    got = ST.labels("AAA", SESSION, ctx(stale))
    assert (got["sector_selloff"], got["sector_trend"]) == ("unknown", "unknown")
    assert ST.labels("ETF1", SESSION, ctx())["sector_trend"] == "unknown"       # no sector: no sector labels


def test_earnings_near_before_after_none_unknown():
    assert ST.earnings_near(["2026-12-28"], "2026-12-22") == "before"            # 4 sessions ahead
    assert ST.earnings_near(["2026-12-30"], "2026-12-22") == "none"              # 6 sessions ahead, and scheduled
    assert ST.earnings_near(["2026-12-16", "2027-03-16"], "2026-12-22") == "after"
    assert ST.earnings_near(["2026-11-20"], "2026-12-22") == "none"              # reported a month ago
    assert ST.earnings_near(["2026-09-20"], "2026-12-22") == "unknown"           # nothing scheduled and one is due
    assert ST.earnings_near([], "2026-12-22") == "unknown" and ST.earnings_near(None, "2026-12-22") == "unknown"


def _trades(n_closed=3):
    closed = [{"symbol": "AAA", "kind": "sector_stock", "signal_date": str(DAYS[880 + 3 * i].date()),
               "entry_date": str(DAYS[881 + 3 * i].date()), "entry": 100.0 + i, "exit_date": str(DAYS[883 + 3 * i].date()),
               "exit": 101.0 + i, "exit_why": "target", "sessions": 2, "pct": round(1.0 - 0.7 * i, 3), "usd": 1.0}
              for i in range(n_closed)]
    open_ = [{"symbol": "AAA", "kind": "sector_stock", "signal_date": str(DAYS[997].date()), "entry_date": str(DAYS[998].date()),
              "entry": 120.0, "mark": 121.0, "mark_date": str(DAYS[999].date()), "pct": 0.73, "usd": 73.0}]
    return closed, open_


# 1 ── totals agree
def test_closed_count_and_average_equal_the_scoreboards_record():
    closed, open_ = _trades(5)
    rows = ST.rows_for("swing", SB.VERSION, "2026-09-09", closed, open_, ctx())
    mine = [r for r in rows if r["status"] == "closed"]
    rec = SB.summarise(closed)
    assert len(mine) == rec["trades"] and round(float(np.mean([r["pct"] for r in mine])), 3) == rec["avg_pct"]
    assert [r["status"] for r in rows].count("open") == 1 and rows[-1]["mark"] == 121.0 and rows[-1]["exit"] is None
    assert rows[0]["entry_at"].endswith("T00:00:00Z") and rows[0]["excess_pct"] is not None
    assert all(r[k] is not None for r in rows for k in ST.TEXT_LABELS)


def test_forward_needs_the_rule_frozen_and_the_log_started():
    c = [{"symbol": "AAA", "signal_date": d, "entry_date": d, "entry": 1.0, "exit_date": d, "exit": 1.0, "sessions": 1, "pct": 0.0}
         for d in ("2026-12-21", "2026-12-22", "2027-01-04")]
    assert [r["forward"] for r in ST.rows_for("swing", "V", "2026-09-09", c, [], ctx())] == [False, True, True]
    assert [r["forward"] for r in ST.rows_for("later", "V", "2027-01-01", c, [], ctx())] == [False, False, True]


# 6 ── short sign
def test_a_short_at_100_covered_at_95_is_positive():
    assert ST.signed_pct("short", 100.0, 95.0) == 5.0
    assert ST.signed_pct("long", 100.0, 95.0) == -5.0
    assert ST.signed_pct("short", 100.0, 95.0, cost=0.001) == 4.9


# 7 ── one bad book
def test_a_book_that_raises_leaves_the_others_written_and_is_named():
    closed, open_ = _trades()
    sink = {"swing": {"closed": closed, "open": open_}, "pullback": {"closed": closed, "open": []}}
    posted = []

    def post(book, version, rows):
        if book == "swing":
            raise RuntimeError("store answered HTTP 500")
        posted.append((book, len(rows)))
        return {"inserted": len(rows)}

    res = ST.write_books(sink, ctx(), post)
    assert posted == [("pullback", 3)] and res["pullback"]["ok"] and res["pullback"]["inserted"] == 3
    assert not res["swing"]["ok"] and "HTTP 500" in res["swing"]["error"]
    assert not res["relative_drop"]["ok"] and "no trades list" in res["relative_drop"]["error"]


def test_numpy_values_and_nan_never_reach_the_store():
    import json
    closed, _ = _trades(1)
    closed[0].update(sessions=np.int64(2), pct=np.float64(1.5), entry=float("nan"))
    seen = []
    ST.write_books({"swing": {"closed": closed, "open": []}}, ctx(), lambda b, v, rows: seen.extend(rows) or {},
                   spec={"swing": ("V", "2026-09-09", None)})
    json.dumps(seen, allow_nan=False)
    assert seen[0]["entry"] is None and type(seen[0]["sessions"]) is int


# 9 ── small cells
def test_29_trades_show_a_count_only_and_30_show_an_average():
    row = lambda i: {"book": "swing", "status": "closed", "pct": 1.0 if i % 3 else -1.0,          # noqa: E731
                     "signal_date": f"2027-01-{1 + i % 20:02d}", "spy_state": "trend"}
    small, enough = ST.cell([row(i) for i in range(29)]), ST.cell([row(i) for i in range(30)])
    assert small["closed"] == 29 and "avg_pct" not in small and "win_pct" not in small and small["signal_dates"] == 20
    assert enough["closed"] == 30 and enough["avg_pct"] == round(float(np.mean([1.0 if i % 3 else -1.0 for i in range(30)])), 3)
    s = ST.summary([row(i) for i in range(30)] + [{**row(1), "spy_state": "range"}, {**row(2), "status": "open"}])
    assert s["swing"]["by"]["trend"]["closed"] == 30 and "avg_pct" not in s["swing"]["by"]["range"] and s["swing"]["open"] == 1


def test_the_shadow_books_hand_over_every_trade_not_the_recent_slice():
    from tradepro_strategies import relative_drop as RD
    cal = pd.bdate_range("2025-01-01", periods=420)
    spy = pd.Series(np.linspace(500, 400, 420), index=cal)
    px = np.linspace(100, 90, 420)
    px[300:] *= 0.85
    f = pd.DataFrame({"open": px, "close": px, "raw_close": px}, index=cal)
    sink: dict = {}
    out = RD.run({"AAA": f}, spy, start=str(cal[250].date()), sink=sink)
    assert len(sink["relative_drop"]["closed"]) == out["record"]["trades"] >= 1
    rows = ST.rows_for("relative_drop", RD.VERSION, RD.START, sink["relative_drop"]["closed"], [], ctx(),
                       timed_exit=f"{RD.HOLD} sessions held")
    assert rows[0]["exit_why"] == "10 sessions held" and rows[0]["sessions"] == RD.HOLD


# 10 ── no orders
def test_no_broker_module_is_imported():
    src = (ROOT / "strategy_trades.py").read_text()
    mods = {n.module or "" for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom)} | {
        a.name for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Import) for a in n.names}
    assert not [m for m in mods if any(w in m.lower() for w in ("oms", "order", "broker", "execution", "ib_insync"))]
    assert "/api/oms" not in src and SB.build.__doc__ and '"placed_orders": 0' in (ROOT / "shadow_books.py").read_text()


# ── more books (build steps 2, 4 and 5; owner 23 Dec 2026: capture as many trades as possible) ──


def test_an_intraday_trade_is_labelled_from_the_session_before_and_keeps_its_own_side():
    day, prev = str(DAYS[900].date()), str(DAYS[899].date())
    raw = [{"rule": "rule7", "date": day, "symbol": "AAA", "side": "short", "entry_time": "10:05", "entry": 100.0,
            "exit": 95.0, "exit_why": "close", "pct": 4.94, "final": True}]
    shaped = ST.intraday_trades(raw, ctx())
    row = ST.rows_for("rule7_breakout", ST.INTRADAY_VERSION, "2026-11-16", shaped, [], ctx(), side="long")[0]
    assert row["side"] == "short" and row["pct"] > 0 and row["sessions"] == 0 and row["excess_pct"] is None
    assert row["entry_at"].startswith(day + "T1") and row["exit_at"] is None and row["kind"] == "intraday"
    want = ST.labels("AAA", prev, ctx())
    assert {k: row[k] for k in ST.TEXT_LABELS} == {k: want[k] for k in ST.TEXT_LABELS}
    # acceptance test 3, intraday half: the trade's own daily bar changes no label
    moved = {k: v.copy() for k, v in FRAMES.items()}
    for v in moved.values():
        v.iloc[900:] = v.iloc[900:] * 2.9
    again = ST.rows_for("rule7_breakout", ST.INTRADAY_VERSION, "2026-11-16", ST.intraday_trades(raw, ctx(moved)), [], ctx(moved))[0]
    assert {k: again[k] for k in ST.TEXT_LABELS} == {k: row[k] for k in ST.TEXT_LABELS}


def test_an_intraday_trade_with_no_earlier_session_is_unknown_not_guessed():
    raw = [{"rule": "rule2", "date": str(DAYS[0].date()), "symbol": "AAA", "side": "short", "entry_time": "10:30",
            "entry": 50.0, "exit": 50.5, "exit_why": "stop", "pct": -1.06}]
    row = ST.rows_for("rule2_gap_short", ST.INTRADAY_VERSION, "2026-11-16", ST.intraday_trades(raw, ctx()), [], ctx())[0]
    assert all(row[k] == "unknown" for k in ST.TEXT_LABELS) and row["atr_pct"] is None


def test_a_published_lane_becomes_trades_entered_at_the_signal_close():
    lane = {"signal_bar": "2026-12-22",
            "open": [{"symbol": "AAA", "entry_date": "2026-12-21", "entry_price": 200.0, "mark_pct": 1.5, "last_date": "2026-12-22"},
                     {"symbol": "BBB", "entry_date": "2026-12-22", "entry_price": 50.0, "last_close": 49.0},
                     {"symbol": "CCC", "entry_date": "2026-12-22", "open": True, "no_bars": True}],
            "closed": [{"symbol": "DDD", "entry_date": "2026-12-21", "entry_price": 10.0, "exit_date": "2026-12-22",
                        "exit_price": 9.7, "exit_reason": "stop", "ret_pct": -3.0, "sessions": 1}]}
    t = ST.lane_trades(lane, "2026-12-22")
    assert [x["symbol"] for x in t["open"]] == ["AAA", "BBB"] and t["open"][0]["mark"] == 203.0
    assert t["open"][1]["pct"] == -2.0 and t["open"][1]["mark_date"] == "2026-12-22"
    c = t["closed"][0]
    assert (c["signal_date"], c["entry_date"], c["exit_why"], c["sessions"], c["pct"]) == ("2026-12-21", "2026-12-21", "stop", 1, -3.0)


def test_a_board_that_cannot_be_read_leaves_its_books_unwritten_and_named():
    def get(universe):
        if universe == "desk_verdicts":
            raise RuntimeError("HTTP 503")
        return {"signal_bar": "2026-12-22", "fast_lane": {"open": [], "closed": []}, "trend_lane": {"open": [], "closed": []}}
    sink: dict = {}
    problems = ST.board_books(get, sink)
    assert set(sink) == {"playbook_fast", "playbook_trend"} and "503" in problems["desk_verdicts"]
    res = ST.write_books(sink, ctx(), lambda b, v, rows: {"inserted": len(rows)})
    assert res["playbook_fast"]["ok"] and not res["desk_verdict"]["ok"]      # nothing posted: nothing flagged as vanished


def test_every_book_of_the_spec_built_so_far_is_in_the_writer():
    assert set(ST.books_spec()) == {"swing", "swing_5_session", "pullback", "relative_drop", "rule7_breakout", "rule2_gap_short",
                                    "downtrend_short", "rotation", "rotation_defensive", "playbook_fast",
                                    "playbook_trend", "desk_verdict"}
    assert ST.books_spec()["downtrend_short"][3] == "short" and ST.books_spec()["rule2_gap_short"][3] == "short"


# ── GATED_DIP_PAPER_V1 step 1: the gate columns ────────────────────────
def test_the_swing_gate_is_spys_state_at_the_session_before_the_signal():
    from tradepro_strategies import spy_regime as SR
    closed, open_ = _trades(3)
    rows = ST.rows_for("swing", SB.VERSION, "2026-09-09", closed, open_, ctx())
    spy = FRAMES["SPY"]
    c, h, l = (list(map(float, spy[k])) for k in ("close", "high", "low"))
    for r in rows:
        i = list(spy.index).index(pd.Timestamp(r["signal_date"])) - 1
        assert r["gate_date"] == str(spy.index[i].date()) and r["gate_date"] < r["signal_date"]
        assert r["gate_on"] == SR.gate_on(SR.state_at(c, h, l, i)) and r["gate_on"] is not None
    # only the swing book carries it
    assert {(r["gate_date"], r["gate_on"]) for r in ST.rows_for("pullback", SB.VERSION, "2026-09-09", closed, open_, ctx())} == {(None, None)}


def test_the_gate_cannot_see_the_signal_days_bar_or_any_later_one():
    closed, _ = _trades(1)
    sig = pd.Timestamp(closed[0]["signal_date"])
    before = ST.rows_for("swing", SB.VERSION, "2026-09-09", closed, [], ctx())[0]
    moved = {k: v.copy() for k, v in FRAMES.items()}
    later = moved["SPY"].index >= sig                                # the signal day and everything after
    moved["SPY"].loc[later, ["open", "high", "low", "close"]] *= 3.0
    after = ST.rows_for("swing", SB.VERSION, "2026-09-09", closed, [], ctx(moved))[0]
    assert (after["gate_date"], after["gate_on"]) == (before["gate_date"], before["gate_on"])


def test_the_gate_is_empty_not_guessed_when_spy_cannot_say():
    closed, _ = _trades(1)
    thin = {**FRAMES, "SPY": FRAMES["SPY"].iloc[700:]}               # under two years of SPY before the signal
    row = ST.rows_for("swing", SB.VERSION, "2026-09-09", closed, [], ctx(thin))[0]
    assert (row["gate_date"], row["gate_on"]) == (None, None)


def test_gate_on_means_trending_with_medium_or_high_volatility():
    from tradepro_strategies.spy_regime import gate_on
    assert gate_on(("med", "trend")) and gate_on(("high", "trend"))
    assert gate_on(("low", "trend")) is False and gate_on(("high", "range")) is False and gate_on(("med", "neutral")) is False
    assert gate_on(None) is None


def test_the_record_can_be_read_by_gate():
    rows = [{"book": "swing", "status": "closed", "pct": 1.0, "signal_date": "2026-12-22", "gate_on": g}
            for g in (True, True, False, None)]
    assert {k: v["closed"] for k, v in ST.summary(rows, "gate_on")["swing"]["by"].items()} == {"on": 2, "off": 1, "not set": 1}
