"""Rebuild the overseas daily file and push it to the shared store.

    tradepro-harvest-overseas             # all series, whole history, beside the store
    tradepro-harvest-overseas --out DIR   # write under DIR instead (research; nothing is pushed)

Run by the nightly harvest. See tradepro_strategies/overseas_bars.py for what
the series are and why every row is labelled Yahoo.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", help="write under this directory and push nothing")
    ap.add_argument("--no-vix-futures", action="store_true", help="skip the CBOE settlement files")
    a = ap.parse_args(argv)
    from .. import overseas_bars as OB
    df, meta = OB.build()
    store = SimpleNamespace(base_dir=Path(a.out), _s3=None) if a.out else None
    out = OB.write(df, meta, store=store)
    print("overseas bars: " + json.dumps(out))
    bad = bool(out["missing"]) or (out["shared_store"] and not out["pushed_to_shared_store"])
    if not a.no_vix_futures:
        from .. import vix_futures as VX
        try:
            vdf, vmeta = VX.build()
            vout = VX.write(vdf, vmeta, store=store or OB._store())
            print("vix futures: " + json.dumps(vout))
            # a contract file CBOE does not publish is named, not a failure
            bad = bad or (vout["shared_store"] and not vout["pushed_to_shared_store"])
            out["vix_futures_rows"] = vout["rows"]
        except Exception as e:  # noqa: BLE001 — named in the exit line; the bars above are written
            print(f"vix futures: FAILED: {e}", file=sys.stderr)
            bad = True
    try:
        from ..run_log import log_run
        log_run("overseas-bars", "write", "fail" if bad else "ok",
                summary=f"{out['series']} series, {out['rows']} rows, missing {out['missing'] or 'none'}")
    except Exception:  # noqa: BLE001 — the log is extra
        pass
    if bad:
        print(f"overseas bars: missing {out['missing']}; pushed={out['pushed_to_shared_store']}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
