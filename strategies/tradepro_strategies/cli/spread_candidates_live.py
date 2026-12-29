"""Spread candidates at live prices, three times a session. No orders.

    tradepro-spread-candidates-live            # run if this is a run slot; print
    tradepro-spread-candidates-live --push     # and publish today-setups/spread_candidates_live
    tradepro-spread-candidates-live --force    # run past the last slot (never outside the session)

Scheduled at 09:50, 11:30 and 14:30 New York (ONE_SIGNAL_V1). A holiday, a closed
session and the later slots of a half-day publish nothing. A run that priced under
90% of its names is tried again 5, 15 and 30 minutes later; the fullest try stays
published, and what failed is said in its headline. The nightly list is never touched.
"""
from __future__ import annotations

import argparse
import json

from .. import spread_candidates_live as L

PROCESS = "spread-candidates-live"


FULL_CHAINS_KEY = "spread_live_full_chains"   # settings: "true" switches the fast read off without a deploy


def full_chains_setting(base: str, token: str) -> bool:
    try:
        from .. import income_spreads as I
        v = I._kv_get(base, token, FULL_CHAINS_KEY)
        v = v.get("value", v) if isinstance(v, dict) else v
        return str(v).strip().strip('"').lower() in ("1", "true", "yes", "on")
    except Exception:  # noqa: BLE001 — no such setting is the usual case: the fast read
        return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--full-chains", action="store_true", help="read whole chains, as before 24 Dec 2026")
    a = ap.parse_args(argv)
    from .push_to_api import load_credentials
    base, token = load_credentials()
    status, line, rc = "fail", "", 0

    def publish(art: dict) -> int:
        """One artifact and its trade list. Used for each early group and for the final list."""
        tl = art.pop("trade_list", None)
        if art.get("trade_list_note"):
            print("  " + art["trade_list_note"])
        if tl and a.push:
            from .trade_list import publish as publish_trade_list
            publish_trade_list(base, token, tl)
        elif tl:
            print("  trade list: " + tl["headline"])
        rc = 0
        if a.push:
            from .income_spreads import _publish
            rc = _publish(base, token, L.ARTIFACT_UNIVERSE, art, "tradepro-spread-candidates-live")
        art["_publish_rc"] = rc             # read by main for the last publish; popped before anything else uses the artifact
        return rc

    def early(art: dict) -> None:
        print("  early: " + str(art.get("headline")))
        publish(art)

    try:
        full = a.full_chains or full_chains_setting(base, token)
        # Try 1 is the scheduled run. A retry runs past the slot (never outside the session) and
        # publishes nothing early: a part-read retry must not replace a fuller list.
        from .. import ibkr_priority as P

        def one_try(n: int) -> dict:
            # The run has first call on the IBKR session for the length of one try: the intraday bar
            # harvest stands aside while the claim holds (29 Dec 2026: it sent ~2,100 requests during a run).
            # Another job with the session (the paper spread book) finishes first, up to 30 minutes.
            busy = P.wait_until_free(base, token, PROCESS, max_wait_s=30 * 60) if a.push else None
            if busy:
                print(f"  {busy['holder']} still has the IBKR session until {busy['until_utc'][11:16]} UTC: going ahead beside it")
            held = P.claim(base, token, PROCESS, L.BUDGET_S // 60 + 5) if a.push else None
            if held is False:
                print("  session claim NOT written: the bar harvest will not stand aside for this try")
            try:
                art = L.run(base, token, force=a.force or n > 1, full_chains=full, on_group=early if n == 1 else None,
                            dark_tries=L.RETRY_DARK_TRIES)
                if art.get("status") != "skipped":
                    art["session_claim"] = "held" if held else "not written" if held is False else "not asked for (no --push)"
                return art
            finally:
                if a.push:
                    P.release(base, token, PROCESS)

        art, g, tries = L.run_with_retries(one_try, publish)
        line = "spread candidates live: " + str(art.get("headline"))
        print(line)
        if art["status"] == "skipped":
            return 0
        for c in art.get("candidates") or []:
            print(f"  {c['symbol']:5} {c['side']} {c['expiry']} {c['short_strike']:g}/{c['long_strike']:g}  "
                  f"credit {c['credit_mid']:.2f} = {c['credit_share_of_width']:.0%} of width · read {c.get('quote_time_utc')}")
        cov = (art.get("coverage") or {}).get("owner_names") or {}
        if cov.get("names"):
            print(f"  your names: {cov['priced']} of {cov['names']} priced; not priced by reason: {cov.get('not_priced_by_reason')}")
        if a.json:
            print(json.dumps(art, indent=1, default=str))
        # One rule: ok only when at least 90% of the names asked for were priced (28 and 29 Dec 2026:
        # logged ok with nothing priced, then with 40 of 90).
        status = L.log_status(g)
        if art.get("warning"):
            print("  " + art["warning"])
        if tries > 1:
            line += f" | {tries} tries"
        rd = art.get("read")
        if rd:
            # Every run logs these (LIVE_QUOTES_FAST_READ_V1, done-when 2).
            stats = (f" | fast read: {rd['names_priced']} of {rd['names_asked']} names priced, {rd['contract_lookups']} contract lookups, "
                     f"{rd['too_many_requests']} 'too many requests', {rd['snapshot_requests']} snapshot requests for "
                     f"{rd['contracts_asked']} contracts, {rd.get('ibkr_requests_by_the_api_in_this_run')} IBKR requests by the API, "
                     f"{art.get('run_seconds')}s ({', '.join(f'{k} {v}s' for k, v in (rd.get('seconds') or {}).items())})")
            print(" " + stats)
            line += stats
        elif art["status"] == "live":
            line += " | whole chains read (fast read switched off)"
        rc = art.pop("_publish_rc", 0)
        if rc:
            status, line = "fail", line + " (publish failed)"
    except Exception as exc:  # noqa: BLE001 — named in the run log, never silent
        status, line, rc = "fail", f"spread candidates live FAILED: {type(exc).__name__}: {str(exc)[:200]}", 1
        print(line)
    if a.push:
        try:
            from ..run_log import log_run
            log_run(PROCESS, "scan", status, summary=line[:600], error=(line[:300] if status != "ok" else None))
        except Exception:  # noqa: BLE001 — the log is extra
            pass
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
