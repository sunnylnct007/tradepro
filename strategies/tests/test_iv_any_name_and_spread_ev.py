"""Implied vol for any name in trade fit, and a put spread valued at its own
capped payoff on the options board (29 Nov 2026; agent item 15)."""
from datetime import date

import pytest

from tradepro_strategies import trade_fit as TF
from tradepro_strategies.cli.options_screen import SPREAD_FRAC, empirical_spread_ev

TODAY = date(2026, 11, 29)


# ── implied vs realised ───────────────────────────────────────────────────

def test_panw_27_nov_reads_implied_below_realised():
    v = TF.vol_read({"trade_date": "2026-11-27T00:00:00", "iv": 0.59562, "source": "ibkr_web_7283"}, 0.6608, TODAY, 5)
    assert v["current"] and v["iv_hv"] == 0.9
    assert v["detail"].startswith("IV 59.6% vs HV30 66.1% = 0.9× (2026-11-27, ibkr_web_7283)")


def test_a_stale_reading_is_dated_and_never_current():
    v = TF.vol_read({"trade_date": "2026-11-10", "iv": 0.4}, 0.3, TODAY, 5)
    assert v["current"] is False and "STALE, 19 days old" in v["detail"]


def test_no_reading_says_so():
    v = TF.vol_read(None, 0.3, TODAY, 5)
    assert v["iv"] is None and v["current"] is False and "no implied-vol reading" in v["detail"]


def test_trade_fit_reads_the_store_when_the_income_scan_has_no_row():
    from test_trade_fit import BOOK0, KV, T
    kw = dict(etf="ETF", etf_tech=T["ETFUP"], spy_tech=T["SPY"], qqq_tech=T["QQQ"], intraday=None, events=[],
              book=BOOK0, income_row=None, covered_call=None, segment="seg", segment_share_pct=None, cap_pct=45.0,
              want_flag="neutral", kv=KV, today=date(2026, 11, 27))
    hv = T["UP"]["hv30"]
    rich = TF.score_symbol("X", tech=T["UP"], iv_row={"trade_date": "2026-11-27", "iv": hv * 1.5, "source": "s"}, **kw)
    c = next(c for c in next(r for r in rich["setups"] if r["setup"] == "call_spread_resistance")["conditions"]
             if c["label"] == "implied vol above realised")
    assert c["ok"] is True and c["detail"].startswith("IV ")
    assert rich["vol"]["iv_hv"] == 1.5
    none = TF.score_symbol("X", tech=T["UP"], **kw)
    c = next(c for c in next(r for r in none["setups"] if r["setup"] == "call_spread_resistance")["conditions"]
             if c["label"] == "implied vol above realised")
    assert c["ok"] is None


def test_implied_move_travels_beside_the_realised_one():
    tech = {"close": 100.0, "hv30": 0.30}
    m = TF.trade_maths("covered_call", tech, TF.settings({}), income_row=None, covered_call={"ticket": "t"},
                       vol={"current": True, "iv": 0.60, "as_of": "2026-11-27"})
    assert m["expected_move_1m_implied"] == pytest.approx(2 * m["expected_move_1m"], rel=1e-3)


# ── the spread's own expectancy ───────────────────────────────────────────

def _flat(n=400, px=100.0):
    return [px] * n


def test_dia_shape_needs_88_pct_and_the_number_is_printed():
    # DIA 490/462 for $348: width 28, credit 3.48 → needs (28 − 3.48)/28 = 87.6%
    ev = empirical_spread_ev(_flat(400, 500.0), spot=500.0, short_strike=490, long_strike=462,
                             credit_per_share=3.48, dte=30)
    assert ev["breakeven_win_pct"] == 87.6
    # flat history: never breached → keeps the credit less the round-trip cost
    assert ev["p_worthless_hist_pct"] == 100.0
    assert ev["ev_usd"] == pytest.approx((3.48 - 3.48 * SPREAD_FRAC) * 100, abs=0.01)


def test_a_crash_history_is_capped_at_the_max_loss():
    closes = []
    for _ in range(40):                                   # repeated 30% drops
        closes += [100.0] * 15 + [70.0] * 15
    ev = empirical_spread_ev(closes, spot=100.0, short_strike=95, long_strike=90,
                             credit_per_share=1.0, dte=21)
    worst_per_contract = -(5 - 1.0 + 1.0 * SPREAD_FRAC) * 100
    assert ev["ev_usd"] >= worst_per_contract - 0.01      # never below the capped loss
    assert ev["p_max_loss_hist_pct"] > 0 and ev["ev_usd"] < 0
    assert ev["edge_vs_worst_case_pts"] < 0


def test_missing_leg_or_thin_history_publishes_nothing():
    assert empirical_spread_ev(_flat(), spot=100, short_strike=95, long_strike=None, credit_per_share=1, dte=30) is None
    assert empirical_spread_ev(_flat(50), spot=100, short_strike=95, long_strike=90, credit_per_share=1, dte=30) is None
    assert empirical_spread_ev(_flat(), spot=100, short_strike=95, long_strike=96, credit_per_share=1, dte=30) is None
