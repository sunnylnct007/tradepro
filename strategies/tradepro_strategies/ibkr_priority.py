"""Who has first call on the one IBKR session (29 Dec 2026).

Every job reaches IBKR through the API's single paper login. On 29 Dec the 13:00 New York
spread run priced 16 of 90 names: about 2,100 requests went to IBKR during its 22 minutes,
nearly all from the two 5-minute bar harvests, and IBKR answered "too many requests" 30 times.

The live spread run claims the session for the length of one try; the intraday bar harvest
checks the claim before it starts and every few symbols, and stands aside while it holds. The
next harvest cycle fills what was skipped. A claim always carries an end time, so a run that
dies cannot hold the session; a claim that cannot be read never stops a harvest.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

KEY = "ibkr_session_priority"      # settings-kv: {"holder", "until_utc", "set_utc"}
MAX_MINUTES = 45                   # no claim is believed for longer than this, whatever it says


def active(value, now: datetime) -> dict | None:
    """The claim in force at `now`, or None. Pure."""
    if isinstance(value, dict) and isinstance(value.get("value"), dict):
        value = value["value"]
    if not isinstance(value, dict) or not value.get("holder") or not value.get("until_utc"):
        return None
    try:
        until = datetime.fromisoformat(str(value["until_utc"]).replace("Z", "+00:00"))
    except ValueError:
        return None
    if until <= now or until - now > timedelta(minutes=MAX_MINUTES):
        return None
    return {"holder": str(value["holder"]), "until_utc": until.isoformat(timespec="seconds")}


def _put(base: str, token: str, value: dict) -> None:
    """Write the claim. The settings store only updates a key that exists (PUT answers 404 for a
    new one: on 29 Dec the first claims were all lost that way), so the first write creates it."""
    import requests
    h = {"Authorization": f"Bearer {token}"} if token else {}
    r = requests.put(f"{base.rstrip('/')}/api/settings-kv/{KEY}", json=value, headers=h, timeout=15)
    if r.status_code == 404:
        r = requests.post(f"{base.rstrip('/')}/api/settings-kv/", headers=h, timeout=15,
                          json={"key": KEY, "value": value, "valueType": "json", "category": "Operations",
                                "label": "IBKR session: who has first call",
                                "description": "Set by the live spread run for the length of one try; the intraday bar harvest "
                                               "stands aside while it holds. Always carries an end time."})
    r.raise_for_status()


def claim(base: str, token: str, holder: str, minutes: int, now: datetime | None = None) -> bool:
    """Claim the session until now + minutes. False when it could not be written: the run goes on."""
    now = now or datetime.now(timezone.utc)
    try:
        _put(base, token, {"holder": holder, "set_utc": now.isoformat(timespec="seconds"),
                           "until_utc": (now + timedelta(minutes=min(minutes, MAX_MINUTES))).isoformat(timespec="seconds")})
        return True
    except Exception:  # noqa: BLE001 — without the claim the run is no worse off than before
        return False


def release(base: str, token: str, holder: str) -> bool:
    try:
        _put(base, token, {"holder": None, "until_utc": None, "released_by": holder,
                           "set_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        return True
    except Exception:  # noqa: BLE001 — the claim ends by itself at its end time
        return False


def held(base: str, token: str, now: datetime | None = None) -> dict | None:
    """The claim in force now, read from settings. None when there is none or it cannot be read."""
    from .income_spreads import _kv_get
    try:
        return active(_kv_get(base, token, KEY), now or datetime.now(timezone.utc))
    except Exception:  # noqa: BLE001 — an unreadable claim never stops a harvest
        return None


def wait_until_free(base: str, token: str, me: str, *, max_wait_s: float, sleep=None, clock=None, every_s: float = 30) -> dict | None:
    """Wait while ANOTHER job holds the session (29 Dec 2026: the paper spread book's 14:45 New York
    run started in the middle of the 14:30 spread run, and both read the same login at once).
    → None when the session is free, or the claim still in force when the wait ran out: the caller
    goes ahead then, and says so. A claim of one's own never blocks."""
    import time
    sleep = sleep or time.sleep
    clock = clock or (lambda: datetime.now(timezone.utc))
    start = clock()
    while True:
        c = held(base, token, clock())
        if c is None or c["holder"] == me:
            return None
        if (clock() - start).total_seconds() + every_s > max_wait_s:
            return c
        sleep(every_s)
