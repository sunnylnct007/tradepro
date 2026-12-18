"""How old is the live book, counted in sessions, and is it behind.

The live book is IBKR's end-of-day statement, so it is always the last
close at best. That is normal. What is NOT normal is a statement that should
have arrived and did not: on 18 Dec 2026 every live-book tool served the
15 Dec close for two more sessions with the date in a field nobody reads,
while IBKR was refusing the download. The owner traded on it.

So every answer built from the book carries the same block, and when a
statement was missed the HEADLINE says STALE — first field, not a footnote.

Pure: a date and a clock in, a dict out.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

# IBKR has the statement for a session ready by the UK morning; the first
# scheduled read is 07:20 UTC. From 08:00 UTC the day after a session, that
# session's statement is owed.
STATEMENT_OWED_HOUR_UTC = 8
# The US close in UTC, winter or summer, is no later than 21:00.
CLOSE_HOUR_UTC = 21


def _is_session(d: date) -> bool:
    try:
        from .bar_cache.asset_classes.us_etf import UsEtfPlugin
        return bool(UsEtfPlugin._is_session(d))
    except Exception:  # noqa: BLE001 — no calendar: weekdays, which only ever over-counts a holiday
        return d.weekday() < 5


def _sessions_after(start: date, end: date) -> list[date]:
    out, d = [], start + timedelta(days=1)
    while d <= end:
        if _is_session(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def book_age(report_date, now_utc: datetime | None = None) -> dict:
    """`report_date`: the statement's date (YYYY-MM-DD or a date), or None.

    age_sessions     US sessions that have CLOSED since the statement — trades
                     in those sessions are not in the book.
    missed_statements statements that should have arrived by now and have not.
    stale            True when at least one statement was missed, or the date
                     is unknown. Unknown is never "fresh".
    """
    now = now_utc or datetime.now(timezone.utc)
    try:
        rd = report_date if isinstance(report_date, date) and not isinstance(report_date, datetime) \
            else date.fromisoformat(str(report_date)[:10])
    except (TypeError, ValueError):
        return {"report_date": None, "age_sessions": None, "missed_statements": None, "stale": True,
                "headline": "STALE — the live book carries no statement date, so its age cannot be known. "
                            "Check holdings in IBKR before acting on it."}

    today = now.date()
    closed = [d for d in _sessions_after(rd, today)
              if d < today or now.hour >= CLOSE_HOUR_UTC]
    owed_through = today - timedelta(days=1 if now.hour >= STATEMENT_OWED_HOUR_UTC else 2)
    missed = _sessions_after(rd, owed_through)
    stale = bool(missed)
    if stale:
        headline = (f"STALE — holdings are from the close of {rd.isoformat()}; "
                    f"{len(missed)} later statement(s) did not arrive ({', '.join(d.isoformat() for d in missed)}). "
                    f"Trades since {rd.isoformat()} are NOT shown. Check holdings in IBKR before acting on this.")
    elif closed:
        headline = (f"Holdings are from the close of {rd.isoformat()}; the session of "
                    f"{closed[-1].isoformat()} has closed since and its statement is not due yet.")
    else:
        headline = f"Holdings are from the close of {rd.isoformat()}, the latest statement due."
    return {"report_date": rd.isoformat(), "age_sessions": len(closed), "missed_statements": len(missed),
            "stale": stale, "headline": headline}
