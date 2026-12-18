"""Macro-event stress test on the live book (options review item 14,
28 Nov 2026). Pure: the exposure block in, net liquidation after each
scenario out, against the owner's floor.

Each leg is REPRICED at the shocked price: shares move one for one, and an
option is valued by Black-Scholes at the new price with the volatility solved
from its own mark, less its value now. A spread therefore cannot lose more
than its width or gain more than its credit.

The first version extrapolated each segment's greeks,

    net_delta_dollars × m  +  ½ × gamma_dollars_per_1pct × (100 m)²

which is only good for small moves. Gamma near expiry is very large and very
local: on 8 Dec 2026 a 3-day index call spread, worth at most its width,
showed a five-figure loss in the hawkish scenario where it would have gained.
That formula remains only as the fallback for an option leg that has no
price, strike, expiry or solved volatility, and the output counts those legs.
Volatility is held at today's level in every scenario (stated, not hidden).
Hedges are inside the segment's net already.
Each segment moves by the scenario's move for the index ETF it is hedged
with (settings-kv `risk_guardrails.segment_hedge_etf`); a segment with no
mapped ETF takes the scenario's "default" move, or the index move times the
segment's beta (`risk_guardrails.segment_beta`, default 1.0).

Scenarios (settings-kv `risk_guardrails.stress_scenarios` overrides):
  base            — the priced outcome: no move
  hawkish_shock   — SMH −7%, IGV −5%, QQQ −4%, SPY −3%, unmapped −2.5%
  dovish_relief   — SMH +3%, IGV +2.5%, QQQ +2%, SPY +1.5%, unmapped +1%

Honesty: a segment with unknown gamma says so; a floor in GBP needs an FX
rate and the output names it; the hike odds are an OWNER INPUT until a feed
exists (settings-kv `macro.fomc_hike_odds_pct`) and the output says
"not available" rather than guessing. Nothing here places an order.
"""
from __future__ import annotations

from datetime import date

DEFAULT_SCENARIOS: dict[str, dict] = {
    # Moves are keyed by the INDEX ETF a segment is hedged with (settings-kv
    # `risk_guardrails.segment_hedge_etf` maps segment → ETF); "default" covers
    # segments with no mapped ETF. Nothing here names a segment of any book.
    "base": {"label": "priced outcome — no move", "index_move_pct": 0.0, "moves": {}},
    "hawkish_shock": {"label": "hawkish surprise", "index_move_pct": -4.0,
                      "moves": {"SMH": -7.0, "SOXX": -7.0, "IGV": -5.0, "QQQ": -4.0, "SPY": -3.0, "default": -2.5}},
    "dovish_relief": {"label": "dovish relief", "index_move_pct": 2.0,
                      "moves": {"SMH": 3.0, "SOXX": 3.0, "IGV": 2.5, "QQQ": 2.0, "SPY": 1.5, "default": 1.0}},
}
DEFAULT_CUSHION_MIN_GBP = 15_000.0


def segment_pnl(seg: dict, move_pct: float) -> dict:
    m = move_pct / 100.0
    net = float(seg.get("net_usd") or 0.0)
    gamma = seg.get("gamma_usd_per_1pct")
    first = net * m
    second = 0.5 * float(gamma) * (move_pct ** 2) if gamma is not None else 0.0
    return {"segment": seg.get("segment"), "move_pct": move_pct, "first_order_usd": round(first, 0),
            "gamma_usd": round(second, 0), "pnl_usd": round(first + second, 0),
            "gamma_unknown_legs": int(seg.get("gamma_unknown_legs") or 0)}


def leg_pnl(leg: dict, move_pct: float, today: date, iv_mult: float = 1.0) -> tuple[float | None, str]:
    """(P&L in dollars, method) for one exposure leg after `move_pct` in its
    underlying. Methods: "shares", "repriced", "delta_gamma" (the fallback),
    or (None, "unpriced") when there is nothing to work from. `iv_mult`
    scales the leg's volatility at the shocked price (1.3 = volatility up 30%)."""
    m = move_pct / 100.0
    qty, spot = float(leg.get("qty") or 0), leg.get("spot")
    kind = str(leg.get("kind") or "")
    if kind == "stock":
        return (qty * float(spot) * m, "shares") if spot else (float(leg.get("delta_usd") or 0) * m, "shares")
    strike, expiry, iv = leg.get("strike"), leg.get("expiry"), leg.get("iv")
    if spot and strike and expiry and kind in ("put", "call"):
        s0, k = float(spot), float(strike)
        s1 = s0 * (1 + m)
        t = max((date.fromisoformat(str(expiry)[:10]) - today).days, 0) / 365.0

        def intrinsic(s: float) -> float:
            return max(k - s, 0.0) if kind == "put" else max(s - k, 0.0)
        if t <= 0:
            return qty * 100 * (intrinsic(s1) - intrinsic(s0)), "repriced"
        if iv:
            from .quant_engine.options.black_scholes import BlackScholesPricer
            pr = BlackScholesPricer(risk_free_rate=0.04)
            return qty * 100 * (pr.price(s1, k, t, float(iv) * float(iv_mult), kind) - pr.price(s0, k, t, float(iv), kind)), "repriced"
    d, g = leg.get("delta_usd"), leg.get("gamma_usd_per_1pct")
    if d is None:
        return None, "unpriced"
    return float(d) * m + (0.5 * float(g) * move_pct ** 2 if g is not None else 0.0), "delta_gamma"


def run_scenario(exposure: dict, scenario: dict, *, betas: dict | None = None,
                 segment_to_etf: dict | None = None, today: date | None = None) -> dict:
    rows, total = [], 0.0
    moves = scenario.get("moves") or {}
    today = today or date.today()
    iv_mult = float(scenario.get("iv_mult") or 1.0)
    legs_by_seg: dict[str, list[dict]] = {}
    for leg in exposure.get("legs") or []:
        legs_by_seg.setdefault(str(leg.get("segment")), []).append(leg)
    # Reprice only when the exposure block carries what repricing needs (an
    # older block, or a hand-built one, has segment totals and nothing else).
    can_reprice = any(l.get("spot") for ls in legs_by_seg.values() for l in ls)
    for seg in exposure.get("segments") or []:
        name = str(seg.get("segment"))
        etf = str((segment_to_etf or {}).get(name) or "").upper()
        if name in moves:                      # an override keyed by segment name (owner's kv)
            mv = float(moves[name])
        elif etf and etf in moves:
            mv = float(moves[etf])
        elif "default" in moves:
            mv = float(moves["default"])
        else:
            mv = float(scenario.get("index_move_pct", 0.0)) * float((betas or {}).get(name, 1.0))
        r = segment_pnl(seg, mv)
        r["method"] = "delta_gamma"
        if can_reprice and legs_by_seg.get(name):
            pnl, approx = 0.0, 0
            for leg in legs_by_seg[name]:
                v, how = leg_pnl(leg, mv, today, iv_mult)
                pnl += v or 0.0
                approx += how == "delta_gamma"
            # first_order_usd stays as the reference; gamma_usd is now everything beyond it
            r.update(pnl_usd=round(pnl, 0), gamma_usd=round(pnl - r["first_order_usd"], 0),
                     method="repriced", legs_approximated=approx)
        rows.append(r)
        total += r["pnl_usd"]
    return {"label": scenario.get("label"), "index_move_pct": scenario.get("index_move_pct"),
            "iv_mult": iv_mult, "segments": rows, "pnl_usd": round(total, 0),
            "gamma_unknown_legs": sum(r["gamma_unknown_legs"] for r in rows),
            "legs_approximated": sum(r.get("legs_approximated") or 0 for r in rows),
            "method": "repriced" if can_reprice else "delta_gamma"}


def stress(exposure: dict, *, nav_usd: float | None, floor_gbp: float | None, gbp_per_usd: float | None,
           scenarios: dict | None = None, betas: dict | None = None, cushion_min_gbp: float | None = None,
           events: list[dict] | None = None, implied_moves: dict | None = None,
           hike_odds: dict | None = None, today: date | None = None,
           segment_to_etf: dict | None = None) -> dict:
    scen = scenarios or DEFAULT_SCENARIOS
    cushion_min = float(cushion_min_gbp if cushion_min_gbp is not None else DEFAULT_CUSHION_MIN_GBP)
    floor_usd = (float(floor_gbp) / float(gbp_per_usd)) if (floor_gbp and gbp_per_usd) else None
    out_sc = {}
    flags = []
    for key, sc in scen.items():
        r = run_scenario(exposure, sc, betas=betas, segment_to_etf=segment_to_etf, today=today)
        nav_after = (float(nav_usd) + r["pnl_usd"]) if nav_usd is not None else None
        r["nav_after_usd"] = round(nav_after, 0) if nav_after is not None else None
        if nav_after is not None and floor_usd is not None:
            cushion_usd = nav_after - floor_usd
            r["cushion_to_floor_usd"] = round(cushion_usd, 0)
            r["cushion_to_floor_gbp"] = round(cushion_usd * float(gbp_per_usd), 0)
            r["breaches_floor"] = bool(cushion_usd < 0)
            r["thin_cushion"] = bool(0 <= cushion_usd * float(gbp_per_usd) < cushion_min)
            if r["breaches_floor"]:
                flags.append(f"{key}: net liquidation would fall BELOW the floor by £{-r['cushion_to_floor_gbp']:,.0f}")
            elif r["thin_cushion"]:
                flags.append(f"{key}: only £{r['cushion_to_floor_gbp']:,.0f} above the floor (minimum cushion £{cushion_min:,.0f})")
        else:
            r["cushion_to_floor_usd"] = None
            r["breaches_floor"] = None
            r["thin_cushion"] = None
        out_sc[key] = r
    gaps = []
    if nav_usd is None:
        gaps.append("net liquidation not supplied — scenarios show P&L only")
    if floor_usd is None:
        gaps.append("account floor or FX not available — the floor test cannot run")
    unk = sum(r["gamma_unknown_legs"] for r in out_sc.values()) // max(1, len(out_sc))
    repriced = any(r.get("method") == "repriced" for r in out_sc.values())
    approx = max((r.get("legs_approximated") or 0 for r in out_sc.values()), default=0)
    if unk and not repriced:
        gaps.append(f"{unk} option leg(s) without gamma — second-order term excluded for them")
    if approx:
        gaps.append(f"{approx} option leg(s) could not be repriced (no price, strike, expiry or volatility) — "
                    "their greeks are extrapolated instead, which overstates large moves")
    return {
        "version": "FOMC_STRESS_V1",
        "as_of": (today or date.today()).isoformat(),
        "nav_usd": nav_usd, "floor_gbp": floor_gbp, "floor_usd": round(floor_usd, 0) if floor_usd else None,
        "gbp_per_usd": gbp_per_usd, "cushion_min_gbp": cushion_min,
        "scenarios": out_sc, "flags": flags, "gaps": gaps,
        "events": events or [],
        "implied_moves": implied_moves or {},
        "hike_odds": hike_odds or {"available": False, "note": "no rate-odds feed; settings-kv macro.fomc_hike_odds_pct is the owner input"},
        "how": (("every leg is repriced at the shocked price — shares one for one, options by Black-Scholes at the "
                 "volatility solved from their own mark, held unchanged — so a spread cannot lose more than its width; "
                 if repriced else
                 "per segment: net delta-dollars × move + ½ × gamma-dollars-per-1% × move²; ")
                + "each segment moves by the scenario's move for its hedge ETF, else the default, else the index move "
                  "× segment beta; hedges are inside each segment's net"),
        "placed_orders": 0,
    }


def implied_move_from_straddle(call_mid: float | None, put_mid: float | None, spot: float | None) -> float | None:
    """ATM straddle price as a % of spot ≈ the market's expected move to that expiry."""
    if not call_mid or not put_mid or not spot or spot <= 0:
        return None
    return round((call_mid + put_mid) / spot * 100.0, 2)
