"""The one trade list (TRADE_LIST_V1): six ordered checks, one result, one reason. No network."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

from tradepro_strategies import spread_candidates as C
from tradepro_strategies import spread_check as SC
from tradepro_strategies import trade_list as T

SETTLED = date(2026, 12, 4)
RULE = dict(SC.RULE_DEFAULTS)


def _closes(tail=None):
    """A base at 100 with an old peak at 125, then rising swing lows (99, 102) up to 109."""
    seg = lambda a, b, n: list(np.linspace(a, b, n))[1:]  # noqa: E731
    tail = tail or ([100.0] + seg(100, 104, 10) + seg(104, 99, 10) + seg(99, 106, 12) + seg(106, 102, 10) + seg(102, 109, 14))
    base = [100.0] * (320 - len(tail))
    base[100:110] = [125.0] * 10
    return base + tail


def _bars(closes=None):
    c = np.array(closes or _closes(), float)
    return pd.DataFrame({"close": c, "high": c * 1.005, "low": c * 0.995}, index=pd.bdate_range(end="2026-12-04", periods=len(c)))


def _q(strike, bid=1.0, ask=1.1, right="P", expiry="2027-01-08", source="g3_chain"):
    return {"expiry": expiry, "strike": strike, "right": right, "capture_date": "2026-12-04", "bid": bid, "ask": ask,
            "open_interest": 500, "source": source, "spot": 109.0}


CHAIN = [_q(k) for k in (105, 100, 98, 95, 90)]


def _pair(**kw):
    return {"short_strike": 100.0, "long_strike": 95.0, "width": 5.0, "expiry": "2027-01-08", "credit_mid": 1.2, "credit_natural": 1.0,
            "required_share_of_width": 0.2, "credit_share_of_width": 0.24, "max_loss_gbp": 285.0, "quote_source": "IBKR",
            "margin_over_breakeven": 1.8, **kw}


def _judge(monkeypatch, *, passing=None, near=None, seen=None, **kw):
    def fake(c, h, l, index, chains, as_of, rule, fx, right):
        if seen is not None:
            seen.append(chains)
        return ([dict(p) for p in passing or []], near, {})
    monkeypatch.setattr(C, "best_spreads", fake)
    args = dict(bars=_bars(), settled=SETTLED, quotes=CHAIN, quote_error=None, earnings=("2027-02-10", "scheduled (earnings store)"),
                rule=RULE, fx=0.75, live=False)
    return T.judge("AAA", kw.pop("side", "P"), **{**args, **kw})


def test_a_swing_close_is_the_extreme_of_4_before_and_up_to_4_after_with_at_least_2_after():
    lows = T.swing_points(_closes(), high=False)
    assert [round(v) for _, v in lows] == [99, 102]
    c = [10, 9, 8, 7, 6, 5, 6, 7]                      # the low has 2 sessions after it: a swing
    assert [v for _, v in T.swing_points(c, high=False)] == [5]
    assert T.swing_points(c[:-1], high=False) == []    # 1 session after it: not yet
    assert T.swing_points([5.0] * 30, high=False) == []


def test_a_put_passes_the_chart_checks_and_each_failure_is_named():
    fails, facts = T.chart_checks(_closes(), "P")
    assert fails == [] and facts["swing_level"] == 102.0 and facts["high_close_12m"] == 125.0
    seg = lambda a, b, n: list(np.linspace(a, b, n))[1:]  # noqa: E731
    falling = [100.0] + seg(100, 104, 10) + seg(104, 101, 10) + seg(101, 106, 12) + seg(106, 99, 10) + seg(99, 100.5, 5)
    f, _ = T.chart_checks(_closes(falling), "P")
    assert [x["check"] for x in f] == [3, 3, 5] and "latest swing low 99.00 is not above the one before (101.00)" in f[0]["why"]
    assert f[1]["near"] is None or "a close above" in f[1]["near"]
    peak = _closes(); peak[100:110] = [100.0] * 10; peak[-200:-190] = [111.0] * 10
    f, _ = T.chart_checks(peak, "P")
    assert [x["check"] for x in f] == [4] and "5% needed" in f[0]["why"]


def test_a_small_miss_of_the_average_carries_the_exact_price():
    c = _closes()
    s50 = sum(c[-50:]) / 50
    c[-1] = s50 * 0.99
    f, _ = T.chart_checks(c, "P")
    miss = next(x for x in f if "50-day" in x["why"])
    assert miss["near"] == f"a close above {sum(c[-50:]) / 50:.2f}"
    c[-1] = s50 * 0.95
    assert next(x for x in T.chart_checks(c, "P")[0] if "50-day" in x["why"])["near"] is None


def test_a_call_needs_falling_highs_below_the_200_day_above_the_20_day_and_near_the_50_day():
    seg = lambda a, b, n: list(np.linspace(a, b, n))[1:]  # noqa: E731
    tail = [130.0] + seg(130, 124, 8) + seg(124, 128, 10) + seg(128, 116, 12) + seg(116, 121, 10) + seg(121, 112, 12) + seg(112, 117, 9)
    c = [130.0] * (320 - len(tail)) + tail
    fails, facts = T.chart_checks(c, "C")
    assert facts["swing_level"] == 121.0
    assert [f["why"] for f in fails if "swing high" in f["why"]] == []
    assert c[-1] < facts["sma200"] and c[-1] > facts["sma20"]
    up, _ = T.chart_checks(_closes(), "C")
    assert any("not below the 200-day" in f["why"] for f in up) and all(f["check"] == 3 for f in up)


def test_earnings_unknown_is_missing_information_and_a_report_before_expiry_fails():
    ex = ["2027-01-08", "2027-01-29"]
    assert T.earnings_check(None, "fund: no earnings report", ex, "2026-12-18") == (None, ex)
    f, _ = T.earnings_check(None, "no report date held for this name", ex, "2026-12-18")
    assert f["check"] == 2 and f["missing"] is True
    assert T.earnings_check("2027-01-20", "scheduled", ex, "2026-12-18") == (None, ["2027-01-08"])
    f, usable = T.earnings_check("2027-01-08", "scheduled", ex, "2026-12-18")
    assert usable == [] and "on or before the 2027-01-08 expiry" in f["why"] and not f["missing"]


def test_ready_needs_this_sessions_ibkr_quotes_and_a_stored_pass_says_so():
    assert T.decide([], live=True, passed_row={"quote_source": "IBKR"})[0] == T.READY
    res, why, _ = T.decide([], live=False, passed_row={"quote_source": "IBKR"})
    assert res == T.CHECK and why.startswith("passes on last night's prices")
    assert T.decide([], live=True, passed_row={"quote_source": "Yahoo"})[0] == T.CHECK
    near = T._fail(6, "price: credit 0.90, the rule needs 1.00", near="a credit of 1.00")
    assert T.decide([near], live=True, passed_row=None) == (T.CLOSE, "check 6 price: credit 0.90, the rule needs 1.00; READY needs a credit of 1.00", 6)
    hard = T._fail(3, "trend: no")
    assert T.decide([near, hard], live=True, passed_row=None) == (T.NO, "check 3 trend: no", 3)
    assert T.decide([T._fail(2, "earnings date not known", missing=True)], live=True, passed_row=None)[0] == T.CHECK


def test_only_strikes_beyond_the_swing_level_are_priced_and_a_stored_pass_is_not_ready(monkeypatch):
    seen = []
    row = _judge(monkeypatch, passing=[_pair()], seen=seen)
    assert sorted(seen[0]["2027-01-08"]) == [90, 95, 98, 100]                   # 105 is above the 102 swing low
    assert row["result"] == T.CHECK and row["reason"] == "passes on last night's prices: needs a quote from the session"
    assert (row["short_strike"], row["min_credit"], row["take_profit"], row["exit"]) == (100.0, 1.0, 0.6, "a daily close below 102")
    live = _judge(monkeypatch, passing=[_pair()], live=True, quote_time="2026-12-04T15:00:00+00:00")
    assert live["result"] == T.READY and live["quote_time"] and live["checks_1_to_5"] is True
    assert _judge(monkeypatch, passing=[_pair(quote_source="Yahoo")], live=True)["result"] == T.CHECK


def test_the_strike_is_not_moved_closer_and_a_near_credit_is_close_with_the_credit_needed(monkeypatch):
    near = {"short_strike": 100.0, "long_strike": 95.0, "expiry": "2027-01-08", "required_share_of_width": 0.25,
            "credit_share_of_width": 0.21, "margin_over_breakeven": 1.3, "why": ["credit under 1.5x"]}
    row = _judge(monkeypatch, near=near, live=True)
    assert row["result"] == T.CLOSE and row["reason"].endswith("READY needs a credit of 1.25") and row["failed_check"] == 6
    far = _judge(monkeypatch, near={**near, "credit_share_of_width": 0.10}, live=True)
    assert far["result"] == T.NO and far["reason"].startswith("check 6 price: credit 0.50")
    enough = _judge(monkeypatch, near={**near, "credit_share_of_width": 0.30}, live=True)
    assert enough["result"] == T.NO and "fails the price rule: credit under 1.5x" in enough["reason"]
    none = _judge(monkeypatch, quotes=[_q(105), _q(103)])
    assert none["result"] == T.NO and none["failed_check"] == 5 and "no two quoted strikes below the swing level 102" in none["reason"]


def test_missing_data_quotes_and_earnings_are_named(monkeypatch):
    assert _judge(monkeypatch, bars=_bars()[:150])["reason"] == "check 1 data: 150 daily closes stored, 200 needed"
    stale = _judge(monkeypatch, settled=date(2026, 12, 7))
    assert stale["failed_check"] == 1 and "before the last session 2026-12-07" in stale["reason"]
    no_q = _judge(monkeypatch, quotes=[])
    assert no_q["result"] == T.CHECK and no_q["reason"] == "quote missing: no option chain stored"
    one_sided = _judge(monkeypatch, quotes=[_q(100, bid=None), _q(95, ask=None)])
    assert one_sided["result"] == T.CHECK and "quoted on both sides" in one_sided["reason"]
    unknown = _judge(monkeypatch, earnings=(None, "no report date held"), passing=[_pair()])
    assert unknown["result"] == T.CHECK and unknown["reason"].startswith("earnings date not known")
    inside = _judge(monkeypatch, earnings=("2027-01-05", "scheduled"), passing=[_pair()])
    assert inside["result"] == T.NO and inside["failed_check"] == 2


def test_names_come_in_the_owners_order_and_an_empty_or_old_screen_list_says_so():
    assert T.name_order(["B", "A"], ["A", "C"], ["D", "B"]) == [("B", "your lists"), ("A", "your lists"), ("C", "spread scan"), ("D", "IBKR screens")]
    today = date(2026, 12, 23)
    assert T.screen_names(None, today)[0] == [] and "none stored" in T.screen_names([], today)[1]
    names, note = T.screen_names({"names": ["afrm", "BE", "not a ticker!"], "updated": "2026-12-01"}, today)
    assert names == ["AFRM", "BE"] and note.endswith("22 days old")
    assert "no date" in T.screen_names(["ZTS"], today)[1]


def test_ready_sorts_first_then_credit_over_average_loss_and_priority_names_follow():
    rows = [{"symbol": "N", "side": "P", "result": T.NO, "reason": "x"},
            {"symbol": "S", "side": "P", "result": T.CHECK, "reason": T.STORED_PASS + ": needs a quote", "credit_over_avg_loss": 2.0},
            {"symbol": "C", "side": "P", "result": T.CLOSE, "reason": "y", "credit_over_avg_loss": 1.2},
            {"symbol": "R1", "side": "P", "result": T.READY, "reason": "z", "credit_over_avg_loss": 1.6},
            {"symbol": "R2", "side": "C", "result": T.READY, "reason": "z", "credit_over_avg_loss": 2.4}]
    assert [r["symbol"] for r in T.sort_rows(rows)] == ["R2", "R1", "C", "S", "N"]
    assert T.priority_names({"rows": rows}) == ["S", "C", "R1", "R2"]


def test_the_record_keeps_ready_close_and_price_only_rows_and_grades_them_at_expiry():
    base = {"side": "P", "expiry": "2027-01-08", "short_strike": 100.0, "long_strike": 95.0, "credit_now": 1.2, "price_now": 109.0, "swing_level": 102.0}
    art = {"session": "2026-12-04", "mode": "live", "rows": [
        {**base, "symbol": "R", "result": T.READY, "reason": "ok"}, {**base, "symbol": "C", "result": T.CLOSE, "reason": "near"},
        {**base, "symbol": "N", "result": T.NO, "reason": "no"}]}
    rec = T.record_rows(art, [{"symbol": "R", "side": "P", "expiry": "2027-01-08", "short_strike": 104.0, "long_strike": 100.0, "credit_mid": 1.0},
                              {"symbol": "X", "side": "P", "expiry": "2027-01-08", "short_strike": 50.0, "long_strike": 45.0, "credit_mid": 1.0, "spot": 60.0}])
    assert [(r["symbol"], r["kind"]) for r in rec] == [("R", "READY"), ("C", "CLOSE"), ("X", "PRICE_ONLY")]
    merged = T.merge_record(rec, [{**rec[0], "credit": 1.3}])
    assert len(merged) == 3 and next(r for r in merged if r["symbol"] == "R")["credit"] == 1.3
    closes = {"R": 97.0, "C": 101.0}
    assert T.grade(merged, lambda s, d: closes.get(s), "2026-12-30") == 0                       # nothing has expired
    assert T.grade(merged, lambda s, d: closes.get(s), "2027-01-08") == 2
    r, c = (next(x for x in merged if x["symbol"] == s) for s in "RC")
    assert (r["graded"], r["graded_win"]) == (-1.7, False) and (c["graded"], c["graded_win"]) == (1.2, True)
    assert T.record_summary(merged)["READY"] == {"stored": 1, "graded": 1, "wins": 0, "sum_per_share": -1.7}


def test_the_tool_shows_a_ready_row_as_check_once_its_quote_is_old_and_keeps_every_owner_name():
    from tradepro_strategies.mcp import tools as t
    built = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)
    art = {"as_of_utc": built.isoformat(), "mode": "live", "rows": [
        {"symbol": "R", "side": "P", "result": T.READY, "reason": "ok", "list": "spread scan", "credit_over_avg_loss": 2.0},
        {"symbol": "MINE", "side": "P", "result": T.NO, "reason": "check 3 trend: no", "list": "your lists", "sector": "XLK"},
        {"symbol": "OTHER", "side": "P", "result": T.NO, "reason": "check 3 trend: no", "list": "spread scan"}]}
    out = t._trade_list_reply(art, built + timedelta(hours=1), True)
    assert [(r["symbol"], r["result"]) for r in out["rows"]] == [("R", "READY"), ("MINE", "NO")] and "sector" not in out["rows"][1]
    assert out["freshness_note"].startswith("LIVE") and out["your_names_returned"] == 1
    late = t._trade_list_reply(art, built + timedelta(hours=4), True, all_rows=True)
    assert late["rows"][0]["result"] == T.CHECK and "was READY at 15:00 UTC" in late["rows"][0]["reason"] and len(late["rows"]) == 3
    assert t._trade_list_reply(art, built + timedelta(hours=1), False)["rows"][0]["result"] == T.CHECK
    assert [r["symbol"] for r in t._trade_list_reply(art, built, True, {"OTHER"})["rows"]] == ["OTHER"]
