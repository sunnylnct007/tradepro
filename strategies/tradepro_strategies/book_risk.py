"""Daily book risk check (owner plan, 18 Dec 2026, priority 2).

Pure: the exposure block (live_exposure) and a few settings in; out comes

  1. each segment's typical one-day move in dollars and its share of the
     book's daily risk,
  2. named scenarios against the owner's floor, every leg repriced with its
     volatility raised (stress_test does the repricing),
  3. the smallest fall of the same shape that first breaches the floor,
  4. the first trims that would restore the floor, and the scenario table
     again with those trims applied.

Proposals only. Nothing here places, drafts or stages an order.

What is assumed, and stated in the output rather than hidden:
  * a scenario is an instant move; time decay is not credited;
  * a segment the scenario does not name does not move;
  * how far volatility rises in each scenario is a setting, not a measurement;
  * within a segment every name is taken to move together, so segment daily
    risk is the sum of its names' — an upper figure, not a diversified one;
  * shares have no implied volatility of their own: the average of the same
    name's option legs is used, else a figure supplied by the caller (recent
    realised volatility), else the name is listed as a gap, not counted as zero.

Scenario moves are keyed by the index fund a segment is hedged with
(settings `risk_guardrails.segment_hedge_etf`), or by segment name in the
owner's own settings (`risk_guardrails.book_scenarios`). Nothing in this file
names a segment or a holding of any book.
"""
from __future__ import annotations

from datetime import date
from math import sqrt

from .stress_test import leg_pnl, run_scenario

VERSION = "BOOK_RISK_V1"
SEMIS = ("SMH", "SOXX")
TECH = ("QQQ", "IGV", "XLK")


def _moves(semis: float, tech: float, other: float = 0.0) -> dict:
    return {**{e: semis for e in SEMIS}, **{e: tech for e in TECH}, "default": other}


DEFAULT_SCENARIOS: dict[str, dict] = {
    "semis_down_7": {"label": "semiconductors −7%, technology −4%, the rest unchanged",
                     "moves": _moves(-7, -4), "iv_mult": 1.15},
    "semis_down_15": {"label": "semiconductors −15%, technology −7%, the rest unchanged",
                      "moves": _moves(-15, -7), "iv_mult": 1.30},
    "semis_down_25": {"label": "semiconductors −25%, technology −12%, the rest unchanged",
                      "moves": _moves(-25, -12), "iv_mult": 1.50},
    "like_2022": {"label": "2022-style: semiconductors −40%, technology −30%, the rest −10%",
                  "moves": _moves(-40, -30, -10), "iv_mult": 1.50},
    "rally": {"label": "rally: semiconductors +15%, technology +8%, the rest unchanged",
              "moves": _moves(15, 8), "iv_mult": 0.90},
}
# The breach search scales this scenario up until the floor goes.
BREACH_SHAPE = "semis_down_7"
# The trims are chosen to restore the floor in this scenario.
TRIM_TARGET = "semis_down_15"


# ── 1. daily risk by segment ────────────────────────────────────────────

def daily_risk(exposure: dict, *, vols: dict | None = None) -> dict:
    """|net delta-dollars per name| × volatility / √252, summed by segment."""
    by_name: dict[tuple[str, str], dict] = {}
    for leg in exposure.get("legs") or []:
        key = (str(leg.get("segment")), str(leg.get("symbol") or "").upper())
        d = by_name.setdefault(key, {"delta": 0.0, "ivs": []})
        d["delta"] += float(leg.get("delta_usd") or 0.0)
        if leg.get("iv"):
            d["ivs"].append(float(leg["iv"]))
    segs: dict[str, dict] = {}
    gaps = []
    for (seg, sym), d in by_name.items():
        if d["ivs"]:
            vol, src = sum(d["ivs"]) / len(d["ivs"]), "implied"
        elif (vols or {}).get(sym):
            vol, src = float(vols[sym]), "realised"
        else:
            if abs(d["delta"]) >= 1:
                gaps.append({"symbol": sym, "segment": seg,
                             "note": "no volatility for this name — left out of daily risk, not counted as zero"})
            continue
        s = segs.setdefault(seg, {"segment": seg, "daily_move_usd": 0.0, "names": []})
        move = abs(d["delta"]) * vol / sqrt(252)
        s["daily_move_usd"] += move
        s["names"].append({"symbol": sym, "net_delta_usd": round(d["delta"], 0), "vol": round(vol, 3),
                           "vol_source": src, "daily_move_usd": round(move, 0)})
    total = sum(s["daily_move_usd"] for s in segs.values())
    rows = []
    for s in sorted(segs.values(), key=lambda x: -x["daily_move_usd"]):
        s["names"].sort(key=lambda n: -n["daily_move_usd"])
        rows.append({"segment": s["segment"], "daily_move_usd": round(s["daily_move_usd"], 0),
                     "share_of_daily_risk_pct": round(s["daily_move_usd"] / total * 100, 1) if total else None,
                     "names": s["names"]})
    return {"total_daily_move_usd": round(total, 0), "segments": rows, "gaps": gaps,
            "how": "per name: |net delta-dollars| × volatility ÷ √252; a segment is the sum of its names, "
                   "which assumes they move together"}


# ── 2. scenarios against the floor ──────────────────────────────────────

def _nav_after(exposure: dict, sc: dict, nav_usd: float, *, segment_to_etf, today) -> tuple[float, dict]:
    r = run_scenario(exposure, sc, segment_to_etf=segment_to_etf, today=today)
    return nav_usd + r["pnl_usd"], r


def scenario_table(exposure: dict, *, nav_usd: float | None, floor_gbp: float | None, gbp_per_usd: float | None,
                   scenarios: dict | None = None, segment_to_etf: dict | None = None,
                   today: date | None = None) -> list[dict]:
    rows = []
    for key, sc in (scenarios or DEFAULT_SCENARIOS).items():
        r = run_scenario(exposure, sc, segment_to_etf=segment_to_etf, today=today)
        row = {"scenario": key, "label": sc.get("label"), "iv_mult": r.get("iv_mult"), "pnl_usd": r["pnl_usd"],
               "by_segment": [{"segment": s["segment"], "move_pct": s["move_pct"], "pnl_usd": s["pnl_usd"]}
                              for s in r["segments"]],
               "legs_approximated": r.get("legs_approximated") or 0,
               "nlv_after_usd": None, "nlv_after_gbp": None, "vs_floor_gbp": None, "breaches_floor": None}
        if nav_usd is not None:
            after = float(nav_usd) + r["pnl_usd"]
            row["nlv_after_usd"] = round(after, 0)
            if gbp_per_usd:
                row["nlv_after_gbp"] = round(after * float(gbp_per_usd), 0)
                if floor_gbp:
                    row["vs_floor_gbp"] = round(row["nlv_after_gbp"] - float(floor_gbp), 0)
                    row["breaches_floor"] = bool(row["vs_floor_gbp"] < 0)
        rows.append(row)
    return rows


# ── 3. the fall that first breaches the floor ───────────────────────────

def scaled(sc: dict, k: float) -> dict:
    return {"label": sc.get("label"), "moves": {m: float(v) * k for m, v in (sc.get("moves") or {}).items()},
            "iv_mult": 1.0 + (float(sc.get("iv_mult") or 1.0) - 1.0) * k}


def breach(exposure: dict, *, nav_usd: float | None, floor_gbp: float | None, gbp_per_usd: float | None,
           shape: dict, segment_to_etf: dict | None = None, today: date | None = None,
           max_scale: float = 12.0) -> dict:
    """Scale `shape` (all its moves together) until net liquidation meets the floor."""
    if nav_usd is None or not floor_gbp or not gbp_per_usd:
        return {"available": False, "note": "needs account value, floor and exchange rate"}
    floor_usd = float(floor_gbp) / float(gbp_per_usd)

    def gap(k: float) -> float:
        return _nav_after(exposure, scaled(shape, k), float(nav_usd), segment_to_etf=segment_to_etf, today=today)[0] - floor_usd
    if gap(0.0) < 0:
        return {"available": True, "already_below_floor": True, "scale": 0.0, "moves": {},
                "note": "net liquidation is already below the floor with no move at all"}
    if gap(max_scale) >= 0:
        return {"available": True, "found": False,
                "note": f"the floor holds even at {max_scale:g} times this scenario"}
    lo, hi = 0.0, max_scale
    # the first crossing, on a grid, then refined: P&L need not be monotonic in k
    step = max_scale / 240
    k = step
    while k <= max_scale and gap(k) >= 0:
        lo, k = k, k + step
    hi = min(k, max_scale)
    for _ in range(30):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if gap(mid) >= 0 else (lo, mid)
    sc = scaled(shape, hi)
    return {"available": True, "found": True, "scale": round(hi, 3),
            "moves": {m: round(v, 1) for m, v in sc["moves"].items()}, "iv_mult": round(sc["iv_mult"], 2),
            "note": "the smallest fall of this shape that takes net liquidation to the floor"}


# ── 4. first trims ──────────────────────────────────────────────────────

def without(exposure: dict, contracts: set[str]) -> dict:
    """The exposure block with those legs gone and the segment totals rebuilt."""
    legs = [l for l in exposure.get("legs") or [] if str(l.get("contract")) not in contracts]
    agg: dict[str, dict] = {}
    for l in legs:
        d = agg.setdefault(str(l.get("segment")), {"long": 0.0, "hedge": 0.0, "gamma": 0.0, "unk": 0, "n": 0})
        d["hedge" if l.get("is_hedge") else "long"] += float(l.get("delta_usd") or 0.0)
        d["n"] += 1
        if l.get("gamma_usd_per_1pct") is None:
            d["unk"] += 1
        else:
            d["gamma"] += float(l["gamma_usd_per_1pct"])
    gross = sum(d["long"] for d in agg.values() if d["long"] > 0)
    cap = float(exposure.get("cap_pct") or 0) or None
    segs = []
    for s in exposure.get("segments") or []:
        d = agg.get(str(s.get("segment")))
        if not d:
            continue
        share = d["long"] / gross * 100 if gross > 0 and d["long"] > 0 else 0.0
        segs.append({**s, "legs": d["n"], "long_usd": round(d["long"], 0), "hedge_usd": round(d["hedge"], 0),
                     "net_usd": round(d["long"] + d["hedge"], 0), "gamma_usd_per_1pct": round(d["gamma"], 0),
                     "gamma_unknown_legs": d["unk"], "share_of_gross_long_pct": round(share, 1),
                     "over_cap": bool(cap and share > cap)})
    return {**exposure, "legs": legs, "segments": segs, "gross_long_usd": round(gross, 0),
            "net_usd": round(sum(d["long"] + d["hedge"] for d in agg.values()), 0)}


def units(exposure: dict) -> list[dict]:
    """What can be closed as ONE decision without leaving something worse behind.

    Shares go with the short calls written against them (selling the shares
    alone would leave the calls uncovered). Options of one name, expiry and
    right go together (closing one leg of a spread leaves the other). Hedges
    are never offered as trims.
    """
    out: dict[tuple, dict] = {}
    legs = [l for l in exposure.get("legs") or [] if not l.get("is_hedge")]
    has_shares = {str(l.get("symbol")).upper() for l in legs if l.get("kind") == "stock" and float(l.get("qty") or 0) > 0}
    for l in legs:
        sym, kind = str(l.get("symbol") or "").upper(), str(l.get("kind"))
        covered = kind == "call" and float(l.get("qty") or 0) < 0 and sym in has_shares
        key = (sym, "shares") if kind == "stock" or covered else (sym, kind, str(l.get("expiry")))
        u = out.setdefault(key, {"symbol": sym, "segment": str(l.get("segment")), "legs": [],
                                 "what": "shares" if key[1] == "shares" else f"{kind}s expiring {l.get('expiry')}"})
        u["legs"].append(l)
        if covered:
            u["what"] = "shares and the calls written against them"
    return list(out.values())


def trims(exposure: dict, *, nav_usd: float | None, floor_gbp: float | None, gbp_per_usd: float | None,
          target: dict, policy_of: dict | None = None, unrealised_of: dict | None = None,
          segment_to_etf: dict | None = None, today: date | None = None, max_trims: int = 8) -> dict:
    """Rank the units by loss removed in `target` per pound of loss booked by
    closing now, then take them in order until `target` no longer breaches.

    Order: a unit the put book already marks CLOSE first; then units in a
    segment past its cap; then the rest. Inside each group, a unit that books
    a gain (or nothing) comes before one that books a loss, and the rest by
    loss removed per pound booked. A unit whose P&L is not known is ranked by
    loss removed alone and says so.
    """
    today = today or date.today()
    if nav_usd is None or not floor_gbp or not gbp_per_usd:
        return {"available": False, "note": "needs account value, floor and exchange rate"}
    fx, floor_usd = float(gbp_per_usd), float(floor_gbp) / float(gbp_per_usd)
    moves, iv_mult = target.get("moves") or {}, float(target.get("iv_mult") or 1.0)
    over_cap = {str(s.get("segment")) for s in exposure.get("segments") or [] if s.get("over_cap")}

    def seg_move(seg: str) -> float:
        etf = str((segment_to_etf or {}).get(seg) or "").upper()
        return float(moves[seg] if seg in moves else moves[etf] if etf in moves else moves.get("default", 0.0))

    cands = []
    for u in units(exposure):
        loss = 0.0
        for l in u["legs"]:
            v, _ = leg_pnl(l, seg_move(str(l.get("segment"))), today, iv_mult)
            loss += v or 0.0
        removed = -loss                         # positive = this unit loses money in the target scenario
        if removed <= 0:
            continue
        contracts = [str(l.get("contract")) for l in u["legs"]]
        pnls = [(unrealised_of or {}).get(c.upper()) for c in contracts]
        booked = sum(pnls) if all(p is not None for p in pnls) else None
        policies = sorted({str((policy_of or {}).get(c.upper())) for c in contracts if (policy_of or {}).get(c.upper())})
        group = 0 if "CLOSE" in policies else 1 if u["segment"] in over_cap else 2
        if booked is None:
            ratio, rank = None, (group, 2, -removed)
        elif booked >= 0:
            ratio, rank = None, (group, 0, -removed)
        else:
            ratio = removed / -booked
            rank = (group, 1, -ratio)
        cands.append({"symbol": u["symbol"], "segment": u["segment"], "close": u["what"], "contracts": contracts,
                      "put_book_policy": policies or None,
                      "loss_removed_gbp": round(removed * fx, 0),
                      "pnl_booked_gbp": round(booked * fx, 0) if booked is not None else None,
                      "loss_removed_per_pound_booked": round(ratio, 2) if ratio is not None else None,
                      "why_here": ("the put book already says CLOSE" if group == 0 else
                                   "its segment is past the cap" if group == 1 else "largest loss removed for the P&L given up"),
                      "_rank": rank})
    cands.sort(key=lambda c: c["_rank"])

    def breaches(ex: dict) -> tuple[bool, float]:
        after, _ = _nav_after(ex, target, float(nav_usd), segment_to_etf=segment_to_etf, today=today)
        return after < floor_usd, after

    chosen, gone = [], set()
    bad, after = breaches(exposure)
    needed = bad
    for c in cands:
        if not bad or len(chosen) >= max_trims:
            break
        gone |= set(c["contracts"])
        bad, after = breaches(without(exposure, gone))
        chosen.append({k: v for k, v in c.items() if k != "_rank"} | {"target_nlv_after_gbp": round(after * fx, 0)})
    return {"available": True, "needed": needed, "restores_floor": needed and not bad,
            "target_label": target.get("label"), "trims": chosen, "contracts_removed": sorted(gone),
            "ranked": [{k: v for k, v in c.items() if k != "_rank"} for c in cands[:20]],
            "note": ("the floor already holds in the target scenario — no trim is needed" if not needed else
                     "these trims restore the floor in the target scenario" if not bad else
                     f"the floor is still breached after {len(chosen)} trim(s) — the list below is everything ranked"),
            "how": "loss removed = what the unit loses in the target scenario; P&L booked = its unrealised P&L if closed "
                   "at the mark. Closing at the mark does not change net liquidation today. Proposals only.",
            "placed_orders": 0}


# ── the whole check ─────────────────────────────────────────────────────

def book_risk(exposure: dict, *, nav_usd: float | None, floor_gbp: float | None, gbp_per_usd: float | None,
              scenarios: dict | None = None, segment_to_etf: dict | None = None, vols: dict | None = None,
              policy_of: dict | None = None, unrealised_of: dict | None = None,
              today: date | None = None) -> dict:
    scen = scenarios or DEFAULT_SCENARIOS
    kw = dict(nav_usd=nav_usd, floor_gbp=floor_gbp, gbp_per_usd=gbp_per_usd, segment_to_etf=segment_to_etf, today=today)
    table = scenario_table(exposure, scenarios=scen, **kw)
    shape = scen.get(BREACH_SHAPE) or next(iter(scen.values()))
    target_key = TRIM_TARGET if TRIM_TARGET in scen else next(iter(scen))
    # the mildest scenario that breaches is the one to fix; else the standing target
    for row in table:
        if row["breaches_floor"] and row["pnl_usd"] < 0:
            target_key = row["scenario"]
            break
    tr = trims(exposure, target=scen[target_key], policy_of=policy_of, unrealised_of=unrealised_of, **kw)
    after = None
    if tr.get("trims"):
        after = scenario_table(without(exposure, set(tr["contracts_removed"])), scenarios=scen, **kw)
    gaps = []
    if nav_usd is None:
        gaps.append("account value not supplied — scenarios show P&L only")
    if not floor_gbp or not gbp_per_usd:
        gaps.append("floor or exchange rate not available — the floor test cannot run")
    unmapped = sorted({str(s.get("segment")) for s in exposure.get("segments") or []
                       if not (segment_to_etf or {}).get(str(s.get("segment")))
                       and not any(str(s.get("segment")) in (sc.get("moves") or {}) for sc in scen.values())})
    if unmapped:
        gaps.append("segments with no index fund mapped take each scenario's 'the rest' move: " + ", ".join(unmapped))
    approx = max((r["legs_approximated"] for r in table), default=0)
    if approx:
        gaps.append(f"{approx} option leg(s) could not be repriced and are extrapolated from their greeks")
    breaching = [r["label"] for r in table if r["breaches_floor"]]
    headline = ("Floor test not run — " + "; ".join(gaps[:2]) if nav_usd is None or not floor_gbp or not gbp_per_usd else
                f"{len(breaching)} of {len(table)} scenarios take net liquidation below the floor"
                + (f"; first: {breaching[0]}" if breaching else ""))
    return {"version": VERSION, "as_of": (today or date.today()).isoformat(), "headline": headline,
            "floor_gbp": floor_gbp, "gbp_per_usd": gbp_per_usd,
            "daily_risk": daily_risk(exposure, vols=vols),
            "scenarios": table,
            "floor_breach": breach(exposure, shape=shape, **kw) | {"shape": shape.get("label")},
            "trim_target": target_key, "trims": tr, "scenarios_after_trims": after,
            "gaps": gaps,
            "assumptions": ["instant moves; time decay is not credited",
                            "volatility is raised by each scenario's iv_mult — a setting, not a measurement",
                            "a segment the scenario does not name takes 'the rest' move",
                            "options are repriced by Black-Scholes from the volatility solved from their own mark"],
            "placed_orders": 0}
