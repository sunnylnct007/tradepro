"""DESK_VERDICT_V1 amendment 3: the paper book the nightly list keeps, and the
paper order lane that trades it one open later."""
from __future__ import annotations

from datetime import date

from tradepro_strategies import desk_verdict as D
from tradepro_strategies.paper.strategies import swing_playbook as M

from test_swing_playbook_orders import bar, lane, order

FRI, MON = "2026-12-18", date(2026, 12, 21)


def buy(sym, close=100.0, stop=96.0, targets=(104.0, 110.0), as_of=FRI, verdict=D.BUY):
    return {"symbol": sym, "verdict": verdict, "as_of": as_of, "close": close, "stop": stop, "targets": list(targets), "sector_fund": "XLK"}


def bars(*closes, start=19):
    return [{"date": f"2026-12-{start + i:02d}", "high": c, "low": c, "close": c} for i, c in enumerate(closes)]


def test_every_buy_is_opened_at_the_close_with_its_stop_and_last_target():
    out = D.paper_lane(None, [buy("AAA"), buy("WWW", verdict=D.WAIT)], lambda s: None, FRI)
    (t,) = out["open"]
    assert (t["symbol"], t["entry_date"], t["entry_price"], t["stop_close_at_or_below"], t["target"]) == ("AAA", FRI, 100.0, 96.0, 110.0)   # the LAST target
    assert [c["symbol"] for c in out["candidates"]] == ["AAA"] and out["signal_bar"] == FRI


def test_a_buy_without_a_stop_or_with_a_target_under_the_close_is_not_booked_and_says_so():
    out = D.paper_lane(None, [buy("NOS", stop=None), buy("NOT", targets=()), buy("LOW", targets=(99.0,))], lambda s: None, FRI)
    assert out["open"] == [] and set(out["not_booked"]) == {"NOS", "NOT", "LOW"}


def test_running_twice_on_one_close_changes_nothing():
    once = D.paper_lane(None, [buy("AAA")], lambda s: None, FRI)
    twice = D.paper_lane(once, [buy("AAA")], lambda s: [{"date": FRI, "close": 100.0}], FRI)
    assert twice["open"] == once["open"] and twice["candidates"] == once["candidates"] and twice["closed"] == []


def test_closed_on_the_stop_the_first_target_or_session_twenty_first_match_wins():
    prev = D.paper_lane(None, [buy("STP"), buy("TGT"), buy("OLD"), buy("RUN")], lambda s: None, FRI)
    series = {"STP": bars(99, 95.9, 120), "TGT": bars(101, 104.0, 110.0, 90), "RUN": bars(101, 102),
              "OLD": [{"date": f"2027-01-{i:02d}", "high": 100, "low": 100, "close": 100.5} for i in range(1, 26)]}
    out = D.paper_lane(prev, [], series.get, "2027-01-25")
    got = {x["symbol"]: x for x in out["closed"]}
    assert got["STP"]["exit_date"] == "2026-12-20" and got["STP"]["exit_reason"].startswith("stop") and got["STP"]["ret_pct"] == -4.1
    assert got["TGT"]["exit_reason"].startswith("target") and got["TGT"]["exit_price"] == 110.0   # 104 (the first target) did not sell it
    assert got["OLD"]["sessions"] == 20 and got["OLD"]["exit_reason"] == "session 20"
    assert [t["symbol"] for t in out["open"]] == ["RUN"] and out["open"][0]["sessions_held"] == 2
    assert out["summary"]["closed"] == 3 and out["candidates"] == []


def test_an_open_name_is_not_opened_again_and_unread_bars_leave_it_open():
    prev = D.paper_lane(None, [buy("AAA")], lambda s: None, FRI)
    out = D.paper_lane(prev, [buy("AAA", as_of="2026-12-21")], lambda s: None, "2026-12-21")
    assert len(out["open"]) == 1 and out["open"][0]["entry_date"] == FRI
    assert out["not_booked"] == {"AAA": "already open in the paper book"} and "could not be read" in out["open"][0]["note"]
    assert out["candidates"] == []                                  # nothing new to buy at the next open


def test_a_missed_night_is_checked_against_every_close_since():
    prev = D.paper_lane(None, [buy("AAA")], lambda s: None, FRI)
    out = D.paper_lane(prev, [], {"AAA": bars(99, 95, 101, 102)}.get, "2026-12-22")
    assert out["closed"][0]["exit_date"] == "2026-12-20" and out["open"] == []


def art(book, signal=FRI):
    return {"signal_bar": signal, "headline": "h", "paper_lane": book}


def test_the_lane_buys_what_the_book_opened_last_night(monkeypatch):
    book = D.paper_lane(None, [buy("AAA", close=50.0, stop=48.0, targets=(52.0,))], lambda s: None, FRI)
    s = lane(monkeypatch, art(book), cls=M.DeskVerdictStrategy)
    (o,) = s.on_bar(bar("AAA"))
    assert o.quantity == 40 and o.signal_ref_price == 50.0 and o.signal_bar == FRI      # $2,000 // 50
    assert o.risk_stop_price == 48.0 and o.risk_target_price == 52.0
    assert s.FEED == "desk_verdicts" and s.BOARD == "desk-verdict-orders" and s.MAX_PER_SECTOR is None


def test_the_lane_sells_what_the_book_closed_and_holds_what_is_still_open(monkeypatch):
    prev = D.paper_lane(None, [buy("OUT", close=50.0, stop=48.0, targets=(52.0,), as_of="2026-12-16"),
                               buy("KEEP", close=50.0, stop=48.0, targets=(52.0,), as_of="2026-12-16")], lambda s: None, "2026-12-16")
    px = {"OUT": [{"date": "2026-12-17", "close": 49.0}, {"date": FRI, "close": 47.5}],
          "KEEP": [{"date": "2026-12-17", "close": 50.5}, {"date": FRI, "close": 51.0}]}
    book = D.paper_lane(prev, [], px.get, FRI)
    held = dict(orders=[order("OUT", qty=40, at="2026-12-17T14:35:00Z"), order("KEEP", qty=40, at="2026-12-17T14:35:00Z")],
                account={"OUT": 40, "KEEP": 40}, entry={"OUT": "2026-12-17", "KEEP": "2026-12-17"})
    s = lane(monkeypatch, art(book), cls=M.DeskVerdictStrategy, **held)
    (o,) = s.on_bar(bar("OUT"))
    assert o.side.name == "SELL" and o.quantity == 40 and o.signal_ref_price == 47.5 and o.signal_bar == FRI
    assert s.on_bar(bar("KEEP")) == []


def test_a_book_from_another_night_buys_nothing(monkeypatch):
    book = D.paper_lane(None, [buy("AAA", close=50.0, stop=48.0, targets=(52.0,), as_of="2026-12-17")], lambda s: None, "2026-12-17")
    s = lane(monkeypatch, art(book, signal="2026-12-17"), cls=M.DeskVerdictStrategy)
    assert s.on_bar(bar("AAA")) == [] and "2026-12-18" in s._todays()["error"]


def test_a_second_run_on_one_close_rebuilds_that_nights_entries_but_never_an_earlier_nights():
    once = D.paper_lane(None, [buy("NEW", targets=(101.0, 104.0)), buy("GONE")], lambda s: None, FRI)
    again = D.paper_lane(once, [buy("NEW", stop=95.0, targets=(101.0, 108.0))], lambda s: [{"date": FRI, "close": 100.0}], FRI)
    (t,) = again["open"]
    assert (t["symbol"], t["stop_close_at_or_below"], t["target"]) == ("NEW", 95.0, 108.0)      # corrected before the open
    later = D.paper_lane(again, [buy("NEW", stop=90.0, targets=(120.0,), as_of="2026-12-21")],
                         lambda s: [{"date": FRI, "close": 100.0}, {"date": "2026-12-21", "close": 101.0}], "2026-12-21")
    assert later["open"][0]["stop_close_at_or_below"] == 95.0 and later["open"][0]["entry_date"] == FRI
