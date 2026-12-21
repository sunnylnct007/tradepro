"""The four-asset core, held on IBKR PAPER (owner asked 20 Dec 2026).

FOUR_ASSET_GBP_V1 passed 4 of 5 gates: S&P 500, Nasdaq 100, long Treasuries and
gold at 25% each, in pounds, with London lines. This module buys the four lines
once, values the holding, and writes a ledger line each month. It is held
whatever the market light says.

Sizes are the owner's and are NOT in this repository: the core size is read from
settings `four_asset_core` ({"core_gbp": ..., "start": "YYYY-MM-DD"}).

The quarterly reset is sent in the first London sessions of January, April,
July and October (the registered rule resets at each quarter-end, effective the
next session). Distributions are not read from IBKR: each is logged by hand.
"""
from __future__ import annotations

import hashlib
import math
import uuid
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

SID = "four_asset_core_gbp"
BROKER = "IBKR_PAPER"
BOARD = "four-asset-core"
CONFIG_KEY, STATE_KEY = "four_asset_core", "four_asset_core_state"
LONDON = ZoneInfo("Europe/London")

#: London pound line -> IBKR contract id (LSEETF). Looked up in IBKR on 20 Dec 2026.
#: EQQQ and SGLN are also US tickers of unrelated instruments, so every order
#: and quote goes by contract id, never by a symbol search.
LINES = {"CSP1": 78999225, "EQQQ": 35628280, "IBTL": 181150859, "SGLN": 86656185}
SLEEVE = {"CSP1": "S&P 500", "EQQQ": "Nasdaq 100", "IBTL": "US Treasuries 20+ years", "SGLN": "gold"}
DISTRIBUTING = ("EQQQ", "IBTL")
GBPUSD_CONID = 12087797
#: Rough pound price of each line in December 2026. ONLY a guard on units: IBKR
#: quotes and fills these lines in PENCE (measured 20 Dec 2026: CSP1 read 61750
#: against a close of about 617 pounds), and a 100-fold error would buy 100
#: times too many shares. A reading is accepted only within 5x either way.
REF_GBP = {"CSP1": 617.0, "EQQQ": 529.0, "IBTL": 2.32, "SGLN": 55.4}
TARGET = 0.25
BAND = (0.20, 0.30)
BUY_WINDOW = (time(8, 5), time(16, 20))          # London: after the opening auction, before the close
DEAD = ("REJECTED", "CANCELLED", "EXPIRED")
WORKING = ("SUBMITTED", "WORKING", "PARTIALLY_FILLED", "PENDING_APPROVAL")
RESET_MONTHS, RESET_DAYS = (1, 4, 7, 10), 7       # the reset is tried in the first 7 days after a quarter-end
#: A reset trade smaller than this is not sent: it is below what a London order costs to place.
MIN_TRADE_GBP = 50.0


def in_buy_window(now: datetime) -> bool:
    """A London weekday between 08:05 and 16:20. Bank holidays are not modelled:
    an order sent on one is a DAY order that expires unfilled and is retried."""
    t = now.astimezone(LONDON)
    return t.weekday() < 5 and BUY_WINDOW[0] <= t.time() < BUY_WINDOW[1]


def to_pounds(line: str, raw: float | None) -> float | None:
    """A quote, mark or fill price for this line, in pounds. IBKR gives pence for
    quotes and fills; a mark may come in pounds. Whichever of raw/100 and raw sits
    within 5x of the line's rough pound price is the answer; neither = unknown."""
    ref = REF_GBP.get(line)
    if not raw or not ref or not math.isfinite(raw) or raw <= 0:
        return None
    for v in (raw / 100.0, raw):
        if ref / 5 <= v <= ref * 5:
            return v
    return None


def shares_for(pounds: float, price: float) -> int:
    """Whole shares that fit in the sleeve at this price. 0 for a price that is not one."""
    if not price or price <= 0 or not math.isfinite(price):
        return 0
    return int(pounds // price)


def client_order_id(symbol: str, side: str, tag: str) -> str:
    """Same strategy, line, side and tag -> same id, so a second run cannot place the order twice."""
    return str(uuid.UUID(hashlib.md5(f"{SID}:{symbol}:{side}:{tag}".encode()).hexdigest()))


def bare(o: dict) -> str:
    return str(o.get("symbol") or "").split("_")[0].upper()


def holdings(orders: list[dict]) -> dict[str, dict]:
    """Per line, from this strategy's own fills: shares held, pounds paid less pounds received."""
    out = {s: {"shares": 0.0, "cost_gbp": 0.0, "bought_gbp": 0.0} for s in LINES}
    for o in orders:
        s, q = bare(o), float(o.get("filledQty") or 0)
        if s not in out or q <= 0:
            continue
        p = to_pounds(s, float(o.get("avgFillPrice") or 0)) or 0.0
        sign = 1 if str(o.get("side") or "").upper() == "BUY" else -1
        out[s]["shares"] += sign * q
        out[s]["cost_gbp"] += sign * q * p
        if sign > 0:
            out[s]["bought_gbp"] += q * p
    return out


def open_buys(orders: list[dict]) -> set[str]:
    """Lines with a BUY that is filled or still working: nothing more is sent for them."""
    return {bare(o) for o in orders
            if str(o.get("side") or "").upper() == "BUY" and str(o.get("state") or "").upper() not in DEAD}


def unpriced_fills(orders: list[dict]) -> list[str]:
    """Filled orders whose price is missing or is not a believable price for the line."""
    return sorted({bare(o) for o in orders if bare(o) in LINES and float(o.get("filledQty") or 0) > 0
                   and not to_pounds(bare(o), float(o.get("avgFillPrice") or 0))})


def valuation(core_gbp: float, held: dict[str, dict], prices: dict[str, float], distributions_gbp: float) -> dict:
    """Value in pounds, gain against the core size, weights of the invested part, and the band reading.

    Cash = the core size, plus distributions received, less what the fills cost.
    A line with shares and no price makes the whole value unknown, never a guess.
    """
    rows, invested, missing = [], 0.0, []
    for s in LINES:
        sh, px = held[s]["shares"], prices.get(s)
        val = sh * px if sh and px else (0.0 if not sh else None)
        if val is None:
            missing.append(s)
        else:
            invested += val
        rows.append({"line": s, "sleeve": SLEEVE[s], "shares": sh, "price_gbp": px, "value_gbp": None if val is None else round(val, 2),
                     "cost_gbp": round(held[s]["cost_gbp"], 2)})
    cash = core_gbp + distributions_gbp - sum(h["cost_gbp"] for h in held.values())
    if missing:
        return {"rows": rows, "cash_gbp": round(cash, 2), "value_gbp": None, "gain_gbp": None,
                "note": f"no price for {', '.join(missing)}: the value is not known"}
    for r in rows:
        r["weight_pct"] = round(100 * r["value_gbp"] / invested, 2) if invested else None
    total = invested + cash
    out_of_band = [r["line"] for r in rows if r["weight_pct"] is not None
                   and not BAND[0] * 100 <= r["weight_pct"] <= BAND[1] * 100]
    return {"rows": rows, "cash_gbp": round(cash, 2), "invested_gbp": round(invested, 2), "value_gbp": round(total, 2),
            "gain_gbp": round(total - core_gbp, 2),
            "gain_pct": round(100 * (total / core_gbp - 1), 2) if core_gbp else None,
            "band_rule": {"would_reset": bool(out_of_band), "lines_outside_20_30": out_of_band,
                          "note": "report only: the registered rule is the quarterly reset"}}


def furthest_below(val: dict) -> str | None:
    """The line furthest below 25%: where a distribution is reinvested."""
    rows = [r for r in val.get("rows", []) if r.get("weight_pct") is not None]
    return min(rows, key=lambda r: r["weight_pct"])["line"] if rows else None


def rebalance_trades(val: dict, min_pounds: float = MIN_TRADE_GBP) -> list[dict]:
    """Whole-share trades that put each line back at 25% of the invested part.
    A trade under min_pounds is left out."""
    if not val.get("invested_gbp"):
        return []
    out = []
    for r in val["rows"]:
        diff = TARGET * val["invested_gbp"] - r["value_gbp"]
        n = int(abs(diff) // r["price_gbp"]) if r["price_gbp"] else 0
        if n and n * r["price_gbp"] >= min_pounds:
            out.append({"line": r["line"], "side": "BUY" if diff > 0 else "SELL", "shares": n, "pounds": round(n * r["price_gbp"], 2)})
    return out


def reset_quarter(now: datetime, start: str = "") -> str | None:
    """The quarter whose reset is due now ('2026Q4'), or None. Due in the first
    RESET_DAYS days of January, April, July and October, for a holding that began
    on or before that quarter-end."""
    t = now.astimezone(LONDON)
    if t.month not in RESET_MONTHS or t.day > RESET_DAYS:
        return None
    quarter_end = t.date().replace(day=1) - timedelta(days=1)
    if start and str(start) > quarter_end.isoformat():
        return None
    return f"{quarter_end.year}Q{quarter_end.month // 3}"


def reset_step(rec: dict, orders: list[dict], today: str) -> str:
    """What this run does for a quarter's reset, from its record and the order book:
    'done' (already complete, or the last send has fully filled), 'wait' (orders sent
    today or still working), or 'send' (nothing sent yet, or an earlier day's send
    did not fully fill: the trades are worked out again from today's weights)."""
    if rec.get("done"):
        return "done"
    if any(str(o.get("state") or "").upper() in WORKING for o in orders):
        return "wait"
    sends = rec.get("sends") or []
    if not sends:
        return "send"
    by_id = {str(o.get("clientOrderId")): o for o in orders}
    last = sends[-1]
    if last["trades"] and all(float((by_id.get(t["client_order_id"]) or {}).get("filledQty") or 0) >= t["shares"] for t in last["trades"]):
        return "done"
    return "wait" if last.get("date") == today else "send"


def last_weekday(d: date) -> date:
    """The last weekday of d's month."""
    nxt = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    x = nxt - timedelta(days=1)
    while x.weekday() >= 5:
        x -= timedelta(days=1)
    return x


def month_line_due(now: datetime, ledger: list[dict]) -> str | None:
    """'YYYY-MM' when this run should write the month's line: the last weekday of the
    month, after the London close, and no line for that month yet."""
    t = now.astimezone(LONDON)
    key = f"{t:%Y-%m}"
    if t.date() != last_weekday(t.date()) or t.time() < time(16, 35):
        return None
    return None if any(row.get("month") == key for row in ledger) else key


def month_line(month: str, val: dict, state: dict, issues: list[str]) -> dict:
    prev = [row for row in state.get("ledger", []) if row.get("value_gbp") is not None]
    base = prev[-1]["value_gbp"] if prev else None
    dist = [d for d in state.get("distributions", []) if str(d.get("date", "")).startswith(month)]
    return {"month": month, "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
            "value_gbp": val.get("value_gbp"), "gain_gbp": val.get("gain_gbp"), "gain_pct": val.get("gain_pct"),
            "change_on_last_line_gbp": None if base is None or val.get("value_gbp") is None else round(val["value_gbp"] - base, 2),
            "weights_pct": {r["line"]: r.get("weight_pct") for r in val.get("rows", [])},
            "distributions_gbp": round(sum(float(d.get("gbp") or 0) for d in dist), 2),
            "band_rule_would_reset": (val.get("band_rule") or {}).get("would_reset"),
            "quarter_end": month[-2:] in ("03", "06", "09", "12"),
            "issues": issues}
