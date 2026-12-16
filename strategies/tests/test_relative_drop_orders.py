"""The relative-drop PAPER lane: buys only today's published names, at most 5,
never a name the account holds for someone else; sells only its own shares,
late in session 10."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from tradepro_strategies.paper.strategies import relative_drop as M
from tradepro_strategies.paper.strategy import Bar, OrderSide, OrderType

SID = "relative_drop_ibkr"
THU = date(2026, 12, 17)                       # a plain Thursday; signal close = Wed 16 Dec


def art(last="2026-12-16", names=("AAA", "BBB")):
    return {"relative_drop": {"last_session": last, "state": "active", "buy_at_next_open_on_paper": [
        {"symbol": s, "signal_date": last, "behind_spy_pct": -9.0 - i, "signal_close": 50.0}
        for i, s in enumerate(names)]}}


def order(sym, side="BUY", state="FILLED", qty=40, filled=None, at="2026-12-17T14:35:00Z", px=50.0):
    return {"strategyId": SID, "symbol": sym, "side": side, "state": state, "qty": qty,
            "filledQty": qty if filled is None else filled, "avgFillPrice": px, "createdAtUtc": at}


def lane(monkeypatch, *, names=("AAA", "BBB"), orders=(), account=None, at="2026-12-17 09:35", entry=None):
    s = M.RelativeDropStrategy(strategy_id=SID, params={"broker": "ibkr"})
    now = datetime.fromisoformat(at).replace(tzinfo=M.NY)
    monkeypatch.setattr(s, "_now", lambda: now)
    s._list = M.todays_list(art(names=names), THU)
    s._orders_cache = None if orders is None else list(orders)
    s.seed_positions(dict(account or {}), {})
    for sym, d in (entry or {}).items():
        s._fill_price[sym], s._entry_bar[sym] = 50.0, d
    monkeypatch.setattr(M.MeanReversionSwingStrategy, "_history", lambda self, sym, bar: ([50.0], None))
    monkeypatch.setattr(s, "_broker_positions", lambda: {k: float(v) for k, v in (account or {}).items()})
    monkeypatch.setattr(s, "_working_sells", lambda: {})
    import tradepro_strategies.live_quote as lq
    monkeypatch.setattr(lq, "live_prices", lambda syms: {})
    return s


def bar(sym, px=50.0):
    return Bar(symbol=sym, timestamp=datetime(2026, 12, 17, 14, 35, tzinfo=timezone.utc), open=px, high=px,
               low=px, close=px, volume=1, timeframe_seconds=86400)


def test_the_list_must_be_for_the_close_right_before_today():
    ok = M.todays_list(art(), THU)
    assert ok["picks"] == ["BBB", "AAA"] and "error" not in ok          # furthest behind first
    old = M.todays_list(art(last="2026-12-15"), THU)
    assert old["picks"] == [] and "2026-12-16" in old["error"]
    assert M.todays_list(art(last="2026-12-17"), THU)["picks"] == []    # tonight's list is for tomorrow
    assert M.todays_list({}, THU)["error"]
    assert M.todays_list(art(), date(2026, 12, 19))["picks"] == []      # Saturday
    assert M.todays_list(art(last="2026-12-18"), date(2026, 12, 21))["picks"]   # Monday uses Friday


def test_a_pick_is_bought_at_market_for_2000_dollars(monkeypatch):
    o = lane(monkeypatch).on_bar(bar("AAA"))
    assert [(x.symbol, x.side, x.type, x.quantity, x.strategy_id) for x in o] == [
        ("AAA", OrderSide.BUY, OrderType.MARKET, 40, SID)]


def test_nothing_else_is_bought(monkeypatch):
    assert lane(monkeypatch).on_bar(bar("ZZZ")) == []                                  # not on the list
    assert lane(monkeypatch, at="2026-12-17 11:00").on_bar(bar("AAA")) == []            # window over
    assert lane(monkeypatch, orders=None).on_bar(bar("AAA")) == []                     # OMS unreadable
    assert lane(monkeypatch, account={"AAA": 7}).on_bar(bar("AAA")) == []              # someone else's shares


def test_an_order_from_an_earlier_tick_is_not_repeated(monkeypatch):
    for st, filled in (("SUBMITTED", 0), ("WORKING", 0), ("FILLED", 40), ("CANCELLED", 10)):
        assert lane(monkeypatch, orders=[order("AAA", state=st, filled=filled)]).on_bar(bar("AAA")) == []
    assert lane(monkeypatch, orders=[order("AAA", state="REJECTED", filled=0)]).on_bar(bar("AAA"))   # retried


def test_never_more_than_five_open(monkeypatch):
    names = tuple(f"N{i}" for i in range(8))
    s = lane(monkeypatch, names=names)
    assert sum(len(s.on_bar(bar(n))) for n in names) == 5
    working = [order(f"W{i}", state="WORKING", filled=0) for i in range(3)]
    s = lane(monkeypatch, names=names, orders=working)
    assert sum(len(s.on_bar(bar(n))) for n in names) == 2


def test_sells_late_in_session_ten_and_not_before(monkeypatch):
    # entered Thu 3 Dec: session 1 = 3 Dec, session 10 = Wed 16 Dec
    kw = dict(orders=[order("OWN", at="2026-12-03T14:35:00Z")], account={"OWN": 40}, entry={"OWN": "2026-12-03"})
    assert lane(monkeypatch, at="2026-12-15 15:45", **kw).on_bar(bar("OWN")) == []
    assert lane(monkeypatch, at="2026-12-16 15:15", **kw).on_bar(bar("OWN")) == []
    o = lane(monkeypatch, at="2026-12-16 15:30", **kw).on_bar(bar("OWN"))
    assert [(x.side, x.quantity, x.type) for x in o] == [(OrderSide.SELL, 40, OrderType.MARKET)]
    assert lane(monkeypatch, at="2026-12-17 09:15", **kw).on_bar(bar("OWN")) == []      # before the bell
    assert lane(monkeypatch, at="2026-12-17 09:45", **kw).on_bar(bar("OWN"))            # missed close: next session


def test_only_our_own_shares_are_sold(monkeypatch):
    kw = dict(at="2026-12-16 15:45", orders=[order("OWN", at="2026-12-03T14:35:00Z")], entry={"OWN": "2026-12-03"})
    assert lane(monkeypatch, account={"OWN": 100}, **kw).on_bar(bar("OWN"))[0].quantity == 40   # 60 are someone else's
    assert lane(monkeypatch, account={"OWN": 25}, **kw).on_bar(bar("OWN"))[0].quantity == 25    # broker holds less
    s = lane(monkeypatch, account={"OWN": 40}, **kw)
    s._orders_cache = None
    assert s.on_bar(bar("OWN")) == []                                                   # cannot prove they are ours
    s = lane(monkeypatch, account={"OWN": 40}, **kw)
    monkeypatch.setattr(s, "_broker_positions", lambda: None)
    assert s.on_bar(bar("OWN")) == []                                                   # broker unreadable


def test_a_time_exit_does_not_need_stored_bars(monkeypatch):
    s = lane(monkeypatch, at="2026-12-16 15:45", account={"OWN": 40}, entry={"OWN": "2026-12-03"},
             orders=[order("OWN", at="2026-12-03T14:35:00Z")])
    monkeypatch.setattr(M.MeanReversionSwingStrategy, "_history", lambda self, sym, bar: (None, "no bars"))
    assert s.on_bar(bar("OWN"))[0].side == OrderSide.SELL


def test_the_record_shows_orders_holdings_and_results(monkeypatch):
    s = lane(monkeypatch, account={"OWN": 40}, entry={"OWN": "2026-12-03"}, orders=[
        order("OWN", at="2026-12-03T14:35:00Z"), order("AAA", state="REJECTED", filled=0, px=None),
        order("OLD", at="2026-12-01T14:35:00Z"), order("OLD", "SELL", at="2026-12-14T20:35:00Z", px=55.0)])
    b = s.board()
    assert {r["symbol"]: (r["order"] or {}).get("state") for r in b["buys_today"]} == {"AAA": "REJECTED", "BBB": None}
    assert [(h["symbol"], h["sessions_held"], "warning" in h) for h in b["held"]] == [("OWN", 11, False)]
    assert b["closed"][0]["symbol"] == "OLD" and b["closed"][0]["pct"] == 10.0


@pytest.mark.parametrize("names,board,ran", [((), False, False), (("AAA",), True, False), (("AAA",), False, True)])
def test_the_command_opens_a_session_only_when_there_is_something_to_do(monkeypatch, names, board, ran):
    from tradepro_strategies.cli import paper_session, relative_drop_orders as C
    sent, published = [], []
    monkeypatch.setattr(M.RelativeDropStrategy, "_todays", lambda self: M.todays_list(art(names=names), THU))
    monkeypatch.setattr(M.RelativeDropStrategy, "_own_orders", lambda self: [])
    monkeypatch.setattr(M.RelativeDropStrategy, "_seed_from_oms", lambda self: None)
    monkeypatch.setattr(M.RelativeDropStrategy, "publish", lambda self: published.append(1))
    monkeypatch.setattr(paper_session, "main", lambda a: sent.append(a) or 0)
    assert C.main(["--board"] if board else []) == 0
    assert bool(sent) is ran and bool(published) is not ran
    if ran:
        a = paper_session._parse_args(sent[0])
        assert (a.broker, a.strategy, a.strategy_id, a.symbols, a.max_open_positions) == (
            "ibkr", "relative_drop", SID, "AAA", 5)
        s = paper_session._build_strategy(a, ["AAA"])
        assert isinstance(s, M.RelativeDropStrategy) and s.enforce_placement_window and s.risk.allow_short is False
