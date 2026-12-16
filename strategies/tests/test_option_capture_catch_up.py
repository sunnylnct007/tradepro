"""The evening catch-up run, and a spread list that knows which close it holds.

15 Dec 2026: the Mac was offline for the whole evening. No name held that
session's quotes, yet the list showed three names as "15 Dec close": they were
Monday's quotes, captured after midnight UTC and filed under Tuesday."""
from datetime import date
from unittest.mock import patch

import pytest

from tradepro_strategies import spread_candidates as L
from tradepro_strategies.cli import option_chain_capture as C


@pytest.mark.parametrize("at,session", [
    ("2026-12-15T00:02:08.299345Z", date(2026, 12, 14)),  # Monday's close, read after midnight UTC
    ("2026-12-15T22:30:00Z", date(2026, 12, 15)),
    ("2026-12-12T14:38:46Z", date(2026, 12, 11)),         # Saturday: Friday's close still shown
    ("2026-12-16T13:05:00Z", None),                       # pre-market
    ("2026-12-16T16:05:54Z", None),                       # mid-session
    ("2026-12-16T21:29:00", None),                        # 16:29 New York, no zone on the stamp
    ("2026-12-16T21:30:00", date(2026, 12, 16)),
])
def test_which_close_a_row_holds(at, session):
    assert C.closing_session(at) == session


def _row(at, filed, strike=90.0, bid=1.0, ask=1.2, right="P"):
    return {"symbol": "AAA", "expiry": "2027-01-15", "strike": strike, "right": right, "bid": bid, "ask": ask,
            "source": "g3_chain", "capture_date": f"{filed}T00:00:00", "captured_at_utc": at}


def test_mondays_quotes_filed_under_tuesday_are_stale_on_the_list():
    q = [_row("2026-12-15T00:02:08Z", "2026-12-15")]
    out = L.judge_symbol("AAA", q, None, settled=date(2026, 12, 15), rule={}, fx=0.75)
    assert out["kind"] == "stale_chain" and "2026-12-14" in out["not_shown"]


def test_mid_session_rows_never_mix_into_the_evening_chain():
    q = [_row("2026-12-16T16:05:00Z", "2026-12-16", strike=80.0), _row("2026-12-16T22:20:00Z", "2026-12-16")]
    session, chains = L.latest_put_chains(q)
    assert session == "2026-12-16" and list(chains["2027-01-15"]) == [90.0]


def test_held_means_a_two_sided_closing_put_for_that_session():
    store = {"DONE": [_row("2026-12-16T22:20:00Z", "2026-12-16")],
             "INTRADAY": [_row("2026-12-16T16:05:00Z", "2026-12-16")],
             "ONE_SIDED": [_row("2026-12-16T22:20:00Z", "2026-12-16", bid=None)],
             "CALLS_ONLY": [_row("2026-12-16T22:20:00Z", "2026-12-16", right="C")],
             "YESTERDAY": [_row("2026-12-15T22:20:00Z", "2026-12-15")], "NONE": []}
    # "BROKEN" raises KeyError: an unreadable name is captured again, never skipped
    assert C.held_for_session([*store, "BROKEN"], date(2026, 12, 16), read=lambda s: store[s]) == {"DONE"}


def test_waits_for_the_api_then_gives_up():
    t = [0.0]
    kw = dict(clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))
    answers = iter([False, True])
    assert C.api_reachable(probe=lambda: next(answers), wait_s=60, **kw) is True

    def down():
        raise OSError("no route")
    assert C.api_reachable(probe=down, wait_s=60, **kw) is False


def _run(*argv, held=frozenset(), reachable=True):
    asked, published = [], []

    def fetch(sym, **_kw):
        asked.append(sym)
        return ([{"symbol": sym, "expiry": "2027-01-15", "strike": 1.0, "right": "P",
                  "bid": 1, "ask": 2, "openInterest": 5, "spot": 1.0}], "ok",
                {"ibkr": "P", "yahoo": "", "why": {}})

    with patch.object(C, "_in_capture_window", lambda: (True, "evening")), \
         patch.object(C, "api_reachable", lambda: reachable), \
         patch.object(C, "held_for_session", lambda syms, session: set(held)), \
         patch.object(C, "capture_symbol_ibkr_first", fetch), \
         patch.object(C, "second_expiry_pass", lambda *a, **k: {"added": 0, "asked": 0, "legs": 0, "same_expiry": 0,
                                                                "none": 0, "stopped_at_budget": False}), \
         patch.object(C, "publish_spread_list", lambda: published.append(1) or 0), \
         patch.object(C, "_post_rows", len), patch("time.sleep", lambda *_: None), \
         patch("sys.argv", ["x", "--symbols", "AAA,BBB", "--pace", "0", *argv]):
        return C.main(), asked, len(published)


def test_catch_up_fetches_only_the_missing_names_then_publishes():
    assert _run("--missing-only", "--publish-list", held={"AAA"}) == (0, ["BBB"], 1)


def test_catch_up_with_nothing_missing_still_publishes():
    assert _run("--missing-only", "--publish-list", held={"AAA", "BBB"}) == (0, [], 1)


def test_the_ordinary_run_is_unchanged_and_publishes_nothing():
    assert _run(held={"AAA"}) == (0, ["AAA", "BBB"], 0)


def test_no_api_means_no_walk_and_a_failed_exit():
    assert _run("--publish-list", reachable=False) == (3, [], 0)


def test_the_list_is_never_published_off_the_cloud_image(monkeypatch):
    monkeypatch.delenv("JOBS_COMMIT", raising=False)
    assert C.publish_spread_list() == 1
