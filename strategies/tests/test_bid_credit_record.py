"""BID_CREDIT_RECORD_V1: pairs that pass the price rule at the bid/ask credit, recorded on paper."""
from __future__ import annotations

import test_trade_list as H
from tradepro_strategies import trade_list as T


def test_only_pairs_that_pass_every_part_of_the_rule_at_the_bid_credit_are_listed_with_similar_movers(monkeypatch):
    pairs = [H._pair(),                                               # bid 1.00 on 5 wide: 20% of width, needs 20%
             H._pair(short_strike=85.0, long_strike=80.0, credit_natural=0.95),   # under the rule's share and under $1
             H._pair(short_strike=80.0, long_strike=75.0, credit_natural=None)]   # no bid/ask credit read
    row = H._judge(monkeypatch, passing=pairs, movers=H.FakeMovers(avg_loss=0.10))
    got = row["bid_credit_passes"]
    assert [(x["short_strike"], x["credit_bid"], x["credit_mid"], x["min_credit_price_rule"]) for x in got] == [(90.0, 1.0, 1.2, 1.0)]
    assert got[0]["similar_movers"] == {"avg_loss": 0.10, "rows": 5000, "months": 60, "enough": True, "min_credit": 0.75,
                                        "passes_at_bid": True, "passes_at_mid": True}
    dear = H._judge(monkeypatch, passing=[H._pair()], movers=H.FakeMovers(avg_loss=0.15))["bid_credit_passes"][0]["similar_movers"]
    assert (dear["min_credit"], dear["passes_at_bid"], dear["passes_at_mid"]) == (1.12, False, True)
    thin = H._judge(monkeypatch, passing=[H._pair()], movers=H.FakeMovers(rows=10))["bid_credit_passes"][0]["similar_movers"]
    assert thin["enough"] is False and thin["passes_at_bid"] is None     # not enough history is not a pass


def test_the_pound_limit_is_judged_on_the_bid_credit_too():
    rule = {**H.RULE, "max_loss_gbp": 300.0}
    sim = lambda s, l, e: ({"avg_loss": 0.1, "rows": 999, "months": 99, "enough": True}, 0.75)  # noqa: E731
    assert len(T.bid_credit_passes([H._pair()], rule, 0.75, sim)) == 1                       # (5 − 1.00) × 100 × 0.75 = £300
    assert T.bid_credit_passes([H._pair()], rule, 0.76, sim) == []


def test_the_record_never_changes_a_rows_result(monkeypatch):
    def run(passing):
        return H._judge(monkeypatch, passing=passing, live=True, quote_time="2026-12-04T15:00:00+00:00")
    a, b = run([H._pair()]), run([H._pair(credit_natural=0.2)])
    assert a["bid_credit_passes"] and not b["bid_credit_passes"]
    strip = lambda r: {k: v for k, v in r.items() if k != "bid_credit_passes"}  # noqa: E731
    assert strip(a) == strip(b) and a["result"] == T.READY


def _art(day="2026-12-28", **kw):
    x = {"symbol": "AAA", "side": "P", "expiry": "2027-01-08", "short_strike": 90.0, "long_strike": 85.0, "width": 5.0,
         "credit_bid": 1.0, "credit_mid": 1.2, "min_credit_price_rule": 1.0, "price": 100.0, "quotes": "this session",
         "quote_time": "2026-12-28T15:00:00+00:00", "similar_movers": {"enough": True, "passes_at_bid": True, "min_credit": 0.75}, **kw}
    return {"session": day, "bid_credit_passes": [x]}


def test_rows_are_kept_per_day_and_pair_and_settled_at_expiry_on_the_bid_credit():
    assert T.bid_record_rows(_art(day="2026-12-24")) == []                                # the record starts Mon 28 Dec
    rec, dropped = T.merge_bid_record([], T.bid_record_rows(_art()))
    rec, _ = T.merge_bid_record(rec, T.bid_record_rows(_art(credit_bid=1.05)))            # a later run the same day replaces
    rec, _ = T.merge_bid_record(rec, T.bid_record_rows(_art(day="2026-12-29")))           # the next day is its own row
    rec, _ = T.merge_bid_record(rec, T.bid_record_rows(_art(short_strike=85.0, long_strike=80.0,
                                                            similar_movers={"enough": True, "passes_at_bid": False})))
    assert dropped == 0 and [(r["date"], r["short_strike"], r["credit"]) for r in rec] == [
        ("2026-12-28", 85.0, 1.0), ("2026-12-28", 90.0, 1.05), ("2026-12-29", 90.0, 1.0)]
    assert all(r["kind"] == T.BID_KIND for r in rec)
    assert T.grade(rec, lambda s, d: 88.0, "2027-01-08") == 3                              # closes 2 under the 90 strike
    by = {(r["date"], r["short_strike"]): r["graded"] for r in rec}
    assert by == {("2026-12-28", 85.0): 1.0, ("2026-12-28", 90.0): -0.95, ("2026-12-29", 90.0): -1.0}
    s = T.bid_record_summary(rec)
    assert s["all"] == {"stored": 3, "settled": 3, "wins": 1, "sum_at_bid": -0.95, "sum_at_mid": -0.4, "avg_pct_of_width_at_bid": -6.33}
    assert s["similar_movers_pass_at_bid"]["stored"] == 2 and s["similar_movers_fail_at_bid"]["wins"] == 1
    again, _ = T.merge_bid_record(rec, T.bid_record_rows(_art()))                          # a re-run keeps the grade
    assert [r.get("graded") for r in again] == [1.0, -0.95, -1.0]


def test_when_room_runs_out_settled_rows_go_first_and_the_count_is_reported(monkeypatch):
    monkeypatch.setattr(T, "BID_RECORD_KEEP", 2)
    old = [{**T.bid_record_rows(_art(day=d))[0], **g} for d, g in (("2026-12-28", {}), ("2026-12-29", {"graded": 1.0, "graded_win": True}),
                                                                   ("2026-12-30", {}))]
    rec, dropped = T.merge_bid_record(old, [])
    assert dropped == 1 and [r["date"] for r in rec] == ["2026-12-28", "2026-12-30"]
