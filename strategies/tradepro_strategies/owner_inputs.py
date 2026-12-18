"""Owner inputs — the few figures and decisions only the owner can supply,
writable by the reviewing agent over MCP (owner, 28 Nov 2026: "ensure the
update functionality is available to claude for review").

The owner reviews TradePro through another Claude session on the REMOTE,
read-only MCP endpoint. Until now that agent could read every block but could
not record the owner's answer to it — the cash figure, a per-contract
decision on a short put, the hike odds — so each one waited for a terminal.

The boundary stays tight. This module writes ONLY the fields below, each:
  - DISPLAY-ONLY: read by the put book, the cash calendar and the stress test
    to classify and to warn. Nothing that places, sizes or releases an order
    reads any of them. TradePro never places on the live account (OWNER
    BASICS 1), and these fields cannot change that.
  - validated (type, range, allowed decisions), with a REQUIRED reason;
  - stamped with the date it was set, so a stale figure is visible;
  - appended to an audit log (settings-kv `owner_inputs_log`: when, field,
    old, new, reason, via) — nothing is overwritten silently.
Anything outside this list is refused by name.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Callable

LOG_KEY = "owner_inputs_log"
LOG_KEEP = 500
PUT_DECISIONS = ("ACCEPT", "CLOSE", "HOLD", "ROLL", "CLEAR")

# field -> (settings-kv key, value path inside it, what reads it)
FIELDS: dict[str, dict] = {
    "cash_available_usd": {"key": "risk_guardrails", "path": "cash_available_usd", "as_of": "cash_available_as_of",
                           "read_by": "put book ACCEPT test and the cash calendar"},
    "account_value_usd": {"key": "risk_guardrails", "path": "account_value_usd", "as_of": "account_value_as_of",
                          "read_by": "the live book's put limits, exposure and stress test (in place of the fixed figure on the job)"},
    "account_floor_gbp": {"key": "risk_guardrails", "path": "account_floor_gbp", "as_of": "account_floor_as_of",
                          "read_by": "the stress test and the daily book risk check: the level net liquidation is tested against"},
    "fomc_hike_odds_pct": {"key": "macro", "path": "fomc_hike_odds_pct", "as_of": "fomc_hike_odds_as_of",
                           "read_by": "the FOMC stress test (display)"},
    "trade_fit_symbol": {"key": "trade_fit", "path": "extra_symbols", "as_of": "extra_symbols_as_of",
                         "read_by": "the trade-fit scan scores it and the daily harvest keeps its bars current (display only)"},
    "spread_rule": {"key": "spread_rule", "path": None, "as_of": "as_of",
                    "read_by": "spread_check's verdict (owner rule 4 Dec 2026: the trade makes money on average) — advisory, places nothing"},
    "put_override": {"key": "put_overrides", "path": None, "as_of": None,
                     "read_by": "put book row (shown beside the engine's verdict) and the cash calendar's 'after planned closes'"},
    "price_level": {"key": "price_levels", "path": None, "as_of": "as_of",
                    "read_by": "the price-level watcher (checks every 15 minutes in the regular session and emails once when the level is reached) and the levels board — an alert, places nothing",
                    "takes_effect": "at the watcher's next 15-minute check"},
}

#: the most price levels kept active at once
MAX_PRICE_LEVELS = 60
_LEVEL_RE = __import__("re").compile(r"^\s*([A-Za-z][A-Za-z0-9.\-]{0,11})\s*(>=|<=|>|<)\s*\$?\s*([0-9]+(?:\.[0-9]+)?)\s*$")


def level_id(symbol: str, op: str, level: float) -> str:
    return f"{symbol}-{'GE' if op == '>=' else 'LE'}-{level:g}"


class OwnerInputError(ValueError):
    pass


#: spread_rule parts and their allowed ranges (inclusive)
SPREAD_RULE_RANGES = {
    "expectancy_multiple": (1.0, 5.0),
    "min_credit_share": (0.0, 0.5),
    "min_credit_usd": (0.0, 20.0),
    "max_loss_gbp": (100.0, 20_000.0),
}


def validate(field: str, value: Any, reason: str, contract: str | None) -> Any:
    if field not in FIELDS:
        raise OwnerInputError(f"'{field}' is not an owner input; allowed: {', '.join(sorted(FIELDS))}")
    if not (reason or "").strip():
        raise OwnerInputError("a reason is required — it is what the audit log shows the owner later")
    if field in ("cash_available_usd", "account_value_usd"):
        try:
            v = float(value)
        except (TypeError, ValueError):
            raise OwnerInputError(f"{field} must be a number of US dollars, got {value!r}") from None
        if v < 0:
            raise OwnerInputError(f"{field} cannot be negative")
        if field == "account_value_usd" and v == 0:
            raise OwnerInputError("account_value_usd must be above zero")
        return round(v, 2)
    if field == "account_floor_gbp":
        try:
            v = float(value)
        except (TypeError, ValueError):
            raise OwnerInputError(f"account_floor_gbp must be a number of pounds, got {value!r}") from None
        if v <= 0:
            raise OwnerInputError("account_floor_gbp must be above zero")
        return round(v, 2)
    if field == "fomc_hike_odds_pct":
        try:
            v = float(value)
        except (TypeError, ValueError):
            raise OwnerInputError(f"fomc_hike_odds_pct must be a percentage, got {value!r}") from None
        if not 0 <= v <= 100:
            raise OwnerInputError("fomc_hike_odds_pct must be between 0 and 100")
        return v
    if field == "trade_fit_symbol":
        v = str(value or "").strip().upper()
        sym = v.lstrip("-")
        if not sym or not sym.replace(".", "").replace("-", "").isalnum() or len(sym) > 12:
            raise OwnerInputError(f"trade_fit_symbol must be a ticker (prefix '-' to remove), got {value!r}")
        return v
    if field == "spread_rule":
        import json as _json
        v = value
        if isinstance(v, str):
            try:
                v = _json.loads(v)
            except ValueError:
                raise OwnerInputError('spread_rule must be an object, e.g. {"expectancy_multiple": 1.5}') from None
        if not isinstance(v, dict) or not v:
            raise OwnerInputError(f"spread_rule must be a non-empty object of {', '.join(SPREAD_RULE_RANGES)}")
        out = {}
        for k, x in v.items():
            if k not in SPREAD_RULE_RANGES:
                raise OwnerInputError(f"spread_rule has no part '{k}'; allowed: {', '.join(SPREAD_RULE_RANGES)}")
            try:
                f = float(x)
            except (TypeError, ValueError):
                raise OwnerInputError(f"spread_rule.{k} must be a number, got {x!r}") from None
            lo, hi = SPREAD_RULE_RANGES[k]
            if not lo <= f <= hi:
                raise OwnerInputError(f"spread_rule.{k} must be between {lo:g} and {hi:g}, got {f:g}")
            out[k] = f
        return out
    if field == "price_level":
        raw = str(value or "").strip()
        if raw.upper().startswith("CANCEL"):
            ident = raw[6:].strip().upper()
            if not ident:
                raise OwnerInputError("to cancel a price level give its id: 'CANCEL SKHY-GE-137'")
            return {"cancel": ident}
        m = _LEVEL_RE.match(raw)
        if not m:
            raise OwnerInputError("price_level must look like 'SKHY >= 137' or 'SNOW <= 250' (or 'CANCEL <id>'), "
                                  f"got {value!r}")
        sym, op, lvl = m.group(1).upper(), m.group(2), float(m.group(3))
        if lvl <= 0:
            raise OwnerInputError("the level must be above zero")
        op = ">=" if op in (">=", ">") else "<="
        return {"symbol": sym, "op": op, "level": lvl}
    # put_override
    if not (contract or "").strip():
        raise OwnerInputError("put_override needs the contract (the OCC symbol on the put-book row)")
    d = str(value or "").strip().upper()
    if d not in PUT_DECISIONS:
        raise OwnerInputError(f"put_override decision must be one of {', '.join(PUT_DECISIONS)}, got {value!r}")
    return d


def apply(field: str, value: Any, *, reason: str, contract: str | None = None,
          read: Callable[[str], Any], write: Callable[[str, Any], None], via: str = "mcp",
          today: date | None = None, now: datetime | None = None) -> dict:
    """Validate, write, log. `read(key)` returns the kv value (dict) or None;
    `write(key, value)` stores it. Returns what changed."""
    v = validate(field, value, reason, contract)
    spec = FIELDS[field]
    today = today or date.today()
    stamp = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    doc = read(spec["key"]) or {}
    if not isinstance(doc, dict):
        raise OwnerInputError(f"settings-kv '{spec['key']}' is not an object — refusing to overwrite it")
    doc = dict(doc)
    if field == "put_override":
        c = str(contract).strip().upper()
        old = doc.get(c)
        if v == "CLEAR":
            doc.pop(c, None)
            new = None
        else:
            new = {"decision": v, "reason": reason.strip(), "date": today.isoformat(), "via": via}
            doc[c] = new
        target = f"put_overrides.{c}"
    elif field == "price_level":
        levels = dict(doc.get("levels") or {})
        if "cancel" in v:
            ident = v["cancel"]
            old = levels.get(ident)
            if old is None:
                raise OwnerInputError(f"no price level with id {ident}; current ids: {', '.join(sorted(levels)) or 'none'}")
            new = {**old, "status": "cancelled", "cancelled_on": today.isoformat(), "cancel_reason": reason.strip()}
            levels[ident] = new
        else:
            ident = level_id(v["symbol"], v["op"], v["level"])
            old = levels.get(ident)
            live = [k for k, x in levels.items() if x.get("status") == "active" and k != ident]
            if len(live) >= MAX_PRICE_LEVELS:
                raise OwnerInputError(f"{MAX_PRICE_LEVELS} price levels are already active — cancel one first")
            new = {"symbol": v["symbol"], "op": v["op"], "level": v["level"], "note": reason.strip(),
                   "set_on": today.isoformat(), "set_at_utc": stamp, "via": via, "status": "active"}
            levels[ident] = new
        doc["levels"] = levels
        doc["as_of"] = today.isoformat()
        target = f"price_levels.{ident}"
    elif field == "spread_rule":
        old = {k: doc.get(k) for k in v}
        doc.update(v)
        doc["as_of"] = today.isoformat()
        new = {k: doc[k] for k in v}
        target = "spread_rule." + ",".join(sorted(v))
    elif field == "trade_fit_symbol":
        old = list(doc.get("extra_symbols") or [])
        cur = [x for x in old if x != v.lstrip("-")]
        if not v.startswith("-"):
            cur.append(v)
        doc["extra_symbols"] = sorted(set(cur))
        doc["extra_symbols_as_of"] = today.isoformat()
        new = doc["extra_symbols"]
        target = "trade_fit.extra_symbols"
    else:
        old = doc.get(spec["path"])
        doc[spec["path"]] = v
        doc[spec["as_of"]] = today.isoformat()
        new = v
        target = f"{spec['key']}.{spec['path']}"
    write(spec["key"], doc)
    entry = {"at_utc": stamp, "field": field, "target": target, "old": old, "new": new,
             "reason": reason.strip(), "via": via}
    log = read(LOG_KEY)
    log = list(log.get("entries") or []) if isinstance(log, dict) else []
    log.append(entry)
    write(LOG_KEY, {"entries": log[-LOG_KEEP:]})
    return {"ok": True, "changed": entry, "read_by": spec["read_by"],
            "note": "display-only owner input; takes effect "
                    + spec.get("takes_effect", "at the next live-risk publish"), "placed_orders": 0}


def overrides_for(doc: dict | None) -> dict[str, dict]:
    """put_overrides keyed by upper-case contract."""
    return {str(k).upper(): v for k, v in (doc or {}).items() if isinstance(v, dict) and v.get("decision")}


def staleness_days(as_of: str | None, today: date | None = None) -> int | None:
    if not as_of:
        return None
    try:
        return ((today or date.today()) - date.fromisoformat(str(as_of)[:10])).days
    except ValueError:
        return None
