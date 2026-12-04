"""Split check over the golden bar store, on demand (4 Dec 2026).

The nightly 1d harvest runs the same check on its last 45 days. This entry
point exists for the BACKLOG: splits that happened before the check existed,
anywhere in a name's history.

    python -m tradepro_strategies.cli.bar_cache_split_check --symbols AAA,BBB --dry-run
    python -m tradepro_strategies.cli.bar_cache_split_check --window-days 9000 --log
"""
from __future__ import annotations

import argparse
import json
import sys

import tradepro_strategies.bar_cache.asset_classes  # noqa: F401 — registers the plugins
from tradepro_strategies.bar_cache.splits import check_and_repair, summarise
from tradepro_strategies.bar_cache.store import BarStore


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tradepro-bar-cache-split-check")
    ap.add_argument("--symbols", default="", help="comma list (default: every symbol held locally)")
    ap.add_argument("--asset", default="us_etf")
    ap.add_argument("--window-days", type=int, default=45,
                    help="how far back to look for split-sized jumps in 1d bars (9000 ≈ all history)")
    ap.add_argument("--resolutions", default="1d,5m,1m", help="resolutions to repair on a confirmed split")
    ap.add_argument("--base-dir", default=None)
    ap.add_argument("--dry-run", action="store_true", help="report what would change; write nothing")
    ap.add_argument("--log", action="store_true", help="write the run_log row (bar-cache-split-check)")
    a = ap.parse_args(argv)

    from tradepro_strategies.cli.bar_cache_harvest import _DEFAULT_BASE_DIR
    store = BarStore(base_dir=a.base_dir or _DEFAULT_BASE_DIR)
    syms = [s.strip().upper() for s in a.symbols.split(",") if s.strip()] or store.local_symbols(a.asset)
    rep = check_and_repair(store, syms, a.asset, window_days=a.window_days,
                           resolutions=[r.strip() for r in a.resolutions.split(",") if r.strip()],
                           dry_run=a.dry_run)
    status, summary, error = summarise(rep)
    print(json.dumps(rep, indent=1, default=str))
    print(f"{status}: {summary}" + (f"\n{error}" if error else ""))
    if a.log and not a.dry_run:
        from tradepro_strategies.run_log import log_run
        log_run("bar-cache-split-check", "data-check", status, summary=summary, error=error)
    return 0 if status == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
