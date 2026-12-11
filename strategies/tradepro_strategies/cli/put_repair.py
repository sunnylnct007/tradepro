"""Repair scanner — call spreads above underwater short puts. A list, no orders.

    tradepro-put-repair            # print
    tradepro-put-repair --push     # publish today-setups/put_repair
"""
from __future__ import annotations

import argparse
import json

from .. import put_repair as R


def _print(art: dict) -> None:
    print(f"PUT REPAIR — {art['as_of_utc']} · live book {art.get('live_book_as_of')} · {art['underwater']} of "
          f"{art['puts_read']} puts underwater · {art['not_priced']} not priced · green and passing: "
          f"{', '.join(art['green_and_passing']) or 'none'}")
    if art.get("long_term_holds_note"):
        print(f"  ! {art['long_term_holds_note']}")
    for r in art["rows"]:
        b = r.get("best")
        print(f"  {r['symbol']:5} {r.get('expiry', '')} {r.get('strike', '')}P · {r['status']} · {(r.get('flags') or {}).get('status', '')}")
        if b:
            print(f"        {b['short_call']:g}/{b['long_call']:g}C credit {b['credit_mid']:.2f} mid / {b['credit_natural']:.2f} "
                  f"bid-ask = {b['credit_share_of_width']:.0%} of width · max loss {b['max_loss_per_share']:.2f} a share · {r.get('quote_source')}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    from .push_to_api import load_credentials
    base, token = load_credentials()
    art = R.scan(base, token)
    _print(art)
    if a.json:
        print(json.dumps(art, indent=1, default=str))
    if a.push:
        from .income_spreads import _publish
        return _publish(base, token, R.ARTIFACT_UNIVERSE, art, "tradepro-put-repair")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
