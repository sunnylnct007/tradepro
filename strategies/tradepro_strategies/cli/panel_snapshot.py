"""Build the one-file daily panel snapshot and push it to the shared store.

    tradepro-panel-snapshot --symbols SPY,AAPL,...

Run by the nightly harvest straight after the bars land, on the machine that
already has the whole store on disk. See tradepro_strategies/panel_snapshot.py.
"""
from __future__ import annotations

import argparse
import json
import sys
import time


def symbols_for(asked: str | None) -> list[str]:
    """The names asked for, plus SPY and the sector funds the rotation reads."""
    from ..momentum_rotation import SECTOR_ETF
    if asked:
        syms = [s.strip().upper() for s in asked.split(",") if s.strip()]
    else:
        from ..universe import harvest_symbols
        syms = list(harvest_symbols())
    return list(dict.fromkeys(["SPY", "QQQ", *SECTOR_ETF.values(), *syms]))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--symbols", help="comma-separated; default = the harvest list")
    a = ap.parse_args(argv)
    from .. import panel_snapshot as PS
    t = time.time()
    df, meta = PS.build(symbols_for(a.symbols))
    out = PS.write(df, meta)
    out["seconds"] = round(time.time() - t, 1)
    print("panel snapshot: " + json.dumps(out))
    try:
        from ..run_log import log_run
        log_run("panel-snapshot", "write", "ok" if (out["pushed_to_shared_store"] or not out["shared_store"]) else "fail",
                summary=f"{out['symbols']} symbols to {out['last_date']}, {out['bytes'] // 1024} KB")
    except Exception:  # noqa: BLE001 — the log is extra
        pass
    if out["shared_store"] and not out["pushed_to_shared_store"]:
        print("panel snapshot: written locally but NOT pushed to the shared store", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
