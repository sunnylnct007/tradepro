"""Central run-log writer — POST operational events to /api/ingest/run-log so every
process on every machine (Mac daemons, harvest, audits) records what it did + any
failure in ONE place, surfaced loud on the cockpit
([[feedback_central_observability_fail_loud]]).

Best-effort by design: observability must NEVER break or block the operation it's
observing, so all delivery errors are swallowed HERE (the one place swallowing is
correct — a failed log post must not fail a trade/harvest). The EVENTS themselves are
fail-loud (status + error carry the reason).
"""
from __future__ import annotations

import logging
import os
import socket
from datetime import datetime, timezone
from typing import Any

_log = logging.getLogger("tradepro.run_log")
# TRADEPRO_MACHINE names a host whose hostname means nothing to a reader
# (Lambda sandboxes); unset, the hostname is the name, as it always was.
_HOST = os.environ.get("TRADEPRO_MACHINE") or socket.gethostname()


def _iso(t: Any) -> str | None:
    if t is None:
        return None
    return t.isoformat() if hasattr(t, "isoformat") else str(t)


def log_runs(events: list[dict], *, base: str | None = None, token: str | None = None) -> bool:
    """Append a batch of run events. Each: {process, kind, status, broker?, symbol?,
    error?, summary?, started_at_utc?, finished_at_utc?}. Returns True on delivery."""
    try:
        import requests
        if base is None:
            from .cli import push_to_api
            base, token = push_to_api.load_credentials()
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        for e in events:
            e.setdefault("machine", _HOST)
            e.setdefault("finished_at_utc", _iso(datetime.now(timezone.utc)))
        resp = requests.post(f"{base.rstrip('/')}/api/ingest/run-log",
                             headers=headers, json={"events": events}, timeout=10)
        return resp.status_code == 200
    # SystemExit IS CAUGHT DELIBERATELY, and it is the whole point.
    #
    # This function's contract is the comment below: never let logging break the
    # op. `except Exception` did not deliver that, because `load_credentials()`
    # calls `sys.exit(2)` when the api-base-url/api-token pair is unreachable,
    # and SystemExit derives from BaseException, not Exception. So on any host
    # without credentials, a best-effort log line KILLED ITS CALLER.
    #
    # Measured 31 Aug 2026: the tradepro-jobs Lambda died with
    # `Runtime.ExitError: exit status 2` immediately after logging
    # "running job=...". No traceback, because the process did not raise — it
    # exited. Every scheduled job on that function would have crashed.
    #
    # KeyboardInterrupt is deliberately NOT caught: a human interrupting a run
    # must still be able to stop it.
    except (Exception, SystemExit) as exc:  # noqa: BLE001 — never let logging break the op
        _log.debug("run_log delivery failed (non-fatal): %s", exc)
        return False


def log_run(process: str, kind: str, status: str, *, broker: str | None = None,
            symbol: str | None = None, error: str | None = None, summary: str | None = None,
            started: Any = None, finished: Any = None,
            base: str | None = None, token: str | None = None) -> bool:
    """Append a single run event. status ∈ ok|fail|partial|stale|warn. On fail/warn,
    pass `error` (fail-loud — the reason must never be lost)."""
    return log_runs([{
        "process": process, "kind": kind, "status": status,
        "broker": broker, "symbol": symbol, "error": error, "summary": summary,
        "started_at_utc": _iso(started), "finished_at_utc": _iso(finished),
    }], base=base, token=token)


NEED_SHARE, FAIL_UNDER_SHARE = 0.90, 0.75


def graded(got: int, asked: int, what: str, *, need: float = NEED_SHARE, fail_under: float = FAIL_UNDER_SHARE) -> tuple[str, str | None]:
    """The one rule for a job that reads prices (owner, 29 Dec 2026): it is ok only when it got
    at least `need` of what it asked for. → (status, the reason when not ok). Nothing asked is ok:
    there was nothing to get. Under `fail_under` the run is a failure, between the two a warning."""
    if asked <= 0:
        return "ok", None
    share = got / asked
    if share >= need:
        return "ok", None
    return ("fail" if share < fail_under else "warn"), f"{got} of {asked} {what}; at least {need:.0%} are needed for a clean run"
