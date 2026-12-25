"""The trade list: every name, one result, one reason. No orders.

    tradepro-trade-list            # build from stored quotes; print
    tradepro-trade-list --push     # publish today-setups/trade_list and store the record

Runs after the nightly spread list (Fargate catch-up) and inside each live
spread run (10:00 and 13:00 New York), which calls `publish` with its quotes.
"""
from __future__ import annotations

import argparse
import json

from .. import trade_list as T

PROCESS = "trade-list"


def store_record(base: str, token: str, art: dict) -> str:
    """Store READY / CLOSE / stored-pass rows and the price-only spreads; grade settled ones."""
    import requests

    from .. import income_spreads as I
    from .. import spread_candidates as C
    h = {"Authorization": f"Bearer {token}"} if token else {}
    old = I._kv_get(base, token, T.RECORD_KEY) or []
    old = json.loads(old) if isinstance(old, str) else old
    old = old.get("rows", []) if isinstance(old, dict) else old
    uni = "spread_candidates_live" if art.get("mode") == "live" else C.ARTIFACT_UNIVERSE
    r = requests.get(f"{base.rstrip('/')}/api/today-setups/{uni}/latest", headers=h, timeout=30)
    price_only = ((r.json().get("artifact") or {}).get("candidates") or []) if r.status_code == 200 else []
    rec = T.merge_record(old, T.record_rows(art, price_only))
    settled = I.last_settled_session()
    closes: dict[str, dict] = {}

    def close_on(sym: str, day: str) -> float | None:
        if sym not in closes:
            from ..daily_bars import load_bars
            b = load_bars(sym, "1d", lookback_days=200, fetched_by=T.ARTIFACT_UNIVERSE)
            closes[sym] = {} if b is None else {str(i)[:10]: float(v) for i, v in b["close"].items()}
        return closes[sym].get(day)
    graded = T.grade(rec, close_on, settled.isoformat()) if settled else 0
    body = {"rows": rec, "summary": T.record_summary(rec)}
    w = requests.put(f"{base.rstrip('/')}/api/settings-kv/{T.RECORD_KEY}", json=body, headers=h, timeout=30)
    if w.status_code == 404:
        w = requests.post(f"{base.rstrip('/')}/api/settings-kv", headers=h, timeout=30, json={
            "Key": T.RECORD_KEY, "Value": body, "ValueType": "json", "Category": "Trade list",
            "Label": "Trade list record", "Description": "READY, CLOSE and price-only spreads by date, graded at expiry"})
    w.raise_for_status()
    art["record"] = body["summary"]
    return f"record {len(rec)} rows, {graded} graded now"


def store_bid_record(base: str, token: str, art: dict) -> str:
    """BID_CREDIT_RECORD_V1: store every pair that passed the price rule at the bid/ask credit in
    this build, with its similar-movers reading; settle the expired ones. Paper only, no orders."""
    import requests

    from .. import income_spreads as I
    h = {"Authorization": f"Bearer {token}"} if token else {}
    old = I._kv_get(base, token, T.BID_RECORD_KEY) or []
    old = json.loads(old) if isinstance(old, str) else old
    old = old.get("rows", []) if isinstance(old, dict) else old
    rec, dropped = T.merge_bid_record(old, T.bid_record_rows(art))
    settled = I.last_settled_session()
    closes: dict[str, dict] = {}

    def close_on(sym: str, day: str) -> float | None:
        if sym not in closes:
            from ..daily_bars import load_bars
            b = load_bars(sym, "1d", lookback_days=200, fetched_by=T.ARTIFACT_UNIVERSE)
            closes[sym] = {} if b is None else {str(i)[:10]: float(v) for i, v in b["close"].items()}
        return closes[sym].get(day)
    graded = T.grade(rec, close_on, settled.isoformat()) if settled else 0
    summary = T.bid_record_summary(rec)
    body = {"spec": T.BID_SPEC, "rows": rec, "summary": summary, "dropped_for_room": dropped}
    w = requests.put(f"{base.rstrip('/')}/api/settings-kv/{T.BID_RECORD_KEY}", json=body, headers=h, timeout=30)
    if w.status_code == 404:
        w = requests.post(f"{base.rstrip('/')}/api/settings-kv", headers=h, timeout=30, json={
            "Key": T.BID_RECORD_KEY, "Value": body, "ValueType": "json", "Category": "Trade list",
            "Label": "Bid-credit paper record",
            "Description": "Every pair that passed the price rule at the bid/ask credit, with similar movers, settled at expiry"})
    w.raise_for_status()
    art["bid_credit_record"] = {"spec": T.BID_SPEC, "passed_in_this_build": len(art.get("bid_credit_passes") or []),
                                "summary": summary, **({"dropped_for_room": dropped} if dropped else {})}
    return f"bid-credit record {len(rec)} rows, {graded} settled now" + (f", {dropped} DROPPED for room" if dropped else "")


def publish(base: str, token: str, art: dict) -> int:
    """Store the record, publish the artifact, write the run log. Used by this CLI and the live run."""
    from .income_spreads import _publish
    note, status = "", "ok"
    try:
        note = store_record(base, token, art)
    except Exception as exc:  # noqa: BLE001 — the list still publishes; the record's failure is named
        note, status = f"RECORD NOT STORED: {type(exc).__name__}: {str(exc)[:120]}", "warn"
        art["record_note"] = note
    try:
        note += "; " + store_bid_record(base, token, art)
    except Exception as exc:  # noqa: BLE001 — named, never silent; the list still publishes
        bad = f"BID-CREDIT RECORD NOT STORED: {type(exc).__name__}: {str(exc)[:120]}"
        note, status = f"{note}; {bad}", "warn"
        art["bid_credit_record"] = {"spec": T.BID_SPEC, "error": bad}
    rc = _publish(base, token, T.ARTIFACT_UNIVERSE, art, "tradepro-trade-list")
    down = [f"{k}: {v}" for k, v in (art.get("sources") or {}).items() if str(v).startswith("DOWN")]
    line = f"{art['headline']}; {note}" + (f"; sources down: {'; '.join(down)}" if down else "")
    print("trade list: " + line)
    try:
        from ..run_log import log_run
        status = "fail" if rc else "warn" if down or status == "warn" else "ok"
        log_run(PROCESS, "build", status, summary=line[:300], error=(line[:600] if status != "ok" else None))
    except Exception:  # noqa: BLE001 — the log is extra
        pass
    return rc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--symbols")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    from .push_to_api import load_credentials
    base, token = load_credentials()
    only = [x.strip().upper() for x in a.symbols.split(",") if x.strip()] if a.symbols else None
    art = T.build(base, token, only=only)
    if a.json:
        print(json.dumps(art, indent=1, default=str))
    if a.push and only:
        print("not published: a --symbols run is a partial list")
    elif a.push:
        return publish(base, token, art)
    print(art["headline"])
    for r in art["rows"]:
        if r["result"] != T.NO:
            print(f"  {r['symbol']:5} {r['side']} {r['result']:5} {r['reason'][:120]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
