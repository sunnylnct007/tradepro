"""Paper trades graded at expiry, by the forward record's method (26 Dec 2026)."""
import datetime as dt

from tradepro_strategies.post_earnings_paper import friday_near, grade, history_legs, iso_day, results_summary


def _days(start: str, n: int) -> list[str]:
    d, out = dt.date.fromisoformat(start), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(1)
    return out


DAYS = _days("2026-09-01", 140)
SESSION = DAYS[100]
EXPIRY = (dt.date.fromisoformat(SESSION) + dt.timedelta(30)).isoformat()


def _closes(end: float) -> list[float]:
    c = [100.0 + (0.5 if i % 2 else -0.5) for i in range(len(DAYS))]
    settle = max(i for i, d in enumerate(DAYS) if d <= EXPIRY)
    for i in range(settle, len(DAYS)):
        c[i] = end
    c[100] = 100.0
    return c


def _detail(**kw) -> dict:
    d = {"session": SESSION, "spot": 100.0, "target_strike": 90.0, "expiry": EXPIRY.replace("-", ""),
         "put": {"strike": 90.0, "bid": 1.00, "ask": 1.10, "priced": True},
         "spread": {"sold_strike": 90.0, "bought_strike": 81.0, "sold_bid": 1.00, "bought_ask": 0.40, "priced": True}}
    d.update(kw)
    return d


def _model(s, k, t, v):
    return 0.02 * k * t ** 0.5


def test_a_put_that_expires_worthless_keeps_the_bid_less_a_dollar():
    r = grade(_detail(), _closes(95.0), DAYS, _closes(95.0), DAYS)
    assert r["status"] == "closed" and r["put"]["premium_source"] == "screen bid"
    assert r["put"]["return_on_cash_pct"] == round(100 * 0.99 / 90, 3) and r["put"]["won"]
    s = r["spread"]
    assert s["credit_source"] == "screen bid and ask" and s["credit"] == 0.6
    assert s["profit"] == 0.58 and s["money_at_risk"] == 8.42 and s["return_on_risk_pct"] == round(100 * 0.58 / 8.42, 3)


def test_below_both_strikes_the_spread_loses_all_its_risk_and_the_put_loses_more():
    r = grade(_detail(), _closes(70.0), DAYS, _closes(70.0), DAYS)
    assert r["put"]["assigned"] and r["put"]["return_on_cash_pct"] == round(100 * (0.99 - 20) / 90, 3)
    assert r["spread"]["return_on_risk_pct"] == -100.0


def test_an_expiry_not_reached_is_left_open():
    assert grade(_detail(), _closes(95.0)[:110], DAYS[:110], [], []) is None


def test_no_screen_quote_uses_the_history_chain_then_an_estimate():
    d = _detail(expiry=None, put={"strike": None, "priced": False}, spread={"priced": False})
    x = (dt.date.fromisoformat(SESSION) + dt.timedelta(28)).isoformat()
    rows = [{"expiration": x, "strike": "90", "bid": "1.2", "ask": "1.3"},
            {"expiration": x, "strike": "80", "bid": "0.3", "ask": "0.5"},
            {"expiration": (dt.date.fromisoformat(SESSION) + dt.timedelta(7)).isoformat(), "strike": "90", "bid": "9", "ask": "9"}]
    r = grade(d, _closes(95.0), DAYS, [], [], rows, _model)
    assert r["put"]["premium_source"] == "history bid" and r["expiry"] == x
    assert r["spread"]["credit_source"] == "history bid and ask" and r["spread"]["credit"] == 0.7
    e = grade(d, _closes(95.0), DAYS, [], [], [], _model)
    assert e["put"]["premium_source"] == "estimate" and e["spread"]["credit_source"] == "estimate"
    assert e["expiry"] == friday_near(SESSION)


def test_a_split_since_entry_is_undone():
    c = [v / 2 for v in _closes(95.0)]          # the store now holds post-split prices
    r = grade(_detail(), c, DAYS, [], [])
    assert r["units_factor"] == 2.0 and r["expiry_close"] == 95.0 and r["put"]["won"]


def test_a_missing_entry_close_cannot_be_graded_and_says_so():
    r = grade(_detail(session="2026-08-03"), _closes(95.0), DAYS, [], [])
    assert r["status"] == "cannot grade" and "2026-08-03" in r["why"]


def test_history_legs_ignore_expiries_outside_20_to_40_days():
    assert history_legs([{"expiration": "2030-01-01", "strike": 90, "bid": 1, "ask": 1}], SESSION, 90.0) == (None, None)


def test_summary_counts_real_and_estimated_and_puts_both_versions_side_by_side():
    a = grade(_detail(), _closes(95.0), DAYS, _closes(95.0), DAYS)
    b = grade(_detail(expiry=None, put={"priced": False}, spread={}), _closes(70.0), DAYS, _closes(70.0), DAYS, [], _model)
    s = results_summary([a, b, {"status": "cannot grade"}])
    assert s["graded"] == 2 and s["cannot_grade"] == 1
    assert s["put_return_on_cash"]["real_quotes"] == 1 and s["put_return_on_cash"]["estimated"] == 1
    assert s["put_return_on_cash"]["won_pct"] == 50.0 and s["spread_return_on_money_at_risk"]["worst_pct"] == -100.0


def test_iso_day():
    assert iso_day("20270219") == "2027-02-19" and iso_day("2027-02-19T00:00:00") == "2027-02-19" and iso_day(None) is None
