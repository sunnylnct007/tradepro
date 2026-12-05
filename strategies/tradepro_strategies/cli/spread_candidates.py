"""Spread candidates — the owner's price rule over every captured chain. No orders.

    tradepro-spread-candidates                 # print
    tradepro-spread-candidates --push          # publish today-setups/spread_candidates
    tradepro-spread-candidates --symbols SPY,QQQ
"""
from __future__ import annotations

import argparse
import json

from .. import spread_candidates as C


def _print(art: dict) -> None:
    cov = art["coverage"]
    print(f"SPREAD CANDIDATES — {art['as_of_utc']} · chains {', '.join(art['chain_capture_dates']) or 'none'} · "
          f"{cov['candidates']} of {cov['names']} names · not shown: {cov['not_shown']}")
    for c in art["candidates"]:
        print(f"  {c['symbol']:5} {c['expiry']} {c['short_strike']:g}/{c['long_strike']:g}P  {c['short_distance_pct']}% below {c['spot']} · "
              f"credit {c['credit_mid']:.2f} mid / {c['credit_natural']:.2f} natural = {c['credit_share_of_width']:.0%} of width · "
              f"break-even {c['breakeven_share_of_width']:.1%} ({c['margin_over_breakeven']}×) · max loss £{c['max_loss_gbp']:,.0f} · {c['quote_source']}")
        for w in c["warnings"]:
            print(f"        ! {w}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--symbols")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    from .push_to_api import load_credentials
    base, token = load_credentials()
    only = {x.strip().upper() for x in a.symbols.split(",") if x.strip()} if a.symbols else None
    art = C.scan(base, token, only=only)
    _print(art)
    if a.json:
        print(json.dumps(art, indent=1, default=str))
    if a.push and only:
        print("not published: a --symbols run is a partial list")
        return 0
    if a.push:
        from .income_spreads import _publish
        return _publish(base, token, C.ARTIFACT_UNIVERSE, art, "tradepro-spread-candidates")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
