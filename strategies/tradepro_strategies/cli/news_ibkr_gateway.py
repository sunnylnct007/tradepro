"""Read IBKR headlines for the candidate names over the Gateway and store them (NEWS_IBKR_V1 route B).

The Web API does not serve per-name headlines on the paper session; the Gateway
does. Both use the one paper login, and whichever logs in last disconnects the
other, so this job takes the login for a few minutes BEFORE THE OPEN:

  1. refuse to run while the US session is open (the paper lanes need the login);
  2. ask the API to stand down for a fixed number of minutes (a timed pause that
     ends by itself, so a crash here cannot leave the API paused);
  3. if no Gateway is running and IBC is installed, start the Gateway through
     IBC (it signs in and answers the dialogs); connect with the read-only
     client id, retrying while the Gateway signs in;
  4. list the news providers the login gets (never hard-coded), read each name;
  5. push the headlines to the API store;
  6. close a Gateway this job started, and hand the login back (always, also
     on failure).

It sends no orders and reads no positions: the socket handshake is the raw one,
which asks IBKR for nothing but the connection.
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

CLIENT_ID = 19                      # docs/IBKR_SESSION_TOPOLOGY.md
NY = ZoneInfo("America/New_York")
_TAG = re.compile(r"^\{([^{}]*)\}")
_PART = re.compile(r"\s*-\s*(\d+)\s*-\s*$")


def session_block(now_utc: datetime, before_min: int = 45, after_min: int = 10) -> str | None:
    """Why the login may not be taken now, or None. Blocked from `before_min`
    before the US open to `after_min` after the close, on weekdays. Holidays
    are not known here: a run on a holiday is merely refused when it need not be."""
    ny = now_utc.astimezone(NY)
    if ny.weekday() >= 5:
        return None
    start = datetime.combine(ny.date(), dtime(9, 30), NY) - timedelta(minutes=before_min)
    end = datetime.combine(ny.date(), dtime(16, 0), NY) + timedelta(minutes=after_min)
    if start <= ny < end:
        return (f"the US session window is open ({start.astimezone(timezone.utc):%H:%M}-"
                f"{end.astimezone(timezone.utc):%H:%M} UTC): the paper lanes hold the IBKR login")
    return None


# Owner, 23 Dec 2026: "we can interrupt the api if needed for a short while" to
# fetch news during the session. So a read MAY run mid-session, but never near
# the open or the close, when the paper lanes place and close orders, and never
# on top of a timed job that needs the API (the spread candidates' live runs).
INTRADAY_EDGE_MIN = 45
INTRADAY_BUSY_NY = ("10:00", "13:00")
INTRADAY_BUSY_MIN = 10
INTRADAY_LEASE_MIN = 6


def read_block(now_utc: datetime, intraday: bool = False) -> str | None:
    """Why the login may not be taken now, or None. Outside the US session
    window this is `session_block`. Inside it, a read is refused unless
    `intraday` is set, and then still refused within INTRADAY_EDGE_MIN of the
    open or the close and within INTRADAY_BUSY_MIN of a busy time."""
    why = session_block(now_utc)
    if why is None or not intraday:
        return why
    ny = now_utc.astimezone(NY)
    open_, close = datetime.combine(ny.date(), dtime(9, 30), NY), datetime.combine(ny.date(), dtime(16, 0), NY)
    first, last = open_ + timedelta(minutes=INTRADAY_EDGE_MIN), close - timedelta(minutes=INTRADAY_EDGE_MIN)
    if not first <= ny <= last:
        return (f"too close to the US open or close: a mid-session read is allowed only "
                f"{first.astimezone(timezone.utc):%H:%M}-{last.astimezone(timezone.utc):%H:%M} UTC")
    for hhmm in INTRADAY_BUSY_NY:
        h, m = (int(x) for x in hhmm.split(":"))
        busy = datetime.combine(ny.date(), dtime(h, m), NY)
        if abs((ny - busy).total_seconds()) <= INTRADAY_BUSY_MIN * 60:
            return f"a timed job needs the API at {busy.astimezone(timezone.utc):%H:%M} UTC; try again 10 minutes after it"
    return None


def port_open(host: str, port: int, timeout: float = 3.0) -> bool:
    """Checked BEFORE the API is asked to stand down: with no Gateway running
    there is nothing to lend the login to."""
    import socket
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


IBC_COMMAND_PORT = 7462


def ibc_dir():
    """Where IBC is installed on this Mac (it signs the Gateway in and answers
    its dialogs, so nobody has to click). TRADEPRO_IBC_DIR overrides ~/ibc."""
    import os
    from pathlib import Path
    return Path(os.environ.get("TRADEPRO_IBC_DIR") or Path.home() / "ibc")


def ibc_start_script():
    """The IBC Gateway start script, or None when IBC is not installed."""
    import os
    p = ibc_dir() / "gatewaystartmacos.sh"
    return p if p.is_file() and os.access(p, os.X_OK) else None


def start_gateway(script) -> str | None:
    """Start the Gateway through IBC, detached. None when launched, else why not.
    The login and the trading mode (paper) come from IBC's own config.ini."""
    import subprocess
    try:
        logs = ibc_dir() / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        with open(logs / "tradepro-start.out", "ab") as out:
            subprocess.Popen([str(script), "-inline"], stdout=out, stderr=out, stdin=subprocess.DEVNULL,
                             start_new_session=True)
        return None
    except Exception as exc:  # noqa: BLE001
        return f"{type(exc).__name__}: {str(exc)[:120]}"


def stop_gateway(wait_s: float = 30.0, sleep=time.sleep) -> str | None:
    """Ask IBC to close the Gateway. None when it has closed, else what is left."""
    import socket
    try:
        with socket.create_connection(("127.0.0.1", IBC_COMMAND_PORT), timeout=5) as s:
            s.sendall(b"STOP\n")
            s.settimeout(5)
            try:
                s.recv(200)
            except OSError:
                pass
    except OSError as exc:
        return (f"the Gateway could not be told to close ({exc}); if it is still signed in, the API "
                "takes the login back and IBC is set to yield")
    waited = 0.0
    while waited < wait_s:
        if not port_open("127.0.0.1", IBC_COMMAND_PORT, timeout=1):
            return None
        sleep(2)
        waited += 2
    return f"the Gateway was told to close but was still running after {wait_s:.0f} seconds"


def clean_headline(raw: str) -> tuple[str, str | None]:
    """IBKR prefixes Gateway headlines with a metadata tag such as
    `{A:800015:L:en}`. Returns (headline without it, language or None)."""
    text = (raw or "").strip()
    m = _TAG.match(text)
    lang = None
    if m:
        text = text[m.end():].strip()
        lm = re.search(r"(?:^|:)L:([^:}]*)", m.group(1))
        lang = lm.group(1).strip() if lm else None
    return text, lang


def is_english(lang: str | None) -> bool:
    """No language tag is kept: the absence of a tag says nothing."""
    return lang is None or lang.strip().lower() in ("", "en", "english")


def to_utc_iso(stamp) -> str | None:
    """The Gateway stamps headlines in UTC, e.g. '2026-12-21 14:55:00.0'."""
    if isinstance(stamp, datetime):
        dt = stamp
    else:
        try:
            dt = datetime.strptime(str(stamp).strip()[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def shape_items(rows: list[dict], provider_names: dict[str, str]) -> list[dict]:
    """Raw Gateway rows -> stored rows: tag stripped, non-English dropped, and
    a story sent in numbered parts ('... -2-', '... -3-') kept once."""
    out, seen = [], set()
    for r in rows:
        text, lang = clean_headline(r.get("headline") or "")
        if not text or not r.get("id") or not is_english(lang):
            continue
        base = _PART.sub("", text).strip()
        code = r.get("provider_code")
        key = (code, base.lower())
        if key in seen:
            continue
        seen.add(key)
        out.append({"id": r["id"], "source_code": code, "provider": provider_names.get(code) or code,
                    "headline": base, "published_at": to_utc_iso(r.get("time"))})
    out.sort(key=lambda x: x["published_at"] or "", reverse=True)
    return out


def connect_with_retry(make_ib, host: str, port: int, attempts: int, wait_s: float, sleep=time.sleep):
    """(ib, providers, None) or (None, [], reason). A Gateway that accepts the
    socket but is not signed in to IBKR returns no providers: that is retried
    too, because the Gateway may still be signing in after the API stood down."""
    last = "not tried"
    for n in range(1, attempts + 1):
        ib = make_ib()
        try:
            ib.run(ib.client.connectAsync(host, port, CLIENT_ID, 15))
            ib.sleep(1)
            accounts = list(ib.client.getAccounts() or [])
            if any(not a.startswith("D") for a in accounts):
                ib.disconnect()
                return None, [], "the Gateway is signed in to a non-paper account: refused"
            providers = ib.run(_with_timeout(ib.reqNewsProvidersAsync(), 20))
            if providers:
                return ib, providers, None
            last = "the Gateway answered but listed no news providers (not signed in to IBKR?)"
        except Exception as exc:  # noqa: BLE001
            last = f"{type(exc).__name__}: {str(exc)[:120]}" or type(exc).__name__
        try:
            ib.disconnect()
        except Exception:  # noqa: BLE001
            pass
        if n < attempts:
            print(f"gateway attempt {n}/{attempts} failed: {last}; retrying in {wait_s:.0f}s", flush=True)
            sleep(wait_s)
    return None, [], f"the Gateway could not be read after {attempts} attempts: {last}"


async def _with_timeout(coro, seconds: float):
    import asyncio
    return await asyncio.wait_for(coro, seconds)


def read_names(ib, providers, symbols: list[str], per_name: int) -> tuple[list[dict], list[str]]:
    """([{symbol, items}], [failed 'SYM: reason']). A name that fails is not
    pushed, so its last stored read keeps its own age."""
    from ib_insync import Stock
    names = {p.code: p.name for p in providers}
    codes = "+".join(names)
    done, failed = [], []
    for sym in symbols:
        try:
            c = Stock(sym, "SMART", "USD")
            if not ib.run(_with_timeout(ib.qualifyContractsAsync(c), 15)) or not c.conId:
                failed.append(f"{sym}: IBKR has no contract for it")
                continue
            rows = ib.run(_with_timeout(ib.reqHistoricalNewsAsync(c.conId, codes, "", "", per_name), 30)) or []
            if not isinstance(rows, list):
                rows = [rows]
            raw = [{"id": r.articleId, "provider_code": r.providerCode, "headline": r.headline, "time": r.time}
                   for r in rows]
            done.append({"symbol": sym, "items": shape_items(raw, names)})
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{sym}: {type(exc).__name__} {str(exc)[:80]}".strip())
    return done, failed


_LINES: list[str] = []
_COUNTS: dict[str, int] = {}


def _say(text: str, **kw) -> None:
    _LINES.append(text)
    print(text, flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("symbols", nargs="*", help="default: the candidate lists held in TradePro")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=7500)
    ap.add_argument("--lease-minutes", type=int, default=12, help="how long the API stands down at most")
    ap.add_argument("--attempts", type=int, default=8)
    ap.add_argument("--retry-seconds", type=float, default=30)
    ap.add_argument("--per-name", type=int, default=50)
    ap.add_argument("--in-session", action="store_true",
                    help="run even inside the US session window (the paper lanes lose the login meanwhile)")
    ap.add_argument("--intraday", action="store_true",
                    help="allow a short read mid-session, away from the open, the close and busy times (read_block)")
    ap.add_argument("--if-requested", action="store_true",
                    help="run only if the desk's 'read now' button left a request (the 2-minute poll)")
    ap.add_argument("--catch-up", action="store_true",
                    help="with --if-requested: also run when today's scheduled read has not succeeded "
                         "(the Mac was off or asleep), once the session window allows it")
    ap.add_argument("--due", default="12:45", help="local time after which a missing read is caught up (HH:MM)")
    ap.add_argument("--catch-up-gap-minutes", type=int, default=45,
                    help="least time between a finished attempt and the next catch-up attempt")
    a = ap.parse_args(argv)
    del _LINES[:]
    why = "asked"
    if a.if_requested:
        status = _status()
        now = datetime.now(timezone.utc)
        if status is not None and status.get("request") == "pending":
            why = "requested"
        elif (a.catch_up and status is not None and not a.in_session and session_block(now) is None
              and catch_up_due(status, now.astimezone(), a.due, a.catch_up_gap_minutes)):
            why = "catch-up"      # in the session window it waits silently: no report every two minutes
        else:
            return 0
    with single_run() as mine:
        if not mine:
            if why != "asked":
                return 0          # the scheduled read is running: the poll leaves it to it
            print("NOT RUN: another Gateway news read is running on this Mac.")
            return 6
        if why == "catch-up":
            _say("catch-up: today's scheduled read has not succeeded; running it now", flush=True)
        code = _run(a)
        line = outcome_line(_LINES)
        _report(code, f"{line} (catch-up for the missed scheduled read)" if why == "catch-up" else line)
        return code


def catch_up_due(status: dict, now_local: datetime, due: str = "12:45", gap_minutes: int = 45) -> bool:
    """True when today's scheduled read is missing and should be run now.

    Weekdays only, after `due` local time (the schedule fires at 12:30; the
    margin lets it finish first), when no read has succeeded since local
    midnight. After any finished attempt it waits `gap_minutes`, so a read
    that keeps failing (wrong password, IBKR down) is tried a few times a day,
    not every two minutes with the API stood down each time."""
    if now_local.weekday() >= 5:
        return False
    try:
        hh, mm = (int(x) for x in due.split(":"))
    except ValueError:
        return False
    if (now_local.hour, now_local.minute) < (hh, mm):
        return False
    run = status.get("lastRun") or {}
    try:
        finished = datetime.fromisoformat(str(run.get("finishedAtUtc")).replace("Z", "+00:00"))
    except ValueError:
        return True                      # nothing has ever been reported
    if finished.tzinfo is None:
        finished = finished.replace(tzinfo=timezone.utc)
    finished = finished.astimezone(now_local.tzinfo)
    if run.get("ok") and finished.date() == now_local.date():
        return False
    return (now_local - finished) >= timedelta(minutes=gap_minutes)


class single_run:
    """One Gateway news read at a time on this Mac: the scheduled read, the
    button and the catch-up share one Gateway and one API pause."""
    def __enter__(self) -> bool:
        import fcntl
        import tempfile
        from pathlib import Path
        self._f = open(Path(tempfile.gettempdir()) / "tradepro-news-ibkr-gateway.lock", "w")
        try:
            fcntl.flock(self._f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self._f.close()
            self._f = None
            return False

    def __exit__(self, *exc) -> None:
        if self._f is not None:
            self._f.close()


def outcome_line(lines: list[str]) -> str:
    """The line that says how the run ended. Clean-up lines ("API resumed")
    come after it and must not be reported as the outcome."""
    for line in reversed(lines):
        if line.startswith(("NOT RUN", "FAILED", "stored")):
            return line
    return lines[-1] if lines else "no output"


def _status() -> dict | None:
    """The API's record of the last read and any pending request, or None.
    A poll that cannot reach the API is silent: it runs every two minutes."""
    import requests

    from .push_to_api import load_credentials
    try:
        base, token = load_credentials()
        r = requests.get(f"{base}/api/integrations/ibkr/news-read", timeout=20,
                         headers={"Authorization": f"Bearer {token}"})
        return r.json() if r.status_code == 200 else None
    except Exception:  # noqa: BLE001
        return None


def _report(code: int, last_line: str) -> None:
    """Tell the API how the run ended, so the desk shows it."""
    import requests

    from .push_to_api import load_credentials
    try:
        base, token = load_credentials()
        requests.post(f"{base}/api/ingest/ibkr-news-run", timeout=30, headers={"Authorization": f"Bearer {token}"},
                      json={"ok": code == 0, "detail": last_line, **_COUNTS})
    except Exception as exc:  # noqa: BLE001
        print(f"WARNING: the outcome could not be reported ({exc})", flush=True)


def _run(a) -> int:
    _COUNTS.clear()

    import requests

    from ..desk_verdict import candidates_from, read_lists
    from .push_to_api import load_credentials

    now = datetime.now(timezone.utc)
    block = None if a.in_session else read_block(now, getattr(a, "intraday", False))
    if block:
        _say(f"NOT RUN: {block}. Nothing was read.")
        return 3
    if session_block(now) is not None:
        # Mid-session: the API is away for as short a time as the read allows.
        a.lease_minutes = min(a.lease_minutes, INTRADAY_LEASE_MIN)
        a.attempts = min(a.attempts, 4)
        _say(f"mid-session read: the API stands down for at most {a.lease_minutes} minutes")

    base, token = load_credentials()
    hdr = {"Authorization": f"Bearer {token}"}
    symbols = [s.upper() for s in a.symbols]
    if not symbols:
        lists, note = read_lists(base, token)
        if not lists:
            _say(f"NOT RUN: {note or 'no candidate lists stored'}. Nothing was read.")
            return 2
        symbols = [s for s in candidates_from(lists) if not s.endswith(".L")]

    try:
        import asyncio
        try:                       # ib_insync needs a current event loop at import
            asyncio.get_event_loop()
        except RuntimeError:
            asyncio.set_event_loop(asyncio.new_event_loop())
        from ib_insync import IB
    except ImportError as exc:
        _say(f"NOT RUN: ib_insync is not installed ({exc}).")
        return 2

    start_script = None
    if not port_open(a.host, a.port):
        start_script = ibc_start_script()
        if start_script is None:
            _say(f"NOT RUN: nothing is listening on port {a.port} (the IB Gateway is not running, and IBC is "
                 f"not installed in {ibc_dir()} to start it). The API was not asked to stand down. Nothing was read.")
            return 5

    paused = False
    started = False
    ib = None
    try:
        r = requests.post(f"{base}/api/integrations/ibkr/pause", headers=hdr, timeout=60,
                          params={"minutes": a.lease_minutes, "reason": "news read on the Gateway (NEWS_IBKR_V1)"})
        if r.status_code != 200 or not r.json().get("pausedUntilUtc"):
            _say(f"NOT RUN: the API did not grant a timed pause (HTTP {r.status_code} {r.text[:160]}). "
                  "Without it the API would take the login back mid-read.")
            if r.status_code == 200:
                paused = True      # an untimed pause was set: the finally below clears it
            return 1
        paused = True
        _say(f"API stood down until {r.json()['pausedUntilUtc']}", flush=True)

        if start_script is not None:
            # Only now, with the API stood down, so the sign-in meets no other session.
            why_not = start_gateway(start_script)
            if why_not:
                _say(f"FAILED: the Gateway could not be started through IBC ({why_not}). Nothing was stored.")
                return 1
            started = True
            _say("Gateway started through IBC; waiting for it to sign in", flush=True)

        ib, providers, why = connect_with_retry(IB, a.host, a.port, a.attempts, a.retry_seconds)
        if ib is None:
            _say(f"FAILED: {why}. Nothing was stored.")
            return 1
        _say(f"providers ({len(providers)}): {', '.join(p.code for p in providers)}", flush=True)
        done, failed = read_names(ib, providers, symbols, a.per_name)
        ib.disconnect()
        ib = None
        if not done:
            _say(f"FAILED: no name could be read ({'; '.join(failed[:5])}). Nothing was stored.")
            return 1
    finally:
        if ib is not None:
            try:
                ib.disconnect()
            except Exception:  # noqa: BLE001
                pass
        if started:
            # A Gateway this job started is closed before the login goes back,
            # so the API does not have to push it off. One the owner started is left alone.
            left = stop_gateway()
            _say("Gateway closed" if left is None else f"WARNING: {left}", flush=True)
        if paused:
            try:
                rr = requests.post(f"{base}/api/integrations/ibkr/resume", headers=hdr, timeout=30)
                _say(f"API resumed (HTTP {rr.status_code})", flush=True)
            except Exception as exc:  # noqa: BLE001
                _say(f"WARNING: resume failed ({exc}); the timed pause ends by itself.", flush=True)

    payload = {"read_at_utc": now.isoformat(), "providers": "+".join(p.code for p in providers), "symbols": done}
    p = requests.post(f"{base}/api/ingest/ibkr-news", headers=hdr, json=payload, timeout=60)
    if p.status_code != 200:
        _say(f"FAILED: the headlines were read but not stored (HTTP {p.status_code} {p.text[:200]}).")
        return 1
    total = sum(len(d["items"]) for d in done)
    _COUNTS.update(names=len(done), headlines=total)
    for f in failed:
        _say(f"  failed {f}")
    _say(f"stored: {len(done)} names, {total} headlines"
         + (f"; {len(failed)} names failed ({', '.join(f.split(':')[0] for f in failed[:8])})" if failed else ""))
    return 0 if not failed else 4


if __name__ == "__main__":
    sys.exit(main())
