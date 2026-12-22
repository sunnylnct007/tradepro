"""SECTOR_WASHOUT_FORWARD_V1 §6, on a made-up market: the gate, the cool-down,
membership, the record, and what the log rows carry. (Acceptance test 1, the
2019–2026 replay against the study, needs the research cache and is the
committed backtests/sector_washout_forward_v1_replay.json: 108 of 108.)"""
import json

import numpy as np
import pandas as pd
import pytest

from tradepro_strategies import sector_washout_feed as F
from tradepro_strategies.signals import sector_washout as W

N = 330
CAL = pd.bdate_range(end="2027-03-31", periods=N)
T = 300            # the trigger session
MEMBERS = {f"K{i}": "Information Technology" for i in range(7)}


def _trend(drop_at=(), drop=0.06, rebound=0.012):
    p, out, falling = 100.0, [], 0
    for i in range(N):
        if i in drop_at:
            p *= 1 - drop
            falling = 8
        elif falling:
            p *= 1 + rebound
            falling -= 1
        else:
            p *= 1.001
        out.append(p)
    return np.array(out)


def _frame(close):
    return pd.DataFrame({"close": close, "source": "ibkr_web"}, index=CAL)


def _fund(drop_at=T):
    c = _trend()
    c[drop_at - 9:] *= np.linspace(0.99, 0.92, 10).tolist() + [0.92] * (N - drop_at - 1)
    return c


def _world(spy_up=True, dippers=4, second_dip=None, volumes=None, extra=None):
    spy = _trend() if spy_up else _trend()[::-1].copy()
    rows = []
    for k, sym in enumerate(MEMBERS):
        drops = (T,) + ((second_dip,) if second_dip else ()) if k < dippers else ()
        c = _trend(drops)
        vol = (volumes or {}).get(sym, 1000.0 * (k + 1))
        rows.append(pd.DataFrame({"date": CAL, "symbol": sym, "close": c, "volume": vol}))
    for sym in extra or ():
        rows.append(pd.DataFrame({"date": CAL, "symbol": sym, "close": _trend((T,)), "volume": 9e9}))
    funds = {f: _frame(_trend()) for f in W.FUNDS}
    funds["XLK"] = _frame(_fund())
    return _frame(spy), funds, pd.concat(rows, ignore_index=True)


def _run(upto=T, record=None, last=None, book=None, **kw):
    spy, funds, mb = _world(**kw)
    cut = CAL[upto]
    eng, info = F.make_engine(spy[spy.index <= cut], {f: d[d.index <= cut] for f, d in funds.items()},
                              mb[mb["date"] <= cut], MEMBERS)
    art, rows = F.evaluate(eng, info, record or {}, last, book or {"read": True, "over_cap": {}})
    SHADOW_ROWS[:] = [r for r in rows if r["strategy"] != "sector_washout"]
    return art, [r for r in rows if r["strategy"] == "sector_washout"]


SHADOW_ROWS: list = []


def test_the_shadow_variants_are_logged_under_their_own_keys_and_never_as_the_tested_rule():
    art, rows = _run(spy_up=False)
    assert rows == [] and {r["strategy"] for r in SHADOW_ROWS} == {"sector_washout_shadow_spy_below_200d"}
    art, rows = _run(dippers=2)                           # 2 of 7 is over 20% but under 3 names
    assert rows == [] and {r["strategy"] for r in SHADOW_ROWS} == {"sector_washout_shadow_breadth_20pct"}
    art, rows = _run()
    assert {r["symbol"] for r in SHADOW_ROWS if r["strategy"] == "sector_washout_shadow_fund"} == {"XLK"}
    assert "never graded" in art["shadow_variants"]["note"]


def test_a_washout_in_a_healthy_market_triggers_and_buys_the_dipping_members_largest_first():
    art, rows = _run()
    assert art["market_gate"]["state"] == "on" and art["headline"].startswith("market gate on; triggered today: XLK")
    (b,) = art["triggers"]
    assert [x["symbol"] for x in b["names"]] == ["K3", "K2", "K1", "K0"]      # by dollar volume
    assert b["facts"]["members_dipping"] == 4 and b["facts"]["fell_5pct_in_10d"] and b["facts"]["below_50d"]
    assert {r["symbol"] for r in rows} == {"K0", "K1", "K2", "K3"}
    d = json.loads(rows[0]["detail"])
    assert d["sectors"] == ["XLK"] and rows[0]["strategy"] == "sector_washout" and rows[0]["signalDate"] == str(CAL[T])[:10]
    assert art["placed_orders"] == 0 and [c["symbol"] for c in art["candidates"]] == ["K3", "K2", "K1", "K0"]


def test_with_spy_below_its_200_day_nothing_is_published_and_the_headline_says_market_gate_off():
    art, rows = _run(spy_up=False)
    assert art["headline"].startswith("market gate off")
    assert art["triggers"] == [] and art["candidates"] == [] and rows == []
    xlk = next(s for s in art["sectors"] if s["fund"] == "XLK")
    assert xlk["breadth"] and not xlk["fires"]            # the sector's own conditions hold; the gate stops it


def test_fewer_than_three_dipping_members_is_not_a_trigger():
    art, rows = _run(dippers=2)
    assert art["triggers"] == [] and rows == []


def test_at_most_five_names_are_bought():
    art, _ = _run(dippers=7)
    assert len(art["triggers"][0]["names"]) == W.MAX_NAMES


def test_a_name_that_is_not_a_member_today_is_never_selected():
    art, _ = _run(extra=("ZZNOTSP",))                     # dips hardest volume, is in the bars file, not on the list
    assert "ZZNOTSP" not in [x["symbol"] for x in art["triggers"][0]["names"]]
    assert next(s for s in art["sectors"] if s["fund"] == "XLK")["members_dipping"] == 4


def test_a_sector_with_an_open_basket_does_not_trigger_again_until_every_name_has_exited():
    record = {"sector_washout": [{"trigger_date": str(CAL[T])[:10], "sector": "XLK", "symbols": ["K3", "K2", "K1", "K0"]}]}
    # two sessions later the same names dip again while still open
    art, rows = _run(upto=T + 2, record=record, last=str(CAL[T + 1])[:10], second_dip=T + 2)
    assert art["triggers"] == [] and rows == [] and len(art["open_baskets"]) == 1
    assert next(s for s in art["sectors"] if s["fund"] == "XLK")["open_paper_basket"] is True
    # the recorded names are re-priced, never re-chosen
    assert [x["symbol"] for x in art["open_baskets"][0]["names"]] == ["K3", "K2", "K1", "K0"]


def test_a_recorded_basket_closes_by_the_live_swing_exit_and_is_graded_but_not_judged_before_fifteen():
    record = {"sector_washout": [{"trigger_date": str(CAL[T])[:10], "sector": "XLK", "symbols": ["K3", "K2", "K1", "K0"]}]}
    art, rows = _run(upto=T + 20, record=record, last=str(CAL[T + 19])[:10])
    (b,) = art["closed_baskets"]
    assert {x["exit_reason"] for x in b["names"]} <= {"target", "stop", "timeout"} and b["ret_pct"] > 0
    assert art["record"]["closed_baskets"] == 1 and art["record"]["graded"] is False
    assert art["record"]["next_review_at"] == 15


def test_a_missed_night_is_caught_up_in_order():
    # last publish was two sessions before the trigger; tonight is the session after it
    art, rows = _run(upto=T + 1, last=str(CAL[T - 2])[:10])
    assert {r["signalDate"] for r in rows} == {str(CAL[T])[:10]} and len(art["open_baskets"]) == 1
    assert art["triggers"] == []                          # it is on the record, but it is not today's


def test_no_session_before_the_forward_start_is_evaluated(monkeypatch):
    monkeypatch.setattr(F, "FORWARD_START", "2027-06-01")
    art, rows = _run()
    assert rows == [] and art["forward_test_started"] is False and "starts on the session of" in art["headline"]


def test_a_flagged_price_join_withholds_the_trigger_and_says_so():
    spy, funds, mb = _world()
    x = funds["XLK"].copy()
    x.iloc[T - 3:, x.columns.get_loc("source")] = "yfinance"
    x.iloc[T - 3:, x.columns.get_loc("close")] *= 0.90      # a 10% step exactly where the source changes
    cut = CAL[T]
    eng, info = F.make_engine(spy[spy.index <= cut], {f: (x if f == "XLK" else d)[d.index <= cut] for f, d in funds.items()},
                              mb[mb["date"] <= cut], MEMBERS)
    art, rows = F.evaluate(eng, info, {}, None, {"read": True, "over_cap": {}})
    rows = [r for r in rows if r["strategy"] == "sector_washout"]
    xlk = next(s for s in art["sectors"] if s["fund"] == "XLK")
    assert "XLK" in art["data"]["flagged_price_joins"] and xlk["fires"] is False and "withheld" in xlk and rows == []


def test_the_book_overlap_flag_names_the_segment_or_says_the_book_was_not_read():
    art, rows = _run(book={"read": True, "over_cap": {"K3": "semis"}, "as_of": "2026-12-15"})
    ov = art["triggers"][0]["book_overlap"]
    assert ov["over_cap"] is True and ov["names_in_segments_over_cap"] == {"K3": "semis"}
    art, _ = _run(book={"read": False, "over_cap": {}, "note": "live book not read (timeout)"})
    assert art["triggers"][0]["book_overlap"] == {"read": False, "note": "live book not read (timeout)"}


def test_a_name_in_two_sectors_is_one_log_row_naming_both_and_reads_back_as_two_baskets():
    legs = [{"symbol": "NVDA", "entry_price": 100.0}, {"symbol": "AMD", "entry_price": 50.0}]
    bs = [{"sector": "XLK", "trigger_date": "2027-01-05", "names": legs, "facts": {}},
          {"sector": "SMH", "trigger_date": "2027-01-05", "names": legs[::-1], "facts": {}}]
    rows = F.log_rows(bs, W.TESTED, {"read": True, "over_cap": {}})
    assert len(rows) == 2 and rows[0]["stopPrice"] == pytest.approx(92.0)
    back = F.baskets_from_log([{"symbol": r["symbol"], "signal_date": r["signalDate"] + "T00:00:00", "detail": r["detail"]} for r in rows])
    assert {(b["sector"], tuple(b["symbols"])) for b in back} == {("XLK", ("NVDA", "AMD")), ("SMH", ("AMD", "NVDA"))}


def test_the_thirty_basket_gates_use_the_fixed_bars():
    closed = [{"trigger_date": f"2027-01-{d:02d}", "sector": "XLK" if d % 2 else "XLF", "ret_pct": 2.0 if d % 4 else -1.0,
               "excess_pts": 1.5 if d % 4 else -1.0} for d in range(1, 31)]
    g = F.grade(closed)
    assert g["graded"] and set(g["gates"]) == {"F1", "F2", "F3", "F4", "F5"}
    assert g["gates"]["F5"]["interval_pts"] == [-1.45, 4.08] and g["gates"]["F2"]["pass"] and g["gates"]["F3"]["pass"]


def test_members_are_brought_to_the_session_by_the_stores_harvester_and_nothing_else(monkeypatch):
    monkeypatch.setattr(F, "SEED_MIN_BARS", 100)
    session = str(CAL[T])[:10]
    full = pd.DataFrame({"close": 1.0, "volume": 1.0, "source": "ibkr_web"}, index=CAL[:T + 1])
    tree = {("us_etf", "HARV"): full,                              # in the main harvest, current
            ("us_equity", "STALE"): full.iloc[:-1],                # held, one session behind
            }                                                      # "NEW" is nowhere yet
    calls = []

    def loader(sym, asset_class="us_etf", fetched_by=""):
        return tree.get((asset_class, sym))

    def harvest(argv):
        calls.append(argv)
        for s in argv[argv.index("--symbols") + 1].split(","):
            tree[("us_equity", s)] = full
        return 0

    got = F.ensure_member_bars(["HARV", "STALE", "NEW"], session, loader=loader, harvest=harvest)
    assert got["note"]["seeded"] == 1 and got["note"]["refreshed"] == 1
    seed, refresh = calls
    assert seed[seed.index("--symbols") + 1] == "NEW" and refresh[refresh.index("--symbols") + 1] == "STALE"
    assert all(a[a.index("--asset") + 1] == "us_equity" and "--allow-partial" in a for a in calls)
    assert all(str(d.index[-1])[:10] == session for d in got["frames"].values())
    mb, sources = F.member_frame(got["frames"])
    assert set(mb["symbol"]) == {"HARV", "STALE", "NEW"} and sources == {"ibkr_web": 3}


def test_a_member_the_harvest_could_not_bring_to_the_session_is_named_not_hidden():
    spy, funds, mb = _world()
    cut = CAL[T]
    mb = mb[(mb["date"] <= cut) & ~((mb["symbol"] == "K6") & (mb["date"] == cut))]
    eng, info = F.make_engine(spy[spy.index <= cut], {f: d[d.index <= cut] for f, d in funds.items()}, mb, MEMBERS)
    assert info["members_without_a_bar_for_the_session"] == ["K6"]


def test_only_tracked_members_are_read():
    """22 Dec 2026: loading all ~500 members took over five hours a night."""
    from tradepro_strategies import sector_washout_feed as F
    members = {"AAPL": "Information Technology", "ZZZZ": "Energy", "XOM": "Energy"}
    assert F.tracked(members, scope={"AAPL", "XOM", "SPY"}) == {"AAPL": "Information Technology", "XOM": "Energy"}
    assert F.HARVEST_MAX_SECONDS <= 600
