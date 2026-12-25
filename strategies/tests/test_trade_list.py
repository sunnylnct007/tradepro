"""The one trade list, version 2: four ordered checks, one result, one reason. No network."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

from tradepro_strategies import spread_candidates as C
from tradepro_strategies import spread_check as SC
from tradepro_strategies import trade_list as T

SETTLED = date(2026, 12, 4)
RULE = dict(SC.RULE_DEFAULTS)


def _closes(n=320, seed=1, vol=0.01):
    rng = np.random.default_rng(seed)
    return list(100 * np.exp(np.cumsum(rng.normal(0, vol, n))))


def _bars(closes=None):
    c = np.array(closes or _closes(), float)
    return pd.DataFrame({"close": c, "high": c * 1.005, "low": c * 0.995}, index=pd.bdate_range(end="2026-12-04", periods=len(c)))


def _q(strike, bid=1.0, ask=1.1, right="P", expiry="2027-01-08", source="g3_chain"):
    return {"expiry": expiry, "strike": strike, "right": right, "capture_date": "2026-12-04", "bid": bid, "ask": ask,
            "open_interest": 500, "source": source, "spot": 100.0}


CHAIN = [_q(k) for k in (95, 90, 85)]


def _pair(**kw):
    return {"short_strike": 90.0, "long_strike": 85.0, "width": 5.0, "expiry": "2027-01-08", "credit_mid": 1.2, "credit_natural": 1.0,
            "required_share_of_width": 0.2, "credit_share_of_width": 0.24, "max_loss_gbp": 285.0, "quote_source": "IBKR",
            "margin_over_breakeven": 1.8, "sessions_to_expiry": 24, **kw}


class FakeMovers:
    names = 100

    def __init__(self, avg_loss=0.10, rows=5000, months=60):
        self.avg, self.rows, self.months, self.asked = avg_loss, rows, months, []

    def loss(self, side, **kw):
        self.asked.append((side, kw))
        return {"avg_loss": self.avg, "rows": self.rows, "months": self.months, "sessions": kw["sessions"],
                "enough": self.rows >= T.MOVERS_MIN_ROWS and self.months >= T.MOVERS_MIN_MONTHS}


def _judge(monkeypatch, *, passing=None, near=None, seen=None, movers=None, **kw):
    def fake(c, h, l, index, chains, as_of, rule, fx, right):
        if seen is not None:
            seen.append(chains)
        return ([dict(p) for p in passing or []], near, {})
    monkeypatch.setattr(C, "best_spreads", fake)
    args = dict(bars=_bars(), settled=SETTLED, quotes=CHAIN, quote_error=None, earnings=("2027-02-10", "scheduled (earnings store)"),
                rule=RULE, fx=0.75, live=False, movers=movers or FakeMovers())
    return T.judge("AAA", kw.pop("side", "P"), **{**args, **kw})


# ── check 4: similar movers ───────────────────────────────────────────────

def test_volatility_uses_only_closes_up_to_the_day():
    c = _closes(200)
    full = T.hv_series(c)
    assert np.isnan(full[:30]).all() and np.isfinite(full[30:]).all()
    assert T.hv_series(c[:120])[-1] == full[119]                      # later closes change nothing earlier
    r = np.diff(np.log(c[89:120]))
    assert abs(full[119] - r.std(ddof=1) * np.sqrt(252)) < 1e-9


def test_similar_movers_average_the_same_spread_over_dates_with_similar_volatility():
    dates = [d.date().isoformat() for d in pd.bdate_range(end="2026-12-04", periods=1500)]
    calm, wild = _closes(1500, seed=2, vol=0.008), _closes(1500, seed=3, vol=0.04)
    m = T.Movers({"CALM": (dates, calm), "WILD": (dates, wild)})
    hv_calm, hv_wild = float(T.hv_series(calm)[-1]), float(T.hv_series(wild)[-1])
    a = m.loss("P", hv_now=hv_calm, distance=0.05, width=0.05, sessions=17)
    b = m.loss("P", hv_now=hv_wild, distance=0.05, width=0.05, sessions=17)
    assert a["enough"] is False and a["rows"] < 300                    # two names: under 300 rows is not enough
    assert b["avg_loss"] > a["avg_loss"] >= 0                          # the same spread costs more among wild movers
    far = m.loss("P", hv_now=hv_wild, distance=0.20, width=0.05, sessions=17)
    assert far["avg_loss"] < b["avg_loss"] and far["rows"] == b["rows"]
    call = m.loss("C", hv_now=hv_wild, distance=0.05, width=0.05, sessions=17)
    assert 0 <= call["avg_loss"] <= 1 and call["months"] >= 24
    assert m.loss("P", hv_now=None, distance=0.05, width=0.05, sessions=17)["avg_loss"] is None


def test_a_test_date_without_its_expiry_close_is_left_out_and_dates_start_in_2021():
    dates = [d.date().isoformat() for d in pd.bdate_range(end="2026-12-04", periods=2000)]
    m = T.Movers({"A": (dates, _closes(2000, vol=0.01))})
    hv, ratio, month = m._rows(17)
    assert min(month) >= "2021-01" and len(hv) == len(ratio)
    assert len(m._rows(60)[0]) < len(hv)                               # a longer life drops the last test dates


# ── the four checks ───────────────────────────────────────────────────────

def test_earnings_unknown_is_missing_information_and_a_report_before_expiry_fails():
    ex = ["2027-01-08", "2027-01-29"]
    assert T.earnings_check(None, "fund: no earnings report", ex, "2026-12-18") == (None, ex)
    f, _ = T.earnings_check(None, "no report date held for this name", ex, "2026-12-18")
    assert f["check"] == 2 and f["missing"] is True
    assert T.earnings_check("2027-01-20", "scheduled", ex, "2026-12-18") == (None, ["2027-01-08"])
    f, usable = T.earnings_check("2027-01-08", "scheduled", ex, "2026-12-18")
    assert usable == [] and "on or before the 2027-01-08 expiry" in f["why"] and not f["missing"]


def test_ready_needs_this_sessions_ibkr_quotes_and_a_stored_pass_says_so():
    assert T.decide([], live=True, passed_row={"quote_source": "IBKR"})[0] == T.READY
    res, why, _ = T.decide([], live=False, passed_row={"quote_source": "IBKR"})
    assert res == T.CHECK and why.startswith("passes on last night's prices")
    assert T.decide([], live=True, passed_row={"quote_source": "Yahoo"})[0] == T.CHECK
    near = T._fail(3, "price rule: credit 0.90, the rule needs 1.00", near="a credit of 1.00")
    assert T.decide([near], live=True, passed_row=None) == (T.CLOSE, "check 3 price rule: credit 0.90, the rule needs 1.00; READY needs a credit of 1.00", 3)
    assert T.decide([T._fail(3, "price rule: no")], live=True, passed_row=None) == (T.NO, "check 3 price rule: no", 3)
    assert T.decide([T._fail(2, "earnings date not known", missing=True)], live=True, passed_row=None)[0] == T.CHECK


def test_a_pair_that_passes_the_price_rule_and_the_similar_movers_is_ready_only_live(monkeypatch):
    seen, movers = [], FakeMovers(avg_loss=0.10)
    row = _judge(monkeypatch, passing=[_pair()], seen=seen, movers=movers)
    assert sorted(seen[0]["2027-01-08"]) == [85, 90, 95]                 # every quoted strike goes to the price rule
    assert row["result"] == T.CHECK and row["reason"] == "passes on last night's prices: needs a quote from the session"
    assert (row["min_credit_price_rule"], row["min_credit_similar_movers"], row["min_credit"], row["take_profit"]) == (1.0, 0.75, 1.0, 0.6)
    assert row["credit_over_similar_loss"] == 2.4 and row["similar_movers"]["rows"] == 5000
    side, asked = movers.asked[0]
    px = row["price_now"]
    assert side == "P" and abs(asked["distance"] - (px - 90) / px) < 1e-3 and abs(asked["width"] - 5 / px) < 1e-3
    five = row["min_credit_by_price"]                                    # Part C: checks 3 and 4 at five share prices
    assert [round(p / px, 2) for p, _ in five] == [0.98, 0.99, 1.0, 1.01, 1.02]
    assert all(need is None for _, need in five)                         # this fixture's 90 strike is above the price: no answer, not a guess
    m2 = FakeMovers(avg_loss=0.10)
    below = _judge(monkeypatch, passing=[_pair(short_strike=60.0, long_strike=55.0)], movers=m2)
    needs = [need for _, need in below["min_credit_by_price"]]
    assert all(n is not None and n >= 0.75 for n in needs) and needs == sorted(needs, reverse=True)   # a put needs less as the share rises
    assert len(m2.asked) == 7 and needs[2] >= below["min_credit_similar_movers"]
    assert {k: v for k, v in below.items() if k != "min_credit_by_price"}["result"] == T.CHECK
    live = _judge(monkeypatch, passing=[_pair()], live=True, quote_time="2026-12-04T15:00:00+00:00")
    assert live["result"] == T.READY and live["quote_time"]
    assert _judge(monkeypatch, passing=[_pair(quote_source="Yahoo")], live=True)["result"] == T.CHECK


def test_check_4_fails_a_credit_under_one_and_a_half_times_the_similar_mover_loss(monkeypatch):
    row = _judge(monkeypatch, passing=[_pair()], live=True, movers=FakeMovers(avg_loss=0.18))        # needs 1.35, has 1.20
    assert row["result"] == T.CLOSE and row["failed_check"] == 4 and row["reason"].endswith("READY needs a credit of 1.35")
    assert "similar movers lost 18.0% of the width on average (5000 rows, 60 months), so 1.35 is needed" in row["reason"]
    far = _judge(monkeypatch, passing=[_pair()], live=True, movers=FakeMovers(avg_loss=0.30))       # needs 2.25
    assert far["result"] == T.NO and far["reason"].startswith("check 4 similar movers: credit 1.20")
    thin = _judge(monkeypatch, passing=[_pair()], live=True, movers=FakeMovers(rows=299))
    assert thin["result"] == T.CHECK and "not enough history (299 rows in 60 months" in thin["reason"]
    assert _judge(monkeypatch, passing=[_pair()], live=True, movers=FakeMovers(months=23))["result"] == T.CHECK


def test_a_near_miss_of_the_price_rule_is_close_with_the_credit_needed_by_both_checks(monkeypatch):
    near = {"short_strike": 90.0, "long_strike": 85.0, "expiry": "2027-01-08", "required_share_of_width": 0.25,
            "credit_share_of_width": 0.21, "margin_over_breakeven": 1.3, "why": ["credit under 1.5x"]}
    row = _judge(monkeypatch, near=near, live=True)                                                  # has 1.05, rule needs 1.25
    assert row["result"] == T.CLOSE and row["failed_check"] == 3 and row["reason"].endswith("READY needs a credit of 1.25")
    both = _judge(monkeypatch, near=near, live=True, movers=FakeMovers(avg_loss=0.17))               # check 4 needs 1.27
    assert both["result"] == T.CLOSE and both["reason"].endswith("READY needs a credit of 1.27") and both["min_credit"] == 1.27
    far = _judge(monkeypatch, near={**near, "credit_share_of_width": 0.10}, live=True)
    assert far["result"] == T.NO and far["reason"].startswith("check 3 price rule: credit 0.50")
    enough = _judge(monkeypatch, near={**near, "credit_share_of_width": 0.30}, live=True)            # fails on something a credit cannot fix
    assert enough["result"] == T.NO and "fails: credit under 1.5x" in enough["reason"]


def test_missing_data_quotes_and_earnings_are_named(monkeypatch):
    assert _judge(monkeypatch, bars=_bars()[:150])["reason"] == "check 1 data: 150 daily closes stored, 200 needed"
    stale = _judge(monkeypatch, settled=date(2026, 12, 7))
    assert stale["failed_check"] == 1 and "before the last session 2026-12-07" in stale["reason"]
    no_q = _judge(monkeypatch, quotes=[])
    assert no_q["result"] == T.CHECK and no_q["reason"] == "quote missing: no option chain stored"
    one_sided = _judge(monkeypatch, quotes=[_q(90, bid=None), _q(85, ask=None)])
    assert one_sided["result"] == T.CHECK and "quoted on both sides" in one_sided["reason"]
    unknown = _judge(monkeypatch, earnings=(None, "no report date held"), passing=[_pair()])
    assert unknown["result"] == T.CHECK and unknown["reason"].startswith("earnings date not known")
    inside = _judge(monkeypatch, earnings=("2027-01-05", "scheduled"), passing=[_pair()])
    assert inside["result"] == T.NO and inside["failed_check"] == 2


def test_no_chart_field_changes_a_result_or_the_order(monkeypatch):
    """Acceptance: trend, swings, averages, the 12-month high, the desk verdict and the volatility
    readings are information. Replace them with anything and every row, reason and position stays."""
    cases = [dict(passing=[_pair()], live=True), dict(passing=[_pair()], live=True, movers=FakeMovers(avg_loss=0.18)),
             dict(passing=[_pair()]), dict(near={"short_strike": 90.0, "long_strike": 85.0, "expiry": "2027-01-08",
                                                  "required_share_of_width": 0.25, "credit_share_of_width": 0.21})]

    def run():
        rows = [{**_judge(monkeypatch, **dict(c)), "symbol": f"S{i}"} for i, c in enumerate(cases)]
        return T.sort_rows(rows)
    base = run()
    assert base[0]["info"]["trend"] is not None and "pct_below_12m_high" in base[0]["info"]
    wild = {"trend": "Down", "swing_high": 1.0, "swing_low": 999.0, "pct_vs_20d": -90.0, "pct_vs_50d": -90.0, "pct_vs_200d": 90.0,
            "pct_below_12m_high": 0.0, "hv30_over_1y_median": 9.9, "desk_verdict": "NO: daily downtrend", "news": "bad"}
    monkeypatch.setattr(T, "info_fields", lambda closes: dict(wild))
    monkeypatch.setattr(T, "normal_moves", lambda *a, **k: 0.01)
    changed = run()
    keep = lambda rows: [{k: v for k, v in r.items() if k != "info"} for r in rows]  # noqa: E731
    assert keep(changed) == keep(base) and changed[0]["info"]["trend"] == "Down"
    monkeypatch.setattr(T, "info_fields", lambda closes: (_ for _ in ()).throw(RuntimeError("down")))
    assert keep(run()) == keep(base)                                   # even a failure to build them changes nothing


def test_the_information_fields_are_built_from_closes():
    c = _closes()
    info = T.info_fields(c)
    assert set(info) >= {"trend", "swing_high", "swing_low", "pct_vs_20d", "pct_vs_50d", "pct_vs_200d", "pct_below_12m_high", "hv30_over_1y_median"}
    assert info["pct_below_12m_high"] == round((1 - c[-1] / max(c[-252:])) * 100, 1)
    vol = float(np.std(np.diff(np.log(np.array(c[-61:]))), ddof=1)) * 100
    assert T.normal_moves(c, 8.0, 16) == round(8.0 / (vol * 4), 2)
    lows = [10, 9, 8, 7, 6, 5, 6, 7]
    assert [v for _, v in T.swing_points(lows, high=False)] == [5] and T.swing_points(lows[:-1], high=False) == []


# ── names, order, record, tool ────────────────────────────────────────────

def test_names_come_in_the_owners_order_and_an_empty_or_old_screen_list_says_so():
    assert T.name_order(["B", "A"], ["A", "C"], ["D", "B"]) == [("B", "your lists"), ("A", "your lists"), ("C", "spread scan"), ("D", "IBKR screens")]
    today = date(2026, 12, 23)
    assert T.screen_names(None, today)[0] == [] and "none stored" in T.screen_names([], today)[1]
    names, note = T.screen_names({"names": ["afrm", "BE", "not a ticker!"], "updated": "2026-12-01"}, today)
    assert names == ["AFRM", "BE"] and note.endswith("22 days old")
    assert "no date" in T.screen_names(["ZTS"], today)[1]


def test_ready_sorts_first_then_credit_over_the_similar_mover_loss_and_priority_names_follow():
    rows = [{"symbol": "N", "side": "P", "result": T.NO, "reason": "x"},
            {"symbol": "S", "side": "P", "result": T.CHECK, "reason": T.STORED_PASS + ": needs a quote", "credit_over_similar_loss": 2.0},
            {"symbol": "C", "side": "P", "result": T.CLOSE, "reason": "y", "credit_over_similar_loss": 1.2},
            {"symbol": "R1", "side": "P", "result": T.READY, "reason": "z", "credit_over_similar_loss": 1.6},
            {"symbol": "R2", "side": "C", "result": T.READY, "reason": "z", "credit_over_similar_loss": 2.4}]
    assert [r["symbol"] for r in T.sort_rows(rows)] == ["R2", "R1", "C", "S", "N"]
    assert T.priority_names({"rows": rows}) == ["S", "C", "R1", "R2"]


def test_the_record_keeps_ready_and_close_rows_with_checks_and_information_and_grades_them_at_expiry():
    base = {"side": "P", "expiry": "2027-01-08", "short_strike": 100.0, "long_strike": 95.0, "credit_now": 1.2, "price_now": 109.0,
            "min_credit": 1.0, "failed_check": None, "similar_movers": {"avg_loss": 0.1, "rows": 900, "months": 40}, "info": {"trend": "Up"}}
    art = {"session": "2026-12-04", "mode": "live", "rows": [
        {**base, "symbol": "R", "result": T.READY, "reason": "ok"}, {**base, "symbol": "C", "result": T.CLOSE, "reason": "near", "failed_check": 4},
        {**base, "symbol": "N", "result": T.NO, "reason": "no"}]}
    rec = T.record_rows(art, [{"symbol": "R", "side": "P", "expiry": "2027-01-08", "short_strike": 104.0, "long_strike": 100.0, "credit_mid": 1.0},
                              {"symbol": "X", "side": "P", "expiry": "2027-01-08", "short_strike": 50.0, "long_strike": 45.0, "credit_mid": 1.0, "spot": 60.0}])
    assert [(r["symbol"], r["kind"]) for r in rec] == [("R", "READY"), ("C", "CLOSE"), ("X", "PRICE_ONLY")]
    assert rec[0]["similar_movers"]["rows"] == 900 and rec[0]["info"] == {"trend": "Up"} and rec[1]["failed_check"] == 4 and rec[0]["version"] == "TRADE_LIST_V2"
    merged = T.merge_record(rec, [{**rec[0], "credit": 1.3}])
    assert len(merged) == 3 and next(r for r in merged if r["symbol"] == "R")["credit"] == 1.3
    closes = {"R": 97.0, "C": 101.0}
    assert T.grade(merged, lambda s, d: closes.get(s), "2026-12-30") == 0                       # nothing has expired
    assert T.grade(merged, lambda s, d: closes.get(s), "2027-01-08") == 2
    r, c = (next(x for x in merged if x["symbol"] == s) for s in "RC")
    assert (r["graded"], r["graded_win"]) == (-1.7, False) and (c["graded"], c["graded_win"]) == (1.2, True)
    assert T.record_summary(merged)["READY"] == {"stored": 1, "graded": 1, "wins": 0, "sum_per_share": -1.7}


def test_the_tool_shows_a_ready_row_as_check_once_its_quote_is_old_and_keeps_every_owner_name():
    from tradepro_strategies.mcp import tools as t
    built = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)
    art = {"as_of_utc": built.isoformat(), "mode": "live", "rows": [
        {"symbol": "R", "side": "P", "result": T.READY, "reason": "ok", "list": "spread scan", "credit_over_similar_loss": 2.0},
        {"symbol": "MINE", "side": "P", "result": T.NO, "reason": "check 3 price rule: no", "list": "your lists", "sector": "XLK"},
        {"symbol": "OTHER", "side": "P", "result": T.NO, "reason": "check 3 price rule: no", "list": "spread scan"}]}
    out = t._trade_list_reply(art, built + timedelta(hours=1), True)
    assert [(r["symbol"], r["result"]) for r in out["rows"]] == [("R", "READY"), ("MINE", "NO")] and "sector" not in out["rows"][1]
    assert out["freshness_note"].startswith("LIVE") and out["your_names_returned"] == 1
    late = t._trade_list_reply(art, built + timedelta(hours=4), True, all_rows=True)
    assert late["rows"][0]["result"] == T.CHECK and "was READY at 15:00 UTC" in late["rows"][0]["reason"] and len(late["rows"]) == 3
    assert t._trade_list_reply(art, built + timedelta(hours=1), False)["rows"][0]["result"] == T.CHECK
    assert [r["symbol"] for r in t._trade_list_reply(art, built, True, {"OTHER"})["rows"]] == ["OTHER"]
