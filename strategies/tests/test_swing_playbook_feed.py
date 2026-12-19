"""SWING_PLAYBOOK_V1 §8 on a made-up market: the switches, what is logged,
and that the log is graded by the exits that were tested."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tradepro_strategies import swing_playbook_feed as F
from tradepro_strategies.signals import sector_washout as W
from tradepro_strategies.signals import swing_playbook as PB

N = 330
CAL = pd.bdate_range(end="2027-03-31", periods=N)
MEMBERS = {"LEAD": "Information Technology", "LAG": "Information Technology", "CALM": "Consumer Staples"}


def _ohlc(c, vol=1e8, wiggle=0.004):
    c = np.asarray(c, float)
    return pd.DataFrame({"open": c, "high": c * (1 + wiggle), "low": c * (1 - wiggle), "close": c,
                         "volume": vol, "source": "ibkr_web"}, index=CAL[:len(c)])


def _up(rate=0.002, n=N):
    return 100 * np.cumprod(np.full(n, 1 + rate))


def _world(spy_rate=0.003, pull=True, upto=N):
    spy = _ohlc(_up(spy_rate) * (1 + 0.001 * np.where(np.arange(N) % 2, 1, -1)))   # a little noise, so beta is defined
    funds = {f: _ohlc(_up(0.002)) for f in W.FUNDS}
    lead = _up(0.004)
    if pull:
        lead[upto - 1] = lead[upto - 2] * 0.985          # one lower close after a steady rise, near its 10-day
    lag = _up(0.0005)                                    # rising, but slower than its fund
    calm = _up(0.0006)
    calm[upto - 12:upto] = calm[upto - 13] * np.linspace(0.995, 0.93, 12)   # weak: below its 50-day, RSI low
    frames = {"LEAD": _ohlc(lead, 2e7), "LAG": _ohlc(lag, 2e7), "CALM": _ohlc(calm, 5e7)}
    cut = CAL[upto - 1]
    return (spy[spy.index <= cut], {f: d[d.index <= cut] for f, d in funds.items()},
            {s: d[d.index <= cut] for s, d in frames.items()})


def _run(record=None, earnings=None, **kw):
    spy, funds, frames = _world(**kw)
    art, rows = F.evaluate(spy, funds, frames, dict(MEMBERS), record or {}, earnings)
    return art, rows


def test_a_pullback_in_a_leader_with_both_switches_on_is_logged_with_its_stop_and_targets():
    art, rows = _run()
    assert art["switches"]["market"]["on"] and art["switches"]["sectors"]["XLK"]["on"]
    (c,) = art["fast_lane"]["candidates"]
    assert c["symbol"] == "LEAD" and c["stop_close_at_or_below"] == pytest.approx(c["close"] * 0.975, abs=0.01)
    assert c["sell_half_at"] == pytest.approx(c["close"] * 1.04, abs=0.01)
    fast = [r for r in rows if r["strategy"] == "swing_playbook"]
    d = json.loads(fast[0]["detail"])
    assert fast[0]["symbol"] == "LEAD" and d["switches"]["market_on"] is True and d["switches"]["sector_on"] is True
    assert "not evaluated" in d["switches"]["news"] and art["placed_orders"] == 0
    assert "FAILED" in art["backtest"]


def test_a_name_slower_than_its_sector_fund_is_not_a_leader():
    art, _ = _run()
    assert "LAG" not in [c["symbol"] for c in art["fast_lane"]["candidates"]]


def test_with_the_market_switch_off_nothing_is_logged_for_the_fast_lane():
    art, rows = _run(spy_rate=-0.002)
    assert art["headline"].startswith("playbook OFF") and art["fast_lane"]["candidates"] == []
    assert [r for r in rows if r["strategy"] == "swing_playbook"] == []
    assert art["fast_lane"]["setup_present_but_a_switch_is_off"] == ["LEAD"]


def test_a_report_inside_five_sessions_leaves_the_name_out_and_says_so():
    art, rows = _run(earnings=lambda s: {"on": "2027-04-02", "checked": True, "within_5_sessions": True})
    assert art["fast_lane"]["candidates"] == [] and art["fast_lane"]["left_out_for_earnings"] == ["LEAD"]


def test_a_name_already_open_on_the_log_is_not_logged_again():
    rec = {"swing_playbook": [{"symbol": "LEAD", "signal_date": str(CAL[N - 2])[:10], "detail": json.dumps({"fund": "XLK"})}]}
    art, rows = _run(record=rec)
    assert art["fast_lane"]["candidates"] == [] and art["fast_lane"]["already_open_on_the_log"] == ["LEAD"]
    assert art["fast_lane"]["open"][0]["stop_close_at_or_below"] > 0


def test_a_logged_row_is_closed_by_the_tested_exit_and_no_verdict_is_given_before_twenty():
    day = str(CAL[N - 12])[:10]
    rec = {"swing_playbook": [{"symbol": "LEAD", "signal_date": day, "detail": json.dumps({"fund": "XLK"})}]}
    art, _ = _run(record=rec, pull=False)
    (x,) = art["fast_lane"]["closed"]
    assert x["exit_reason"] in ("day_5", "target_6", "trail_10d") and x["sessions_held"] <= PB.DAYS and x["ret_pct"] > 0
    r = art["fast_lane"]["record"]
    assert r["closed"] == 1 and r["judged"] is False and r["playbook_bars"]["none_held_past_5"] is True


def test_the_trend_lane_logs_a_steady_large_cap_on_weakness_separately():
    art, rows = _run()
    assert [c["symbol"] for c in art["trend_lane"]["candidates"]] == ["CALM"]
    t = [r for r in rows if r["strategy"] == "swing_playbook_trend"]
    assert t[0]["symbol"] == "CALM" and t[0]["stopPrice"] is None


def test_nothing_is_logged_before_the_forward_start(monkeypatch):
    monkeypatch.setattr(F, "FORWARD_START", "2027-06-01")
    art, rows = _run()
    assert rows == [] and art["fast_lane"]["candidates"] == [] and "starts on the session of" in art["headline"]


def test_the_trend_label_is_the_studys_label():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import backtests.studies.regime_conditioning_v1 as rc
    rng = np.random.default_rng(3)
    c = (100 * np.exp(np.cumsum(rng.normal(0.0003, 0.012, 400)))).tolist()
    h = [x * 1.006 for x in c]
    lo = [x * 0.994 for x in c]
    for i in range(30, 400, 7):
        a = rc.adx(h, lo, c, i)
        want = None if a is None else ("range" if a < 20 else ("trend" if a >= 25 else "neutral"))
        assert PB.trend_label(h, lo, c, i) == want
