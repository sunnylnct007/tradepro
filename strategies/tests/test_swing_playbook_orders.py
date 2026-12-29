"""The swing-playbook PAPER lanes: buy only what last night's log listed (3 at
most, 2 in a sector), sell only what the log has closed, stamp every order with
the close it was decided on, and never act on a log from another night."""
from __future__ import annotations

from datetime import date, datetime, timezone

from tradepro_strategies.paper.strategies import swing_playbook as M
from tradepro_strategies.paper.strategies.mean_reversion_swing import MeanReversionSwingStrategy
from tradepro_strategies.paper.strategies.relative_drop import NY
from tradepro_strategies.paper.strategy import Bar, OrderSide, OrderType

SID = "swing_playbook_ibkr"
MON = date(2026, 12, 21)                       # signal close = Fri 18 Dec


def cand(sym, fund="XLK", close=50.0, checked=True):
    return {"symbol": sym, "fund": fund, "close": close, "stop_close_at_or_below": round(close * .975, 2),
            "sell_half_at": round(close * 1.04, 2), "earnings": {"checked": checked}}


def art(signal="2026-12-18", cands=(), open_=(), closed=(), trend=()):
    return {"signal_bar": signal, "headline": "h",
            "fast_lane": {"candidates": list(cands), "open": [{"symbol": s, "fund": f, "entry_price": 50.0} for s, f in open_],
                          "closed": list(closed)},
            "trend_lane": {"candidates": list(trend), "open": [], "closed": []}}


def order(sym, side="BUY", state="FILLED", qty=100, at="2026-12-17T14:35:00Z", px=50.0, **kw):
    return {"strategyId": SID, "symbol": sym, "side": side, "state": state, "qty": qty, "filledQty": qty,
            "avgFillPrice": px, "createdAtUtc": at, **kw}


def lane(monkeypatch, a, *, orders=(), account=None, at="2026-12-21 09:35", entry=None, cls=M.SwingPlaybookStrategy):
    s = cls(strategy_id=SID, params={"broker": "ibkr"})
    now = datetime.fromisoformat(at).replace(tzinfo=NY)
    monkeypatch.setattr(s, "_now", lambda: now)
    s._list = M.todays_list(a, now.date(), s.LANE)
    s._orders_cache = None if orders is None else list(orders)
    s.seed_positions(dict(account or {}), {})
    for sym, d in (entry or {}).items():
        s._fill_price[sym], s._entry_bar[sym] = 50.0, d
    monkeypatch.setattr(MeanReversionSwingStrategy, "_history", lambda self, sym, bar: ([50.0], None))
    monkeypatch.setattr(s, "_broker_positions", lambda: {k: float(v) for k, v in (account or {}).items()})
    monkeypatch.setattr(s, "_working_sells", lambda: {})
    import tradepro_strategies.live_quote as lq
    monkeypatch.setattr(lq, "live_prices", lambda syms: {})
    return s


def bar(sym, px=50.0, day=21):
    return Bar(symbol=sym, timestamp=datetime(2026, 12, day, 14, 35, tzinfo=timezone.utc), open=px, high=px,
               low=px, close=px, volume=1, timeframe_seconds=86400)


def test_the_log_must_be_for_the_close_right_before_today():
    ok = M.todays_list(art(cands=[cand("AAA"), cand("BBB")]), MON)
    assert ok["picks"] == ["AAA", "BBB"] and ok["fresh"] and "error" not in ok
    old = M.todays_list(art(signal="2026-12-17", cands=[cand("AAA")]), MON)
    assert old["picks"] == [] and not old["fresh"] and "2026-12-18" in old["error"]
    assert not M.todays_list(art(signal="2026-12-21"), MON)["fresh"]            # tonight's log is for tomorrow
    assert M.todays_list({}, MON)["error"]
    assert M.todays_list(art(cands=[cand("AAA")]), date(2026, 12, 19))["picks"] == []      # Saturday


def test_a_name_whose_earnings_date_was_not_checked_is_not_bought():
    t = M.todays_list(art(cands=[cand("AAA"), cand("BBB", checked=False)]), MON)
    assert t["picks"] == ["AAA"] and "BBB" in t["not_bought"]
    assert "BBB" in t["listed"]                                                 # still the log's trade: not a reason to sell


def test_a_listed_name_is_bought_at_market_carrying_the_signal_close(monkeypatch):
    s = lane(monkeypatch, art(cands=[cand("AAA", close=48.0)]))
    (o,) = s.on_bar(bar("AAA", 50.0))
    assert o.side == OrderSide.BUY and o.type == OrderType.MARKET and o.quantity == 100      # $5,000 // 50
    assert o.signal_ref_price == 48.0 and o.signal_bar == "2026-12-18"
    assert o.risk_stop_price == 46.8 and o.risk_target_price == 49.92


def test_a_name_not_on_the_list_is_not_bought_and_nothing_after_eleven(monkeypatch):
    s = lane(monkeypatch, art(cands=[cand("AAA")]))
    assert s.on_bar(bar("ZZZ")) == []
    late = lane(monkeypatch, art(cands=[cand("AAA")]), at="2026-12-21 11:00")
    assert late.on_bar(bar("AAA")) == []


def test_at_most_three_open_and_two_in_one_sector(monkeypatch):
    a = art(cands=[cand("CCC", "XLK"), cand("DDD", "XLE")], open_=[("AAA", "XLK"), ("BBB", "XLK")])
    held = [order("AAA"), order("BBB")]
    s = lane(monkeypatch, a, orders=held, account={"AAA": 100, "BBB": 100},
             entry={"AAA": "2026-12-17", "BBB": "2026-12-17"})
    assert s.on_bar(bar("CCC")) == []                                           # a third chip name
    (o,) = s.on_bar(bar("DDD"))                                                 # the other sector takes the last slot
    assert o.symbol == "DDD"
    full = lane(monkeypatch, art(cands=[cand("DDD", "XLE")], open_=[("AAA", "XLK"), ("BBB", "XLF"), ("CCC", "XLV")]),
                orders=[order("AAA"), order("BBB"), order("CCC")], account={"AAA": 100, "BBB": 100, "CCC": 100},
                entry={k: "2026-12-17" for k in ("AAA", "BBB", "CCC")})
    assert full.on_bar(bar("DDD")) == []


def test_a_name_the_account_already_holds_for_someone_else_is_never_bought(monkeypatch):
    s = lane(monkeypatch, art(cands=[cand("AAA")]), account={"AAA": 30})
    assert s.on_bar(bar("AAA")) == []


def test_held_and_still_open_on_the_log_is_held(monkeypatch):
    s = lane(monkeypatch, art(open_=[("AAA", "XLK")]), orders=[order("AAA")], account={"AAA": 100},
             entry={"AAA": "2026-12-17"})
    assert s.on_bar(bar("AAA")) == []


def test_closed_on_the_log_is_sold_at_market_carrying_the_log_exit_close(monkeypatch):
    closed = [{"symbol": "AAA", "entry_date": "2026-12-16", "exit_date": "2026-12-18", "exit_price": 48.6,
               "exit_reason": "stop", "ret_pct": -2.9}]
    s = lane(monkeypatch, art(closed=closed), orders=[order("AAA")], account={"AAA": 100}, entry={"AAA": "2026-12-17"})
    (o,) = s.on_bar(bar("AAA"))
    assert o.side == OrderSide.SELL and o.type == OrderType.MARKET and o.quantity == 100
    assert o.signal_ref_price == 48.6 and o.signal_bar == "2026-12-18" and "stop" in o.tag


def test_a_sell_is_never_larger_than_this_lane_bought(monkeypatch):
    closed = [{"symbol": "AAA", "entry_date": "2026-12-16", "exit_date": "2026-12-18", "exit_price": 48.6, "exit_reason": "day_5"}]
    s = lane(monkeypatch, art(closed=closed), orders=[order("AAA", qty=40)], account={"AAA": 140},
             entry={"AAA": "2026-12-17"})
    (o,) = s.on_bar(bar("AAA"))
    assert o.quantity == 40


def test_nothing_is_sold_before_the_open_or_on_the_day_it_was_bought(monkeypatch):
    pre = lane(monkeypatch, art(), orders=[order("AAA")], account={"AAA": 100}, entry={"AAA": "2026-12-17"},
               at="2026-12-21 09:15")
    assert pre.on_bar(bar("AAA")) == []
    same = lane(monkeypatch, art(), orders=[order("AAA", at="2026-12-21T14:31:00Z")], account={"AAA": 100},
                entry={"AAA": "2026-12-21"}, at="2026-12-21 10:00")
    assert same.on_bar(bar("AAA")) == []


def test_a_stale_log_sells_nothing_until_the_backstop(monkeypatch):
    stale = art(signal="2026-12-16")
    s = lane(monkeypatch, stale, orders=[order("AAA")], account={"AAA": 100}, entry={"AAA": "2026-12-17"})
    assert s.on_bar(bar("AAA")) == []                                           # 3 sessions held
    old = lane(monkeypatch, stale, orders=[order("AAA", at="2026-12-09T14:35:00Z")], account={"AAA": 100},
               entry={"AAA": "2026-12-09"})
    (o,) = old.on_bar(bar("AAA"))                                               # 9 sessions held
    assert o.side == OrderSide.SELL and "cannot be read" in o.tag


def test_relisted_last_night_is_kept_not_sold_and_rebought(monkeypatch):
    closed = [{"symbol": "AAA", "entry_date": "2026-12-11", "exit_date": "2026-12-18", "exit_price": 51.0, "exit_reason": "day_5"}]
    s = lane(monkeypatch, art(cands=[cand("AAA")], closed=closed), orders=[order("AAA")], account={"AAA": 100},
             entry={"AAA": "2026-12-14"})
    assert s.on_bar(bar("AAA")) == []


def test_the_trend_lane_has_no_sector_cap_no_backstop_and_buys_most_traded_first(monkeypatch):
    tr = [{"symbol": "LOW", "close": 50.0, "target": 54.5, "traded_value_20d_musd": 900},
          {"symbol": "BIG", "close": 50.0, "target": 54.5, "traded_value_20d_musd": 4000}]
    t = M.todays_list(art(trend=tr), MON, "trend_lane")
    assert t["picks"] == ["BIG", "LOW"]
    s = lane(monkeypatch, art(trend=tr), cls=M.SwingPlaybookTrendStrategy)
    (o,) = s.on_bar(bar("BIG"))
    assert o.quantity == 40 and o.risk_target_price == 54.5                     # $2,000 // 50
    old = lane(monkeypatch, art(signal="2026-12-16"), orders=[order("AAA", at="2026-11-02T14:35:00Z")],
               account={"AAA": 40}, entry={"AAA": "2026-11-02"}, cls=M.SwingPlaybookTrendStrategy)
    assert old.on_bar(bar("AAA")) == []                                         # unreadable log: holds


def test_the_board_sets_each_round_trip_beside_the_log(monkeypatch):
    closed = [{"symbol": "AAA", "entry_date": "2026-12-10", "exit_date": "2026-12-16", "exit_price": 53.0,
               "exit_reason": "day_5", "ret_pct": 5.9}]
    orders = [order("AAA", at="2026-12-11T14:31:00Z", px=50.5, signalBar="2026-12-10T00:00:00", signalRefPrice=50.0),
              order("AAA", side="SELL", at="2026-12-17T14:31:00Z", px=52.47, signalBar="2026-12-16T00:00:00", signalRefPrice=53.0)]
    b = lane(monkeypatch, art(closed=closed), orders=orders).board()
    (trip,) = b["closed"]
    assert trip["pct"] == 3.9 and trip["log_pct"] == 5.9
    assert trip["paid_vs_signal_close_pct"] == 1.0 and trip["sold_vs_log_exit_close_pct"] == -1.0
    assert b["book_vs_orders"]["matched_to_the_log"] == 1 and b["held"] == []
    assert "FAILED" in b["warning"]


def test_an_unreadable_order_book_means_no_order(monkeypatch):
    s = lane(monkeypatch, art(cands=[cand("AAA")]), orders=None)
    assert s.on_bar(bar("AAA")) == []
    assert s.board()["orders_readable"] is False


def test_both_lanes_run_as_the_swing_family_and_the_tick_names_registered_strategies():
    from tradepro_strategies.cli import paper_session, swing_playbook_orders as C
    import tradepro_strategies.paper.strategies as S
    for name, sid, *_ in C.LANES:
        assert name in paper_session._SWING_FAMILY and name in S.available()
        assert S.build(name, strategy_id=sid, params={"broker": "ibkr"}).strategy_id == sid
    assert len({sid for _, sid, *_ in C.LANES}) == len(C.LANES) == 3


def test_a_name_not_bought_says_the_lane_is_full_not_that_the_clock_ran_out():
    # 29 Dec 2026: three listed names had no paper buy and each said "the buying
    # window has closed". Both lanes held 5 of 5; that was the reason.
    from tradepro_strategies.paper.strategies.relative_drop import why_not_ordered
    full = why_not_ordered("EEE", ["AAA", "BBB", "CCC", "DDD", "FFF"], 5, None, False, True)
    assert "holds 5 of its 5 positions" in full and "AAA, BBB" in full and "window" not in full
    assert "2 names in this sector" in why_not_ordered("EEE", ["AAA"], 3, 2, True, True)
    assert "buying window" in why_not_ordered("EEE", ["AAA"], 5, None, False, True)
    assert why_not_ordered("EEE", ["AAA"], 5, None, False, False) == "not ordered yet (5 open at most)"
    # a held name is never told the lane is full on its own account
    assert "buying window" in why_not_ordered("AAA", ["AAA", "B", "C", "D", "E"], 5, None, False, True)
