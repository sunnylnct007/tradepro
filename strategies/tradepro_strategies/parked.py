"""Parked candidate feeds — switched off by CONFIG, not deleted.

OPTIONS_AND_SIGNALS_REVIEW_2026_11 "Cut or park" (owner, 28 Nov 2026: "we can
also cut stuff from TradePro that is not worth pursuing"): a parked feed keeps
its result doc and its code, but stops putting candidates on the screens, the
emails and the scheduled jobs. Reviving it is a settings change, not a rewrite.

One switch, read by every touch-point:

    settings-kv `parked_feeds` = {"<feed>": {"since": ..., "reason": ...}}
                                 {"<feed>": null}   ← revives a default-parked feed

The kv entry overrides DEFAULTS per feed. When a feed is parked its job still
runs on schedule but builds nothing: it publishes a PARKED marker in place of
candidates, so every screen, the digest and MCP read "parked, since X,
because Y" — never yesterday's ideas as if they were current.
"""
from __future__ import annotations

import datetime as _dt
import json
import logging

log = logging.getLogger(__name__)

KV_KEY = "parked_feeds"

DEFAULTS: dict[str, dict] = {
    "post_earnings_puts": {
        "since": "2026-11-29",
        "reason": ("parked by the Nov 2026 review (cut or park): POST_EARNINGS_PUT_V2 passed its 8 gates "
                   "with a named weak pass (W6 on nine 2022 events, one regime since Oct 2020) and does not "
                   "license funding; its forward record is not yet graded. Focus is the defined-risk "
                   "income engine."),
        "revive": "settings-kv parked_feeds = {\"post_earnings_puts\": null}",
        # The forward-test record (strategy_candidate_log, 134 rows / 56 names
        # 30 Aug–16 Nov) is the only evidence that could ever revive the feed,
        # so parking takes it off the screens, the digest and MCP but keeps
        # appending to the record. {"keep_forward_record": false} stops that too.
        "keep_forward_record": True,
    },
}


def resolve(feed: str, kv_value: dict | None) -> dict | None:
    """The parking entry for `feed`, or None when it is live. Pure."""
    kv_value = kv_value if isinstance(kv_value, dict) else {}
    if feed in kv_value:
        v = kv_value[feed]
        if not v:                       # null / false / {} → live
            return None
        return dict(DEFAULTS.get(feed, {}), **(v if isinstance(v, dict) else {"reason": str(v)}))
    return DEFAULTS.get(feed)


def _kv(base: str | None, token: str | None) -> dict | None:
    if not base:
        return None
    try:
        from .income_spreads import _kv_get
        v = _kv_get(base, token or "", KV_KEY) or {}
        v = v.get("value", v) if isinstance(v, dict) else v
        return json.loads(v) if isinstance(v, str) else (v if isinstance(v, dict) else {})
    except Exception as exc:  # noqa: BLE001
        # An unreadable switch falls back to DEFAULTS — a default-parked feed
        # stays parked rather than resuming on a network blip.
        log.warning("parked_feeds unreadable (%s) — using defaults", str(exc)[:120])
        return None


def parked(feed: str, base: str | None = None, token: str | None = None) -> dict | None:
    return resolve(feed, _kv(base, token))


def marker(feed: str, entry: dict, *, now: _dt.datetime | None = None) -> dict:
    """The artifact a parked feed publishes in place of candidates."""
    now = now or _dt.datetime.now(_dt.UTC)
    return {"as_of_utc": now.isoformat(), "feed": feed, "parked": True,
            "parked_since": entry.get("since"), "parked_reason": entry.get("reason"),
            "revive": entry.get("revive"), "candidates": [], "candidates_v2": [], "near_misses": []}
