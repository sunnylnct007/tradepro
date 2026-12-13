"""Owner price levels: stored through the audited owner-input route, judged
on regular-session prices, alerted ONCE, and never overwritten by the watcher.

Owner, 12 Dec 2026: three actions were missed in a row because nothing
watched the level. These tests pin the parts that would make it miss again
or cry wolf: the parse, the once-only fire, the email-before-mark order, and
the re-read before the write.
"""
import datetime as dt

import numpy as np
import pandas as pd
import pytest

from tradepro_strategies import owner_inputs as OI
from tradepro_strategies import price_levels as PL
from tradepro_strategies.cli import trade_alerts as TA

OPEN = dt.datetime(2026, 12, 14, 15, 0, tzinfo=dt.timezone.utc)      # Monday 10:00 New York
SHUT = dt.datetime(2026, 12, 12, 15, 0, tzinfo=dt.timezone.utc)      # Saturday


def _store():
    kv = {}
    return kv, (lambda k: kv.get(k)), (lambda k, v: kv.__setitem__(k, v))


def test_a_level_is_stored_with_its_note_and_logged():
    kv, read, write = _store()
    r = OI.apply("price_level", "abc >= 137", reason="close the put when green", read=read, write=write)
    lv = kv["price_levels"]["levels"]["ABC-GE-137"]
    assert lv == {**lv, "symbol": "ABC", "op": ">=", "level": 137.0, "note": "close the put when green", "status": "active"}
    assert kv[OI.LOG_KEY]["entries"][-1]["target"] == "price_levels.ABC-GE-137"
    assert "15-minute" in r["note"]


@pytest.mark.parametrize("bad", ["ABC 137", "ABC == 137", ">= 137", "ABC >= 0", "ABC >= minus"])
def test_a_malformed_level_is_refused_and_nothing_is_written(bad):
    kv, read, write = _store()
    with pytest.raises(OI.OwnerInputError):
        OI.apply("price_level", bad, reason="x", read=read, write=write)
    assert kv == {}


def test_cancel_keeps_the_record_and_stops_the_alert():
    kv, read, write = _store()
    OI.apply("price_level", "ABC <= 50", reason="add on a dip", read=read, write=write)
    OI.apply("price_level", "CANCEL abc-le-50", reason="changed my mind", read=read, write=write)
    assert kv["price_levels"]["levels"]["ABC-LE-50"]["status"] == "cancelled"
    assert PL.active(kv["price_levels"]) == {}
    with pytest.raises(OI.OwnerInputError):
        OI.apply("price_level", "CANCEL NOPE-GE-1", reason="x", read=read, write=write)


def test_reached_respects_the_direction():
    doc = {"levels": {"A-GE-10": {"symbol": "A", "op": ">=", "level": 10, "status": "active"},
                      "B-LE-10": {"symbol": "B", "op": "<=", "level": 10, "status": "active"}}}
    q = lambda a, b: {"A": {"price": a, "source": "t"}, "B": {"price": b, "source": "t"}}  # noqa: E731
    assert [e["id"] for e in PL.evaluate(doc, q(9.99, 10.01))] == []
    assert [e["id"] for e in PL.evaluate(doc, q(10.0, 10.0))] == ["A-GE-10", "B-LE-10"]


def test_a_name_with_no_quote_is_not_fired_and_not_treated_as_zero():
    doc = {"levels": {"B-LE-10": {"symbol": "B", "op": "<=", "level": 10, "status": "active"}}}
    assert PL.evaluate(doc, {}) == []


def test_levels_are_judged_in_the_regular_session_only():
    assert PL.regular_session(OPEN) and not PL.regular_session(SHUT)
    assert not PL.regular_session(dt.datetime(2026, 12, 14, 22, 30, tzinfo=dt.timezone.utc))   # after the close


def _step(kv, *, now=OPEN, price=140.0, send=None, dry_run=False):
    sent = []
    out = TA.owner_levels_step(
        "http://x", None, dry_run=dry_run, now=now, kv_get=lambda k: kv.get(k),
        kv_put=lambda k, v: kv.__setitem__(k, v),
        quotes_for=lambda syms: {s: {"price": price, "source": "test"} for s in syms},
        send=send or (lambda subj, body: sent.append((subj, body))), publish=lambda art: kv.__setitem__("_board", art))
    return out, sent


def _one_level():
    kv, read, write = _store()
    OI.apply("price_level", "ABC >= 137", reason="close the put when green", read=read, write=write)
    return kv


def test_a_reached_level_emails_once_and_never_again():
    kv = _one_level()
    out, sent = _step(kv)
    assert out["fired"] == ["ABC-GE-137"] and len(sent) == 1
    assert "ABC" in sent[0][0] and "close the put when green" in sent[0][1]
    assert kv["price_levels"]["levels"]["ABC-GE-137"]["status"] == "fired"
    out2, sent2 = _step(kv)
    assert out2["fired"] == [] and sent2 == []


def test_a_failed_email_leaves_the_level_active_for_the_next_run():
    kv = _one_level()

    def boom(subj, body):
        raise RuntimeError("smtp down")
    out, _ = _step(kv, send=boom)
    assert out["fired"] == []
    assert kv["price_levels"]["levels"]["ABC-GE-137"]["status"] == "active"


def test_nothing_fires_outside_the_session_or_on_a_dry_run():
    kv = _one_level()
    out, sent = _step(kv, now=SHUT)
    assert not out["checked"] and sent == []
    out, sent = _step(kv, dry_run=True)
    assert sent == [] and kv["price_levels"]["levels"]["ABC-GE-137"]["status"] == "active"


def test_a_level_set_while_the_watcher_was_working_survives_its_write():
    kv = _one_level()

    def send(subj, body):                         # the owner stores another level mid-run
        OI.apply("price_level", "XYZ <= 20", reason="added during the run",
                 read=lambda k: kv.get(k), write=lambda k, v: kv.__setitem__(k, v))
    _step(kv, send=send)
    lv = kv["price_levels"]["levels"]
    assert lv["ABC-GE-137"]["status"] == "fired" and lv["XYZ-LE-20"]["status"] == "active"


def _bars(n=300, drift=0.001, seed=1):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(drift, 0.01, n)))
    return pd.DataFrame({"close": c, "adj_factor": 1.0}, index=pd.bdate_range("2025-10-01", periods=n))


def test_the_board_gives_facts_distances_and_says_it_is_not_a_signal():
    doc = {"levels": {"ABC-GE-137": {"symbol": "ABC", "op": ">=", "level": 137.0, "status": "active", "note": "n"}}}
    art = PL.board(doc, want_to_own=["WTO"], load=lambda s: _bars(seed=len(s)),
                   quotes={"ABC": {"price": 130.0, "source": "test"}}, now=OPEN)
    rows = {r["symbol"]: r for r in art["rows"]}
    assert set(rows) == {"ABC", "WTO"} and rows["WTO"]["want_to_own"]
    a = rows["ABC"]
    assert {"trend", "vs_20d_pct", "vs_50d_pct", "vs_200d_pct", "rsi14", "day_change_pct"} <= set(a)
    assert a["price_now"] == 130.0 and a["levels"][0]["away_pct"] == pytest.approx(5.38, abs=0.01)
    assert "not buy signals" in art["note"] and art["placed_orders"] == 0


def test_a_name_without_bars_is_shown_as_a_gap_not_dropped():
    art = PL.board({}, extra=["NOBARS"], load=lambda s: None, now=OPEN)
    assert art["rows"][0]["gap"] == "no daily bars in the store"
