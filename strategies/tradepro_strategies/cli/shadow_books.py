"""Publish the shadow books' scoreboard (no orders). See
tradepro_strategies/shadow_books.py and SHADOW_BOOKS_V1.md.

    tradepro-shadow-books            # print the scoreboard
    tradepro-shadow-books --push     # publish today-setups/shadow-books
"""
from __future__ import annotations

import argparse
import sys

import requests

from .. import shadow_books as B

ARTIFACT_UNIVERSE = "shadow-books"


def text(a: dict) -> str:
    lines = [f"SHADOW BOOKS ({a['version']}) — no orders; last session {(a.get('daily') or {}).get('last_session')}"]
    for r in a["scoreboard"]:
        if r.get("n") is None:
            lines.append(f"  {r['book']:22s} {r['verdict']}")
        elif "return_pct" in r:
            lines.append(f"  {r['book']:22s} {r['n']} decisions  {r['return_pct']:+.2f}% (control {r['control_return_pct']:+.2f}%)"
                         f"  worst DD {r['worst_dd_pct']:+.2f}% (control {r['control_worst_dd_pct']:+.2f}%)  → {r['verdict']}")
        else:
            lines.append(f"  {r['book']:22s} n={r['n']}  win {r.get('win_pct')}%  avg {r.get('avg_pct')}%"
                         + (f"  open {r['open']} at {r.get('open_avg_pct')}%" if r.get("open") else "")
                         + f"  → {r['verdict']}")
            if r.get("caveat"):
                lines.append(f"      ! {r['caveat']}")
    d = a.get("daily") or {}
    if d.get("missing") or d.get("poisoned") or d.get("stale"):
        lines.append(f"  NOT COVERED — missing {d.get('missing')} poisoned {d.get('poisoned')} stale {d.get('stale')}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--push", action="store_true")
    a = ap.parse_args(argv)
    sink: dict = {}
    art = B.build(sink=sink)
    print(text(art))
    if art["errors"]:
        print(f"books NOT computed: {art['errors']}", file=sys.stderr)
    if not a.push:
        return 0
    from .push_to_api import load_credentials
    base, token = load_credentials()
    body = {"universe": ARTIFACT_UNIVERSE, "label": "latest",
            "uploaded_by": "tradepro-shadow-books", "artifact": art}
    r = requests.post(f"{base.rstrip('/')}/api/ingest/today-setups", json=body,
                      headers={"Authorization": f"Bearer {token}"} if token else {},
                      timeout=(5, 60))
    if r.status_code >= 300:
        print(f"publish FAILED {r.status_code}: {r.text[:300]}", file=sys.stderr)
        return 1
    print(f"published {ARTIFACT_UNIVERSE}")
    # The trade log comes AFTER the publish and inside its own guard: the relative-drop
    # order lane reads the published record, and nothing here may cost it that.
    log_failed = trade_log(sink, base, token)
    return 1 if art["errors"] or log_failed else 0


def trade_log(sink: dict, base: str, token: str | None) -> bool:
    """Write each book's trades to the one trade log (SHADOW_BOOKS_V1_TRADE_LOG.md). True when any book failed."""
    try:
        from .. import strategy_trades as ST
        from ..observability import git_sha
        hdr = {"Authorization": f"Bearer {token}"} if token else {}

        def post(book, version, rows):
            r = requests.post(f"{base.rstrip('/')}/api/ingest/strategy-trades", headers=hdr, timeout=(5, 120),
                              json={"book": book, "rule_version": version, "rows": rows})
            if r.status_code != 200:
                raise RuntimeError(f"store answered HTTP {r.status_code}: {r.text[:200]}")
            j = r.json()
            return {k: j.get(k) for k in ("inserted", "updated", "revisions", "missing_in_replay")}

        def board(universe):
            r = requests.get(f"{base.rstrip('/')}/api/today-setups/{universe}/latest", headers=hdr, timeout=(5, 60))
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}")
            j = r.json() or {}
            return j.get("artifact") or j

        for universe, why in ST.board_books(board, sink).items():
            print(f"trade log: the {universe} board was not read ({why}); its books are not written tonight", file=sys.stderr)
        import os
        res = ST.write_books(sink, ST.live_context(base, token), post,
                             sha=git_sha() or os.environ.get("TRADEPRO_GIT_SHA"))
    except Exception as exc:  # noqa: BLE001 — named, and the scoreboard above is already published
        print(f"trade log NOT written: {type(exc).__name__}: {str(exc)[:300]}", file=sys.stderr)
        return True
    for book, r in res.items():
        if r["ok"]:
            print(f"trade log {book}: {r['rows']} rows ({r['closed']} closed); new {r.get('inserted')}, "
                  f"updated {r.get('updated')}, revisions {r.get('revisions')}, missing in replay {r.get('missing_in_replay')}")
        else:
            print(f"trade log {book} NOT written: {r['error']}", file=sys.stderr)
    return any(not r["ok"] for r in res.values())


if __name__ == "__main__":
    raise SystemExit(main())
