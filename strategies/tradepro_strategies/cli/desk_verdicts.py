"""Desk verdicts — one BUY / WAIT / NO per candidate. A list, no orders.

    tradepro-desk-verdicts                    # print
    tradepro-desk-verdicts --symbols KO,HD    # these names only (never published)
    tradepro-desk-verdicts --push             # log the record, publish today-setups/desk_verdicts
"""
from __future__ import annotations

import argparse
import json
import sys

from .. import desk_verdict as D


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--symbols", help="comma-separated; a partial list is never published")
    ap.add_argument("--budget-seconds", type=float, default=240.0)
    a = ap.parse_args(argv)
    from .push_to_api import load_credentials
    base, token = load_credentials()
    only = [x.strip().upper() for x in (a.symbols or "").split(",") if x.strip()]
    art = D.scan(base, token, symbols=only or None, budget_seconds=a.budget_seconds)
    print(f"DESK VERDICTS — {art['headline']}")
    for r in art["rows"]:
        lv = f" · level {r['level']}" if r["level"] is not None else ""
        st = f" · stop {r['stop']}" if r["stop"] is not None else ""
        tg = f" · target {' / '.join(str(t) for t in r['targets'])}" if r["targets"] else ""
        print(f"  {r['symbol']:6} {r['verdict']:11}{lv}{st}{tg} · {r['reason']}")
    if a.json:
        print(json.dumps(art, indent=1, default=str))
    if not a.push:
        return 0
    if only:
        print("not published: a --symbols run is a partial list")
        return 0
    if not art["bars_as_of"]:
        print("not published: no bars were read")
        return 1
    import requests
    hdr = {"Authorization": f"Bearer {token}"} if token else {}
    rows = D.log_rows(art["rows"])
    # the log first: a published verdict that is not on the record cannot be graded later
    if rows:
        lr = requests.post(f"{base.rstrip('/')}/api/candidate-log", json=rows, headers=hdr, timeout=60)
        if lr.status_code >= 300:
            print(f"candidate log FAILED {lr.status_code}: {lr.text[:200]} — nothing published", file=sys.stderr)
            return 1
        print(f"forward record: {len(rows)} row(s) logged")
    from .income_spreads import _publish
    return _publish(base, token, D.ARTIFACT_UNIVERSE, art, "tradepro-desk-verdicts")


if __name__ == "__main__":
    raise SystemExit(main())
