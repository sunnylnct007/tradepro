"""Desk verdicts (DESK_VERDICT_V1). Every series and name here is made up."""
from __future__ import annotations

import json
import pathlib
from datetime import date, timedelta

import pandas as pd
import pytest

from tradepro_strategies import desk_verdict as D

AS_OF = "2026-12-18"
CLEAR = {"trade": "BUY 10 AAA", "book_as_of": AS_OF, "checks": [
    {"check": "earnings", "status": "CLEAR", "why": "no AAA earnings up to 2026-12-22"},
    {"check": "group exposure", "status": "CLEAR", "why": "takes AAA from 0% to 5% of the account; your line is 30%"}]}


def bars(closes, spread=0.5):
    n = len(closes)
    days = [(date(2026, 12, 18) - timedelta(days=n - 1 - i)).isoformat() for i in range(n)]
    return [{"date": d, "high": c + spread, "low": c - spread, "close": c} for d, c in zip(days, closes)]


def wave(n, start, drift, amp=4.0, period=16):
    """A zig-zag with a drift per bar: gives clean swing highs and lows."""
    out = []
    for i in range(n):
        ph = i % period
        tri = ph if ph <= period // 2 else period - ph
        out.append(start + drift * i + amp * tri / (period // 2))
    return out


def flat30(n=65):
    return [{"t": f"t{i}", "high": 100.0 + (i % 7) * 0.01 * (1 if i % 2 else -1)} for i in range(n)]


def run(closes, *, book=CLEAR, b30=None, news=(), as_of=AS_OF, **kw):
    def _book(_close):
        if isinstance(book, Exception):
            raise book
        return book

    def _b30():
        if isinstance(b30, Exception):
            raise b30
        return b30 if b30 is not None else flat30()

    def _news():
        if isinstance(news, Exception):
            raise news
        return list(news)
    return D.verdict("aaa", bars(closes), as_of=as_of, earnings=_book, bars30=_b30, news=_news, news_since="2026-12-17", **kw)


def pullback():
    """Long rise, then a slide to just under the 50-day; still above the 200-day."""
    c = [100 + 0.4 * i for i in range(250)]
    return c + [c[-1] - 1.6 * (i + 1) for i in range(8)]


def test_swings_need_bars_on_both_sides_and_take_the_first_of_a_tie():
    v = [1, 2, 5, 2, 1, 2, 5, 5, 2, 1, 9]
    assert D.swings(v, 2, high=True) == [(2, 5), (6, 5)]
    assert D.swings([5, 4, 1, 4, 5], 2, high=False) == [(2, 1)]


def test_step_1_a_daily_downtrend_is_no_and_shows_the_swing_points():
    v = run(wave(260, 300, -0.5, amp=14.0))
    assert v["verdict"] == D.NO and v["step"].startswith("1") and "highs" in v["reason"] and "→" in v["reason"]
    assert v["level"] is None and v["label"] == "not proven"


def test_the_live_book_never_decides_a_verdict_and_is_never_read():
    """Amendment 1 (19 Dec 2026): a signal list. A stale book, a crowded group
    or a STOP from the book changes nothing; the owner checks it himself."""
    c = pullback()
    stale = {**CLEAR, "checks": [{"check": "book", "status": "CANNOT TELL", "why": "the live book is from an unknown date"}, *CLEAR["checks"]]}
    crowd = {**CLEAR, "checks": [CLEAR["checks"][0], {"check": "group exposure", "status": "CAUTION", "why": "33% of the account"}]}
    short = {**CLEAR, "checks": [{"check": "short", "status": "STOP", "why": "opens a short"}, *CLEAR["checks"]]}
    for b in (stale, crowd, short):
        v = run(c, book=b)
        assert v["verdict"] == D.BUY and "book not checked" in v["book_note"] and "book_checks" not in v["evidence"]
    src = pathlib.Path(D.__file__).read_text()
    assert "live-book-risk" not in src and "held_in" not in src


def test_step_3_earnings_close_is_no_and_an_unconfirmed_date_is_cannot_tell():
    c = pullback()
    e = lambda st, why: {**CLEAR, "checks": [{"check": "earnings", "status": st, "why": why}, CLEAR["checks"][1]]}  # noqa: E731
    v = run(c, book=e("STOP", "AAA reports on 2026-12-21, within 2 sessions"))
    assert v["verdict"] == D.NO and v["step"] == "3 earnings"
    assert run(c, book=e("CANNOT TELL", "could not confirm AAA's earnings date"))["verdict"] == D.UNKNOWN
    assert run(c, book={**CLEAR, "checks": [CLEAR["checks"][1]]})["verdict"] == D.UNKNOWN


def test_step_4_three_falling_30_minute_highs_is_wait_with_a_trigger():
    highs = [100.0] * 65
    for i, p in ((10, 110.0), (25, 108.0), (40, 106.0)):
        highs[i] = p
    v = run(pullback(), b30=[{"t": f"t{i}", "high": h} for i, h in enumerate(highs)])
    assert v["verdict"] == D.WAIT and v["level"] == 106.0 and "daily close above 106.00" in v["reason"] and D.logged(v)
    assert run(pullback(), b30=D.Missing("3 of 5 sessions"))["verdict"] == D.UNKNOWN


def test_step_5_a_material_headline_is_wait_old_news_is_ignored_and_unscored_news_does_not_decide():
    c = pullback()
    item = {"title": "AAA cuts guidance", "published_at": "2026-12-18T14:00:00+00:00", "material": True, "error": None, "about": "AAA"}
    v = run(c, news=[item])
    assert v["verdict"] == D.WAIT and "cuts guidance" in v["reason"] and v["level"] is None and not D.logged(v)
    assert run(c, news=[{**item, "published_at": "2026-12-10T14:00:00+00:00"}])["verdict"] == D.BUY
    # amendment 2: unscored or unread news does not decide; the row says so and goes on
    down = run(c, news=[{**item, "material": None, "error": "provider unavailable"}])
    assert down["verdict"] == D.BUY and "news not scored: 1 headline(s)" in down["news_note"]
    unread = run(c, news=D.Missing("AAA headlines could not be read"))
    assert unread["verdict"] == D.BUY and "news not read" in unread["news_note"]
    assert run(c, news=[item])["news_note"] is None


def test_step_6_more_than_two_percent_above_the_50_day_is_wait():
    v = run([100 + 0.4 * i for i in range(260)])
    assert v["verdict"] == D.WAIT and v["step"] == "6 extended" and "above the 50-day" in v["reason"]


def test_step_7_a_pullback_is_buy_with_level_stop_and_targets_and_missing_data_is_never_buy():
    c = pullback()
    v = run(c)
    assert v["verdict"] == D.BUY and "uptrend pullback" in v["reason"]
    assert v["level"] == round(c[-1], 2) and v["stop"] < v["close"] and v["stop_rule"].startswith("a daily close below")
    assert v["targets"][0] == v["evidence"]["sma50"] and v["targets"][-1] <= round(c[-1] * 1.10, 2)
    assert set(v) >= {"symbol", "verdict", "level", "stop", "targets", "reason", "as_of", "evidence"}
    assert run(c[-150:])["verdict"] == D.UNKNOWN
    late = run(c, as_of="2026-12-21")
    assert late["verdict"] == D.UNKNOWN and "2026-12-21" in late["reason"]


def test_step_7_neither_setup_is_wait_no_setup():
    c = [100 + 0.4 * i for i in range(250)] + [200 - 0.3 * i for i in range(1, 5)] + [199.6, 199.9, 200.2, 200.4]
    v = run(c)
    assert v["step"] in ("7 no setup", "6 extended") and v["verdict"] == D.WAIT


def test_buys_nos_and_waits_with_a_trigger_are_logged_and_only_from_the_start_date():
    buy = run(pullback())
    rows = D.log_rows([{**buy, "as_of": "2026-12-21"}, {**buy, "as_of": "2026-12-18"},
                       {**buy, "as_of": "2026-12-21", "verdict": D.NO},                 # amendment 5: a NO is graded too
                       {**buy, "as_of": "2026-12-21", "verdict": D.WAIT, "level": None},
                       {**buy, "as_of": "2026-12-21", "verdict": D.UNKNOWN}])
    assert [json.loads(r["detail"])["verdict"] for r in rows] == [D.BUY, D.NO]
    assert rows[0]["strategy"] == "desk_verdict" and rows[0]["signalDate"] == "2026-12-21"
    assert json.loads(rows[0]["detail"])["verdict"] == D.BUY and rows[0]["spot"] == buy["close"]


def test_grading_at_5_and_20_sessions_against_spy_and_the_stocks_own_average():
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2024-06-03", periods=700)]
    stock = {d: 100.0 + 0.1 * i for i, d in enumerate(days)}
    spy = {d: 400.0 for d in days}
    on = days[650]
    rec = [{"symbol": "AAA", "signalDate": on, "detail": json.dumps({"verdict": "BUY"})},
           {"symbol": "AAA", "signalDate": days[695], "detail": json.dumps({"verdict": "BUY"})},
           {"symbol": "AAA", "signalDate": on, "detail": json.dumps({"verdict": "WAIT"})}]
    g = D.grade(rec, {"AAA": stock}, spy)
    b5 = g["buy"]["sessions_5"]
    want = (stock[days[655]] / stock[on] - 1) * 100
    assert g["buy"]["logged"] == 2 and b5["graded"] == 1 and b5["mean_return_pct"] == round(want, 2)
    assert b5["mean_vs_spy_pts"] == round(want, 2) and b5["mean_vs_own_average_pts"] < 0
    assert g["wait_with_trigger"]["sessions_20"]["graded"] == 1
    assert g["review"] == {"at": 30, "graded_buys": 1, "due": False, "note": g["review"]["note"]} and "1 of 30" in g["review"]["note"]


def test_thirty_minute_bars_need_five_complete_sessions_ending_on_the_close():
    idx = pd.DatetimeIndex([t for d in pd.bdate_range("2026-12-14", "2026-12-18")
                            for t in pd.date_range(f"{d.date()} 09:30", f"{d.date()} 15:55", freq="5min", tz="America/New_York")]).tz_convert("UTC")
    df = pd.DataFrame({"high": range(len(idx))}, index=idx)
    out = D.thirty_minute(df, AS_OF)
    assert len(out) == 65 and out[0]["t"] == "2026-12-14 09:30" and out[0]["high"] == 5.0
    with pytest.raises(D.Missing):
        D.thirty_minute(df[df.index < "2026-12-18"], AS_OF)
    with pytest.raises(D.Missing):
        D.thirty_minute(None, AS_OF)


def test_the_tool_the_job_and_the_follow_up_exist_and_the_spec_is_committed():
    import lambda_handler as H
    from tradepro_strategies.mcp import tools as t
    root = pathlib.Path(t.__file__).parents[1]
    assert "desk_verdicts" in H.JOBS and callable(t.desk_verdicts)
    assert '@instrumented("desk_verdicts")' in (root / "mcp" / "server.py").read_text()
    from tradepro_strategies.cli import harvest_daily as HD
    assert ("tradepro-desk-verdicts", "tradepro_strategies.cli.desk_verdicts") in [(n, m) for n, m, _ in HD.FOLLOW_UPS]
    # not behind the Lambda candidate lists: that chain is near its 900 s ceiling
    assert "desk_verdicts" not in (root / "cli" / "spread_candidates.py").read_text()
    spec = (root.parent / "DESK_VERDICT_V1.md").read_text()
    assert "not a tested edge" in spec and all(s in spec for s in D.TREND_LANE)


# ── the verify columns (19 Dec 2026): facts beside the verdict ──────────────

def test_rsi_extremes_and_short_series():
    assert D.rsi([float(i) for i in range(1, 40)]) == 100.0
    assert D.rsi([float(40 - i) for i in range(40)]) == 0.0
    assert D.rsi([1.0] * 10) is None


def test_trend_label_from_the_last_two_swing_points():
    assert D.trend_label([(1, 10), (9, 12)], [(4, 8), (12, 9)]) == "Up"
    assert D.trend_label([(1, 12), (9, 10)], [(4, 9), (12, 8)]) == "Down"
    assert D.trend_label([(1, 10), (9, 12)], [(4, 9), (12, 8)]) == "Mixed"
    assert D.trend_label([(1, 10)], [(4, 9), (12, 8)]) == "Not enough swing points"


def test_every_judged_row_carries_the_technical_facts():
    v = run(pullback())["verify"]
    assert {"swing_highs", "swing_lows", "trend", "pct_vs_50d", "pct_vs_200d", "rsi14", "move_5d_pct",
            "swing_low_below_close"} <= set(v)
    assert v["pct_vs_200d"] > 0 and v["pct_vs_50d"] <= 0
    down = run(wave(260, 300, -0.5, amp=14.0))
    assert down["verdict"] == D.NO and down["verify"]["trend"] == "Down"


def test_a_row_without_bars_has_no_facts_to_show():
    assert D.verdict("AAA", None, as_of=AS_OF, earnings=None, bars30=None, news=None, news_since=AS_OF)["verify"] == {}


def test_earnings_last_and_next_from_the_calendar():
    rows = [{"report_date": "2026-09-24T00:00:00", "uploaded_at": "2026-09-25"},
            {"report_date": "2027-01-05T00:00:00", "uploaded_at": "2026-12-18"}]
    e = D.earnings_dates(rows, AS_OF)
    assert (e["last"], e["next"], e["next_estimated"]) == ("2026-09-24", "2027-01-05", False)


def test_earnings_next_is_an_estimate_when_the_calendar_has_none():
    e = D.earnings_dates([{"report_date": "2026-10-27T00:00:00", "uploaded_at": "2026-10-28"}], AS_OF)
    assert e["last"] == "2026-10-27" and e["next"] == "2027-01-26" and e["next_estimated"] is True
    assert "NOT ON THE CALENDAR" in e["note"]


def test_earnings_not_held_and_not_read_are_said_loudly_and_differently():
    assert "NOT HELD" in D.earnings_dates([], AS_OF)["note"]
    assert "NOT READ" in D.earnings_dates(None, AS_OF)["note"]
    assert D.earnings_dates([], AS_OF)["held"] is False


def test_news_fact_counts_since_the_session_and_keeps_the_newest_link():
    items = [{"title": "old", "link": "u0", "published_at": "2026-12-10T10:00:00+00:00"},
             {"title": "first", "link": "u1", "published_at": "2026-12-17T10:00:00+00:00"},
             {"title": "newest", "link": "u2", "published_at": "2026-12-18T15:00:00+00:00"}]
    n = D.news_fact(items, "2026-12-17")
    assert n["count"] == 2 and n["top"]["title"] == "newest" and n["top"]["link"] == "u2"
    assert D.news_fact([], "2026-12-17") == {"read": True, "since": "2026-12-17", "count": 0, "at_least": False, "top": None}


def test_a_failed_news_read_is_never_a_zero_count():
    n = D.news_fact(None, "2026-12-17", error="yahoo: Timeout")
    assert n["read"] is False and "NOT READ" in n["note"] and "count" not in n


# ── the owner's lists, held in TradePro (19 Dec 2026). Names here are made up. ──

def test_lists_are_parsed_and_anything_that_is_not_a_ticker_is_dropped():
    got = D.parse_lists({"lists": [{"name": "A list", "lane": "Trend", "symbols": ["aaa", " BBB ", "AAA", "", "DROP TABLE", "BRK.B", 7]},
                                   {"name": "empty", "lane": "HiVol", "symbols": []}, "junk"]})
    assert got == [{"name": "A list", "lane": "Trend", "symbols": ["AAA", "BBB", "BRK.B"]}]
    assert D.parse_lists(None) == [] and D.parse_lists({"lists": "x"}) == []


def test_candidates_keep_list_order_and_a_name_on_two_lists_carries_both_lanes():
    lists = [{"name": "t", "lane": "Trend", "symbols": ["AAA", "BBB"]}, {"name": "h", "lane": "HiVol", "symbols": ["BBB", "CCC"]}]
    got = D.candidates_from(lists)
    assert list(got) == ["AAA", "BBB", "CCC"]
    assert got == {"AAA": "Trend", "BBB": "Trend + HiVol", "CCC": "HiVol"}


def test_the_candidate_source_never_reads_the_live_book():
    import inspect
    src = inspect.getsource(D.scan) + inspect.getsource(D.candidates_from) + inspect.getsource(D.stored_names)
    assert "live-book" not in src and "flex" not in src.lower()


def test_semis_switch_needs_the_name_and_the_fund_both_rising():
    up, down = bars(wave(260, 100, 0.5, amp=14.0)), bars(wave(260, 300, -0.5, amp=14.0))
    assert D.semis_switch("Up", up)["on"] is True
    assert D.semis_switch("Mixed", up)["on"] is False
    off = D.semis_switch("Up", down)
    assert off["on"] is False and off["size"] == "half" and "half size" in off["note"]


def test_semis_switch_without_the_fund_cannot_tell():
    assert D.semis_switch("Up", None)["on"] is None
    assert D.semis_switch("Not enough swing points", bars(wave(260, 100, 0.5, amp=14.0)))["on"] is None


# ── amendment 4: a swing point already broken counts before it is confirmed ──

def test_a_low_under_the_last_swing_low_is_the_latest_swing_low_without_later_bars():
    lows = [10, 9, 8, 7, 8, 9, 10, 9.5, 6.5, 6.8]                # swing low 7 at index 3; 6.5 two bars from the end
    conf = D.swings(lows, 3, high=False)
    assert conf == [(3, 7)]
    assert D.with_break(conf, lows, high=False) == [(3, 7), (8, 6.5)]


def test_an_unconfirmed_extreme_that_broke_nothing_is_not_a_swing_point():
    lows = [10, 9, 8, 7, 8, 9, 10, 9.5, 7.5, 7.8]
    conf = D.swings(lows, 3, high=False)
    assert D.with_break(conf, lows, high=False) == conf
    highs = [1, 2, 3, 4, 3, 2, 1, 2, 3.9, 3]
    assert D.with_break(D.swings(highs, 3, high=True), highs, high=True) == [(3, 4)]


def test_a_high_over_the_last_swing_high_is_the_latest_swing_high():
    highs = [1, 2, 3, 4, 3, 2, 1, 2, 5, 4.5]
    assert D.with_break(D.swings(highs, 3, high=True), highs, high=True) == [(3, 4), (8, 5)]
    assert D.with_break([], highs, high=True) == []


# ── amendment 5: the NO side is graded; reward against risk is a fact ────────

def test_a_no_is_logged_and_graded_and_the_downtrend_no_is_reported_on_its_own():
    import json
    rows = [{"symbol": "DWN", "verdict": D.NO, "step": "1 daily downtrend", "as_of": "2026-12-21", "close": 10.0, "level": None,
             "level_kind": None, "stop": None, "targets": [], "reason": "daily downtrend"},
            {"symbol": "ERN", "verdict": D.NO, "step": "3 earnings", "as_of": "2026-12-21", "close": 10.0, "level": None,
             "level_kind": None, "stop": None, "targets": [], "reason": "earnings"},
            {"symbol": "OLD", "verdict": D.NO, "step": "1 daily downtrend", "as_of": "2026-12-18", "close": 10.0, "level": None,
             "level_kind": None, "stop": None, "targets": [], "reason": "before the record starts"}]
    logged = D.log_rows(rows)
    assert [r["symbol"] for r in logged] == ["DWN", "ERN"]
    assert json.loads(logged[0]["detail"])["step"] == "1 daily downtrend"
    days = [f"2026-12-{d:02d}" for d in range(21, 32)]
    px = {d: 10.0 + i for i, d in enumerate(days)}
    g = D.grade(logged, {"DWN": px, "ERN": px}, {d: 100.0 for d in days})
    assert g["no"]["logged"] == 2 and g["no_daily_downtrend"]["logged"] == 1
    assert g["no"]["sessions_5"]["graded"] == 2 and g["no"]["sessions_5"]["mean_vs_spy_pts"] == 50.0
    assert g["buy"]["logged"] == 0 and "review" in g


def _five_minute(days_and_closes):
    idx = pd.DatetimeIndex([t for d, close in days_and_closes
                            for t in pd.date_range(f"{d} 09:30", f"{d} {close}", freq="5min", tz="America/New_York")]).tz_convert("UTC")
    return pd.DataFrame({"high": range(len(idx))}, index=idx)


def test_an_early_close_is_a_complete_session_and_a_short_day_with_bars_missing_is_not():
    """24 Dec 2026 closed at 13:00 New York: 42 five-minute bars. The fixed 60 made all 36 names CANNOT TELL."""
    week = ["2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23"]
    assert D.bars_needed("2026-12-23") == 60 and D.bars_needed("2026-12-24") == 33
    half = _five_minute([(d, "15:55") for d in week] + [("2026-12-24", "12:55")])
    out = D.thirty_minute(half, "2026-12-24")
    assert out[-1]["t"] == "2026-12-24 12:30" and sum(r["t"].startswith("2026-12-24") for r in out) == 7
    full = _five_minute([(d, "15:55") for d in ["2026-12-17"] + week])           # a full day still passes
    assert len(D.thirty_minute(full, "2026-12-23")) == 65
    gap = _five_minute([(d, "15:55") for d in week] + [("2026-12-24", "11:55")])  # 30 of 42 bars: really missing
    with pytest.raises(D.Missing, match="4 of 5 sessions to 2026-12-24"):
        D.thirty_minute(gap, "2026-12-24")
    short_full_day = _five_minute([(d, "15:55") for d in week[:3]] + [("2026-12-23", "12:55"), ("2026-12-24", "12:55")])
    with pytest.raises(D.Missing):                                                # 42 bars on a full day is not complete
        D.thirty_minute(short_full_day, "2026-12-24")
