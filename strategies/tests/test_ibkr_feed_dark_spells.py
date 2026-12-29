"""Dark spells of the IBKR paper feed, read from the health check's run log (29 Dec 2026)."""
from tradepro_strategies.mcp import tools as t

DARK = "auth VALID but snapshot DARK (SPY served no last/IV after warm-up retry)"


def _row(hhmm, status, error=None):
    return {"kind": "probe", "status": status, "error": error, "summary": None, "finished_at_utc": f"2026-12-28T{hhmm}:00Z"}


def test_a_spell_runs_from_the_first_dark_check_to_the_next_good_one():
    rows = [_row("17:45", "ok"), _row("18:15", "degraded", DARK), _row("18:00", "ok"), _row("18:30", "degraded", DARK), _row("18:45", "ok")]
    (s,) = t.dark_spells(rows)                                   # rows in any order
    assert s["last_ok_before_utc"].endswith("18:00:00Z") and s["first_dark_check_utc"].endswith("18:15:00Z")
    assert s["first_ok_after_utc"].endswith("18:45:00Z") and s["checks_dark"] == 2 and s["minutes_at_least"] == 30
    assert s["ended_by"] == "a good check"


def test_a_check_that_failed_another_way_does_not_end_a_spell():
    rows = [_row("18:00", "ok"), _row("18:15", "degraded", DARK), _row("18:30", "fail", "No valid lb criteria 401"),
            _row("18:45", "degraded", DARK), _row("19:00", "ok")]
    (s,) = t.dark_spells(rows)
    assert s["checks_dark"] == 2 and s["checks_failed_another_way"] == 1 and s["minutes_at_least"] == 45


def test_a_spell_still_dark_at_the_close_or_at_the_last_check_says_so():
    (s,) = t.dark_spells([_row("20:30", "ok"), _row("20:45", "degraded", DARK), _row("21:15", "closed")])
    assert s["first_ok_after_utc"] is None and s["ended_by"].startswith("the market closing")
    (s,) = t.dark_spells([_row("18:00", "degraded", DARK)])
    assert s["ended_by"] == "still dark at the last check" and s["last_ok_before_utc"] is None


def test_a_failed_check_alone_is_not_a_dark_spell():
    assert t.dark_spells([_row("18:00", "ok"), _row("18:15", "fail", "401"), _row("18:30", "ok")]) == []


# ── one rule for a job that reads prices ──────────────────────────────────


def test_a_job_is_ok_only_when_it_got_nine_tenths_of_what_it_asked_for():
    from tradepro_strategies.cli.paper_spread_book import marks_grade
    from tradepro_strategies.run_log import graded
    assert graded(58, 64, "open spreads marked") == ("ok", None)
    assert graded(50, 64, "open spreads marked")[0] == "warn" and graded(30, 64, "x")[0] == "fail"
    assert graded(0, 0, "x") == ("ok", None)
    assert marks_grade("2026-12-28: entered 32, marks 58 ok / 6 missing, exits 10, skipped 105", graded) == ("ok", None)
    status, why = marks_grade("2026-12-28: entered 0, marks 20 ok / 44 missing, exits 0, skipped 0", graded)
    assert status == "fail" and why.startswith("20 of 64 open spreads marked")
    assert marks_grade("board only", graded) == ("ok", None)
