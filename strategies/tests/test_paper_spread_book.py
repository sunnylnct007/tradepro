"""PAPER_SPREAD_BOOK_V1 acceptance tests (spec §10), on the pure rule module."""
from __future__ import annotations

import ast
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from tradepro_strategies import paper_spread_book as B

ROOT = Path(__file__).resolve().parents[1] / "tradepro_strategies"


def _leg(strike, bid, ask, delta):
    return {"strike": float(strike), "bid": bid, "ask": ask, "delta": delta}


CHAIN = [_leg(110, 6.0, 6.4, -0.48), _leg(105, 3.9, 4.2, -0.36), _leg(102.5, 3.0, 3.3, -0.29), _leg(100, 2.3, 2.5, -0.24),
         _leg(97.5, 1.7, 1.9, -0.19), _leg(95, 1.2, 1.4, -0.15), _leg(92.5, 0.9, 1.1, -0.11), _leg(90, 0.6, 0.8, -0.08)]


def _study_pick(legs, S):
    """The selection lines of `trades()` in backtests/studies/rich_iv_spreads_v1.py, on a frame."""
    x = pd.DataFrame(legs)
    s = x[(x.bid > 0) & (x.ask >= x.bid) & x.delta.abs().between(0.20, 0.30)]
    sh = s.iloc[(s.delta.abs() - 0.25).abs().argsort()[:1]].iloc[0]
    gap = sh.strike - x.strike
    c = x[(x.ask > 0) & (gap >= 0.025 * S) & (gap <= 0.08 * S)]
    lg = c.iloc[(c.strike - (sh.strike - 0.05 * S)).abs().argsort()[:1]].iloc[0]
    return float(sh.strike), float(lg.strike)


# 1 ── held quotes
def test_quotes_identical_to_an_earlier_sessions_capture_are_held_quotes():
    assert B.held_quotes((2.3, 2.5, 1.2, 1.4), (2.30, 2.50, 1.20, 1.40))
    assert not B.held_quotes((2.3, 2.5, 1.2, 1.41), (2.30, 2.50, 1.20, 1.40))      # one cent moved: a market
    assert not B.held_quotes((2.3, 2.5, 1.2, 1.4), None)                           # nothing captured to compare


# 2 ── market closed, holiday, after an early close
def test_no_session_on_a_holiday_before_the_open_or_after_an_early_close():
    days = [date(2026, 12, 23), date(2026, 12, 24), date(2026, 12, 28)]           # 25 Dec is a holiday
    close = lambda d: datetime(d.year, d.month, d.day, 18 if d.day == 24 else 21, 0, tzinfo=timezone.utc)  # noqa: E731
    at = lambda *a: datetime(2026, 12, *a, tzinfo=timezone.utc)                   # noqa: E731
    assert B.session(at(23, 19, 45), days, close)["open"]
    assert not B.session(at(25, 19, 45), days, close)["open"]                     # holiday
    assert not B.session(at(23, 13, 0), days, close)["open"]                      # before 09:30 New York
    half = B.session(at(24, 19, 45), days, close)
    assert not half["open"] and half["half_day"] and "early close" in half["reason"]
    assert B.session(at(24, 16, 45), days, close)["open"]
    # the one run slot: 75 minutes before the close, retried until 30 minutes before it
    assert B.in_run_slot(at(23, 19, 45), close(date(2026, 12, 23)))
    assert not B.in_run_slot(at(23, 16, 45), close(date(2026, 12, 23)))           # the half-day slot on a full day
    assert B.in_run_slot(at(24, 16, 45), close(date(2026, 12, 24)))
    assert not B.in_run_slot(at(23, 20, 31), close(date(2026, 12, 23)))


# 3 ── strike choice equals the tested rule's
def test_the_strikes_are_the_ones_the_tested_rule_picks():
    for spot in (108.0, 104.0, 112.0):
        sh, lg, why = B.choose(CHAIN, spot)
        assert why == "chosen" and (sh["strike"], lg["strike"]) == _study_pick(CHAIN, spot)
    sh, lg, why = B.choose([_leg(100, 2.3, 2.5, -0.45)], 108.0)
    assert sh is None and why.startswith("no_short")
    sh, lg, why = B.choose([_leg(100, 2.3, 2.5, -0.25), _leg(99, 2.0, 2.2, -0.22)], 108.0)
    assert lg is None and why.startswith("no_long")


def test_the_expiry_is_30_to_45_days_out_nearest_37():
    t = date(2026, 12, 23)
    assert B.pick_expiry(["2027-01-15", "2027-01-22", "2027-01-29", "2027-02-19"], t) == "2027-01-29"   # 37 days
    assert B.pick_expiry(["2027-01-15", "2027-02-19"], t) is None                                       # 23 and 58 days
    assert B.candidate_fridays(t) == ["2027-01-29", "2027-01-22", "2027-02-05"]


# 4 ── earnings
def test_a_report_before_expiry_or_an_unknown_date_leaves_the_name_out():
    from tradepro_strategies.income_spreads import earnings_answer
    t, e = date(2026, 12, 23), "2027-01-29"
    assert not B.earnings_gate("single", "2027-01-20", "scheduled", t, e)[0]
    assert B.earnings_gate("single", "2027-02-10", "scheduled", t, e)[0]
    assert B.earnings_gate("etf", None, "", t, e)[0]
    # an estimate within 7 days after the expiry is "unknown" to the store's own reader, and unknown is left out
    nxt, basis = earnings_answer(["2025-02-03", "2025-05-05", "2025-08-04", "2025-11-03", "2026-02-02", "2026-05-04",
                                  "2026-08-03", "2026-11-02"], e, today=t.isoformat())
    assert nxt is None and "too close to rule out" in basis
    ok, why = B.earnings_gate("single", nxt, basis, t, e)
    assert not ok and why.startswith("earnings_unknown")


# 5 ── IV rank and the arms
def test_99_readings_are_unranked_and_the_line_is_50():
    t = date(2026, 12, 23)
    def readings(n):
        days = pd.bdate_range(end="2026-12-22", periods=n)
        return [(d.date().isoformat(), v) for d, v in zip(days, np.linspace(0.20, 0.60, n))]
    r99 = B.iv_rank(0.40, readings(99), t)
    assert r99["iv_rank"] is None and r99["iv_rank_readings"] == 99 and B.arm_of(r99["iv_rank"]) == B.UNRANKED
    at50 = B.iv_rank(0.40, readings(100), t)
    assert at50["iv_rank"] == 50.0 and B.arm_of(at50["iv_rank"]) == B.RULE
    under = B.iv_rank(0.3996, readings(100), t)
    assert under["iv_rank"] == 49.9 and B.arm_of(under["iv_rank"]) == B.CONTROL
    assert B.iv_rank(0.40, readings(100) + [(t.isoformat(), 9.0)], t)["iv_high_1y"] == 0.60   # today is not in its own window
    assert B.iv_rank(None, readings(150), t)["iv_rank"] is None


def test_one_unit_per_name_and_expiry_and_control_may_later_enter_rule():
    assert B.may_enter(B.RULE, set()) == (True, False)
    assert B.may_enter(B.RULE, {B.CONTROL}) == (True, True)          # also_control
    assert B.may_enter(B.CONTROL, {B.RULE}) == (False, False)
    assert B.may_enter(B.RULE, {B.RULE}) == (False, False)
    assert B.may_enter(B.RULE, {B.UNRANKED}) == (False, False)
    rows = B.mark_signals([{"arm": B.RULE, "symbol": s, "expiry": "2027-01-29", "iv_rank": r}
                           for s, r in (("A", 55), ("B", 90), ("C", 70))] +
                          [{"arm": B.CONTROL, "symbol": "D", "expiry": "2027-01-29", "iv_rank": 10}])
    assert [r["symbol"] for r in rows if r["signal"]] == ["B", "C"]


# 6 ── fills
def test_q25_is_a_quarter_of_the_way_from_mid_to_the_natural():
    sh, lg = _leg(100, 1.4, 1.8, -0.25), _leg(95, 0.6, 1.0, -0.15)   # mid 1.60 − 0.80, natural 1.40 − 1.00
    c = B.credits({**sh, "bid": 1.6, "ask": 2.0}, {**lg, "bid": 0.6, "ask": 1.0})
    assert (c["credit_mid"], c["credit_natural"], c["credit_q25"]) == (1.0, 0.6, 0.9)
    k = B.costs({**sh, "bid": 1.0, "ask": 1.4}, {**lg, "bid": 0.7, "ask": 0.7})
    assert (k["cost_mid"], k["cost_natural"], k["cost_q25"]) == (0.5, 0.7, 0.55)
    assert B.credits(_leg(100, 0.5, 0.6, -0.25), _leg(95, 0.6, 0.7, -0.2)) is None      # no credit


SPREAD = {"id": 7, "arm": B.RULE, "symbol": "AAA", "expiry": "2027-01-29", "entry_at_utc": "2026-12-23T19:45:00+00:00",
          "short_strike": 100.0, "long_strike": 95.0, "width": 5.0,
          "credit_mid": 1.0, "credit_q25": 0.9, "credit_natural": 0.6}


# 7 ── X1 at one fill and not another
def test_x1_closes_at_mid_and_leaves_the_natural_fill_open():
    mark = {"spread_id": 7, "session": "2027-01-05", "status": "ok", "cost_mid": 0.48, "cost_q25": 0.53, "cost_natural": 0.68}
    out = B.exits_at_mark(SPREAD, mark, set())
    assert [(x["exit"], x["fill"]) for x in out] == [("X1", "mid")]
    assert out[0]["pnl_share_of_width"] == round((1.0 - 0.48) / 5 - 0.004, 6)
    assert B.exits_at_mark(SPREAD, mark, {("X1", "mid")}) == []                    # written once
    assert B.exits_at_mark(SPREAD, {**mark, "status": "mark_missing"}, set()) == []
    blown = B.exits_at_mark(SPREAD, {**mark, "cost_mid": 3.1, "cost_q25": 3.2, "cost_natural": 3.4}, set())
    assert {(x["exit"], x["fill"]) for x in blown} == {("X2", f) for f in B.FILLS}


# 8 ── expiry
def test_expiry_settles_on_the_close():
    out = B.settle(SPREAD, 97.0, "2027-01-29", {("X1", "mid")})
    assert len(out) == 8 and ("X1", "mid") not in {(x["exit"], x["fill"]) for x in out}
    x3 = next(x for x in out if (x["exit"], x["fill"]) == ("X3", "q25"))
    assert "loss 3.00 of 5.00" in x3["reason"]                                      # 60% of width before credit and fees
    assert x3["pnl_share_of_width"] == round((0.9 - 3.0) / 5 - 0.004, 6)
    worthless = next(x for x in B.settle(SPREAD, 104.0, "2027-01-29", set()) if (x["exit"], x["fill"]) == ("X3", "q25"))
    assert worthless["pnl_share_of_width"] == round(0.9 / 5 - 0.002, 6)             # one fee: nothing was paid to close
    assert B.settle(SPREAD, 80.0, "2027-01-29", set())[0]["reason"].startswith("expired: close 80.00, loss 5.00")


def test_the_readout_keeps_arms_apart_and_says_how_far_the_first_read_is():
    spreads = [{**SPREAD, "id": i, "symbol": f"S{i}", "arm": (B.RULE if i % 2 else B.CONTROL)} for i in range(1, 7)]
    exits = [x for s in spreads for x in B.settle(s, 104.0, "2027-01-29", set())]
    r = B.readout(spreads, [], exits, sessions_between=lambda a, b: [], today="2027-02-01")
    cell = next(c for c in r["record"] if (c["arm"], c["exit"], c["fill"]) == (B.RULE, "X3", "q25"))
    assert cell["closed"] == 3 and cell["won_pct"] == 100.0 and cell["independent_expiries"] == 1
    assert r["first_read"]["closed"] == 3 and not r["first_read"]["reached"]
    assert not r["verdict"]["X1"]["ready"] and "gates" not in r["verdict"]["X1"]
    assert B.independent_expiries(["2027-01-29", "2027-02-05", "2027-02-19", "2027-03-19"]) == 3
    assert B.contracts_for(4000.0, 5.0, 0.9) == 9 and B.contracts_for(None, 5.0, 0.9) is None


# 10 ── no orders
def test_no_order_route_is_imported_and_no_order_is_sent():
    for f in ("paper_spread_book.py", "cli/paper_spread_book.py"):
        src = (ROOT / f).read_text()
        mods = {n.module or "" for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom)} | {
            a.name for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Import) for a in n.names}
        assert not [m for m in mods if any(w in m.lower() for w in ("oms", "order", "broker", "execution", "ib_insync"))], f
        assert "/api/oms" not in src and "/orders" not in src
    assert '"placed_orders": 0' in (ROOT / "cli/paper_spread_book.py").read_text()


def test_the_iv_backfill_leaves_captured_days_alone():
    import pytest

    from tradepro_strategies.cli.iv_backfill import only_missing
    series = [("2026-01-05", 0.30), ("2026-12-21", 0.41)]
    assert only_missing(series, {"2026-12-21"}) == [("2026-01-05", 0.30)]
    with pytest.raises(RuntimeError):
        only_missing(series, None)                    # store unread: write nothing, not everything


# ── the 22 Dec 2026 fault: one unretried volatility read filed all 52 rows UNRANKED ──


class _FakeApi:
    def __init__(self, snaps, series=None, book=None):
        self.snaps, self.series, self._book, self.asked, self.sent = list(snaps), series or [], book, 0, None

    def get(self, path, **kw):
        if "quote" in path:
            self.asked += 1
            return {"snapshot": {"7283": self.snaps.pop(0) if self.snaps else None, "31": "100"}}
        return {"series": self.series}

    def book(self):
        return self._book

    def store(self, **rows):
        self.sent = rows
        return {"ranked_late": len(rows.get("late_ranks") or [])}


def test_the_volatility_read_is_retried_and_na_is_not_a_reading():
    from datetime import date
    from tradepro_strategies.cli import paper_spread_book as C
    api = _FakeApi([None, "N/A", "41.5%"])
    assert C.iv_now(api, "AAA", date(2026, 12, 23), series=[], sleep=lambda s: None) == (0.415, C.IV_LIVE)
    assert api.asked == 3


def test_with_no_live_reading_the_latest_stored_one_is_used_and_labelled():
    from datetime import date
    from tradepro_strategies.cli import paper_spread_book as C
    series = [{"trade_date": "2026-12-21T00:00:00", "iv": 0.50, "source": "ibkr_web_7283"},
              {"trade_date": "2026-12-22T00:00:00", "iv": 0.61, "source": "ibkr_web_7283"}]
    v, src = C.iv_now(_FakeApi([]), "AAA", date(2026, 12, 23), series=series, sleep=lambda s: None)
    assert v == 0.61 and src.startswith("stored daily reading 2026-12-22 (ibkr_web_7283)") and "no live reading" in src
    old = [{"trade_date": "2026-12-10T00:00:00", "iv": 0.5, "source": "x"}]
    assert C.iv_now(_FakeApi([]), "AAA", date(2026, 12, 23), series=old, sleep=lambda s: None) == (None, None)


def test_rows_filed_unranked_are_ranked_late_from_that_sessions_stored_reading():
    from tradepro_strategies.cli import paper_spread_book as C
    days = pd.bdate_range("2026-06-01", "2026-12-21")
    series = [{"trade_date": str(d.date()), "iv": 0.20 + 0.40 * k / (len(days) - 1), "source": "ibkr_gateway_hist_iv"}
              for k, d in enumerate(days)]
    series.append({"trade_date": "2026-12-22", "iv": 0.50, "source": "ibkr_web_7283"})
    row = lambda i, sym, **kw: {"id": i, "arm": "UNRANKED", "symbol": sym, "expiry": "2027-01-29T00:00:00",       # noqa: E731
                                "entry_at_utc": "2026-12-22T19:45:35Z", **kw}
    book = {"spreads": [row(1, "AAA"), row(2, "BBB"), row(3, "CCC", entry_at_utc="2026-12-23T19:45:00Z"), row(4, "DDD")],
            "marks": [], "exits": [{"spread_id": 4, "exit": "X1", "fill": "mid"}]}
    api = _FakeApi([], series=series, book=book)
    rc, line = C.rank_late(api, "2026-12-22")
    sent = api.sent["late_ranks"]
    assert rc == 0 and [r["id"] for r in sent] == [1, 2]                    # another day's row and a row with a result are left
    assert all(r["arm"] == "RULE" and r["iv_rank"] == 75.0 and r["signal"] for r in sent)
    assert all(r["iv_source"].startswith("stored daily reading 2026-12-22 (ibkr_web_7283)") and r["iv_source"].endswith("ranked late") for r in sent)
    assert "ranked late 2 of 2" in line

def test_names_added_to_the_scan_later_stay_out_of_the_book_until_the_review():
    from datetime import date
    from tradepro_strategies.cli.paper_spread_book import added_later
    cfg = {"max_loss_gbp": 1, "added_later": ["aaa", "BBB"], "added_later_until": "2027-01-29"}
    assert added_later(cfg, date(2026, 12, 23)) == ({"AAA", "BBB"}, "2027-01-29")
    assert added_later(cfg, date(2027, 1, 29)) == (set(), "2027-01-29")          # the review day: the hold ends
    assert added_later(None, date(2026, 12, 23)) == (set(), None) and added_later({}, date(2026, 12, 23)) == (set(), None)
