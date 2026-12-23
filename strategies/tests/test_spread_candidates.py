"""Spread candidates — the owner's price rule over a captured chain (no network)."""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from tradepro_strategies import spread_candidates as C
from tradepro_strategies import spread_check as SC

CAP = "2026-12-04"
EXP = "2027-01-08"


def _bars(n=1500, spot=100.0):
    # a calm, steadily rising stock: ends above its 50- and 200-day averages
    c = spot * np.exp(0.0004 * (np.arange(n) - (n - 1))) * (1 + 0.004 * np.sin(np.arange(n) / 3.0))
    c[-1] = spot
    idx = pd.bdate_range(end=CAP, periods=n)
    return pd.DataFrame({"close": c, "high": c * 1.005, "low": c * 0.995}, index=idx)


def _q(strike, bid, ask, source="g3_chain", expiry=EXP, cap=CAP, right="P", oi=500):
    return {"expiry": expiry, "strike": strike, "right": right, "capture_date": cap, "bid": bid, "ask": ask,
            "delta": -0.2, "open_interest": oi, "source": source, "spot": 100.0}


CHAIN = [_q(92, 1.50, 1.60), _q(90, 0.40, 0.50), _q(88, 0.20, 0.25)]


def _judge(quotes=CHAIN, bars=None, **kw):
    kw.setdefault("settled", date(2026, 12, 4))
    return C.judge_symbol("AAA", quotes, _bars() if bars is None else bars, rule=dict(SC.RULE_DEFAULTS), fx=0.75, **kw)


def test_a_rich_credit_far_from_a_calm_stock_is_a_candidate():
    c = _judge()["candidate"]
    assert (c["short_strike"], c["long_strike"]) == (92, 90)
    assert c["credit_mid"] == 1.1 and c["credit_natural"] == 1.0
    assert c["margin_over_breakeven"] >= 1.5 and c["max_loss_gbp"] <= 3000
    assert c["quote_source"] == "IBKR" and c["warnings"] == []


def test_a_pair_that_pays_nothing_at_the_bid_ask_is_not_a_credit():
    wide = [_q(92, 0.10, 3.00), _q(90, 0.05, 0.60)]       # mid 1.225, natural −0.50
    out = _judge(wide)
    assert "candidate" not in out and out["kind"] == "quotes_too_wide"


def test_a_thin_credit_is_not_shown_and_names_the_nearest_miss():
    out = _judge([_q(97, 0.30, 0.34), _q(95, 0.20, 0.22)])
    assert out["kind"] == "none_pass" and "nearest" in out["not_shown"]


def test_a_chain_from_before_the_last_session_is_not_used():
    out = _judge([_q(92, 1.5, 1.6, cap="2026-12-03"), _q(90, 0.4, 0.5, cap="2026-12-03")])
    assert out["kind"] == "stale_chain"


def test_no_chain_and_no_two_sided_puts_are_named():
    assert _judge([])["kind"] == "no_chain"
    assert _judge([_q(92, None, 1.6), _q(90, 0.0, 0.5)])["kind"] == "no_quotes"


def test_warnings_do_not_block():
    yahoo = [_q(92, 1.50, 1.60, source="yfinance_chain", oi=None), _q(90, 0.40, 0.50, source="yfinance_chain")]
    c = _judge(yahoo, held=True, earnings=("2026-12-20", "scheduled (earnings store)"))["candidate"]
    text = " | ".join(c["warnings"])
    for needle in ("already held", "Yahoo end-of-day", "earnings inside the life", "open interest not served"):
        assert needle in text


def test_a_close_below_its_averages_is_one_trend_warning():
    c = np.r_[np.full(300, 110.0), np.full(20, 100.0)]
    row = {"expiry": EXP, "quote_source": "IBKR", "credit_natural": 1.0, "credit_mid": 1.1,
           "credit_share_of_width": 0.5, "short_open_interest": 500}
    w = C.warnings_for(row, c=c, similar={}, multiple=1.5, held=False, next_earnings=None, earnings_basis=None,
                       bars_as_of=CAP, capture_date=CAP)
    assert len(w) == 1 and "200-day" in w[0] and "50-day" in w[0]


def test_an_ibkr_row_replaces_a_yahoo_row_for_the_same_strike():
    cap, chains = C.latest_put_chains([_q(92, 1.0, 1.2, source="yfinance_chain"), _q(92, 1.5, 1.6)])
    assert cap == CAP and chains[EXP][92.0]["source"] == "g3_chain"


def test_trend_of_names_five_states_and_gives_the_reason():
    up = C.trend_of(np.linspace(50, 100, 260))
    assert up["label"] == "up" and up["slope_50d_pct"] > 0 and up["reason"].startswith("Up:")
    down = C.trend_of(np.linspace(100, 50, 260))
    assert down["label"] == "down" and down["slope_50d_pct"] < 0 and down["ret_20d_pct"] < 0
    # a long fall, then a rally that clears the 20-day but not the 50- or 200-day
    bounce = C.trend_of(np.concatenate([np.linspace(150, 50, 250), np.linspace(51, 55, 12)]))
    assert bounce["label"] == "bounce" and bounce["name"] == "Bounce in downtrend" and bounce["vs_20d_pct"] > 0
    # a long rise, then a dip under the 20-day that is still well over a rising 200-day
    pull = C.trend_of(np.concatenate([np.linspace(50, 100, 250), np.linspace(99, 92, 8)]))
    assert pull["label"] == "pullback" and pull["slope_200d_pct"] > 0
    # flat, then 1% under the 200-day: noise, not a downtrend
    flat = np.full(260, 100.0); flat[-1] = 99.0
    assert C.trend_of(flat)["label"] == "neutral"
    assert C.trend_of(np.ones(210)) is None    # under 220 bars: no trend claimed


def test_swings_compare_the_last_two_highs_and_lows():
    x = np.arange(130)
    falling = 100 - 0.2 * x + 5 * np.sin(x / 6.0)
    assert C._swings(falling) == ("lower", "lower")
    assert C._swings(falling[::-1].copy()) == ("higher", "higher")
    assert C._swings(np.linspace(1, 2, 130)) == (None, None)


def _row(margin, loss):
    return {"margin_over_breakeven": margin, "max_loss_gbp": loss}


def test_smaller_risk_choices_keep_only_pairs_that_risk_less_than_every_better_ranked_one():
    ranked = [_row(4.0, 2000), _row(3.5, 2500), _row(3.0, 1200), _row(2.8, 1500), _row(2.0, 600)]
    assert C.smaller_risk_choices(ranked) == [_row(3.0, 1200), _row(2.0, 600)]
    assert C.smaller_risk_choices(ranked[:1]) == [] and C.smaller_risk_choices([]) == []


def test_a_loss_budget_picks_the_best_ranked_pair_that_fits_it_and_says_why():
    cand = {"symbol": "AAA", "spot": 100.0, **_row(4.0, 2000), "why_this_pair": "top",
            "choices": [_row(3.0, 1200), _row(2.0, 600)]}
    assert C.pick_within(cand, None) is cand and C.pick_within(cand, 2500) is cand
    p = C.pick_within(cand, 1500)
    assert (p["margin_over_breakeven"], p["max_loss_gbp"], p["symbol"]) == (3.0, 1200, "AAA")
    assert "£1,500" in p["why_this_pair"] and "£2,000" in p["why_this_pair"] and "choices" not in p
    assert C.pick_within(cand, 500) is None


def test_the_row_states_how_it_was_ranked_and_carries_its_own_warnings_per_choice():
    wide = [_q(92, 1.50, 1.60), _q(90, 0.40, 0.50), _q(88, 0.20, 0.25), _q(86, 0.10, 0.14)]
    c = _judge(wide)["candidate"]
    assert "highest credit ÷ break-even" in c["why_this_pair"] and c["expiries_searched"] == [EXP]
    for ch in c["choices"]:
        assert ch["max_loss_gbp"] < c["max_loss_gbp"] and ch["margin_over_breakeven"] <= c["margin_over_breakeven"]
        assert isinstance(ch["warnings"], list) and "similar_vol" in ch and "_loss" not in ch
    assert "_loss" not in c


def test_a_bid_ask_credit_under_half_the_mid_blocks_the_pair():
    # mid 1.10, bid/ask credit 0.40: positive, but under half the mid
    out = _judge([_q(92, 1.20, 1.90), _q(90, 0.40, 0.80)])
    assert "candidate" not in out and out["kind"] == "quotes_too_wide" and "under half the mid" in out["not_shown"]


def test_served_open_interest_under_the_minimum_blocks_and_unserved_only_warns():
    low = _judge([_q(92, 1.50, 1.60, oi=99), _q(90, 0.40, 0.50)])
    assert "candidate" not in low and low["kind"] == "open_interest_too_low" and "under 100" in low["not_shown"]
    assert "candidate" in _judge([_q(92, 1.50, 1.60, oi=100), _q(90, 0.40, 0.50)])
    unknown = _judge([_q(92, 1.50, 1.60, oi=None), _q(90, 0.40, 0.50)])["candidate"]
    assert any("open interest not served" in w for w in unknown["warnings"])


CALLS = [_q(108, 1.50, 1.60, right="C"), _q(110, 0.40, 0.50, right="C"), _q(112, 0.20, 0.25, right="C")]


def _rally_bars():
    # a fall, then a rally that ends just under the 20-day average on an up day
    b = _bars()
    c = b["close"].to_numpy().copy()
    c[-40:] = np.r_[np.linspace(c[-41], 112, 20), np.linspace(111, 96, 14), np.linspace(97, 100, 6)]
    return pd.DataFrame({"close": c, "high": c * 1.005, "low": c * 0.995}, index=b.index)


def test_call_timing_needs_a_rally_into_an_average_from_below():
    ok, why = C.call_timing(_rally_bars()["close"].to_numpy())
    assert ok and "under its" in why
    assert C.call_timing(_bars()["close"].to_numpy())[0] is False        # above its averages: not at resistance
    falling = np.linspace(120, 100, 300)
    assert C.call_timing(falling)[0] is False                             # at the lows, no bounce


def test_a_call_spread_is_listed_only_when_the_timing_holds():
    out = _judge(CALLS, right="C")
    assert "candidate" not in out and out["kind"] == "call_timing"
    c = _judge(CALLS, bars=_rally_bars(), right="C")["candidate"]
    assert (c["side"], c["short_strike"], c["long_strike"]) == ("C", 108, 110) and "20-day" in c["timing"]
    assert c["short_distance_pct"] == 8.0 and c["max_loss_gbp"] <= 3000
    assert any("selling calls against the trend" in w for w in c["warnings"])


def test_call_warnings_name_the_trend_and_existing_short_calls():
    up = np.linspace(50, 100, 300)
    row = {"side": "C", "expiry": EXP, "quote_source": "IBKR", "credit_share_of_width": 0.5, "short_open_interest": 500}
    w = C.warnings_for(row, c=up, similar={}, multiple=1.5, held=False, next_earnings=None, earnings_basis=None,
                       bars_as_of=CAP, capture_date=CAP, short_calls=True)
    text = " | ".join(w)
    assert "selling calls against the trend" in text and "short calls already in the live book" in text
    put = C.warnings_for({**row, "side": "P"}, c=up, similar={}, multiple=1.5, held=False, next_earnings=None,
                         earnings_basis=None, bars_as_of=CAP, capture_date=CAP, short_calls=True)
    assert put == []


def test_the_put_side_is_unchanged_and_carries_its_side():
    assert _judge()["candidate"]["side"] == "P"


def test_bars_that_stop_before_the_last_session_block_the_name_on_both_sides():
    old = _bars().iloc[:-20]
    for right, chain in (("P", CHAIN), ("C", CALLS)):
        out = _judge(chain, bars=old, right=right)
        assert "candidate" not in out and out["kind"] == "stale_bars" and "before the last session" in out["not_shown"]


def test_implied_chance_of_profit_is_the_lognormal_chance_past_the_break_even():
    # break-even at the money, tiny vol-time: about a coin flip, slightly under for a put spread
    p = C.implied_chance_of_profit(100, 100, 30, 0.20, "P")
    assert 0.47 < p < 0.50 and abs(p + C.implied_chance_of_profit(100, 100, 30, 0.20, "C") - 1) < 1e-3
    far = C.implied_chance_of_profit(100, 85, 30, 0.20, "P")
    assert far > 0.99 and C.implied_chance_of_profit(100, 85, 30, 0.80, "P") < far      # more vol, less sure
    assert C.implied_chance_of_profit(100, 115, 30, 0.20, "C") > 0.98
    for bad in (None, 0.0, 9.0):
        assert C.implied_chance_of_profit(100, 90, 30, bad, "P") is None


def test_a_row_carries_both_chances_of_profit_and_the_gap():
    quotes = [dict(_q(92, 1.50, 1.60), iv=0.30), dict(_q(90, 0.40, 0.50), iv=0.32), _q(88, 0.20, 0.25)]
    c = _judge(quotes)["candidate"]
    assert c["breakeven_price"] == 90.9 and 0 < c["pop_implied"] < 1 and 0 < c["pop_historical"] <= 1
    assert c["pop_gap_pts"] == round((c["pop_historical"] - c["pop_implied"]) * 100, 1)
    no_iv = _judge()["candidate"]
    assert no_iv["pop_implied"] is None and no_iv["pop_gap_pts"] is None and no_iv["pop_historical"] > 0


def test_a_chain_read_on_a_weekend_belongs_to_fridays_session_and_raises_no_date_warning():
    # CAP is a Friday. The same chain read again on the Sunday holds Friday's closing quotes.
    sunday = [{**q, "capture_date": "2026-12-06"} for q in CHAIN]
    c = _judge(sunday)["candidate"]
    assert c["capture_date"] == "2026-12-06" and c["quote_session"] == CAP
    assert not any("bars end" in w for w in c["warnings"])
    assert C.quote_session("2026-12-07", date(2026, 12, 7)) == "2026-12-07"
    assert C.quote_session("2026-12-06", None) == "2026-12-06"


# ── re-check one pair at live prices ─────────────────────────────────────

def _live(spot=100.0, short=(1.50, 1.60), long=(0.40, 0.50)):
    return [{**_q(92, *short), "spot": spot}, {**_q(90, *long), "spot": spot}]


def _recheck(rows, **kw):
    args = dict(side="P", expiry=EXP, short_strike=92, long_strike=90, rule=dict(SC.RULE_DEFAULTS), fx=0.75,
                today=date(2026, 12, 7))
    args.update(kw)
    return C.recheck_pair(rows, _bars(), **args)


def test_a_recheck_at_the_same_prices_passes_with_the_lists_own_numbers():
    out = _recheck(_live())
    assert out["verdict"] == "PASSES" and out["why"] == [] and out["spot"] == 100.0
    assert out["live"]["credit_mid"] == 1.1 and out["live"]["credit_natural"] == 1.0
    assert out["live"]["margin_over_breakeven"] >= 1.5


def test_a_recheck_measures_the_distance_from_the_live_price_not_the_last_close():
    out = _recheck(_live(spot=93.0))                        # the stock fell: the 92 strike is now 1.1% away
    assert out["verdict"] == "DOES NOT PASS" and out["live"]["short_distance_pct"] == 1.1
    assert any("1.1% from the price 93.00" in w for w in out["why"])


def test_a_recheck_fails_when_the_live_credit_has_gone():
    out = _recheck(_live(short=(0.30, 0.40), long=(0.25, 0.35)))     # mid 0.05, bid/ask −0.05
    assert out["verdict"] == "DOES NOT PASS" and any("no credit at the bid/ask" in w for w in out["why"])


def test_a_recheck_without_a_live_quote_is_not_checked_and_never_a_pass():
    one_sided = _recheck([{**_q(92, 1.5, 1.6), "spot": 100.0}, {**_q(90, None, 0.5), "spot": 100.0}])
    assert one_sided["verdict"] == "NOT CHECKED" and "no two-sided live quote on the 90 long strike" in one_sided["why"][0]
    missing = _recheck([{**_q(92, 1.5, 1.6), "spot": 100.0}])
    assert missing["verdict"] == "NOT CHECKED" and "not in IBKR's live chain" in missing["why"][0]
    assert _recheck([])["verdict"] == "NOT CHECKED"


def test_the_session_clock_knows_the_regular_us_hours():
    from datetime import datetime, timezone
    assert C.us_session_open(datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)) is True       # Monday 10:00 New York
    assert C.us_session_open(datetime(2026, 12, 7, 13, 0, tzinfo=timezone.utc)) is False      # before the open
    assert C.us_session_open(datetime(2026, 12, 6, 15, 0, tzinfo=timezone.utc)) is False      # Sunday


# ── the re-check's own read: a narrow window, and one more try when prices are dark ──

def test_the_recheck_window_covers_the_pair_and_a_margin_either_side():
    w = C.recheck_window(100.0, 92.0, 90.0)
    assert w["P"] == (-0.15, -0.03) and w["C"] == w["P"]
    assert C.recheck_window(None, 92.0, 90.0) is None and C.recheck_window(0.0, 92.0, 90.0) is None


def _recheck_with(monkeypatch, answer):
    import pandas as pd
    from tradepro_strategies import daily_bars
    from tradepro_strategies.cli import option_chain_capture as OC
    calls = []
    bars = pd.DataFrame({"close": [100.0] * 10, "high": [101.0] * 10, "low": [99.0] * 10},
                        index=[f"2026-11-{d:02d}" for d in range(2, 12)])
    monkeypatch.setattr(daily_bars, "load_bars", lambda *a, **k: bars)

    def fake(symbol, **kw):
        calls.append(kw)
        return answer
    monkeypatch.setattr(OC, "capture_symbol_ibkr", fake)
    out = C.recheck("http://x", "t", symbol="AAA", side="P", expiry="2027-01-15", short_strike=92.0, long_strike=90.0)
    return out, calls


def test_dark_prices_answer_at_once_say_what_to_do_and_ask_the_caller_to_try_again(monkeypatch):
    """One read only: a dark read takes 25-45 s and the request limit is 60."""
    dark = ([], {"P": "IBKR SESSION DOWN: chain error: could not read AAA spot — the stream never warmed"})
    out, calls = _recheck_with(monkeypatch, dark)
    assert len(calls) == 1 and out["verdict"] == "NOT CHECKED"
    assert out["why"][1] == C.RECHECK_DARK_HINT and out["retry_after_s"] == C.RECHECK_RETRY_WAIT_S
    assert calls[0]["window"]["P"] == (-0.15, -0.03) and calls[0]["min_two_sided"] == 2


def test_a_failure_that_is_not_the_session_asks_for_no_retry(monkeypatch):
    gone = ([], {"P": "IBKR returned no chain: no strikes for AAA JAN27"})
    out, calls = _recheck_with(monkeypatch, gone)
    assert len(calls) == 1 and out["verdict"] == "NOT CHECKED" and len(out["why"]) == 1 and "retry_after_s" not in out


# ── SPREAD_CANDIDATES_COVERAGE_AND_LIVE_RUN, Fix A (22 Dec 2026) ───────────


def test_every_owner_name_is_priced_or_listed_with_its_reason():
    from tradepro_strategies import spread_candidates as C
    results = [{"symbol": "AAA", "side": "P", "candidate": {"x": 1}},
               {"symbol": "BBB", "side": "P", "kind": "none_pass", "not_shown": "no spread passes the price rule"},
               {"symbol": "CCC", "side": "P", "kind": "no_expiry", "not_shown": "no captured expiry 14–60 days out"},
               {"symbol": "DDD", "side": "P", "kind": "quotes_too_wide", "not_shown": "every strike pair was set aside"},
               {"symbol": "CCC", "side": "C", "candidate": {"x": 1}}]
    cov = C.owner_coverage(["AAA", "BBB", "CCC", "DDD", "EEE"], ["AAA", "BBB", "CCC", "DDD"], results)
    assert (cov["names"], cov["priced"]) == (5, 2)
    assert [(r["symbol"], r["kind"]) for r in cov["not_priced"]] == [("CCC", "no_expiry"), ("DDD", "quotes_too_wide"), ("EEE", "not_scanned")]
    assert cov["not_priced_by_reason"] == {"no_expiry": 1, "quotes_too_wide": 1, "not_scanned": 1}
    assert all(r["reason"] for r in cov["not_priced"])


def test_the_owner_list_is_read_from_a_list_a_dict_or_text():
    from tradepro_strategies import spread_candidates as C
    assert C.parse_owner_names(["aaa", " BBB ", "AAA"]) == ["AAA", "BBB"]
    assert C.parse_owner_names({"symbols": ["x"]}) == ["X"] and C.parse_owner_names("a, b c") == ["A", "B", "C"]
    assert C.parse_owner_names('["q","r"]') == ["Q", "R"] and C.parse_owner_names(None) == []


def test_a_row_from_a_short_record_says_so_as_a_warning():
    from tradepro_strategies import spread_candidates as C
    import numpy as np
    row = {"side": "P", "expiry": "2027-01-15", "quote_source": "IBKR", "credit_share_of_width": 0.3,
           "short_open_interest": 500, "short_history": "short history: daily bars start 2025-06-02 (393 sessions, under 3 years), so the historical loss comes from a short record"}
    kw = dict(c=np.linspace(90, 100, 260), similar={}, multiple=1.5, held=False, next_earnings=None,
              earnings_basis=None, bars_as_of="2026-12-22", capture_date="2026-12-22")
    assert any(w.startswith("short history") for w in C.warnings_for(row, **kw))
    assert not any(w.startswith("short history") for w in C.warnings_for({k: v for k, v in row.items() if k != "short_history"}, **kw))


# ── the usable ones first (Fix D) ─────────────────────────────────────────

def _facts(**kw):
    return {"high_52w": 120.0, "below_52w_high_pct": 16.7, "swing_low": 93.0, "swing_high": 108.0, "daily_downtrend": False, **kw}


def _top_row(**kw):
    return {"symbol": "AAA", "side": "P", "expiry": "2027-01-08", "short_strike": 92.0, "long_strike": 90.0,
            "next_earnings": None, "credit_mid": 1.1, "margin_over_breakeven": 2.0, **kw}


def test_a_put_far_from_its_high_below_its_swing_low_with_no_earnings_is_not_left_out():
    row = _top_row()
    C.top_labels(row, _facts(), None)
    assert row["left_out_of_top"] == [] and row["swing"] == {"kind": "nearest 3-month swing low at or below the price",
                                                             "price": 93.0, "short_strike_beyond": True}
    assert row["below_52w_high_pct"] == 16.7 and row["desk_verdict"]["reason"] == "not on the desk verdict list"


def test_each_of_the_four_put_reasons_leaves_the_row_out_and_says_why():
    near = _top_row(); C.top_labels(near, _facts(below_52w_high_pct=4.9), None)
    assert "within 5%" in near["left_out_of_top"][0]
    at = _top_row(); C.top_labels(at, _facts(below_52w_high_pct=5.0), None)
    assert at["left_out_of_top"] == []
    down = _top_row(); C.top_labels(down, _facts(), {"verdict": "NO", "step": "1 daily downtrend", "reason": "daily downtrend: highs 110 → 105"})
    assert down["left_out_of_top"] == ["daily downtrend: daily downtrend: highs 110 → 105"] and down["desk_verdict"]["verdict"] == "NO"
    off_list = _top_row(); C.top_labels(off_list, _facts(daily_downtrend=True), None)
    assert off_list["left_out_of_top"][0].startswith("daily downtrend")
    earn = _top_row(next_earnings="2027-01-05"); C.top_labels(earn, _facts(), None)
    assert earn["left_out_of_top"] == ["earnings 2027-01-05 fall before the 2027-01-08 expiry"]
    above = _top_row(short_strike=95.0); C.top_labels(above, _facts(), None)
    assert above["left_out_of_top"] == ["short strike 95 is above the nearest swing low 93"]
    none = _top_row(); C.top_labels(none, _facts(swing_low=None), None)
    assert "no swing low below the price" in none["left_out_of_top"][0]


def test_a_call_is_left_out_for_earnings_or_a_strike_below_the_swing_high_only():
    ok = _top_row(side="C", short_strike=110.0, long_strike=112.0)
    C.top_labels(ok, _facts(below_52w_high_pct=1.0, daily_downtrend=True), None)        # put-only reasons do not apply
    assert ok["left_out_of_top"] == []
    low = _top_row(side="C", short_strike=106.0, long_strike=108.0); C.top_labels(low, _facts(), None)
    assert low["left_out_of_top"] == ["short strike 106 is below the nearest swing high 108"]


def test_top_keeps_five_in_the_lists_order_and_an_empty_top_names_the_nearest_misses():
    rows = [{**_top_row(symbol=f"S{i}"), "left_out_of_top": [] if i % 2 == 0 else ["x"]} for i in range(14)]
    out = C.build_top(rows)
    assert [r["symbol"] for r in out["top"]] == ["S0", "S2", "S4", "S6", "S8"] and "top_note" not in out
    misses = [{"symbol": s, "nearest": {"expiry": "2027-01-08", "short_strike": 90.0, "long_strike": 85.0,
                                        "credit_share_of_width": 0.1, "required_share_of_width": 0.2, "margin_over_breakeven": m}}
              for s, m in (("A", 0.5), ("B", 1.4), ("C", 1.1), ("D", 0.9))] + [{"symbol": "E"}]
    out = C.build_top([rows[1]], misses)
    assert out["top"] == [] and out["top_note"].startswith("nothing passes today: 1 spread passes the price rule")
    assert [m["symbol"] for m in out["nearest_misses"]] == ["B", "C", "D"] and out["nearest_misses"][0]["credit_needed"] == 1.0
    assert C.build_top([], [])["top_note"] == "nothing passes today"


def test_chart_facts_use_the_desk_verdicts_swing_rule():
    b = _bars()
    f = C.chart_facts(b["high"].to_numpy(float), b["low"].to_numpy(float), b["close"].to_numpy(float))
    assert f["high_52w"] >= 100.0 and 0 <= f["below_52w_high_pct"] < 5 and f["daily_downtrend"] is False
    assert f["swing_low"] is None or f["swing_low"] <= 100.0
