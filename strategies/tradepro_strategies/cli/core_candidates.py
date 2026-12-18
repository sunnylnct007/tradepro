"""Core-building candidates — names in an uptrend, a list, no orders.

    tradepro-core-candidates            # print
    tradepro-core-candidates --push     # publish today-setups/core_candidates
"""
from __future__ import annotations

import argparse
import json

from .. import core_candidates as C


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--budget-seconds", type=float, default=300.0)
    a = ap.parse_args(argv)
    from .push_to_api import load_credentials
    base, token = load_credentials()
    art = C.scan(base, token, budget_seconds=a.budget_seconds)
    print(f"CORE CANDIDATES — bars {art['bars_as_of']} · {art['headline']}")
    print(f"  market: {art['market_state'].get('note')}")
    for r in art["rows"]:
        print(f"  {r['symbol']:6} {r['sector_fund']:5} close {r['close']:>9} · {r['pct_above_200d']:+.1f}% vs 200d · "
              f"6m {r['return_6m_pct']}% · " + ("; ".join(r["flags"]) or "no flags"))
    if a.json:
        print(json.dumps(art, indent=1, default=str))
    if a.push:
        if not art["rows"] and art["counts"]["read"] == 0:
            print("not published: no bars were read")
            return 1
        from .income_spreads import _publish
        return _publish(base, token, C.ARTIFACT_UNIVERSE, art, "tradepro-core-candidates")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
