"""Floors for short puts carrying earnings — a list, no orders.

    tradepro-put-floors            # print
    tradepro-put-floors --push     # publish today-setups/put_floors
"""
from __future__ import annotations

import argparse
import json

from .. import put_floors as F


def _print(art: dict) -> None:
    n = art["not_listed"]
    print(f"PUT FLOORS — {art['as_of_utc']} · live book {art.get('live_book_as_of')} · {len(art['rows'])} of "
          f"{art['puts_read']} puts carry earnings · not listed: {n['no_earnings_inside']} without, {n['fund']} funds")
    for x in n["earnings_not_checked"]:
        print(f"  ! earnings NOT CHECKED: {x}")
    for r in art["rows"]:
        e, t = r["earnings"], r.get("timing") or {}
        print(f"  {r['symbol']:5} {r['expiry']} {r['strike']:g}P · earnings {e['on']}{' (estimated)' if e['estimated'] else ''} · "
              f"{t.get('status', '')} · {r['status']} · {r.get('quote_source') or ''}")
        for c in r.get("choices") or []:
            print(f"        floor {c['floor_strike']:g}: ${c['cost_usd']:,} ({c['cost_share_of_premium']} of premium) · "
                  f"max loss ${r['max_loss_before_usd']:,} → ${c['max_loss_after_usd']:,} · {c['why_this_strike']}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    from .push_to_api import load_credentials
    base, token = load_credentials()
    art = F.scan(base, token)
    _print(art)
    if a.json:
        print(json.dumps(art, indent=1, default=str))
    if a.push:
        from .income_spreads import _publish
        return _publish(base, token, F.ARTIFACT_UNIVERSE, art, "tradepro-put-floors")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
