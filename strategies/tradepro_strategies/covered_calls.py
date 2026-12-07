"""Covered-call manager (options review item 4, 28 Nov 2026). Pure: the live
book's share lots and short calls in, proposals and roll flags out.

Rules (RISK_GUARDRAILS_V1 §5 and §12, the owner's):
  - sell calls INTO STRENGTH: only when the stock is up on the day and above
    its session VWAP; a bounce to the trigger level adds 10–20% to the premium
  - ~0.30 delta (0.20–0.30 band), plain, never a spread — the shares cover it
  - strike 8–18% above spot by default, never below the owner's stated cap
    for the name, and shown against the cost basis so a strike far below
    basis is visible
  - premium ≥ min_premium_pct_per_month of spot (settings-kv; owner decision
    2% vs 3%) — below it, do not sell
  - keep part uncovered: ≥ ~40% of a large holding (or ≥ 300 shares) stays
    free so a gap-up is kept
  - roll UP AND OUT when the call's delta exceeds ~0.50 or the stock is
    within ~5% of the strike, for even money or a small credit
  - roll DOWN when the call has lost ≥ 50% of its value after a fall (buy it
    back on the down day, sell the new closer call on the next bounce)
  - the next monthly that clears the events window; never a call across an
    earnings print without saying so
Every proposal names the gate it fails. Nothing here places an order.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Optional

DEFAULTS = {
    "target_delta": 0.30, "delta_band": [0.20, 0.30], "roll_up_delta": 0.50, "roll_up_within_pct": 5.0,
    "roll_down_captured_pct": 50.0, "roll_down_fall_pct": 10.0, "roll_down_fall_sessions": 30,
    "strike_above_spot_pct": [8.0, 18.0], "min_premium_pct_per_month": 2.0,
    "keep_uncovered_pct": 40.0, "keep_uncovered_shares": 300, "min_dte": 25, "max_dte": 60,
}

CallsFn = Callable[[str, str], list[dict]]   # (symbol, expiry) -> call legs [{strike,bid,ask,delta,...}]


@dataclass
class Lot:
    symbol: str
    shares: float
    cost_basis: Optional[float]
    spot: Optional[float]
    covered_shares: float = 0.0
    calls: list[dict] = field(default_factory=list)


def settings(kv: dict | None) -> dict:
    s = dict(DEFAULTS)
    cc = (kv or {}).get("covered_call") or {}
    for k, v in cc.items():
        if v is not None and k in s:
            s[k] = v
    if isinstance(cc.get("delta"), list) and len(cc["delta"]) == 2:
        s["delta_band"] = [float(cc["delta"][0]), float(cc["delta"][1])]
        s["target_delta"] = float(cc["delta"][1])
    return s


def mid(leg: dict) -> Optional[float]:
    b, a = leg.get("bid"), leg.get("ask")
    if b is None or a is None:
        return None
    return (float(b) + float(a)) / 2.0


def into_strength(intraday: dict | None) -> tuple[bool, str]:
    """Up on the day and above the session VWAP — both, with their numbers."""
    if not intraday:
        return False, "no intraday read (5-minute bars missing) — cannot confirm strength"
    if intraday.get("live") is False:
        return False, f"market closed — last session {intraday.get('session')}; strength is read in the session"
    up = intraday.get("day_pct")
    above = intraday.get("above_vwap")
    if up is None or above is None:
        return False, "intraday read incomplete"
    ok = up > 0 and above is True
    return ok, (f"{'up' if up > 0 else 'down'} {up:+.1f}% on the day, {'above' if above else 'below'} VWAP {intraday.get('vwap')}"
                + ("" if ok else " — wait for strength"))


def assess_call(call: dict, spot: float | None, s: dict, fall_pct: float | None = None) -> dict:
    """Flags for one short call. FLAGS, not instructions (owner, 7 Dec 2026:
    "keep it as flag only"): each says what tripped and leaves the choice.

    `fall_pct` = how far the stock sits below its recent high. The written
    rule for a roll-down is "≥50% captured AND the stock fell ≥10%"; until
    7 Dec 2026 only the first half was checked, so a call that had simply
    decayed with time read "buy it back"."""
    out = {"contract": call.get("contract"), "strike": call.get("strike"), "expiry": call.get("expiry"), "dte": call.get("dte"),
           "delta": call.get("delta"), "flag": "HOLD", "why": ""}
    delta = call.get("delta")
    credit, mark = call.get("credit"), call.get("mark")
    captured = ((float(credit) - float(mark)) / float(credit) * 100.0) if (credit and mark is not None and float(credit) > 0) else None
    out["captured_pct"] = round(captured, 1) if captured is not None else None
    out["fall_pct"] = round(fall_pct, 1) if fall_pct is not None else None
    near = (spot is not None and call.get("strike") and spot >= float(call["strike"]) * (1 - float(s["roll_up_within_pct"]) / 100.0))
    n, need = int(s["roll_down_fall_sessions"]), float(s["roll_down_fall_pct"])
    if (delta is not None and abs(float(delta)) >= float(s["roll_up_delta"])) or near:
        out["flag"] = "CALL TESTED"
        out["why"] = (f"delta {abs(float(delta)):.2f} ≥ {s['roll_up_delta']}" if delta is not None and abs(float(delta)) >= float(s["roll_up_delta"])
                      else f"spot within {s['roll_up_within_pct']}% of the {call['strike']:g} strike") + \
            " — decision due, yours: hold, close, or roll up and out. A flag, not an instruction"
    elif captured is not None and captured >= float(s["roll_down_captured_pct"]):
        if fall_pct is None:
            out["why"] = f"{captured:.0f}% captured; the stock's fall from its {n}-session high could not be measured, so the roll-down rule was not checked"
        elif fall_pct >= need:
            out["flag"] = "ROLL-DOWN CANDIDATE"
            out["why"] = (f"{captured:.0f}% of the premium captured and the stock is {fall_pct:.0f}% below its {n}-session high "
                          f"(rule: ≥{s['roll_down_captured_pct']:g}% and ≥{need:g}%) — a candidate, your decision. A flag, not an instruction")
        else:
            out["why"] = (f"{captured:.0f}% captured, but the stock is only {fall_pct:.0f}% below its {n}-session high "
                          f"(the roll-down rule needs ≥{need:g}%) — no flag")
    else:
        out["why"] = f"{captured:.0f}% captured" if captured is not None else "no mark to judge"
    return out


def propose_call(lot: Lot, *, expiry: str | None, legs: list[dict], intraday: dict | None, events: dict | None,
                 cap_pref: float | None, s: dict, today: date | None = None) -> dict:
    """One proposal (or a named refusal) for a lot's uncovered shares."""
    free = lot.shares - lot.covered_shares
    keep = max(float(s["keep_uncovered_shares"]), lot.shares * float(s["keep_uncovered_pct"]) / 100.0) if lot.shares >= 500 else 0.0
    sellable = max(0.0, free - keep)
    contracts = int(sellable // 100)
    out = {"symbol": lot.symbol, "shares": lot.shares, "covered_shares": lot.covered_shares, "uncovered_shares": free,
           "keep_free_shares": keep, "contracts_sellable": contracts, "cost_basis": lot.cost_basis, "spot": lot.spot,
           "expiry": expiry, "status": None, "why": [], "ticket": None}
    if contracts <= 0:
        out["status"] = "NONE"; out["why"].append(f"no sellable lot: {free:g} uncovered, keeping {keep:g} free"); return out
    ok, why_s = into_strength(intraday)
    out["strength"] = why_s
    if not expiry:
        out["status"] = "BLOCKED"; out["why"].append("no monthly expiry in the window"); return out
    ev = events or {}
    if any(str(e.get("kind")) == "earnings" for e in (ev.get("events") or [])):
        out["why"].append("earnings inside the expiry — say so before selling across it")
    if lot.spot is None or not legs:
        out["status"] = "BLOCKED"; out["why"].append("no spot or no quoted call legs"); return out
    lo_d, hi_d = (float(x) for x in s["delta_band"])
    lo_k, hi_k = (lot.spot * (1 + float(s["strike_above_spot_pct"][0]) / 100.0), lot.spot * (1 + float(s["strike_above_spot_pct"][1]) / 100.0))
    cands = []
    for l in legs:
        k, d, m = l.get("strike"), l.get("delta"), mid(l)
        if k is None or d is None or m is None:
            continue
        k, d = float(k), abs(float(d))
        if not (lo_d <= d <= hi_d) or not (lo_k <= k <= hi_k):
            continue
        if cap_pref is not None and k < float(cap_pref):
            continue
        cands.append((abs(d - float(s["target_delta"])), k, d, m, l))
    if not cands:
        out["status"] = "BLOCKED"
        out["why"].append(f"no call at Δ {lo_d}–{hi_d} and {s['strike_above_spot_pct'][0]}–{s['strike_above_spot_pct'][1]}% above spot"
                          + (f" at or above the owner's cap {cap_pref:g}" if cap_pref else ""))
        return out
    _, k, d, m, leg = sorted(cands)[0]
    dte = (date.fromisoformat(expiry) - (today or date.today())).days
    months = max(dte, 1) / 30.4
    prem_pct_month = (m / lot.spot * 100.0) / months
    out.update({"strike": k, "delta": round(d, 2), "premium_mid": round(m, 2), "dte": dte,
                "premium_pct_of_spot_per_month": round(prem_pct_month, 2),
                "cap_vs_basis_pct": (round((k / lot.cost_basis - 1) * 100, 1) if lot.cost_basis else None)})
    if prem_pct_month < float(s["min_premium_pct_per_month"]):
        out["status"] = "BLOCKED"
        out["why"].append(f"premium {prem_pct_month:.2f}%/month of spot < {s['min_premium_pct_per_month']}% — not worth the cap")
        return out
    if lot.cost_basis and k < lot.cost_basis:
        out["why"].append(f"strike {k:g} is {abs(out['cap_vs_basis_pct']):.0f}% BELOW the {lot.cost_basis:.2f} cost basis — called away at a loss")
    if not ok:
        out["status"] = "WAIT"; out["why"].append(why_s); 
    else:
        out["status"] = "PROPOSE"
    out["ticket"] = f"SELL {contracts} × {lot.symbol} {expiry} {k:g}C @ ~{m:.2f} (Δ {d:.2f}, {prem_pct_month:.1f}%/month)" + ("" if ok else " — on the next green session")
    return out


def covered_calls(equity: list[dict], calls: list[dict], *, kv: dict | None, spots: dict[str, float | None],
                  cost_basis: dict[str, float | None], intraday_for: Callable[[str], Optional[dict]] | None,
                  legs_for: CallsFn | None, expiry_for: Callable[[str], tuple[Optional[str], Optional[dict]]] | None,
                  call_greeks: Callable[[dict], Optional[dict]] | None = None, today: date | None = None,
                  fall_for: Callable[[str, int], Optional[float]] | None = None) -> dict:
    s = settings(kv)
    caps = ((kv or {}).get("covered_call") or {}).get("cap_preference") or {}
    lots: dict[str, Lot] = {}
    for e in equity:
        sym = str(e.get("symbol") or "").upper(); q = float(e.get("qty") or 0)
        if q <= 0 or not sym:
            continue
        lots[sym] = Lot(symbol=sym, shares=q, cost_basis=cost_basis.get(sym), spot=spots.get(sym))
    managed, rolls = [], []
    for c in calls:
        sym = str(c.get("symbol") or "").upper()
        lot = lots.get(sym)
        g = call_greeks(c) if call_greeks else None
        c2 = dict(c, delta=(g or {}).get("delta", c.get("delta")))
        spread_q = float(c.get("spread_qty") or 0)
        free_q = abs(float(c.get("qty") or 0)) - spread_q        # contracts the shares would have to cover
        if c.get("structure") == "call_spread":
            # the short leg of a call spread: the bought call above it is the cover, not the shares
            a = {"contract": c.get("contract"), "strike": c.get("strike"), "expiry": c.get("expiry"), "dte": c.get("dte"),
                 "delta": c2.get("delta"), "flag": "SPREAD LEG", "captured_pct": None, "symbol": sym,
                 "long_strike": c.get("long_strike"), "covered_by_shares": False,
                 "why": (f"short leg of a {c.get('strike'):g}/{c.get('long_strike'):g} call spread — its risk is the width; "
                         f"no covered-call roll advice applies")}
            managed.append(a)
            continue
        a = assess_call(c2, lot.spot if lot else None, s,
                        fall_pct=fall_for(sym, int(s["roll_down_fall_sessions"])) if fall_for else None)
        a["symbol"] = sym
        a["covered_by_shares"] = bool(lot and lot.shares - lot.covered_shares >= free_q * 100)
        if not a["covered_by_shares"]:
            a["why"] += " · NOT fully covered by shares" + (f" ({spread_q:g} of the contracts are a spread with the {c.get('long_strike'):g} call)" if spread_q else "")
        if lot:
            lot.covered_shares += free_q * 100
            lot.calls.append(a)
        managed.append(a)
        if a["flag"] != "HOLD":
            rolls.append(a)
    proposals = []
    for sym, lot in sorted(lots.items()):
        expiry, events = (expiry_for(sym) if expiry_for else (None, None))
        legs = legs_for(sym, expiry) if (legs_for and expiry) else []
        intraday = intraday_for(sym) if intraday_for else None
        proposals.append(propose_call(lot, expiry=expiry, legs=legs, intraday=intraday, events=events,
                                      cap_pref=caps.get(sym), s=s, today=today))
    counts = {k: sum(1 for p in proposals if p["status"] == k) for k in ("PROPOSE", "WAIT", "BLOCKED", "NONE")}
    return {"version": "COVERED_CALLS_V1", "as_of": (today or date.today()).isoformat(), "settings": s,
            "lots": [{"symbol": l.symbol, "shares": l.shares, "covered_shares": l.covered_shares,
                      "uncovered_shares": l.shares - l.covered_shares, "cost_basis": l.cost_basis, "spot": l.spot,
                      "calls": l.calls} for l in lots.values()],
            "calls": managed, "rolls": rolls, "proposals": proposals, "counts": counts,
            "placed_orders": 0,
            "how": "sell ~0.30Δ plain calls into strength (up on the day, above VWAP) on the next monthly that clears events; "
                   "keep part uncovered; flags only, never instructions: CALL TESTED at Δ≥0.5 or within 5% of the strike; ROLL-DOWN CANDIDATE at 50% captured AND the stock ≥10% below its 30-session high; "
                   "strike shown against cost basis; premium floor %/month from settings-kv"}
