"""Post-earnings puts on paper (January 2027 season): fresh bars, one new trade
a sector a day, and the bought put recorded beside the sold one."""
import datetime as dt
import json

from tradepro_strategies import post_earnings_paper as PP
from tradepro_strategies.cli import post_earnings_puts as P

UTC = dt.UTC


def test_a_run_after_the_close_expects_todays_bar_and_a_run_before_it_yesterdays():
    # Tue 12 Jan 2027, 23:30 UTC = 18:30 New York: today's close is expected.
    assert PP.expected_session(dt.datetime(2027, 1, 12, 23, 30, tzinfo=UTC)) == dt.date(2027, 1, 12)
    # The old slot, 20:45 UTC = 15:45 New York: the session is still open.
    assert PP.expected_session(dt.datetime(2027, 1, 12, 20, 45, tzinfo=UTC)) == dt.date(2027, 1, 11)
    # Monday before the open expects Friday; so does a Saturday.
    assert PP.expected_session(dt.datetime(2027, 1, 11, 12, 0, tzinfo=UTC)) == dt.date(2027, 1, 8)
    assert PP.expected_session(dt.datetime(2027, 1, 9, 12, 0, tzinfo=UTC)) == dt.date(2027, 1, 8)


def test_bars_one_session_old_are_not_fresh():
    assert PP.bars_are_fresh("2027-01-12", dt.date(2027, 1, 12))
    assert not PP.bars_are_fresh("2027-01-11", dt.date(2027, 1, 12))
    assert not PP.bars_are_fresh(None, dt.date(2027, 1, 12))


def test_the_scan_fails_instead_of_publishing_from_yesterdays_close(monkeypatch):
    """The fault in the Aug to Dec record: 52 of 55 signals read the previous close."""
    closes = [100.0 + i * 0.01 for i in range(320)]
    days = [f"d{i}" for i in range(319)] + ["2027-01-11"]
    monkeypatch.setattr(P, "_bars", lambda sym, sessions=320: (closes, days))
    monkeypatch.setattr(PP, "expected_session", lambda now: dt.date(2027, 1, 12))
    called = []
    monkeypatch.setattr(P, "_recent_reports", lambda base: called.append(1) or {})
    cands, near, market = P.scan("http://x")
    assert cands == [] and near == []
    assert market["scan_failed"] is True and market["ok"] is None
    assert "2027-01-12" in market["reason"] and "2027-01-11" in market["reason"]
    assert not called, "a failed scan must not go on to evaluate names"


def test_a_name_whose_own_bar_is_missing_is_listed_with_the_reason_not_a_strike(monkeypatch):
    spy = ([100.0 + i * 0.01 for i in range(320)], [f"d{i}" for i in range(319)] + ["2027-01-12"])
    old = ([50.0] * 317 + [50.0, 44.0, 43.0], [f"d{i}" for i in range(317)] + ["2027-01-07", "2027-01-08", "2027-01-11"])
    monkeypatch.setattr(P, "_bars", lambda sym, sessions=320: spy if sym == "SPY" else old)
    monkeypatch.setattr(PP, "expected_session", lambda now: dt.date(2027, 1, 12))
    monkeypatch.setattr(P, "_recent_reports", lambda base: {"AAA": "2027-01-07"})
    cands, near, market = P.scan("http://x")
    assert cands == []
    assert near[0]["symbol"] == "AAA" and "2027-01-11" in near[0]["why_not"] and "strike" not in near[0]


def test_bought_put_is_the_listed_strike_nearest_ten_percent_below_or_nothing():
    puts = [{"strike": k, "ask": 1.0} for k in (100, 95, 91, 89, 80)]
    assert PP.bought_leg(puts, 100.0)["strike"] == 91
    assert PP.bought_leg([{"strike": 100}, {"strike": 97}], 100.0) is None      # nothing 7% to 13% below
    assert PP.bought_leg([{"strike": 100}], 100.0) is None


def _c(sym, vol, report="2027-01-11"):
    return {"symbol": sym, "annual_vol_pct": vol, "report_date": report}


def test_one_new_trade_a_sector_a_day_takes_the_least_volatile():
    sector = {"AAA": "XLK", "BBB": "XLK", "CCC": "XLV"}.get
    cands = [_c("AAA", 60.0), _c("BBB", 35.0), _c("CCC", 80.0)]
    taken = PP.choose(cands, set(), {}, sector)
    assert [c["symbol"] for c in taken] == ["BBB", "CCC"]
    a = next(c for c in cands if c["symbol"] == "AAA")
    assert a["paper"]["taken"] is False and "BBB" in a["paper"]["why"] and "XLK" in a["paper"]["why"]


def test_a_report_is_entered_once_and_a_second_run_keeps_the_days_first_choice():
    sector = {"AAA": "XLK", "BBB": "XLK"}.get
    # AAA was taken on an earlier day for this report: never again.
    cands = [_c("AAA", 30.0)]
    assert PP.choose(cands, {("AAA", "2027-01-11")}, {}, sector) == []
    assert "already" in cands[0]["paper"]["why"]
    # Earlier today the run took AAA in XLK. A rerun sees a calmer BBB and still keeps AAA.
    cands = [_c("AAA", 60.0), _c("BBB", 20.0)]
    taken = PP.choose(cands, set(), {"XLK": "AAA"}, sector)
    assert [c["symbol"] for c in taken] == ["AAA"]


def test_the_paper_row_holds_both_versions_and_says_no_orders():
    c = {"symbol": "AAA", "report_date": "2027-01-11", "sector": "XLK", "spot": 100.0, "strike": 90.0,
         "listed_strike": 90.0, "expiry": "20270212", "bid": 2.0, "ask": 2.3, "bought_strike": 81.0,
         "bought_bid": 0.4, "bought_ask": 0.6, "size_factor": 0.5, "annual_vol_pct": 70.0}
    row = PP.paper_row(c, "2027-01-12")
    d = json.loads(row["detail"])
    assert row["strategy"] == "post_earnings_puts_paper" and row["signalDate"] == "2027-01-12"
    assert d["put"] == {"strike": 90.0, "bid": 2.0, "ask": 2.3, "priced": True}
    assert d["spread"]["credit_at_bid_ask"] == 1.4 and d["spread"]["max_loss"] == 7.6 and d["spread"]["priced"]
    assert d["orders"].startswith("none")
    # No chain: the trade is still recorded, unpriced, never with an invented premium.
    bare = PP.paper_row({"symbol": "BBB", "report_date": "2027-01-11", "strike": 45.0, "pricing_note": "chain served no expiry list"}, "2027-01-12")
    b = json.loads(bare["detail"])
    assert b["put"]["priced"] is False and b["spread"]["priced"] is False and b["spread"]["credit_at_bid_ask"] is None


def test_an_unreadable_record_takes_no_paper_trade(monkeypatch):
    monkeypatch.setattr(P, "scan", lambda base: ([{"symbol": "AAA", "report_date": "2027-01-11", "strike": 90.0, "spot": 100.0}], [],
                                                 {"ok": True, "as_of": "2027-01-12", "reason": "ok"}))
    monkeypatch.setattr(P, "price_candidates", lambda cands, base, token: 0)
    def boom(base, token, session):
        raise RuntimeError("503")
    monkeypatch.setattr(P, "_paper_record", boom)
    art, cands, _ = P.build_artifact("http://x", "t")
    assert art["paper"]["taken"] == [] and "unreadable" in art["paper"]["note"]
    assert cands[0]["paper"]["taken"] is False
