"""Desk checks: can tonight's desk be used? Publishes them; one email, only when one is red.

    tradepro-desk-decisions            # print
    tradepro-desk-decisions --push     # publish today-setups/desk-decisions and mail when red
"""
from __future__ import annotations

import argparse

from .. import desk_decisions as DD


def text_of(art: dict) -> str:
    lines = ["TradePro desk checks", "", art["headline"], ""]
    for r in art["checks"]:
        lines.append(f"  [{r['status'].upper():9}] {r['label']}: {r['reason']}")
        if r.get("names"):
            lines.append(f"              names: {', '.join(r['names'])}")
    return "\n".join(lines + ["", "Nothing has been placed or closed."])


def main(argv: list[str] | None = None, *, send=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--push", action="store_true")
    a = ap.parse_args(argv)
    from .push_to_api import load_credentials
    base, token = load_credentials()
    art = DD.read(base, token)
    body = text_of(art)
    print(body)
    if not a.push:
        return 0
    from .income_spreads import _publish
    rc = _publish(base, token, DD.ARTIFACT_UNIVERSE, art, "tradepro-desk-decisions")
    red = [r for r in art["checks"] if r["status"] == DD.RED]
    if red:
        try:
            if send is None:
                from types import SimpleNamespace

                from .email_digest import resolve_smtp_creds, send_email
                send = lambda subject, text: send_email(SimpleNamespace(  # noqa: E731
                    subject=subject, text_body=text, pdf_bytes=None,
                    html_body="<pre style=\"font-family:monospace\">" + text.replace("<", "&lt;") + "</pre>"),
                    resolve_smtp_creds())
            send("[TradePro] NOT READY — " + ", ".join(r["label"] for r in red), body)
        except Exception as exc:  # noqa: BLE001 — the published row still says red
            print(f"WARNING: the desk-checks email could not be sent: {str(exc)[:120]}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
