"""Spread candidates at live prices, twice a session. No orders.

    tradepro-spread-candidates-live            # run if this is a run slot; print
    tradepro-spread-candidates-live --push     # and publish today-setups/spread_candidates_live
    tradepro-spread-candidates-live --force    # run past the last slot (never outside the session)

Scheduled at 10:00 and 13:00 New York. A holiday, a closed session and the
13:00 slot of a half-day publish nothing. The nightly list is never touched.
"""
from __future__ import annotations

import argparse
import json

from .. import spread_candidates_live as L

PROCESS = "spread-candidates-live"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    from .push_to_api import load_credentials
    base, token = load_credentials()
    status, line, rc = "fail", "", 0
    try:
        art = L.run(base, token, force=a.force)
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
        status = "ok" if art["status"] == "live" else "warn"
        tl = art.pop("trade_list", None)
        if art.get("trade_list_note"):
            print("  " + art["trade_list_note"])
        if tl and a.push:
            from .trade_list import publish as publish_trade_list
            publish_trade_list(base, token, tl)
        elif tl:
            print("  trade list: " + tl["headline"])
        if a.push:
            from .income_spreads import _publish
            rc = _publish(base, token, L.ARTIFACT_UNIVERSE, art, "tradepro-spread-candidates-live")
            if rc:
                status, line = "fail", line + " (publish failed)"
    except Exception as exc:  # noqa: BLE001 — named in the run log, never silent
        status, line, rc = "fail", f"spread candidates live FAILED: {type(exc).__name__}: {str(exc)[:200]}", 1
        print(line)
    if a.push:
        try:
            from ..run_log import log_run
            log_run(PROCESS, "scan", status, summary=line[:300], error=(line[:300] if status != "ok" else None))
        except Exception:  # noqa: BLE001 — the log is extra
            pass
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
