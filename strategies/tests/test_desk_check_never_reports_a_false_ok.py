"""The desk check may only say OK on positive evidence.

Owner, 19 Sep 2026: *"how come we are having continuus issues"*. The answer
was that he was the monitoring — every defect that fortnight surfaced because
he asked, not because anything reported it. This file is the detector that
should have existed, and these tests exist because the detector is worthless
if it can itself print a green tick over a failure.

That is not hypothetical: the FIRST draft of desk_check printed

    [ok  ] Execution · ichimoku_equity_ibkr: 48 orders · 9 reached the broker
           · 6 filled · exits 3/27

— OK beside 24 exits that never left the OMS. The rule "not zero" is not the
same as "healthy", and the whole system had already been failing that way for
weeks.
"""
import pytest

from tradepro_strategies.cli import desk_check as dc
from tradepro_strategies.cli.desk_check import (
    BROKEN, OK, UNKNOWN, WARN, Check, verdict_of,
)


def _order(sid, side, state, broker_id):
    return {"strategyId": sid, "side": side, "state": state,
            "brokerOrderId": broker_id}


def _exec_checks(monkeypatch, orders):
    monkeypatch.setattr(dc, "_get", lambda *a, **k: orders)
    monkeypatch.setattr(dc, "LIVE_STRATEGIES", ("s1",))
    return dc.check_execution("http://x", None)


# ── the false-OK this file exists to prevent ──────────────────────────────
def test_a_lane_losing_most_of_its_orders_is_not_OK(monkeypatch):
    """The real ichimoku_equity_ibkr shape on 19 Sep: 48 orders, 9 reached
    the broker, 6 filled, exits 3/27. Some exits DO fill, so the BROKEN rule
    does not catch it — and the first draft printed OK over 24 lost exits."""
    orders = ([_order("s1", "SELL", "FILLED", "b")] * 3
              + [_order("s1", "SELL", "CANCELLED", None)] * 24
              + [_order("s1", "BUY", "FILLED", "b")] * 6
              + [_order("s1", "BUY", "CANCELLED", None)] * 15)
    (c,) = _exec_checks(monkeypatch, orders)
    assert c.status == WARN, f"expected WARN, got {c.status}: {c.detail}"
    assert "48 orders" in c.detail and "9 reached the broker" in c.detail
    assert "exits 3/27" in c.detail
    assert "19% of orders reached the broker" in c.fix


def test_nothing_reaching_the_broker_is_BROKEN(monkeypatch):
    orders = [_order("s1", "BUY", "CANCELLED", None)] * 20
    (c,) = _exec_checks(monkeypatch, orders)
    assert c.status == BROKEN
    assert "NOTHING has ever reached the broker" in c.detail


def test_entries_filling_while_exits_never_do_is_BROKEN(monkeypatch):
    """The swing shape: it can OPEN a position and never CLOSE one."""
    orders = ([_order("s1", "BUY", "FILLED", "b1")] * 12
              + [_order("s1", "SELL", "CANCELLED", None)] * 47)
    (c,) = _exec_checks(monkeypatch, orders)
    assert c.status == BROKEN
    assert "never CLOSED one" in c.fix


def test_a_healthy_lane_is_OK_and_states_its_numbers(monkeypatch):
    orders = ([_order("s1", "BUY", "FILLED", "b1")] * 41
              + [_order("s1", "SELL", "FILLED", "b2")] * 30)
    (c,) = _exec_checks(monkeypatch, orders)
    assert c.status == OK
    assert "71 orders" in c.detail and "exits 30/30" in c.detail


def test_no_orders_at_all_is_UNKNOWN_not_OK(monkeypatch):
    """An absence is not evidence of health."""
    (c,) = _exec_checks(monkeypatch, [])
    assert c.status == UNKNOWN


def test_an_unreadable_oms_is_UNKNOWN_not_OK(monkeypatch):
    def _boom(*a, **k):
        raise ConnectionError("oms down")
    monkeypatch.setattr(dc, "_get", _boom)
    (c,) = dc.check_execution("http://x", None)
    assert c.status == UNKNOWN


# ── boards ────────────────────────────────────────────────────────────────
def test_a_stale_board_is_BROKEN_and_says_do_not_trade(monkeypatch):
    monkeypatch.setattr(dc, "BOARDS", {"wheel": ("Wheel", 30)})
    monkeypatch.setattr(dc, "_get", lambda *a, **k: {
        "asOfUtc": "2026-09-17T16:00:00Z",
        "artifact": {"candidates_v2": [{"eligible": True}] * 13}})
    monkeypatch.setattr(dc, "_hours_since", lambda _: 54.0)
    (c,) = dc.check_boards("http://x", None)
    assert c.status == BROKEN
    assert "54h old" in c.detail and "13 marked eligible" in c.detail
    assert "DO NOT TRADE" in c.fix


def test_a_board_with_no_timestamp_is_UNKNOWN(monkeypatch):
    """Unknowable age must never render as fresh."""
    monkeypatch.setattr(dc, "BOARDS", {"wheel": ("Wheel", 30)})
    monkeypatch.setattr(dc, "_get", lambda *a, **k: {"artifact": {}})
    (c,) = dc.check_boards("http://x", None)
    assert c.status == UNKNOWN


# ── jobs ──────────────────────────────────────────────────────────────────
def test_a_job_exiting_nonzero_is_BROKEN(monkeypatch):
    """The --strangle-dte breakage: exit 2, every run, for two days."""
    monkeypatch.setattr(dc, "SCHEDULED_JOBS", ("com.tradepro.option-chain-capture",))
    monkeypatch.setattr(dc.subprocess, "run", lambda *a, **k: type(
        "R", (), {"stdout": "-\t2\tcom.tradepro.option-chain-capture\n"})())
    (c,) = dc.check_jobs()
    assert c.status == BROKEN
    assert "exited 2" in c.detail


def test_a_job_that_is_not_scheduled_at_all_is_UNKNOWN(monkeypatch):
    monkeypatch.setattr(dc, "SCHEDULED_JOBS", ("com.tradepro.missing",))
    monkeypatch.setattr(dc.subprocess, "run",
                        lambda *a, **k: type("R", (), {"stdout": ""})())
    (c,) = dc.check_jobs()
    assert c.status == UNKNOWN
    assert "not scheduled at all" in c.detail


def test_a_job_exiting_zero_is_OK(monkeypatch):
    monkeypatch.setattr(dc, "SCHEDULED_JOBS", ("com.tradepro.trade-alerts",))
    monkeypatch.setattr(dc.subprocess, "run", lambda *a, **k: type(
        "R", (), {"stdout": "123\t0\tcom.tradepro.trade-alerts\n"})())
    (c,) = dc.check_jobs()
    assert c.status == OK


# ── the harness itself ────────────────────────────────────────────────────
def test_a_check_that_crashes_becomes_UNKNOWN_rather_than_vanishing(monkeypatch):
    """A lane that disappears from the report looks fine by absence."""
    def _boom(*a, **k):
        raise RuntimeError("kaboom")
    monkeypatch.setattr(dc, "check_data", _boom)
    monkeypatch.setattr(dc, "check_boards", lambda *a, **k: [])
    monkeypatch.setattr(dc, "check_live_book", lambda *a, **k: [])
    monkeypatch.setattr(dc, "check_execution", lambda *a, **k: [])
    monkeypatch.setattr(dc, "check_jobs", lambda: [])
    monkeypatch.setattr(dc, "check_broker_agrees", lambda *a, **k: [])
    monkeypatch.setattr(dc, "check_round_trips", lambda *a, **k: [])
    monkeypatch.setattr(dc, "check_option_legs_vs_book", lambda *a, **k: [])
    # Added 4 Oct 2026 with the checks themselves. A test that stubs "all the
    # checks" silently stops doing that the moment a check is added — this one
    # went red immediately, which is the behaviour we want from it.
    monkeypatch.setattr(dc, "check_golden_store", lambda *a, **k: [])
    monkeypatch.setattr(dc, "check_code_version", lambda *a, **k: [])
    monkeypatch.setattr(dc, "check_deployed_api", lambda *a, **k: [])
    monkeypatch.setattr(dc, "check_lane_locations", lambda *a, **k: [])
    # Added 21 Oct 2026 with check_lane_schedules, for the reason stated just
    # above: this test went red the moment that check existed, which is exactly
    # what it is for. It also reads the real filesystem, so leaving it unstubbed
    # would make this assertion depend on the machine it runs on.
    monkeypatch.setattr(dc, "check_lane_schedules", lambda *a, **k: [])
    monkeypatch.setattr(dc, "check_host_power", lambda *a, **k: [])
    # Added 24 Dec 2026 with check_decisions: it reads the network.
    monkeypatch.setattr(dc, "check_decisions", lambda *a, **k: [])
    checks = dc.run_checks("http://x", None)
    assert [c.status for c in checks] == [UNKNOWN]
    assert "kaboom" in checks[0].detail


@pytest.mark.parametrize("statuses,expected_prefix", [
    ([OK, OK], "USABLE —"),
    ([OK, WARN], "USABLE WITH CAVEATS"),
    ([OK, UNKNOWN], "UNVERIFIED"),
])
def test_the_worst_status_decides_the_verdict(statuses, expected_prefix):
    checks = [Check("l", s, "d") for s in statuses]
    assert verdict_of(checks).startswith(expected_prefix)


# ── the verdict must name what is broken, not condemn everything ─────────
def test_a_stale_feed_does_not_tell_the_owner_to_stop_trading():
    """21 Sep: one intraday feed was stale and the mail read 'do not trade
    from these boards' — while all four boards were fresh and every execution
    lane and job was fine. An instruction that overstates its cause gets
    ignored, and then the night it means it, it is ignored too."""
    v = verdict_of([Check("Data · bars_5m", BROKEN, "stale"),
                    Check("Board · Swing", OK, "0h old")])
    assert v.startswith("BOARDS USABLE")
    assert "do not trade" not in v
    assert "plumbing" in v


def test_a_stale_BOARD_does_tell_the_owner_to_stop():
    v = verdict_of([Check("Board · Wheel (put selling)", BROKEN, "72h old")])
    assert v.startswith("BROKEN — do not trade")


def test_broken_execution_is_called_out_as_execution():
    """The boards can be perfect while orders never reach the broker — that is
    a different failure and deserves a different sentence."""
    v = verdict_of([Check("Execution · swing", BROKEN, "nothing reached"),
                    Check("Board · Swing", OK, "0h")])
    assert v.startswith("EXECUTION BROKEN")


def test_a_broker_oms_divergence_counts_as_execution_broken():
    v = verdict_of([Check("Broker vs OMS · swing", BROKEN, "732 shares apart")])
    assert v.startswith("EXECUTION BROKEN")


def test_a_broken_board_outranks_a_broken_feed():
    v = verdict_of([Check("Data · bars_5m", BROKEN, "stale"),
                    Check("Board · Wheel", BROKEN, "72h old")])
    assert v.startswith("BROKEN — do not trade")


def test_unknown_counts_as_bad_so_it_cannot_be_ignored():
    assert Check("l", UNKNOWN, "d").bad is True
    assert Check("l", BROKEN, "d").bad is True
    assert Check("l", OK, "d").bad is False


def test_every_failing_line_carries_a_number():
    """A warning without its number is a mood, not a warning."""
    import re
    checks = [Check("Board", BROKEN, "54h old (limit 30h) — 82 rows"),
              Check("Job", BROKEN, "last run exited 2")]
    for c in checks:
        assert re.search(r"\d", c.detail), f"no number in: {c.detail}"


# ── the data verdict must follow the COUNT, not the wording ───────────────
@pytest.mark.parametrize("verdict,usable,total,expected", [
    # The regression: every dataset good, new wording, reported as a WARNING.
    ("ALL DATA CURRENT", 6, 6, OK),
    ("USABLE", 7, 7, OK),
    ("USABLE WITH GAPS", 6, 7, WARN),
    ("DEGRADED — CHECK BEFORE TRADING", 5, 7, BROKEN),
    # An unparseable report is not a pass.
    ("", None, None, UNKNOWN),
])
def test_the_data_verdict_follows_the_count_not_the_sentence(
        monkeypatch, verdict, usable, total, expected):
    monkeypatch.setattr(dc, "_get", lambda *a, **k: {
        "verdict": verdict, "usable": usable, "total": total, "datasets": []})
    (c,) = dc.check_data("http://x", None)
    assert c.status == expected, f"{verdict!r} {usable}/{total} → {c.status}"


def test_a_perfect_report_carries_no_call_to_action():
    """'see the per-dataset lines below' on a 6/6 result sends the reader
    hunting for a problem that does not exist."""
    import types
    fake = {"verdict": "ALL DATA CURRENT", "usable": 6, "total": 6, "datasets": []}
    orig = dc._get
    dc._get = lambda *a, **k: fake
    try:
        (c,) = dc.check_data("http://x", None)
    finally:
        dc._get = orig
    assert c.status == OK
    assert c.fix == ""


# ── a second lane that places options (8 Nov 2026) ────────────────────────
#
# check_option_legs_vs_book knew ONE record source — the strangle decision
# log — which was right when written and wrong the moment the autobooker
# placed twenty spreads. Forty legs were reported as orphans on every
# dashboard load: "the broker holds a position the desk has no record of
# opening ... nothing will ever close it".
#
# They WERE orphans (the autobooker posted to an endpoint that 404s), but a
# check satisfiable by only one lane cries wolf as soon as a second exists,
# and a banner that is always red is one nobody reads.

def test_the_check_reads_the_autobook_record_too():
    import inspect
    from tradepro_strategies.cli import desk_check as d
    src = inspect.getsource(d.check_option_legs_vs_book)
    assert "options-autobook" in src, (
        "a leg the autobooker recorded placing must not be reported as an "
        "orphan — that alarm is structural, not a finding")


def test_an_absent_autobook_record_is_not_a_claim():
    # Not finding the record must never VOUCH for a leg. An orphan with no
    # record is exactly what this check exists to surface.
    import inspect
    from tradepro_strategies.cli import desk_check as d
    src = inspect.getsource(d.check_option_legs_vs_book)
    i = src.index("options-autobook")
    assert "except Exception" in src[i:i + 500]
    assert "absent record is not a claim" in src[i - 400:i + 500]


def test_a_working_exit_with_dead_duplicates_is_not_a_broken_lane(monkeypatch):
    """25 Nov 2026: AMD's stop exit SUBMITTED (broker id, PreSubmitted for the
    next session) + two later duplicates superseded/rejected. The check read
    "exits 0/2 — never CLOSED one". A working exit is placed, not failed; a
    superseded or operator-rejected duplicate was never an attempt."""
    sub = dict(_order("s1", "SELL", "SUBMITTED", "125427032"), symbol="AMD_US_EQ")
    dup1 = dict(_order("s1", "SELL", "CANCELLED", None), symbol="AMD_US_EQ", cancelledReason="superseded by newer order")
    dup2 = dict(_order("s1", "SELL", "REJECTED", None), symbol="AMD_US_EQ", cancelledReason="duplicate of SUBMITTED 72b0c1bf")
    orders = [_order("s1", "BUY", "FILLED", "b")] * 10 + [sub, dup1, dup2]
    (c,) = _exec_checks(monkeypatch, orders)
    assert c.status == OK, f"{c.status}: {c.detail} / {c.fix}"
    assert "11 orders" in c.detail and "exits 0/1" in c.detail
    assert "1 working at the broker" in c.detail


def test_a_dead_exit_that_was_a_real_attempt_still_counts(monkeypatch):
    """Only superseded/duplicate rows are discounted — an exit the router lost
    (no broker id, our own short error code) is still a miss."""
    lost = dict(_order("s1", "SELL", "CANCELLED", None), cancelledReason="expired_no_broker_ack")
    orders = [_order("s1", "BUY", "FILLED", "b")] * 10 + [lost]
    (c,) = _exec_checks(monkeypatch, orders)
    assert c.status == BROKEN and "never CLOSED one" in c.fix


def test_a_superseded_row_with_no_working_sibling_is_still_a_miss(monkeypatch):
    sup = dict(_order("s1", "SELL", "CANCELLED", None), symbol="X", cancelledReason="superseded by newer order")
    orders = [_order("s1", "BUY", "FILLED", "b")] * 5 + [sup] * 3
    (c,) = _exec_checks(monkeypatch, orders)
    assert c.status == BROKEN and "exits 0/3" in c.detail


def test_an_operator_rejected_sell_with_no_reason_on_the_row_is_still_a_duplicate(monkeypatch):
    """RejectAsync stores the reason in the order's event, not cancelledReason;
    the row reads REJECTED with an empty reason. Beside a working SELL for the
    same name it is the same exit again, not a lost order."""
    import datetime as _dt
    now = _dt.datetime.now(_dt.UTC)
    sub = dict(_order("s1", "SELL", "SUBMITTED", "125427032"), symbol="AMD_US_EQ",
               createdAtUtc=(now - _dt.timedelta(hours=3)).isoformat())
    dup = dict(_order("s1", "SELL", "REJECTED", None), symbol="AMD_US_EQ", cancelledReason="",
               createdAtUtc=(now - _dt.timedelta(hours=2)).isoformat())
    orders = [_order("s1", "BUY", "FILLED", "b")] * 10 + [sub, dup, dict(dup, createdAtUtc=(now - _dt.timedelta(hours=1)).isoformat())]
    (c,) = _exec_checks(monkeypatch, orders)
    assert c.status == OK, f"{c.status}: {c.detail}"
    assert "11 orders" in c.detail and "exits 0/1" in c.detail


def test_a_dead_BUY_beside_a_filled_buy_is_not_discounted(monkeypatch):
    """Only sells get the structural reading: a second buy can be a real
    (failed) re-entry."""
    ok = dict(_order("s1", "BUY", "FILLED", "b"), symbol="X")
    lost = dict(_order("s1", "BUY", "CANCELLED", None), symbol="X", cancelledReason="")
    orders = [ok] * 2 + [lost] * 8
    (c,) = _exec_checks(monkeypatch, orders)
    assert c.status == WARN and "10 orders" in c.detail


def test_a_lost_sell_raised_BEFORE_the_one_that_filled_is_still_a_miss(monkeypatch):
    # Relative timestamps: a hardcoded date aged out of the 7-day window two
    # days after this test was written (27 Nov 2026).
    import datetime as _dt
    now = _dt.datetime.now(_dt.UTC)
    lost = dict(_order("s1", "SELL", "CANCELLED", None), symbol="X", cancelledReason="",
                createdAtUtc=(now - _dt.timedelta(days=2)).isoformat())
    done = dict(_order("s1", "SELL", "FILLED", "b"), symbol="X",
                createdAtUtc=(now - _dt.timedelta(days=1)).isoformat())
    orders = [_order("s1", "BUY", "FILLED", "b")] * 2 + [lost] * 6 + [done]
    (c,) = _exec_checks(monkeypatch, orders)
    assert c.status == WARN and "exits 1/7" in c.detail
