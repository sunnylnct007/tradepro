"""What the PAPER accounts' own fills say (owner asked 19 Dec 2026).

Not a backtest and not a gated test: a measurement of every broker-confirmed
fill on the IBKR paper and T212 demo accounts against that session's official
open and close, and of every round trip against the same trade booked at
closes or at opens. It answers what a rule tested on daily closes loses or
gains when our lanes actually trade it.

    python -m backtests.studies.paper_execution_v1            # print
    python -m backtests.studies.paper_execution_v1 --write    # also backtests/paper_execution_v1_result.json

Reads: /api/oms/orders (the order record) and /api/marketdata/candles (the
golden bar store). Aggregates only: no order is listed by name.
"""
from __future__ import annotations

import argparse
import collections
import json
import statistics as st
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
BROKERS = ("IBKR_PAPER", "T212_DEMO")
OUT = Path(__file__).resolve().parents[1] / "paper_execution_v1_result.json"


def bucket(t: datetime) -> str:
    m = t.hour * 60 + t.minute
    return ("open (to 09:45)" if m <= 585 else "morning" if m < 690 else "midday" if m < 930
            else "late (15:30 on)" if m <= 960 else "after hours")


def stats(v: list[float]) -> dict | None:
    if not v:
        return None
    s = sorted(v)
    return {"n": len(v), "mean_bp": round(st.mean(v), 1), "median_bp": round(st.median(v), 1),
            "p10_bp": round(s[int(.1 * (len(s) - 1))], 1), "p90_bp": round(s[int(.9 * (len(s) - 1))], 1),
            "median_abs_bp": round(st.median([abs(x) for x in v]), 1)}


def fills(orders: list[dict], bars: dict[str, dict[str, dict]]) -> list[dict]:
    out = []
    for o in orders:
        if not (o.get("broker") in BROKERS and o.get("state") == "FILLED" and o.get("fillOrigin") == "broker"
                and o.get("avgFillPrice")):
            continue
        t = datetime.fromisoformat(o["lastStateChangeAtUtc"][:19]).replace(tzinfo=timezone.utc).astimezone(NY)
        sym = str(o["symbol"]).split("_")[0]
        out.append({"lane": o.get("strategyId") or "no strategy", "sym": sym, "side": o["side"], "qty": o["filledQty"],
                    "px": float(o["avgFillPrice"]), "t": t, "bar": (bars.get(sym) or {}).get(t.date().isoformat()),
                    "type": o.get("orderType"), "ref": float(o.get("signalRefPrice") or 0),
                    "signal_bar": str(o.get("signalBar") or "")[:10]})
    return out


def round_trips(F: list[dict]) -> dict[str, list[dict]]:
    """FIFO per lane and name, both sides broker-confirmed."""
    out: dict[str, list[dict]] = collections.defaultdict(list)
    for lane in sorted({f["lane"] for f in F}):
        lots: dict[str, list] = collections.defaultdict(list)
        for f in sorted((f for f in F if f["lane"] == lane), key=lambda f: f["t"]):
            if f["side"] == "BUY":
                lots[f["sym"]].append([f["qty"], f])
                continue
            rem = f["qty"]
            while rem > 1e-9 and lots[f["sym"]]:
                lot = lots[f["sym"]][0]
                m, b = min(rem, lot[0]), lot[1]
                both = bool(f["bar"] and b["bar"])
                out[lane].append({"real": f["px"] / b["px"] - 1, "usd": m * (f["px"] - b["px"]),
                                  "days": (f["t"].date() - b["t"].date()).days,
                                  "at_closes": f["bar"]["close"] / b["bar"]["close"] - 1 if both else None,
                                  "at_opens": f["bar"]["open"] / b["bar"]["open"] - 1 if both else None})
                lot[0] -= m
                rem -= m
                if lot[0] <= 1e-9:
                    lots[f["sym"]].pop(0)
    return out


def measure(orders: list[dict], bars: dict[str, dict[str, dict]]) -> dict:
    F = fills(orders, bars)
    B = [f for f in F if f["bar"]]
    eq = [o for o in orders if o.get("broker") in BROKERS]

    def cost(f: dict, k: str) -> float:
        return (1 if f["side"] == "BUY" else -1) * (f["px"] / f["bar"][k] - 1) * 1e4

    def where(**kw):
        return [f for f in B if all((bucket(f["t"]) if k == "when" else f[k]) == v for k, v in kw.items())]

    lanes = {}
    for lane, R in round_trips(F).items():
        m = [r for r in R if r["at_closes"] is not None]
        lanes[lane] = {
            "round_trips": len(R), "mean_pct": round(100 * st.mean(r["real"] for r in R), 2),
            "median_pct": round(100 * st.median(r["real"] for r in R), 2),
            "won_pct": round(100 * sum(r["real"] > 0 for r in R) / len(R)),
            "median_days_held": st.median(r["days"] for r in R), "usd": round(sum(r["usd"] for r in R)),
            "minus_same_trade_at_closes_pts": round(100 * st.mean(r["real"] - r["at_closes"] for r in m), 2) if m else None,
            "minus_same_trade_at_opens_pts": round(100 * st.mean(r["real"] - r["at_opens"] for r in m), 2) if m else None}
    gap = {}
    for lane in sorted({f["lane"] for f in B}):
        v = [f for f in B if f["lane"] == lane and f["side"] == "BUY" and f["ref"] > 0]
        if v:
            gap[lane] = {"signal_close_to_fill_session_open": stats([(f["bar"]["open"] / f["ref"] - 1) * 1e4 for f in v]),
                         "signal_close_to_fill": stats([(f["px"] / f["ref"] - 1) * 1e4 for f in v])}
    sells = [f for f in F if f["side"] == "SELL"]
    filled = [o for o in eq if o.get("state") == "FILLED"]
    return {
        "orders": len(eq), "by_state": dict(collections.Counter(o.get("state") for o in eq)),
        "fills_broker_confirmed": len(F), "fills_written_by_a_reconciler_excluded": len(filled) - len(F),
        "fills_with_a_stored_bar_for_the_session": len(B),
        "first_order": min(str(o.get("createdAtUtc"))[:10] for o in eq), "last_order": max(str(o.get("createdAtUtc"))[:10] for o in eq),
        "not_filled_by_reason": dict(collections.Counter(
            (o.get("cancelledReason") or "no reason recorded")[:40] for o in eq if o.get("state") != "FILLED").most_common(6)),
        "market_orders_at_the_open_vs_official_open": {
            "buys": stats([cost(f, "open") for f in where(side="BUY", type="MKT", when="open (to 09:45)")]),
            "sells": stats([cost(f, "open") for f in where(side="SELL", type="MKT", when="open (to 09:45)")])},
        "limit_buys_late_in_the_session_vs_official_close": stats([cost(f, "close") for f in where(side="BUY", type="LMT", when="late (15:30 on)")]),
        "fills_outside_the_days_range": sum(1 for f in B if f["lane"] != "no strategy"
                                            and not f["bar"]["low"] * .999 <= f["px"] <= f["bar"]["high"] * 1.001),
        "buy_signals_overnight": gap, "round_trips_by_lane": lanes,
        "what_the_record_cannot_answer": {
            "sell_fills": len(sells), "sell_fills_carrying_the_price_the_exit_was_decided_on": sum(1 for f in sells if f["ref"] > 0),
            "note": "exit cost against the deciding close could not be measured for any lane before 19 Dec 2026"},
        "sign": "cost in basis points; positive = worse for us (paid more on a buy, received less on a sell)",
    }


def load(base: str, token: str | None) -> tuple[list[dict], dict]:
    import requests
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {token}"} if token else {})
    d = s.get(f"{base}/api/oms/orders", params={"limit": 5000}, timeout=90).json()
    orders = d if isinstance(d, list) else (d.get("orders") or d.get("items") or [])
    eq = [o for o in orders if o.get("broker") in BROKERS and o.get("state") == "FILLED"]
    first = min(str(o["createdAtUtc"])[:10] for o in eq)
    bars = {}
    for sym in sorted({str(o["symbol"]).split("_")[0] for o in eq}):
        r = s.get(f"{base}/api/marketdata/candles", timeout=60,
                  params={"symbol": sym, "from": first, "to": datetime.now(timezone.utc).date().isoformat(), "interval": "1d"})
        bars[sym] = {c["timestamp"][:10]: c for c in (r.json().get("candles") or [])} if r.status_code == 200 else {}
    return orders, bars


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    from tradepro_strategies.cli.push_to_api import load_credentials
    base, token = load_credentials()
    res = measure(*load(base.rstrip("/"), token))
    res["as_of_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    print(json.dumps(res, indent=1))
    if a.write:
        OUT.write_text(json.dumps(res, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
