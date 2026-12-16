"""One tick of the relative-drop PAPER order lane (paper/strategies/relative_drop.py).

    python -m tradepro_strategies.cli.relative_drop_orders            # IBKR paper, sends orders
    python -m tradepro_strategies.cli.relative_drop_orders --board    # publish the record only

Reads tonight's published list, then runs the ordinary paper session for those
names plus what this strategy holds. With neither there is nothing to trade, so
it publishes the record and stops.
"""
from __future__ import annotations

import argparse
import logging

SID = "relative_drop_ibkr"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--board", action="store_true", help="publish the record; send no orders")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    from ..paper.strategies.relative_drop import RelativeDropStrategy, own_net
    s = RelativeDropStrategy(strategy_id=SID, params={"broker": "ibkr"})
    t, orders = s._todays(), s._own_orders()
    names = sorted(set(t["picks"]) | set(own_net(orders or [])))
    if a.board or not names:
        s._seed_from_oms()
        s.publish()
        print(f"no orders sent: {'record only' if a.board else t.get('error') or 'nothing to buy and nothing held'}")
        return 1 if t.get("error") or orders is None else 0
    from . import paper_session
    rc = paper_session.main([
        "--broker", "ibkr", "--strategy", "relative_drop", "--strategy-id", SID, "--symbols", ",".join(names),
        "--capital-usd", "10000", "--interval", "1d", "--max-open-positions", "5",
        "--max-position-pct-of-capital", "25", "--placement-mode", "auto", "--reconcile-entries", "--push"])
    return rc or (1 if t.get("error") else 0)


if __name__ == "__main__":
    raise SystemExit(main())
