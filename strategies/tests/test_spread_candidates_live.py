"""The spread list at live prices (Fix C of SPREAD_CANDIDATES_COVERAGE_AND_LIVE_RUN). No network."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from tradepro_strategies import spread_candidates as C
from tradepro_strategies import spread_candidates_live as L
from tradepro_strategies import spread_check as SC


def _bars(n=1500, spot=100.0):
    # a calm, steadily rising stock: ends above its 50- and 200-day averages
    c = spot * np.exp(0.0004 * (np.arange(n) - (n - 1))) * (1 + 0.004 * np.sin(np.arange(n) / 3.0))
    c[-1] = spot
    idx = pd.bdate_range(end="2026-12-04", periods=n)
    return pd.DataFrame({"close": c, "high": c * 1.005, "low": c * 0.995}, index=idx)

SESSION = "2026-12-07"                                  # the Monday after the bars' last close
NOW = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)  # 10:00 New York
OPEN = {"open": True, "session": SESSION, "half_day": False, "reason": "US session open"}
LEGS = {92: (1.50, 1.60), 90: (0.40, 0.50), 88: (0.20, 0.25)}


def _reply(legs=LEGS, spot=100.0, source="last", right="P"):
    return {"spot": spot, "spotSource": source,
            "legs": [{"strike": k, "bid": b, "ask": a, "delta": -0.2, "impliedVolPct": 30.0, "openInterest": 500,
                      "maturityDate": "20270108", "right": right} for k, (b, a) in legs.items()]}


def _read(by_sym=None, default=None):
    def read(sym, right, dte):
        if right == "C":
            return {"spot": 100.0, "spotSource": "last", "legs": []}
        return (by_sym or {}).get(sym, default if default is not None else _reply())
    return read


def _scan(base, token, *, names, quotes_of, bars_of, settled_as, row_guard, workers):
    """The nightly scan's judging step, without its settings and broker reads."""
    cands, not_shown = [], []
    for sym in names:
        try:
            q = quotes_of(sym)
        except Exception as exc:  # noqa: BLE001
            not_shown.append({"symbol": sym, "kind": getattr(exc, "kind", "error"), "not_shown": str(exc)})
            continue
        out = C.judge_symbol(sym, q, bars_of(sym), settled=settled_as, rule=dict(SC.RULE_DEFAULTS), fx=0.75)
        why = row_guard(sym, "P", out["candidate"]) if out.get("candidate") else None
        if why:
            out = {"symbol": sym, "kind": why.split(":")[0], "not_shown": why}
        (cands if out.get("candidate") else not_shown).append(out.get("candidate") or out)
    return {"candidates": cands, "not_shown": not_shown, "not_shown_calls": [], "how_to_read": []}


def _run(read=None, **kw):
    kw.setdefault("owner", ["AAA"])
    kw.setdefault("nightly", {"as_of_utc": "2026-12-05T02:39:00+00:00", "candidates": [{"symbol": "OLD", "side": "P"}]})
    kw.setdefault("moves", {})
    kw.setdefault("stored_of", lambda s: [])
    kw.setdefault("session_of", lambda now: OPEN)
    kw.setdefault("clock", lambda: NOW)
    kw.setdefault("sleep", lambda s: None)
    kw.setdefault("first", [])
    kw.setdefault("asked", [])
    kw.setdefault("trade_list", lambda live: {"headline": "stub", "live": live})
    return L.run("http://x", "", NOW, read=read or _read(), scan=_scan, bars_loader=lambda s: _bars(), **kw)


def test_names_are_taken_in_the_stated_order_and_the_cap_lists_the_rest():
    nightly = {"coverage": {"owner_names": {"not_priced": [{"symbol": "DARK", "kind": "no_expiry"}]}},
               "candidates": [{"symbol": "CAND"}],
               "not_shown": [{"symbol": "NEAR", "nearest": {"required_share_of_width": 0.20, "credit_share_of_width": 0.15}},
                             {"symbol": "FAR", "nearest": {"required_share_of_width": 0.20, "credit_share_of_width": 0.10}}]}
    owner = ["CALM", "MOVED", "DARK", "BIG"]
    picked, left = L.pick_names(owner, nightly, {"MOVED": -3.2, "BIG": 8.0, "CALM": 0.4, "DARK": -9.0})
    assert [p["symbol"] for p in picked] == ["DARK", "BIG", "MOVED", "CAND", "NEAR", "CALM"] and left == []
    assert picked[1]["why"] == "moved +8.0% since the last close" and picked[0]["why"] == "no answer overnight"
    picked, left = L.pick_names(owner, nightly, {"MOVED": -3.2, "BIG": 8.0}, cap=3)
    assert [p["symbol"] for p in picked] == ["DARK", "BIG", "MOVED"] and [p["symbol"] for p in left] == ["CAND", "NEAR", "CALM"]


def test_a_live_row_is_priced_from_this_sessions_quotes_and_carries_its_quote_time():
    art = _run()
    row = next(c for c in art["candidates"] if c["symbol"] == "AAA")
    assert art["status"] == "live" and art["session"] == SESSION
    assert (row["short_strike"], row["long_strike"]) == (92, 90) and row["capture_date"] == SESSION
    assert row["quote_time_utc"] == NOW.isoformat(timespec="seconds") and row["quote_source"] == "IBKR"
    assert art["coverage"]["owner_names"]["priced"] == 1 and "live at 15:00 UTC" in art["headline"]


def test_distances_are_measured_from_the_live_price_not_the_last_close():
    art = _run(read=_read(default=_reply(spot=97.0)))
    row = next(c for c in art["candidates"] if c["symbol"] == "AAA")
    assert row["spot"] == 97.0 and row["bars_as_of"] == SESSION
    assert row["short_distance_pct"] == pytest.approx(100 * (1 - 92 / 97.0), abs=0.06)


def test_quotes_held_from_an_earlier_session_give_no_row():
    stored = [{"capture_date": "2026-12-04", "right": "P", "expiry": "2027-01-08", "strike": k, "bid": b, "ask": a}
              for k, (b, a) in LEGS.items()]
    art = _run(stored_of=lambda s: stored)
    assert not [c for c in art["candidates"] if c["symbol"] == "AAA"]
    assert next(r for r in art["not_shown"] if r["symbol"] == "AAA")["kind"] == "held_quotes"
    moved = [{**r, "bid": r["bid"] + 0.05} for r in stored]         # a market that moved is a market
    assert [c for c in _run(stored_of=lambda s: moved)["candidates"] if c["symbol"] == "AAA"]


def test_a_one_sided_leg_gives_no_row():
    art = _run(read=_read(default=_reply(legs={92: (1.50, None), 90: (0.40, 0.50), 88: (None, 0.25)})))
    assert not art["candidates"]
    assert all(r["kind"] in ("no_quotes", "none_pass", "quotes_too_wide") for r in art["not_shown"] if r["symbol"] == "AAA")


def test_a_prior_close_price_is_not_a_live_read():
    art = _run(read=_read(by_sym={"AAA": _reply(source="prior_close")}))
    assert not [c for c in art["candidates"] if c["symbol"] == "AAA"]
    assert next(r for r in art["not_shown"] if r["symbol"] == "AAA")["kind"] == "no_live_price"
    assert art["coverage"]["owner_names"]["not_priced"][0]["kind"] == "no_live_price"


def test_ibkr_dark_publishes_no_live_prices_and_nothing_from_last_night():
    naps = []
    resets = []
    art = _run(read=_read(default=_reply(source="prior_close")), sleep=naps.append,
               reset_session=lambda: resets.append(len(naps)) or "done")
    assert art["status"] == "no live prices" and art["candidates"] == [] and art["not_shown"] == []
    assert naps == [L.DARK_WAIT_S] * (L.DARK_TRIES - 1) and art["tried"] == L.DARK_TRIES
    assert L.DARK_WAIT_S * (L.DARK_TRIES - 1) == 30 * 60                      # the same half hour, asked every 2 minutes
    assert resets == [L.RESET_AFTER_TRY - 1] and art["session_reset"] == "done"   # once, after the second dark try
    assert "OLD" not in str(art) and "no live prices at 15:00 UTC" in art["headline"]


def test_no_run_outside_the_session_or_at_1300_on_a_half_day():
    closed = {"open": False, "session": SESSION, "reason": "not a US trading session (weekend or holiday)"}
    assert _run(session_of=lambda now: closed)["status"] == "skipped"
    assert _run(session_of=lambda now: closed, force=True)["status"] == "skipped"
    half = {**OPEN, "half_day": True}
    at_1300 = datetime(2026, 12, 7, 17, 0, tzinfo=timezone.utc)      # 12:00 New York: past 10:45
    assert L.slot(at_1300, half) == (False, "no run: half-day, only the 09:50 New York run happens")
    assert L.slot(datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc), half)[0]             # 10:00 New York: the first run
    assert L.slot(datetime(2026, 12, 7, 19, 35, tzinfo=timezone.utc), OPEN)[0]           # 14:35 New York: the last run
    assert not L.slot(datetime(2026, 12, 7, 20, 30, tzinfo=timezone.utc), OPEN)[0]       # 15:30 New York: past it


def test_a_name_past_the_time_limit_is_listed_as_not_read():
    ticks = iter([NOW] + [NOW + timedelta(seconds=L.BUDGET_S + 1)] * 50)
    art = _run(clock=lambda: next(ticks))
    assert not art["candidates"] and art["not_shown"][0]["kind"] == "not_read"


def test_the_live_list_is_served_only_fresh_live_and_in_session():
    art = {"status": "live", "as_of_utc": NOW.isoformat()}
    assert L.is_fresh(art, NOW + timedelta(hours=2, minutes=59), True)[0]
    assert L.is_fresh(art, NOW + timedelta(hours=3, minutes=1), True) == (False, "the live list is 3.0 hours old (limit 3)")
    assert L.is_fresh(art, NOW, False) == (False, "the US session is not open")
    assert not L.is_fresh({**art, "status": "no live prices", "headline": "no live prices at 15:00 UTC"}, NOW, True)[0]
    assert L.is_fresh(None, NOW, True) == (False, "no live list has been published")


def test_the_tool_returns_the_live_list_when_fresh_and_the_nightly_one_labelled_otherwise(monkeypatch):
    from tradepro_strategies.mcp import tools as t
    nightly = {"candidates": [], "chain_capture_dates": ["2026-12-04"], "quote_sessions": ["2026-12-04"], "coverage": {}}
    live = {**_run(), "rule": {}}
    monkeypatch.setattr(t, "_get", lambda path, **k: {"artifact": live if "spread_candidates_live" in path else nightly})
    monkeypatch.setattr(t, "_spy_move_today", lambda: None)
    monkeypatch.setattr(t, "_live_spread_list", lambda now=None: (live, "live list"))
    out = t.spread_candidates()
    assert out["list"] == "live" and out["candidates"][0]["quote_time_utc"] and out["names_read"]
    monkeypatch.setattr(t, "_live_spread_list", lambda now=None: (None, "the US session is not open"))
    out = t.spread_candidates()
    assert out["list"] == "nightly" and out["live_list"] == "not served: the US session is not open"


def test_ready_and_close_names_are_read_first_and_the_trade_list_gets_only_unheld_live_quotes():
    picked, _ = L.pick_names(["CALM"], {"candidates": [{"symbol": "CAND"}]}, {}, first=["RDY", "CAND"])
    assert [p["symbol"] for p in picked] == ["RDY", "CAND", "CALM"] and picked[0]["why"] == "READY or CLOSE on the trade list"
    art = _run()
    live = art["trade_list"]["live"]
    assert live["session"] == SESSION and set(live["rows"]) == {"AAA", "OLD"} and live["spots"]["AAA"] == 100.0
    stored = [{"capture_date": "2026-12-04", "right": "P", "expiry": "2027-01-08", "strike": k, "bid": b, "ask": a}
              for k, (b, a) in LEGS.items()]
    assert _run(stored_of=lambda s: stored)["trade_list"]["live"]["rows"] == {}

    def boom(live):
        raise RuntimeError("down")
    art = _run(trade_list=boom)
    assert art["status"] == "live" and "trade list not rebuilt: RuntimeError: down" == art["trade_list_note"]


def test_names_the_owner_asked_for_are_read_before_every_other_group():
    nightly = {"coverage": {"owner_names": {"not_priced": [{"symbol": "DARK", "kind": "no_expiry"}]}},
               "candidates": [{"symbol": "CAND"}]}
    picked, left = L.pick_names(["DARK", "OWN"], nightly, {}, cap=4, first=["RDY", "ASK2"], asked=["ASK1", "ASK2"])
    assert [p["symbol"] for p in picked] == ["ASK1", "ASK2", "RDY", "DARK"]      # his order, then the usual order
    assert picked[0]["why"] == "asked for first" and picked[2]["why"] == "READY or CLOSE on the trade list"
    assert [p["symbol"] for p in left] == ["CAND", "OWN"]                        # the cap still lists the rest


def test_a_rate_limited_reply_waits_once_and_a_second_one_names_the_reason():
    """23 Dec 2026: after six names IBKR said 'Too Many Requests' and 36 of 45 names were not read."""
    limited = {"error": "secdef/search failed for AAA: <html><title>Too Many Requests</title>", "legs": []}
    calls, naps = [], []

    def once(sym, right, dte):
        calls.append((right, dte))
        return limited if len(calls) == 1 else _reply(right=right)
    rows, spot = L.live_quotes("AAA", SESSION, once, naps.append)
    assert naps == [L.RATE_WAIT_S] and rows and spot == 100.0            # waited once, then read every leg
    naps.clear()
    with pytest.raises(L.NoRow) as e:
        L.live_quotes("AAA", SESSION, lambda s, r, d: limited, naps.append)
    assert e.value.kind == "rate_limited" and naps == [L.RATE_WAIT_S]    # no third ask
    assert L.WORKERS == 1


def test_a_cold_reply_is_asked_again_even_when_it_carries_error_text():
    """Every chain reply names the strikes that are not listed, so error text is the usual case."""
    cold = {"spot": 100.0, "spotSource": "last", "error": "secdef/info failed for strike 140 right C: No Contracts retrieved",
            "legs": [{"strike": 108, "bid": None, "ask": None, "maturityDate": "20270108", "right": "C"}]}
    seen, naps = {}, []

    def read(sym, right, dte):
        seen[(right, dte)] = seen.get((right, dte), 0) + 1
        if right == "C" and seen[(right, dte)] == 1:
            return cold
        return dict(_reply(legs={108: (0.9, 1.0), 110: (0.4, 0.5)} if right == "C" else LEGS, right=right), error=cold["error"])
    rows, _ = L.live_quotes("AAA", SESSION, read, naps.append)
    calls = [r for r in rows if r["right"] == "C"]
    assert all(seen[k] == 2 for k in seen if k[0] == "C") and naps == [L.COLD_RETRY_S] * 2
    assert calls and all(r["bid"] and r["ask"] for r in calls)


# ── one rule for the run, and the retries (ONE_SIGNAL_V1; 29 Dec 2026) ─────


def _live(priced, asked, dark=False, at="2026-12-07T15:16:00+00:00"):
    art = {"status": "live", "as_of_utc": at, "headline": f"live at 15:16 UTC: 0 spreads pass on {asked} names read",
           "read": {"names_priced": priced, "names_asked": asked}, "trade_list": {"headline": f"list of {priced}"}}
    if dark:
        art["feed_went_dark"] = {"why": "dark"}
    return art


def _dark(at="2026-12-07T15:16:00+00:00"):
    return L.no_live_prices(datetime.fromisoformat(at), SESSION, "IBKR served no in-session price", 2)


def test_a_run_is_clean_only_when_nine_in_ten_names_were_priced():
    assert L.grade(_live(81, 90))["grade"] == "ok" and L.log_status(L.grade(_live(81, 90))) == "ok"
    g = L.grade(_live(80, 90))
    assert g["grade"] == "short" and "80 of 90 names priced" in g["why"] and L.log_status(g) == "warn"
    assert L.log_status(L.grade(_live(40, 90))) == "fail"                      # the 29 Dec run: logged ok at the time
    assert L.grade(_live(90, 90, dark=True))["grade"] == "short"
    assert L.grade(_live(0, 90))["grade"] == "failed" and L.grade(_dark())["grade"] == "failed"
    assert L.log_status(L.grade(_dark())) == "fail"


def test_under_three_quarters_priced_the_list_warns_that_it_cannot_say_nothing_today():
    art = L.mark(_live(40, 90), L.grade(_live(40, 90)), 4, None)
    assert art["warning"].startswith("WARNING: only 40 of 90 names have a live price") and "other 50 names were not checked" in art["warning"]
    assert "40 of 90 names priced" in art["headline"] and "not tried again: 4 tries made" in art["headline"]
    assert "warning" not in L.mark(_live(80, 90), L.grade(_live(80, 90)), 1, 5)
    failed = L.mark(_dark(), L.grade(_dark()), 4, None)
    assert failed["scan_failed"] and failed["headline"].startswith("scan failed at 15:16 UTC") and not failed["candidates"]
    assert "read_grade" in L.mark(_live(90, 90), L.grade(_live(90, 90)), 1, None)


def _retry(arts, minutes_per_run=0):
    t = [NOW]
    naps, published = [], []
    arts = iter(arts)

    def run_once(n):
        t[0] += timedelta(minutes=minutes_per_run)
        return next(arts)

    def sleep(s):
        naps.append(s)
        t[0] += timedelta(seconds=s)

    out = L.run_with_retries(run_once, lambda a: published.append(dict(a)), sleep=sleep, clock=lambda: t[0])
    return out, naps, published


def test_a_clean_run_is_published_once_and_not_tried_again():
    (art, g, tries), naps, published = _retry([_live(88, 90)])
    assert tries == 1 and not naps and len(published) == 1 and g["grade"] == "ok" and "trade_list" in published[0]


def test_a_short_run_is_published_then_tried_again_after_5_15_and_30_minutes():
    (art, g, tries), naps, published = _retry([_live(40, 90), _dark(), _live(60, 90), _live(66, 90)])
    assert naps == [300, 900, 1800] and tries == 4
    assert "trying again in 5 minutes" in published[0]["headline"] and published[0]["read_grade"]["priced"] == 40
    # the dark retry never replaced the 40-name list
    assert published[1]["read_grade"]["priced"] == 40 and "trying again in 15 minutes" in published[1]["headline"]
    assert art["read_grade"]["priced"] == 66 and "not tried again: 4 tries made" in art["headline"] and art["warning"]
    assert [("trade_list" in p) for p in published] == [True, False, True, True]     # each list goes out once


def test_retries_stop_as_soon_as_a_run_is_clean():
    (art, g, tries), naps, published = _retry([_dark(), _live(85, 90)])
    assert naps == [300] and tries == 2 and g["grade"] == "ok" and "scan_failed" not in art
    assert published[0]["scan_failed"] and "trying again in 5 minutes" in published[0]["headline"]


def test_four_dark_tries_end_as_scan_failed_with_the_reason():
    (art, g, tries), naps, _ = _retry([_dark()] * 4)
    assert tries == 4 and art["scan_failed"] and "IBKR served no in-session price" in art["headline"] and not art["candidates"]


def test_no_retry_starts_when_the_next_scheduled_run_is_near():
    (art, g, tries), naps, _ = _retry([_live(40, 90)] * 4, minutes_per_run=25)
    # tries end at 25, 55 and 95 minutes: a 30-minute wait after the third would pass the 75-minute window
    assert naps == [300, 900] and tries == 3 and "not tried again: 3 tries made" in art["headline"]


def test_a_skipped_first_run_publishes_nothing():
    (art, g, tries), naps, published = _retry([{"status": "skipped", "headline": "no run"}])
    assert art["status"] == "skipped" and g is None and not published
