"""Trade-fit panel (review item 19). Synthetic bars and book only."""
from datetime import date, timedelta

import numpy as np
import pandas as pd

from tradepro_strategies import trade_fit as TF

TODAY = date(2026, 11, 27)


def _bars(path, vol=1_000_000.0, last_vol=None):
    idx = pd.bdate_range(end=pd.Timestamp(TODAY), periods=len(path))
    c = np.array(path, dtype=float)
    v = np.full(len(c), vol)
    if last_vol is not None:
        v[-1] = last_vol
    return pd.DataFrame({"open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": v}, index=idx)


def up(n=260, a=50.0, b=100.0):
    return list(np.linspace(a, b, n))


def down(n=260, a=100.0, b=50.0):
    return list(np.linspace(a, b, n))


def downtrend_bounce_into_50d(n=260):
    """Falls 120 → 60, then bounces for 5 sessions to ~1.5% under its own 50-day."""
    base = list(np.linspace(120, 60, n - 5))
    target = 60.0
    for _ in range(20):                      # fixed point: the bounce moves the 50-day too
        p = base + list(np.linspace(60, target, 6))[1:]
        target = 0.985 * sum(p[-50:]) / 50
    return p


T = {k: TF.technicals(_bars(v)) for k, v in {"UP": up(), "DOWN": down(), "SPY": up(), "QQQ": up(), "ETFUP": up(), "ETFDN": down(n=260, a=100, b=80)}.items()}
BOOK0 = {"shares": 0, "short_put_open": False, "naked_short_puts": 0, "cash_available_usd": None, "cash_reserve_usd": 50_000}
KV = {}


def _score(sym, tech, etf_tech, *, book=BOOK0, income_row=None, cc=None, seg="seg", share=None, cap=45.0, want="neutral", intraday=None, events=(), spy=None):
    return TF.score_symbol(sym, tech=tech, etf="ETF", etf_tech=etf_tech, spy_tech=spy or T["SPY"], qqq_tech=T["QQQ"],
                           intraday=intraday, events=list(events), book=book, income_row=income_row, covered_call=cc,
                           segment=seg, segment_share_pct=share, cap_pct=cap, want_flag=want, kv=KV, today=TODAY)


def _setup(out, k):
    return next(r for r in out["setups"] if r["setup"] == k)


def test_short_put_open_blocks_the_short_and_a_downtrend_has_no_long_setup():
    tech = TF.technicals(_bars(downtrend_bounce_into_50d()))
    out = _score("AAA", tech, T["ETFDN"], book=dict(BOOK0, short_put_open=True))
    assert _setup(out, "short")["blocked"] == "a short put is open on the name"
    assert out["best_fit"] not in ("momentum_long", "income_put_spread", "cash_secured_put")
    assert "short: blocked" in out["banner"]


def test_quiet_quality_name_with_an_engine_candidate_reads_income_put_spread():
    row = {"symbol": "QQ", "expiry": "2027-01-15", "short_strike": 90, "long_strike": 85, "credit_mid": 1.1, "iv_hv_ratio": 1.2}
    out = _score("QQ", T["UP"], T["ETFUP"], income_row=row)
    inc = _setup(out, "income_put_spread")
    assert inc["score"] == 100 and out["best_fit"] == "income_put_spread"
    assert out["maths"]["kind"] == "option" and "90/85P" in out["maths"]["ticket"]
    assert out["banner"].startswith("Best fit: income put spread 100/100")


def test_engine_rejection_is_the_condition_not_a_rescore():
    out = _score("QQ", T["UP"], T["ETFUP"], income_row={"symbol": "QQ", "reasons": ["thin_credit: 0.12 < 0.20"]})
    c = [x for x in _setup(out, "income_put_spread")["conditions"] if x["label"].startswith("income engine")][0]
    assert c["ok"] is False and "thin_credit" in c["detail"]


def test_held_name_over_the_cap_blocks_long_side_but_scores_the_covered_call():
    cc = {"symbol": "SEMI", "status": "PROPOSE", "uncovered_shares": 300, "ticket": "SELL 3 × SEMI 2027-01-15 110C @ ~3.40"}
    intraday = {"day_pct": 1.4, "above_vwap": True, "vwap": 99.0}
    out = _score("SEMI", T["UP"], T["ETFUP"], book=dict(BOOK0, shares=500), cc=cc, seg="semis", share=67.0, intraday=intraday)
    for k in ("momentum_long", "income_put_spread", "cash_secured_put"):
        assert "67% of the book's gross long, cap 45%" in _setup(out, k)["blocked"]
    assert _setup(out, "covered_call")["score"] == 100 and out["best_fit"] == "covered_call"
    assert "gate: BLOCKED — semis 67% of book, cap 45%" in out["banner"]
    assert _setup(out, "short")["blocked"] == "shares held"


def test_a_failed_study_cannot_be_the_best_fit_even_at_100():
    tech = TF.technicals(_bars(downtrend_bounce_into_50d()))
    out = _score("BBB", tech, T["ETFDN"])
    sh = _setup(out, "short")
    assert sh["score"] == 100 and sh["can_be_best_fit"] is False
    assert out["best_fit"] != "short" and "short 100 (no tested edge)" in out["banner"]


def test_missing_data_counts_as_not_met_and_says_so():
    out = _score("QQ", T["UP"], T["ETFUP"])           # no income row, no intraday
    inc = [c for c in _setup(out, "income_put_spread")["conditions"] if c["ok"] is None]
    assert inc and inc[0]["detail"].startswith("no data")
    assert _setup(out, "income_put_spread")["score"] == 75


def test_an_unchecked_condition_that_could_decide_it_reads_undecided_not_no_trade():
    # PANW, 29 Nov 2026: trend met, sector gate FAILED, not in the income scan,
    # no earnings → 50; the income row passing would make it 75 ≥ 70.
    out = _score("PANW", T["UP"], T["ETFDN"], spy=T["DOWN"])    # SPY below its 200-day, as on 27 Nov
    inc = _setup(out, "income_put_spread")
    assert inc["score"] == 50 and inc["ceiling"] == 75 and inc["unchecked"] == ["income engine passes the name"]
    assert out["best_fit"] is None
    assert out["undecided"]["setup"] == "income_put_spread" and out["undecided"]["ceiling"] == 75
    assert out["banner"].startswith("Undecided: income put spread 50/100 — 75 if income engine passes the name "
                                    "(not in the latest income scan) checks out")
    assert "No trade" not in out["banner"]


def test_no_trade_only_when_checking_everything_could_not_reach_the_bar():
    row = {"symbol": "PANW", "reasons": ["thin_credit: 0.12 < 0.20"]}
    out = _score("PANW", T["UP"], T["ETFDN"], income_row=row, spy=T["DOWN"])
    assert out["undecided"] is None and out["banner"].startswith("No trade")


def test_earnings_inside_the_horizon_fails_the_event_condition():
    ev = [{"kind": "earnings", "on": (TODAY + timedelta(days=10)).isoformat()}]
    out = _score("QQ", T["UP"], T["ETFUP"], events=ev)
    c = [x for x in _setup(out, "income_put_spread")["conditions"] if x["label"].startswith("no earnings")][0]
    assert c["ok"] is False and "earnings" in c["detail"]


def test_momentum_maths_has_a_closing_stop_size_and_the_minimum_check():
    path = up(260, 50, 100)[:-5] + [97.0, 97.5, 98.0, 98.2, 98.4]   # pullback toward the 20-day
    tech = TF.technicals(_bars(path))
    m = TF.trade_maths("momentum_long", tech, TF.settings({}), income_row=None, covered_call=None)
    assert m["stop_close"] < m["entry"] < m["target"] and m["reward_risk"] > 0
    assert m["shares"] == int(3000 // (m["entry"] - m["stop_close"])) and isinstance(m["clears_min_target"], bool)


def test_thresholds_come_from_settings_kv():
    s = TF.settings({"trade_fit": {"best_fit_min_score": 90, "unknown_key": 1}})
    assert s["best_fit_min_score"] == 90 and "unknown_key" not in s
    e = TF.evidence({"trade_fit": {"evidence": {"short": {"status": "tested", "source": "new study"}}}})
    assert e["short"]["status"] == "tested"


def test_intraday_read_from_5_minute_bars():
    rows, prev = [], None
    for d in pd.bdate_range(end=pd.Timestamp(TODAY), periods=6):
        for i in range(12):
            t = pd.Timestamp(d.date()).tz_localize("America/New_York") + pd.Timedelta(hours=9, minutes=30 + 5 * i)
            px = 100 + (5 if d.date() == TODAY else 0) + i * 0.1
            rows.append((t.tz_convert("UTC"), px, px + 0.2, px - 0.2, px, 2000.0 if d.date() == TODAY else 1000.0))
    df = pd.DataFrame(rows, columns=["t", "open", "high", "low", "close", "volume"]).set_index("t")
    from datetime import datetime, timezone
    live_now = datetime(2026, 11, 27, 15, 0, tzinfo=timezone.utc)          # 10:00 New York
    r = TF.intraday_read("X", load=lambda s, res, lookback_days: df, now=live_now)
    assert r["session"] == str(TODAY) and r["gap_pct"] > 3 and r["rel_volume"] == 2.0 and r["above_vwap"] is True
    assert r["live"] is True
    sat = TF.intraday_read("X", load=lambda s, res, lookback_days: df, now=datetime(2026, 11, 28, 15, 0, tzinfo=timezone.utc))
    assert sat["live"] is False


def test_a_closed_session_is_not_read_as_today():
    """Saturday must not score Friday's gap and VWAP as if they were live."""
    friday = {"session": "2026-11-27", "live": False, "gap_pct": 5.0, "rel_volume": 3.0, "above_vwap": True,
              "vwap": 99.0, "range": 0.1, "minutes_since_open": 200, "day_pct": 2.0}
    out = _score("QQ", T["UP"], T["ETFUP"], book=dict(BOOK0, shares=500), intraday=friday,
                 cc={"status": "PROPOSE", "uncovered_shares": 500})
    gap = _setup(out, "intraday")["conditions"][0]
    assert gap["ok"] is None and "market closed — last session 2026-11-27" in gap["detail"]
    strength = _setup(out, "covered_call")["conditions"][1]
    assert strength["ok"] is None and "market closed" in strength["detail"]


def test_build_scores_held_first_and_skips_over_budget_by_name():
    ticks = iter(range(0, 1000, 100))
    out = TF.build(["ZZZ", "YYY"], kv={"trade_fit": {"budget_seconds": 150}}, held_first=["HELD"],
                   bars_for=lambda s: _bars(up()), intraday_for=lambda s: None, events_for=lambda s: [],
                   etf_for=lambda s: "SPY", book_for=lambda s: BOOK0, income_rows={}, covered_calls={},
                   segment_for=lambda s: "seg", segment_share={}, cap_pct=45.0, want_for=lambda s: "neutral",
                   today=TODAY, clock=lambda: next(ticks))
    assert list(out["symbols"])[0] == "HELD" and out["skipped_over_budget"] and out["placed_orders"] == 0


def test_the_module_cannot_place_orders():
    import inspect
    src = inspect.getsource(TF)
    for word in ("place_order", "submit_order", "/orders", "create_order"):
        assert word not in src


def test_live_risk_pushes_trade_fit_and_mcp_serves_it(monkeypatch):
    import inspect
    from tradepro_strategies.cli import live_risk as L
    from tradepro_strategies.mcp import server as S, tools as Tl
    from tradepro_strategies import trade_fit_run as R
    assert "_trade_fit_for(art, base, token)" in inspect.getsource(L.main)
    assert '@instrumented("trade_fit")' in inspect.getsource(S)
    monkeypatch.setattr(Tl, "_get", lambda path, **k: {"artifact": {"as_of_utc": "x", "symbols": {"AAA": {"best_fit": None}}}})
    assert Tl.trade_fit("aaa")["ok"] is True and Tl.trade_fit("aaa")["placed_orders"] == 0
    # ANY SYMBOL: not in the artifact → scored on demand, and said so
    monkeypatch.setattr(R, "score", lambda live, base, tok, mode, symbols: {
        "as_of_utc": "y", "symbols": {"PANW": {"best_fit": "income_put_spread"}, "NOPE": {"error": "only 0 daily bars held"}}})
    on = Tl.trade_fit("PANW")
    assert on["ok"] and on["_source"].startswith("computed on demand") and on["trade_fit"]["best_fit"] == "income_put_spread"
    off = Tl.trade_fit("NOPE")
    assert off["ok"] is False and "trade_fit_symbol" in off["error"]

def test_a_post_earnings_gap_up_never_suggests_a_short_or_a_call_spread():
    """EARNINGS_POP_FADE_V1 failed (agent feedback 28 Nov, item 11)."""
    tech = TF.technicals(_bars(downtrend_bounce_into_50d()))
    pop = {"date": "2026-11-20", "gap_pct": 9.5, "sessions_since": 4}
    out = TF.score_symbol("POP", tech=tech, etf="ETF", etf_tech=T["ETFDN"], spy_tech=T["SPY"], qqq_tech=T["QQQ"],
                          intraday=None, events=[], book=BOOK0, income_row=None, covered_call=None, segment="seg",
                          segment_share_pct=None, cap_pct=45.0, want_flag="neutral", kv=KV, today=TODAY, last_print=pop)
    for k in ("short", "call_spread_resistance"):
        assert "EARNINGS_POP_FADE_V1" in _setup(out, k)["blocked"]
    old = dict(pop, sessions_since=30)
    out2 = TF.score_symbol("POP", tech=tech, etf="ETF", etf_tech=T["ETFDN"], spy_tech=T["SPY"], qqq_tech=T["QQQ"],
                           intraday=None, events=[], book=BOOK0, income_row=None, covered_call=None, segment="seg",
                           segment_share_pct=None, cap_pct=45.0, want_flag="neutral", kv=KV, today=TODAY, last_print=old)
    assert _setup(out2, "short")["blocked"] is None


def test_last_print_gap_measures_bmo_and_amc():
    path = [100.0] * 20
    df = _bars(path)
    df.iloc[15, df.columns.get_loc("open")] = 110.0          # next session opens +10% (AMC print on day 14)
    d14 = str(df.index[14])[:10]
    g = TF.last_print_gap(d14, df)
    assert g["gap_pct"] == 10.0 and g["sessions_since"] == 5
    assert TF.last_print_gap(None, df) is None


def test_history_depth_is_on_every_scored_symbol():
    tech = TF.technicals(_bars(up(120)))
    out = _score("NEW", tech, T["ETFUP"])
    assert out["history"]["sessions"] == 120 and out["history"]["short"] is True and out["history"]["bars_from"]


def test_the_full_scan_scores_every_harvested_name_and_lists_the_rest(monkeypatch):
    """PANW was harvested but unmapped, so the old hand-built universe never
    scored it (29 Nov). Full mode = the harvest + the owner's extras + held;
    a name outside the harvest is listed, not scored on old bars."""
    from tradepro_strategies import trade_fit_run as R
    import tradepro_strategies.universe as U
    seen = {}
    monkeypatch.setattr(U, "harvest_symbols", lambda: ["SPY", "QQQ", "IWM", "SMH", "IGV", "PANW", "AAPL"])
    monkeypatch.setattr(R, "_kv", lambda base, tok, key: {"extra_symbols": ["ZEXT"]} if key == "trade_fit" else
                        {"want_to_own": {"ASML": "want"}})
    monkeypatch.setattr(R, "_latest", lambda base, tok, u: {})
    monkeypatch.setattr(TF, "build", lambda universe, **k: seen.update(universe=list(universe), held=k["held_first"], etf=k["etf_for"]) or {"counts": {}, "symbols": {}})
    art = {"artifact": {"equity": [{"symbol": "HELDX", "qty": 100}], "positions": [], "exposure": {}}}
    out = R.score(art, "http://x", "t", mode="full")
    assert {"PANW", "AAPL", "ZEXT", "HELDX"} <= set(seen["universe"])
    assert "ASML" in out["not_harvested"] and "ASML" not in seen["universe"]
    assert out["held_not_harvested"] == ["HELDX"] and out["extra_symbols"] == ["ZEXT"]
    held = R.score(art, "http://x", "t", mode="held")
    assert set(seen["universe"]) == {"HELDX", "SPY", "QQQ", "IWM", "SMH", "IGV"} and held["mode"] == "held"


def test_sector_leaders_are_strong_names_in_weak_sectors():
    from tradepro_strategies import trade_fit_run as R
    syms = {
        "PANW": {"tech": {"close": 120, "sma50": 110, "sma200": 100, "rs63_vs_etf_pts": 14.0}, "sector_regime": {"etf": "XLK", "above_50d": False}},
        "WEAK": {"tech": {"close": 90, "sma50": 110, "sma200": 100, "rs63_vs_etf_pts": 3.0}, "sector_regime": {"etf": "XLK", "above_50d": False}},
        "SECTUP": {"tech": {"close": 120, "sma50": 110, "sma200": 100, "rs63_vs_etf_pts": 9.0}, "sector_regime": {"etf": "XLF", "above_50d": True}},
        "LAG": {"tech": {"close": 120, "sma50": 110, "sma200": 100, "rs63_vs_etf_pts": -2.0}, "sector_regime": {"etf": "XLK", "above_50d": False}},
    }
    syms["XLP"] = {"tech": {"close": 120, "sma50": 110, "sma200": 100, "rs63_vs_etf_pts": 13.8}, "sector_regime": {"etf": "SPY", "above_50d": False}}
    syms["XLK"] = {"tech": {"close": 120, "sma50": 110, "sma200": 100, "rs63_vs_etf_pts": 20.0}, "sector_regime": {"etf": "XLK", "above_50d": False}}
    L = R.sector_leaders(syms)
    assert [x["symbol"] for x in L["leaders"]] == ["PANW"] and "no directional edge" in L["evidence"]


def test_merge_keeps_the_full_scan_and_refreshes_held_rows():
    from tradepro_strategies import trade_fit_run as R
    latest = {"symbols": {"AAA": {"as_of": "old"}, "HELD": {"as_of": "old"}}, "skipped_over_budget": []}
    m = R.merge_into_latest({"as_of_utc": "now", "symbols": {"HELD": {"as_of": "new"}}}, latest)
    assert m["symbols"]["AAA"]["as_of"] == "old" and m["symbols"]["HELD"]["as_of"] == "new" and m["held_refreshed_at_utc"] == "now"

def test_a_store_behind_the_market_says_so_instead_of_calling_its_last_day_the_last_session():
    """Agent, 29 Nov: 'it says the last session was 23 November, when it was 27 November'."""
    stale = {"session": "2026-11-23", "live": False, "store_behind": True, "last_market_session": "2026-11-27",
             "gap_pct": 1.0, "day_pct": 1.0, "above_vwap": True}
    out = _score("CRDO", T["UP"], T["ETFUP"], book=dict(BOOK0, shares=500), intraday=stale,
                 cc={"status": "PROPOSE", "uncovered_shares": 500})
    gap = _setup(out, "intraday")["conditions"][0]
    assert "5-minute bars stop at 2026-11-23 — the last session was 2026-11-27" in gap["detail"]
    assert "last session was 2026-11-27" in _setup(out, "covered_call")["conditions"][1]["detail"]


def test_intraday_read_flags_a_store_behind_the_exchange_calendar():
    from datetime import datetime, timezone
    rows = []
    for d in pd.bdate_range(end=pd.Timestamp("2026-11-23"), periods=3):
        for i in range(6):
            t = pd.Timestamp(d.date()).tz_localize("America/New_York") + pd.Timedelta(hours=9, minutes=30 + 5 * i)
            rows.append((t.tz_convert("UTC"), 100.0, 100.2, 99.8, 100.0, 1000.0))
    df = pd.DataFrame(rows, columns=["t", "open", "high", "low", "close", "volume"]).set_index("t")
    r = TF.intraday_read("X", load=lambda s, res, lookback_days: df, now=datetime(2026, 11, 29, 12, tzinfo=timezone.utc))
    assert r["session"] == "2026-11-23" and r["store_behind"] is True and r["last_market_session"] == "2026-11-27"
