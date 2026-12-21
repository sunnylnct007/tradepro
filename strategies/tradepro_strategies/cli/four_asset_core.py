"""One tick of the four-asset core on IBKR PAPER (tradepro_strategies/four_asset_core.py).

    python -m tradepro_strategies.cli.four_asset_core               # buy what is missing, then publish the record
    python -m tradepro_strategies.cli.four_asset_core --record      # publish the record only, send nothing
    python -m tradepro_strategies.cli.four_asset_core --distribution EQQQ 41.20
                                                                    # log a cash distribution and reinvest it

Every order goes through the order book (/api/oms/orders) under strategy id
four_asset_core_gbp, so the risk gates run and the ledger separates it from the
other paper lanes. The account is the IBKR PAPER account; the API refuses a
live one.
"""
from __future__ import annotations

import argparse
import logging
import math
import os
from datetime import UTC, datetime

import requests

from .. import four_asset_core as F

_log = logging.getLogger(__name__)


class Api:
    def __init__(self) -> None:
        from .push_to_api import load_credentials
        self.base, self.token = load_credentials()
        self.base = self.base.rstrip("/")
        self.h = {"Authorization": f"Bearer {self.token}"} if self.token else {}

    def get(self, path: str, **params):
        r = requests.get(self.base + path, params=params or None, headers=self.h, timeout=30)
        r.raise_for_status()
        return r.json()

    def send(self, method: str, path: str, body) -> requests.Response:
        return requests.request(method, self.base + path, json=body, headers=self.h, timeout=60)

    def setting(self, key: str):
        r = requests.get(f"{self.base}/api/settings-kv/{key}", headers=self.h, timeout=20)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        v = r.json().get("value")
        import json
        return json.loads(v) if isinstance(v, str) else v

    def save_state(self, state: dict) -> None:
        r = self.send("PUT", f"/api/settings-kv/{F.STATE_KEY}", state)
        if r.status_code == 404:
            r = self.send("POST", "/api/settings-kv", {
                "Key": F.STATE_KEY, "Value": state, "ValueType": "json", "Category": "Paper",
                "Label": "Four-asset core: ledger and state",
                "Description": "Written by the four-asset core lane: monthly ledger lines, distributions, issues."})
        r.raise_for_status()


def own_orders(api: Api) -> list[dict]:
    d = api.get("/api/oms/orders", strategyId=F.SID, limit=500)
    d = d if isinstance(d, list) else d.get("orders") or d.get("items") or []
    return [o for o in d if o.get("strategyId") == F.SID]


def ensure_map(api: Api, issues: list[str]) -> bool:
    """The order book routes each line by the contract id held in broker_ticker_map."""
    try:
        have = {m["source_ticker"]: m["broker_ticker"] for m in api.get("/api/admin/broker-ticker-map", broker=F.BROKER)["mappings"]}
        for s, conid in F.LINES.items():
            if str(have.get(s)) != str(conid):
                r = api.send("PUT", f"/api/admin/broker-ticker-map/{F.BROKER}/{s}",
                             {"brokerTicker": str(conid), "note": "four-asset core: London pound line (LSEETF)"})
                r.raise_for_status()
        return True
    except Exception as exc:  # noqa: BLE001
        issues.append(f"contract ids could not be stored for routing ({str(exc)[:100]}): no order sent")
        return False


def prices(api: Api, issues: list[str]) -> tuple[dict[str, float], dict[str, str], dict[str, float]]:
    """(pounds per share, where from, the raw IBKR reading) per line. A held line is
    valued at market value / shares from the paper account; otherwise an IBKR quote
    by contract id. IBKR quotes these lines in pence: F.to_pounds settles the unit."""
    px, src, raw = {}, {}, {}
    try:
        for p in api.get("/api/integrations/ibkr/account-summary").get("positions") or []:
            s = str(p.get("symbol") or "").upper()
            q, mv = float(p.get("qty") or 0), float(p.get("marketValue") or 0)
            if s in F.LINES and q > 0 and mv > 0 and str(p.get("currency") or "").upper() in ("GBP", "GBX"):
                v = F.to_pounds(s, mv / q)
                if v:
                    px[s], src[s], raw[s] = v, "IBKR paper account: market value / shares", float(p.get("mark") or 0)
    except Exception as exc:  # noqa: BLE001
        issues.append(f"positions could not be read ({str(exc)[:80]})")
    for s, conid in F.LINES.items():
        if s in px:
            continue
        try:
            q = api.get("/api/integrations/ibkr/quote", symbol=s, conid_override=conid, fields="31,84,86").get("quote") or {}
            r = next((float(q[k]) for k in ("last", "ask", "bid") if isinstance(q.get(k), (int, float)) and q[k] > 0), None)
            v = F.to_pounds(s, r)
            if v:
                px[s], src[s], raw[s] = v, "IBKR quote", r
            elif r:
                issues.append(f"{s}: IBKR quote {r} is not a believable price in pence or pounds: not used")
        except Exception as exc:  # noqa: BLE001
            issues.append(f"{s}: no IBKR quote ({str(exc)[:80]})")
    return px, src, raw


def convert(api: Api, need_gbp: float, state: dict, issues: list[str]) -> None:
    """Hold pounds for the purchase: buy the shortfall with the base currency, once a day at most."""
    try:
        rows = {r["key"]: r for r in api.get("/api/integrations/ibkr/ledger")["rows"]}
    except Exception as exc:  # noqa: BLE001
        issues.append(f"cash by currency could not be read ({str(exc)[:80]}): no conversion sent; a purchase borrows pounds")
        return
    # BASE's own currency field reads "BASE"; the base currency is the row whose rate is 1.
    base = next((k for k, r in rows.items() if k != "BASE" and float(r.get("exchangeRate") or 0) == 1.0), None)
    gbp = float((rows.get("GBP") or {}).get("cash") or 0)
    fx = state.setdefault("fx", {})
    fx.update({"base_currency": base, "gbp_cash_before": round(gbp, 2), "read_utc": datetime.now(UTC).isoformat(timespec="seconds")})
    short = need_gbp - gbp
    if base == "GBP" or short <= 0:
        return
    today = f"{datetime.now(UTC):%Y-%m-%d}"
    if fx.get("sent_on") == today:
        return
    qty = int(math.ceil(short / 1000.0) * 1000)
    r = api.send("POST", "/api/integrations/ibkr/orders",
                 {"Symbol": "GBP.USD", "Side": "BUY", "Quantity": qty, "SecType": "CASH", "Conid": F.GBPUSD_CONID})
    fx.update({"sent_on": today, "gbp_bought": qty, "http": r.status_code, "answer": r.text[:200]})
    if r.status_code != 200:
        issues.append(f"conversion of {qty:,} pounds was not accepted (HTTP {r.status_code}): a purchase borrows pounds")


def order(api: Api, symbol: str, side: str, shares: int, tag: str, ref: float, issues: list[str]) -> str:
    """Send one market order through the order book. Returns its client order id."""
    cid = F.client_order_id(symbol, side, tag)
    body = {"ClientOrderId": cid, "Broker": F.BROKER, "Symbol": symbol, "Side": side,
            "Qty": shares, "OrderType": "MKT", "StrategyId": F.SID, "TimeInForce": "DAY", "PlacedBy": "STRATEGY_AUTO",
            "SignalRefPrice": ref}
    r = api.send("POST", "/api/oms/orders", body)
    if r.status_code == 409:                                # today's order for this line is already in the book
        issues.append(f"{symbol}: today's {side} order is in the order book and did not fill or was refused; not sent again today")
    elif r.status_code not in (200, 201):
        issues.append(f"{symbol}: {side} order refused by the order book (HTTP {r.status_code} {r.text[:120]})")
    else:
        st = (r.json() or {}).get("state")
        if st in ("PENDING_APPROVAL", "REJECTED"):
            issues.append(f"{symbol}: {side} order is {st} ({(r.json() or {}).get('cancelledReason') or 'a risk gate refused it'})")
    return cid


def buy(api: Api, symbol: str, shares: int, tag: str, ref: float, issues: list[str]) -> None:
    order(api, symbol, "BUY", shares, tag, ref, issues)


def reset(api: Api, quarter: str, now: datetime, orders: list[dict], held: dict, val: dict, raw: dict,
          state: dict, issues: list[str]) -> list[dict]:
    """Send the quarter-end reset: sells and buys that put each line back at 25%.
    Tried once a London day until the orders have filled; returns what this run sent."""
    today = f"{now.astimezone(F.LONDON):%Y-%m-%d}"
    rec = state.setdefault("resets", {}).setdefault(quarter, {"done": False, "sends": []})
    step = F.reset_step(rec, orders, today)
    if step == "done" and not rec.get("done"):
        rec.update({"done": True, "done_utc": now.isoformat(timespec="seconds")})
    if step != "send":
        return []
    if val.get("value_gbp") is None or any(held[s]["shares"] <= 0 for s in F.LINES):
        issues.append(f"reset for {quarter} not sent: the four lines are not all held and priced")
        return []
    trades = F.rebalance_trades(val)
    if not trades:
        rec.update({"done": True, "done_utc": now.isoformat(timespec="seconds"),
                    "note": f"no trade of {F.MIN_TRADE_GBP:.0f} pounds or more was needed"})
        return []
    if not ensure_map(api, issues):
        return []
    for t in trades:
        t["client_order_id"] = order(api, t["line"], t["side"], t["shares"], f"reset:{quarter}:{today}", raw[t["line"]], issues)
    rec["sends"].append({"date": today, "sent_utc": now.isoformat(timespec="seconds"), "trades": trades,
                         "weights_before_pct": {r["line"]: r.get("weight_pct") for r in val["rows"]}})
    return trades


def tick(record_only: bool, now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    api, issues = Api(), []
    cfg = api.setting(F.CONFIG_KEY) or {}
    core = float(cfg.get("core_gbp") or 0)
    state = api.setting(F.STATE_KEY) or {}
    try:
        orders = own_orders(api)
    except Exception as exc:  # noqa: BLE001 — an unreadable order book means no order
        orders, issues = None, issues + [f"the order book could not be read ({str(exc)[:100]}): no order sent"]
    px, src, raw = prices(api, issues)
    sent = []
    if not core:
        issues.append(f"core size is not set (settings {F.CONFIG_KEY}): nothing bought")
    elif orders is not None and not record_only and F.in_buy_window(now) and f"{now.astimezone(F.LONDON):%Y-%m-%d}" >= str(cfg.get("start") or ""):
        missing = [s for s in F.LINES if s not in F.open_buys(orders)]
        if missing and ensure_map(api, issues):
            convert(api, core * F.TARGET * len(missing), state, issues)
            for s in missing:
                n = F.shares_for(core * F.TARGET, px.get(s) or 0)
                if not n:
                    issues.append(f"{s}: no price to size the purchase: not bought")
                    continue
                buy(api, s, n, f"open:{now.astimezone(F.LONDON):%Y-%m-%d}", raw[s], issues)
                sent.append({"line": s, "shares": n, "sized_at_gbp": px[s], "pounds": round(n * px[s], 2), "price_from": src.get(s)})
            orders = own_orders(api)
    held = F.holdings(orders or [])
    dist = sum(float(d.get("gbp") or 0) for d in state.get("distributions", []))
    val = F.valuation(core, held, px, dist) if orders is not None and core else {"note": "not valued", "rows": []}
    if orders is not None and F.unpriced_fills(orders):
        issues.append(f"fills with no price in the order book: {', '.join(F.unpriced_fills(orders))}; cost and gain are wrong until they are priced")
    quarter = F.reset_quarter(now, str(cfg.get("start") or ""))
    reset_sent = []
    if quarter and orders is not None and core and not record_only and not sent and F.in_buy_window(now):
        reset_sent = reset(api, quarter, now, orders, held, val, raw, state, issues)
    late = [q for q, r in (state.get("resets") or {}).items() if not r.get("done") and q != quarter]
    if late:
        issues.append(f"quarter-end reset not completed for {', '.join(sorted(late))}: the lines were not put back to 25%")
    month = F.month_line_due(now, state.get("ledger", []))
    if month and val.get("value_gbp") is not None:
        state.setdefault("ledger", []).append(F.month_line(month, val, state, issues))
    state["last_run_utc"], state["last_issues"] = now.isoformat(timespec="seconds"), issues
    try:
        api.save_state(state)
    except Exception as exc:  # noqa: BLE001
        issues.append(f"state could not be saved ({str(exc)[:80]})")
    working = sorted({F.bare(o) for o in orders or [] if str(o.get("state") or "").upper() in F.WORKING})
    art = {"as_of_utc": now.isoformat(timespec="seconds"), "strategy_id": F.SID, "account": "IBKR paper",
           "study": "FOUR_ASSET_GBP_V1 (PASS on 4 of 5 gates; gold carries the smaller fall)",
           "rule": "25% each in CSP1, EQQQ, IBTL, SGLN; held whatever the market light says; reset to 25% each quarter-end",
           "core_set": bool(core), "start": cfg.get("start"), **val, "price_from": src,
           "orders_sent_this_run": sent, "orders_working": working, "currency_conversion": state.get("fx"),
           "quarter_end_reset": {"trades_if_reset_now": F.rebalance_trades(val) if val.get("invested_gbp") else [],
                                 "due_now_for": quarter, "sent_this_run": reset_sent, "history": state.get("resets", {}),
                                 "note": f"sent in the first London sessions of January, April, July and October; "
                                         f"a trade under {F.MIN_TRADE_GBP:.0f} pounds is not sent"},
           "reinvest_next_distribution_into": F.furthest_below(val) if val.get("rows") else None,
           "distributions": state.get("distributions", []), "monthly_ledger": state.get("ledger", []),
           "issues": issues, "review": "end of March 2027"}
    from . import push_to_api as _pta
    _pta.push("today-setups", {"universe": F.BOARD, "label": "latest", "uploaded_by": os.uname().nodename, "artifact": art},
              api.base, api.token)
    for i in issues:
        _log.error("four-asset core: %s", i)
    print(f"{F.SID}: sent {len(sent) + len(reset_sent)} order(s); value {val.get('value_gbp')}; {len(issues)} issue(s)")
    return 1 if issues else 0


def distribution(symbol: str, pounds: float) -> int:
    """Log a cash distribution, then buy the line furthest below 25% with it."""
    symbol = symbol.upper()
    if symbol not in F.DISTRIBUTING or pounds <= 0:
        raise SystemExit(f"a distribution comes from one of {F.DISTRIBUTING} and is above 0")
    api, issues = Api(), []
    state, cfg = api.setting(F.STATE_KEY) or {}, api.setting(F.CONFIG_KEY) or {}
    orders = own_orders(api)
    px, _, raw = prices(api, issues)
    before = sum(float(d.get("gbp") or 0) for d in state.get("distributions", []))
    val = F.valuation(float(cfg.get("core_gbp") or 0), F.holdings(orders), px, before)
    target = F.furthest_below(val)
    today = f"{datetime.now(F.LONDON):%Y-%m-%d}"
    n = F.shares_for(pounds, px.get(target) or 0) if target else 0
    entry = {"date": today, "from": symbol, "gbp": round(pounds, 2), "reinvested_into": target if n else None, "shares": n}
    state.setdefault("distributions", []).append(entry)
    api.save_state(state)
    if n and F.in_buy_window(datetime.now(UTC)) and ensure_map(api, issues):
        buy(api, target, n, f"reinvest:{today}:{symbol}", raw[target], issues)
    elif n:
        issues.append("London is shut: the distribution is logged and the purchase was not sent; run again in the session")
    print(entry, issues or "")
    return 1 if issues else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--record", action="store_true", help="publish the record; send no orders")
    ap.add_argument("--distribution", nargs=2, metavar=("LINE", "POUNDS"), help="log a cash distribution and reinvest it")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    if a.distribution:
        return distribution(a.distribution[0], float(a.distribution[1]))
    return tick(a.record)


if __name__ == "__main__":
    raise SystemExit(main())
