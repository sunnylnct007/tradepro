"""One tick of the swing-playbook PAPER order lanes (paper/strategies/swing_playbook.py).

    python -m tradepro_strategies.cli.swing_playbook_orders            # IBKR paper, sends orders
    python -m tradepro_strategies.cli.swing_playbook_orders --board    # publish the records only

Fast lane, then trend lane, each under its own strategy id. A lane with nothing
listed and nothing held publishes its record and sends nothing.
"""
from __future__ import annotations

import argparse
import logging

#: (registry name, strategy id, paper-session capital, max open, max % of capital a position)
LANES = (("swing_playbook", "swing_playbook_ibkr", "15000", "3", "34"),
         ("swing_playbook_trend", "swing_playbook_trend_ibkr", "10000", "5", "25"),
         # BUY verdicts of the nightly desk list (DESK_VERDICT_V1 amendment 3)
         ("desk_verdict", "desk_verdict_ibkr", "10000", "5", "25"))


def tick(name: str, sid: str, capital: str, max_open: str, pct: str, board_only: bool) -> int:
    from ..paper.strategies import build
    from ..paper.strategies.relative_drop import own_net
    s = build(name, strategy_id=sid, params={"broker": "ibkr"})
    t, orders = s._todays(), s._own_orders()
    names = sorted(set(t["picks"]) | set(own_net(orders or [])))
    if board_only or not names:
        s._seed_from_oms()
        s.publish()
        print(f"{sid}: no orders sent: {'record only' if board_only else t.get('error') or 'nothing to buy and nothing held'}")
        return 1 if t.get("error") or orders is None else 0
    from . import paper_session
    rc = paper_session.main([
        "--broker", "ibkr", "--strategy", name, "--strategy-id", sid, "--symbols", ",".join(names),
        "--capital-usd", capital, "--interval", "1d", "--max-open-positions", max_open,
        "--max-position-pct-of-capital", pct, "--placement-mode", "auto", "--reconcile-entries", "--push"])
    return rc or (1 if t.get("error") else 0)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--board", action="store_true", help="publish the records; send no orders")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    worst = 0
    for lane in LANES:
        try:
            worst = max(worst, tick(*lane, a.board) or 0)
        except Exception as exc:  # noqa: BLE001 — one lane failing must not stop the other
            logging.getLogger(__name__).error("%s failed: %s", lane[1], str(exc)[:200])
            worst = 1
    return worst


if __name__ == "__main__":
    raise SystemExit(main())
