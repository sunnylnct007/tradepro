"""The sector-washout PAPER feed, one night (SECTOR_WASHOUT_FORWARD_V1.md).

    tradepro-sector-washout            # evaluate and print; publish nothing
    tradepro-sector-washout --push     # also publish the artifact and append to the candidate log

Publishes a list. Places no order.
"""
from __future__ import annotations

import argparse
import sys

ARTIFACT_UNIVERSE = "sector_washout"


def main(argv: list[str] | None = None) -> int:
    import requests
    from .. import sector_washout_feed as F
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--push", action="store_true")
    a = ap.parse_args(argv)
    from .push_to_api import load_credentials
    base, token = load_credentials()
    try:
        art, rows = F.build(base, token)
    except Exception as e:  # noqa: BLE001 — named, logged, and the step fails: a silent night is a hole in the record
        print(f"sector washout: NOT evaluated: {e}", file=sys.stderr)
        _log("fail", str(e)[:200])
        return 1
    print(F.text(art))
    if not a.push:
        return 0
    hdr = {"Authorization": f"Bearer {token}"} if token else {}
    # the log first: a published trigger that is not on the record cannot be graded later
    if rows:
        lr = requests.post(f"{base.rstrip('/')}/api/candidate-log", json=rows, headers=hdr, timeout=60)
        if lr.status_code >= 300:
            print(f"candidate log FAILED {lr.status_code}: {lr.text[:200]} — nothing published", file=sys.stderr)
            _log("fail", f"candidate log {lr.status_code}")
            return 1
        print(f"forward-test record: {len(rows)} row(s) logged")
    r = requests.post(f"{base.rstrip('/')}/api/ingest/today-setups",
                      json={"universe": ARTIFACT_UNIVERSE, "label": "latest",
                            "uploaded_by": "tradepro-sector-washout", "artifact": art},
                      headers=hdr, timeout=(5, 60))
    if r.status_code >= 300:
        print(f"publish FAILED {r.status_code}: {r.text[:300]}", file=sys.stderr)
        _log("fail", f"publish {r.status_code}")
        return 1
    print(f"published {ARTIFACT_UNIVERSE}")
    _log("ok", art["headline"][:200])
    return 0


def _log(status: str, summary: str) -> None:
    try:
        from ..run_log import log_run
        log_run("sector-washout", "evaluate", status, summary=summary)
    except Exception:  # noqa: BLE001 — the log is extra
        pass


if __name__ == "__main__":
    sys.exit(main())
