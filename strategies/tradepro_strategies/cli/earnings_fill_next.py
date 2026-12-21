"""Fill the next earnings date for names the calendar has none for.

    python -m tradepro_strategies.cli.earnings_fill_next GOOGL QCOM PANW
    python -m tradepro_strategies.cli.earnings_fill_next --dry-run GOOGL

The nightly harvest (Finnhub) carries a date only once it is close and listed.
A name whose next report is further out has no row, and every reader falls back
to "13 weeks after the last report". This asks a second source (Yahoo's
calendar) for the next date and stores it as source `yahoo_estimate`: a
projected date, shown as an estimate everywhere (events.is_estimate_source).
When the harvest later stores the confirmed date, the calendar serves that one.

IBKR's earnings insights were tried first (21 Dec 2026): they exist only as a
preview close to the report, so they return nothing for a date weeks away.
"""
from __future__ import annotations

import argparse
from datetime import date, timedelta

import requests

SOURCE = "yahoo_estimate"
HORIZON_DAYS = 150


def next_date(calendar: dict | None, today: date) -> date | None:
    """The first date in Yahoo's 'Earnings Date' on or after today, inside the horizon."""
    raw = (calendar or {}).get("Earnings Date") if isinstance(calendar, dict) else None
    days = sorted(d for d in (raw if isinstance(raw, (list, tuple)) else [raw]) if isinstance(d, date))
    return next((d for d in days if today <= d <= today + timedelta(days=HORIZON_DAYS)), None)


def has_upcoming(events: list[dict], today: date) -> bool:
    return any(str(e.get("report_date"))[:10] >= today.isoformat() for e in events or [])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("symbols", nargs="+")
    ap.add_argument("--dry-run", action="store_true", help="show what would be stored; write nothing")
    a = ap.parse_args(argv)
    from .push_to_api import load_credentials
    base, token = load_credentials()
    base, h = base.rstrip("/"), ({"Authorization": f"Bearer {token}"} if token else {})
    import yfinance as yf
    today, rows, worst = date.today(), [], 0
    for sym in dict.fromkeys(s.upper() for s in a.symbols):
        try:
            r = requests.get(f"{base}/api/earnings-calendar/{sym}", params={"back": 1, "ahead": HORIZON_DAYS}, headers=h, timeout=20)
            r.raise_for_status()
            if has_upcoming(r.json().get("events") or [], today):
                print(f"{sym}: the calendar already has an upcoming date; left alone")
                continue
            d = next_date(yf.Ticker(sym).calendar, today)
        except Exception as exc:  # noqa: BLE001 — named, and the name stays a gap
            print(f"{sym}: NOT FILLED ({type(exc).__name__}: {str(exc)[:80]})")
            worst = 1
            continue
        if not d:
            print(f"{sym}: NOT FILLED (Yahoo has no date in the next {HORIZON_DAYS} days)")
            worst = 1
            continue
        print(f"{sym}: {d.isoformat()} (estimate, Yahoo)")
        rows.append({"symbol": sym, "reportDate": d.isoformat(), "session": None, "source": SOURCE})
    if rows and not a.dry_run:
        r = requests.post(f"{base}/api/earnings-calendar/", headers=h, json={"rows": rows}, timeout=60)
        r.raise_for_status()
        print(f"stored {len(rows)} estimated date(s) as source {SOURCE}")
    elif a.dry_run:
        print("dry run: nothing written")
    return worst


if __name__ == "__main__":
    raise SystemExit(main())
