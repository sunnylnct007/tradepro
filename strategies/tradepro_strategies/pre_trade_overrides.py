"""The override log of the pre-trade check (December 2026 lessons).

A STOP is final for that trade. When the owner goes ahead anyway, the override
is written here with his one-line reason and counted by month. The log lives in
settings `pre_trade_overrides` (private; never in the repository). It is the only
thing the pre-trade check writes: no order, no ticket.
"""
from __future__ import annotations

import json
from datetime import date

import requests

from .pre_trade import OVERRIDES_KEY, override_log


def apply(base: str, token: str | None, out: dict, reason: str, today: date) -> dict:
    """Read the log, add this override if the verdict is STOP and a reason was
    given, and return the block shown on the answer (with the month's count)."""
    root = base.rstrip("/")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        k = requests.get(f"{root}/api/settings-kv/{OVERRIDES_KEY}", headers=headers, timeout=10)
        v = k.json().get("value") if k.status_code == 200 else []
        if isinstance(v, str):
            v = json.loads(v)
        log, block = override_log(v if isinstance(v, list) else [], out, reason, today)
        if "override_logged" in block:
            r = requests.put(f"{root}/api/settings-kv/{OVERRIDES_KEY}", json=log, headers=headers, timeout=10)
            if r.status_code == 404:
                r = requests.post(f"{root}/api/settings-kv", headers=headers, timeout=10, json={
                    "Key": OVERRIDES_KEY, "Value": log, "ValueType": "json", "Category": "Desk",
                    "Label": "Pre-trade check: overrides of a STOP",
                    "Description": "Each time the owner went ahead against a STOP: the date, the trade and his one-line reason."})
            r.raise_for_status()
        return block
    except Exception as exc:  # noqa: BLE001 — the verdict stands; the count says it was not read
        return {"overrides_this_month": None, "overrides_note": f"the override log could not be read or written ({str(exc)[:80]})"}
