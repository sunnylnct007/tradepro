"""NEWS_IBKR_V1 step 1: ask IBKR for per-name headlines, top headlines and
the Briefing column, and print one table row each (status, count, sources,
newest time) for SHARED_CONTEXT. Read-only. Run it in the US session.

    tradepro-news-ibkr-retest AAPL JNJ CVX
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone


def row_for(d: dict) -> tuple[str, str, str, str]:
    """(status, count, sources, newest) from one API answer. Pure."""
    status = f"HTTP {d.get('httpStatus')}" if d.get("httpStatus") else "not reached"
    if not d.get("ok"):
        return status, "0", "", f"FAILED: {d.get('reason') or 'no reason given'}"
    if "text" in d:
        return status, "1", d.get("sourceCode") or "", f"{d.get('title')!r}, {len(d.get('text') or '')} chars, time {d.get('publishedAt') or 'not sent'}"
    items = d.get("items") or []
    codes = sorted({str(i.get("sourceCode")) for i in items if i.get("sourceCode")})
    newest = max((str(i.get("publishedAt")) for i in items if i.get("publishedAt")), default="no time on any row")
    return status, str(len(items)), ", ".join(codes), newest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("symbols", nargs="+")
    a = ap.parse_args(argv)
    import requests

    from ..news import _api_base_and_token
    base, token = _api_base_and_token()
    hdr = {"Authorization": f"Bearer {token}"} if token else {}

    def ask(path: str, **params) -> dict:
        try:
            r = requests.get(f"{base.rstrip('/')}/api/integrations/ibkr/{path}", params=params, headers=hdr, timeout=90)
            return r.json() if r.status_code == 200 else {"ok": False, "reason": f"TradePro API answered HTTP {r.status_code}"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "reason": f"{type(exc).__name__}: {str(exc)[:120]}"}

    print(f"IBKR news re-test, {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC\n")
    print("| Read | Status | Headlines | Source codes | Newest / detail |")
    print("|---|---|---|---|---|")
    failed = 0
    reads = [(s.upper(), ask(f"news/{s.upper()}", fresh="true", limit=100)) for s in a.symbols]
    reads += [("top", ask("market-news", category="top", limit=100)), ("briefing", ask("market-news", category="briefing"))]
    for name, d in reads:
        failed += 0 if d.get("ok") else 1
        print(f"| {name} | " + " | ".join(row_for(d)) + " |")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
