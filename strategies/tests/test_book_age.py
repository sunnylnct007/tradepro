"""The live book's age in sessions, and the STALE headline (18 Dec 2026)."""
from __future__ import annotations

from datetime import datetime, timezone

from tradepro_strategies.book_age import book_age
from tradepro_strategies.cli import live_risk as LR
from tradepro_strategies.mcp import tools as T


def at(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


def test_the_18_dec_case_reads_stale_with_two_missed_statements():
    a = book_age("2026-12-15", at("2026-12-18T14:06"))
    assert a["stale"] is True and a["missed_statements"] == 2 and a["age_sessions"] == 2
    assert a["headline"].startswith("STALE") and "2026-12-16" in a["headline"] and "2026-12-17" in a["headline"]


def test_last_nights_statement_in_the_session_is_not_stale():
    a = book_age("2026-12-17", at("2026-12-18T14:06"))
    assert a["stale"] is False and a["missed_statements"] == 0 and a["age_sessions"] == 0


def test_after_the_close_and_before_the_statement_is_due_it_is_aged_not_stale():
    a = book_age("2026-12-17", at("2026-12-18T22:30"))
    assert a["stale"] is False and a["age_sessions"] == 1
    early = book_age("2026-12-17", at("2026-12-19T06:00"))
    assert early["stale"] is False


def test_the_morning_after_a_missed_statement_is_stale():
    assert book_age("2026-12-16", at("2026-12-18T08:30"))["stale"] is True


def test_a_weekend_misses_nothing():
    a = book_age("2026-12-18", at("2026-12-21T12:00"))   # Friday's statement, read Monday midday
    assert a["stale"] is False and a["age_sessions"] == 0


def test_an_unknown_date_is_never_fresh():
    for bad in (None, "", "not a date"):
        a = book_age(bad, at("2026-12-18T14:06"))
        assert a["stale"] is True and a["headline"].startswith("STALE")


def test_every_live_book_tool_leads_with_the_headline(monkeypatch):
    art = {"report_date": "2000-01-03", "as_of_utc": "x", "exposure": {"legs": []}, "put_book": {"rows": []},
           "stress": {"a": 1}, "covered_calls": {"a": 1}}
    monkeypatch.setattr(T, "_get", lambda path, *a, **k: {"artifact": art})
    for fn in (T.live_book_exposure, T.put_book, T.fomc_stress, T.covered_calls):
        out = fn()
        assert list(out)[0] == "headline", fn.__name__
        assert out["stale"] is True and out["headline"].startswith("STALE"), fn.__name__


def test_the_failure_mail_names_the_fix_for_a_refused_token_and_no_holdings():
    subject, body = LR.failure_text("IBKR Flex error 1025: Too many failed attempts.")
    assert "NOT refreshed" in subject and "new Flex Web Service token" in body and "STALE" in body
    _, other = LR.failure_text("SendRequest unreachable")
    assert "new Flex Web Service token" not in other
