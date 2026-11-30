"""Daily analysis pack (options/signals review item 18, 28 Nov 2026).

"TradePro should do the donkey work": after the RTH close and again
pre-market, ONE JSON pack the agent reads and discusses decisions from —
it does not rebuild any of it from broker calls.

Pure COMPOSITION. Every number here is computed by the module that owns it
(live_exposure, stress, put_book, covered_calls, trade_fit, income_spreads);
this file only selects, joins and dates them, so the pack can never disagree
with the card or the MCP tool that shows the same block. Sections:

  decisions      what needs the owner today, most urgent first (each names its source block)
  book           exposure by segment + flags; stress scenarios vs the floor
  positions      every short put (effective cost, policy, flags, events, owner
                 decision), share lots + short calls (cover, rolls, proposals)
  symbols        technicals, relative strength, sector regime, best fit and
                 history depth for every held and watched symbol
  volatility     index implied moves + realised vol of the market proxies
  triggers       everything that fired, in one list, each with its source
  income         candidates, rejection count, monitor alerts, unmonitored combos
  freshness      each source's as-of, and a flag when it is behind
  owner_inputs   the inputs the desk is waiting on, and how old they are

Places nothing.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Optional

VERSION = "DAILY_PACK_V1"
MARKET_PROXIES = ("SPY", "QQQ", "IWM", "SMH", "IGV")


def _age_hours(iso: str | None, now: datetime) -> Optional[float]:
    if not iso:
        return None
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return round((now - t).total_seconds() / 3600, 1)
    except ValueError:
        return None


def _fresh(name: str, as_of: str | None, now: datetime, *, last_session: date | None, what: str,
           max_hours: float = 30.0) -> dict:
    """Stale = older than the last settled session (a weekend is not staleness —
    an hours rule cried wolf every Monday). Without a session calendar, fall
    back to `max_hours`."""
    age = _age_hours(as_of, now)
    if age is None:
        return {"source": name, "as_of": as_of, "age_hours": None, "stale": True, "note": f"{name} missing — {what}"}
    if last_session is not None:
        d = str(as_of)[:10]
        stale = d < last_session.isoformat()
        note = f"{name} is from {d}, before the last session {last_session.isoformat()} — {what}" if stale else None
    else:
        stale = age > max_hours
        note = f"{name} is {age:.0f}h old (> {max_hours:.0f}h) — {what}" if stale else None
    return {"source": name, "as_of": as_of, "age_hours": age, "stale": stale, "note": note}


def build_pack(*, live: dict | None, trade_fit: dict | None, income_scan: dict | None, income_monitor: dict | None,
               now: datetime | None = None, last_session: date | None = None, held_first: list[str] | None = None) -> dict:
    """live = the live-book-risk artifact (exposure, stress, put_book,
    covered_calls, positions, report_date); the others are their own latest
    artifacts. Any missing input is named in `freshness`, never filled in."""
    now = now or datetime.now(timezone.utc)
    live, tf, inc, mon = live or {}, trade_fit or {}, income_scan or {}, income_monitor or {}
    expo, stress = live.get("exposure") or {}, live.get("stress") or {}
    pb, cc = live.get("put_book") or {}, live.get("covered_calls") or {}

    # ── freshness first: a stale source is said before anything built on it ──
    fresh = [
        _fresh("live book (Flex)", live.get("as_of_utc"), now, last_session=last_session, what="positions, exposure, stress and the put book are from that read"),
        _fresh("trade fit", tf.get("as_of_utc"), now, last_session=last_session, what="symbol technicals and best fits"),
        _fresh("income scan", inc.get("as_of_utc"), now, last_session=last_session, what="candidates"),
        _fresh("income monitor", mon.get("as_of_utc") or mon.get("published_at_utc"), now, last_session=last_session, what="spread alerts"),
    ]
    rd = live.get("report_date")
    if rd and last_session and rd < last_session.isoformat():
        fresh.append({"source": "Flex statement", "as_of": rd, "stale": True,
                      "note": f"the live statement is for {rd}; the last session was {last_session.isoformat()} — positions are a session behind"})
    behind = []
    if last_session:
        for sym, r in (tf.get("symbols") or {}).items():
            a = str(r.get("as_of") or "")[:10]
            if a and a < last_session.isoformat():
                behind.append(f"{sym} ({a})")
    if behind:
        fresh.append({"source": "daily bars", "stale": True, "names_behind": len(behind),
                      "note": f"{len(behind)} symbol(s) have daily bars older than {last_session.isoformat()}: " + ", ".join(behind[:12])})
    for k, blk in (("exposure", expo), ("stress", stress), ("put_book", pb), ("covered_calls", cc)):
        if not blk:
            fresh.append({"source": k, "stale": True, "note": f"the live-risk artifact carries no {k} block"})
        elif blk.get("error"):
            fresh.append({"source": k, "stale": True, "note": f"{k}: {blk['error']}"})

    # ── book ──
    book = {
        "report_date": rd,
        "exposure": {k: expo.get(k) for k in ("net_usd", "gross_long_usd", "hedges_usd", "net_pct_of_nav", "cap_pct", "flags", "gaps")}
        | {"segments": [{k: s_.get(k) for k in ("segment", "names", "long_usd", "hedge_usd", "net_usd", "share_of_gross_long_pct",
                                                "over_cap", "hedge_cover_pct", "gamma_usd_per_1pct")} for s_ in expo.get("segments") or []]},
        "stress": {k: stress.get(k) for k in ("scenarios", "events", "flags", "gaps", "hike_odds")},
    }

    # ── positions ──
    puts = [{k: r.get(k) for k in ("symbol", "contract", "expiry", "strike", "dte", "structure", "effective_cost", "gap_pct",
                                    "spot", "mark", "policy", "policy_reason", "verdict", "flags", "earnings_dates", "events",
                                    "owner", "flag")}
            | {"stop": (r.get("floor") or {}).get("support"), "stop_basis": "20-day low support (put-book floor)" if r.get("floor") else None}
            for r in pb.get("rows") or []]
    positions = {"short_puts": puts,
                 "share_lots": cc.get("lots") or [],
                 "short_calls": cc.get("calls") or [],
                 "cash_calendar": {k: (pb.get("cash_calendar") or {}).get(k) for k in ("months", "month_at_risk", "month_at_risk_after_plan", "free_cash_usd", "note")},
                 "hedge_coverage": pb.get("hedge_coverage")}

    # ── symbols (held first) ──
    held = [s.upper() for s in (held_first or [])]
    syms = tf.get("symbols") or {}
    order = list(dict.fromkeys([s for s in held if s in syms] + sorted(syms)))
    symbols = []
    for s in order:
        r = syms[s]
        if r.get("error"):
            symbols.append({"symbol": s, "error": r["error"]})
            continue
        best = next((x for x in r.get("setups") or [] if x.get("setup") == r.get("best_fit")), None)
        symbols.append({"symbol": s, "held": s in held, "as_of": r.get("as_of"), "tech": r.get("tech"),
                        "sector_regime": r.get("sector_regime"), "segment": r.get("segment"), "history": r.get("history"), "vol": r.get("vol"),
                        "best_fit": r.get("best_fit"), "best_fit_score": best.get("score") if best else None, "undecided": r.get("undecided"),
                        "blocked": [f"{x['label']}: {x['blocked']}" for x in r.get("setups") or [] if x.get("blocked")],
                        "post_earnings": r.get("post_earnings"), "banner": r.get("banner")})

    # ── volatility ──
    vol = {"index_implied_moves": stress.get("implied_moves"),
           "realised_hv30": {p: (syms.get(p) or {}).get("tech", {}).get("hv30") for p in MARKET_PROXIES if syms.get(p)},
           "note": "implied = ATM straddle on the expiry after the next macro event (stress block); realised = 30-day HV from the golden store"}

    # ── triggers: one list, each with its source ──
    trig: list[dict] = []
    for f in expo.get("flags") or []:
        trig.append({"source": "exposure", "kind": "SECTOR_CAP", "detail": f})
    for f in stress.get("flags") or []:
        trig.append({"source": "stress", "kind": "STRESS", "detail": f})
    for r in pb.get("rows") or []:
        if r.get("policy") in ("CLOSE", "REPAIR"):
            trig.append({"source": "put_book", "kind": r["policy"], "symbol": r.get("symbol"), "contract": r.get("contract"),
                         "detail": r.get("policy_reason"), "owner": (r.get("owner") or {}).get("label")})
        for f in r.get("flags") or []:
            trig.append({"source": "put_book", "kind": f.get("flag"), "symbol": r.get("symbol"), "contract": r.get("contract"), "detail": f.get("note")})
    for s_ in pb.get("cheap_exits_now") or []:
        trig.append({"source": "put_book", "kind": "CHEAP_EXIT", "symbol": s_})
    for r in cc.get("rolls") or []:
        trig.append({"source": "covered_calls", "kind": r.get("flag"), "symbol": r.get("symbol"), "contract": r.get("contract"), "detail": r.get("why")})
    for p in cc.get("proposals") or []:
        if p.get("status") in ("PROPOSE", "WAIT"):
            trig.append({"source": "covered_calls", "kind": f"CALL_{p['status']}", "symbol": p.get("symbol"), "detail": p.get("ticket")})
    for a in mon.get("alerts") or []:
        trig.append({"source": "income_monitor", "kind": a.get("kind"), "symbol": a.get("symbol"), "detail": a.get("detail")})
    for u in mon.get("unmonitored") or []:
        trig.append({"source": "income_monitor", "kind": "UNMONITORED", "symbol": u.get("symbol"), "detail": u.get("note")})

    # ── sector leaders (strong stocks in weak sectors; candidates, not signals) ──
    leaders = tf.get("sector_leaders") or {}

    # ── income ──
    income = {"as_of_utc": inc.get("as_of_utc"),
              "candidates": [{k: c.get(k) for k in ("symbol", "bucket", "expiry", "short_strike", "long_strike", "credit_mid",
                                                    "credit_to_width", "p_full_profit_iv", "max_loss_gbp", "score", "warnings", "events")}
                             for c in inc.get("candidates") or []],
              "rejected_count": len(inc.get("rejected") or []),
              "open_spreads": [{k: o.get(k) for k in ("symbol", "expiry", "short_strike", "long_strike", "close", "close_as_of", "close_stale", "alerts")}
                               for o in mon.get("open_spreads") or []],
              "unmonitored": mon.get("unmonitored") or []}

    # ── owner inputs ──
    ci = pb.get("cash_input") or {}
    hike = (stress.get("hike_odds") or {})
    owner_inputs = {"cash_available_usd": {"set": ci.get("value_usd") is not None, "as_of": ci.get("as_of"),
                                           "age_days": ci.get("age_days"), "stale": ci.get("stale")},
                    "fomc_hike_odds_pct": {"set": bool(hike.get("available")), "as_of": hike.get("as_of")},
                    "put_overrides": pb.get("owner_overrides", 0),
                    "how": "MCP set_owner_input(field, value, reason, contract=None)"}

    # ── decisions, most urgent first ──
    dec: list[dict] = []
    for r in pb.get("rows") or []:
        if r.get("policy") == "CLOSE" and not r.get("owner"):
            dec.append({"rank": 1, "source": "put_book", "what": f"CLOSE {r.get('symbol')} {r.get('expiry')} {r.get('strike')}P", "why": r.get("policy_reason")})
        for f in r.get("flags") or []:
            if f.get("flag") == "EARNINGS_INSIDE" and not r.get("owner"):
                dec.append({"rank": 2, "source": "put_book", "what": f"decide {r.get('symbol')} {r.get('expiry')} {r.get('strike')}P before its print", "why": f.get("note")})
            if f.get("flag") == "EARLY_ASSIGNMENT_LIKELY":
                dec.append({"rank": 2, "source": "put_book", "what": f"{r.get('symbol')} {r.get('strike')}P can be assigned any day", "why": f.get("note")})
    cal = pb.get("cash_calendar") or {}
    if cal.get("month_at_risk"):
        dec.append({"rank": 2, "source": "put_book", "what": f"cash short in {cal['month_at_risk']} (cumulative assignment > free cash)",
                    "why": f"after planned closes: {cal.get('month_at_risk_after_plan') or 'covered'}"})
    for s_ in (expo.get("segments") or []):
        if s_.get("over_cap"):
            dec.append({"rank": 3, "source": "exposure", "what": f"{s_['segment']} past the sector cap",
                        "why": f"{s_.get('share_of_gross_long_pct')}% of gross long vs cap {expo.get('cap_pct')}%"})
    if stress.get("flags"):
        dec.append({"rank": 3, "source": "stress", "what": f"{len(stress['flags'])} stress flag(s) against the floor / cushion",
                    "why": " · ".join(stress["flags"])})
    for a in mon.get("alerts") or []:
        dec.append({"rank": 2, "source": "income_monitor", "what": f"{a.get('kind')} {a.get('symbol')}", "why": a.get("detail")})
    if ci.get("value_usd") is None or ci.get("stale"):
        dec.append({"rank": 4, "source": "owner_inputs", "what": "set or refresh cash available",
                    "why": "without it no put reads ACCEPT and the cash calendar reads unknown"})
    if any(f.get("stale") for f in fresh):
        dec.append({"rank": 0, "source": "freshness", "what": "some inputs are stale — read `freshness` before acting",
                    "why": "; ".join(f["note"] for f in fresh if f.get("stale") and f.get("note"))[:400]})
    dec.sort(key=lambda d: d["rank"])

    return {"version": VERSION, "as_of_utc": now.isoformat(timespec="seconds"),
            "last_session": last_session.isoformat() if last_session else None,
            "decisions": dec, "book": book, "positions": positions, "symbols": symbols, "volatility": vol,
            "triggers": trig, "income": income, "freshness": fresh, "owner_inputs": owner_inputs,
            "sector_leaders": leaders,
            "counts": {"decisions": len(dec), "triggers": len(trig), "symbols": len(symbols), "short_puts": len(puts),
                       "stale_sources": sum(1 for f in fresh if f.get("stale"))},
            "placed_orders": 0,
            "how": "composition only — every number comes from the block that owns it (exposure, stress, put_book, covered_calls, "
                   "trade_fit, income scan/monitor); read `freshness` first; nothing here places an order"}


SECTIONS = ("decisions", "book", "positions", "symbols", "volatility", "triggers", "income", "freshness", "owner_inputs",
            "sector_leaders")


def section(pack: dict, name: str | None, symbol: str | None = None) -> Any:
    """One section (or one symbol) of a pack, for an agent that wants less."""
    if symbol:
        s = symbol.upper()
        return next((x for x in pack.get("symbols") or [] if x.get("symbol") == s), None)
    if not name:
        return pack
    if name not in SECTIONS:
        raise KeyError(f"unknown section '{name}'; one of {', '.join(SECTIONS)}")
    return pack.get(name)
