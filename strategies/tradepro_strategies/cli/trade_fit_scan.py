"""tradepro-trade-fit-scan — score EVERY harvested name for the trade-fit
panel and publish the sector-leaders list (29 Nov 2026).

Runs as a follow-up of the daily harvest on Fargate (warm disk, no 900 s
ceiling), so the panel can answer for any harvested symbol — PANW was missed
because the old universe was a hand list. The live-risk lane then refreshes
held names only, inside its Lambda budget.
"""
from __future__ import annotations

import argparse
import logging
import sys

import requests

from .. import trade_fit_run as R

UNIVERSE = "trade-fit"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--budget-seconds", type=float, default=2400.0)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    from .push_to_api import load_credentials
    base, token = load_credentials()
    if not base:
        print("no API base configured", file=sys.stderr)
        return 2
    live = R._latest(base, token, "live-book-risk")
    out = R.finalise(R.score(live, base, token, mode="full", budget_seconds=a.budget_seconds))
    c, L = out["counts"], out["sector_leaders"]
    print(f"trade fit: {c['scored']} scored · {c['best_fit']} with a best fit · {c['skipped']} over budget · "
          f"{len(out['not_harvested'])} not harvested")
    print(f"sector leaders: {L['count']} strong stocks in weak sectors — " +
          ", ".join(f"{x['symbol']} (+{x['rs63_vs_etf_pts']} vs {x['sector_etf']})" for x in L["leaders"][:8]))
    if not a.push:
        print("(not pushed — pass --push)")
        return 0
    H = {"Authorization": f"Bearer {token}"} if token else {}
    r = requests.post(f"{base.rstrip('/')}/api/ingest/today-setups", headers=H, timeout=(5, 120),
                      json={"universe": UNIVERSE, "label": "latest", "uploaded_by": "tradepro-trade-fit-scan", "artifact": out})
    print(f"pushed: HTTP {r.status_code}")
    return 0 if r.status_code == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())
