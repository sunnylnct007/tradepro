"""Gather what book_risk needs and run it — the one path for the nightly
live-risk job and for the MCP tool's on-demand answer.

Settings come from settings-kv (`risk_guardrails`: floor, segment → index
fund, optional `book_scenarios`; `income_engine`: exchange rate). Account
figures stay there; none is written here.
"""
from __future__ import annotations

import json
import logging
from math import sqrt

log = logging.getLogger(__name__)

# A segment that is only a sector label (a name the owner has not placed in
# one of their own segments) moves with that sector's index fund.
SECTOR_LABEL_ETF = {
    "technology": "XLK", "information technology": "XLK", "healthcare": "XLV", "health care": "XLV",
    "consumer defensive": "XLP", "consumer staples": "XLP", "consumer cyclical": "XLY",
    "consumer discretionary": "XLY", "financial services": "XLF", "financials": "XLF",
    "communication services": "XLC", "energy": "XLE", "industrials": "XLI", "utilities": "XLU",
    "real estate": "XLRE", "basic materials": "XLB", "materials": "XLB",
}


def _kv(base: str, token: str | None, key: str) -> dict:
    from .income_spreads import _kv_get
    try:
        v = _kv_get(base, token or "", key) or {}
        v = v.get("value", v) if isinstance(v, dict) and "value" in v else v
        v = json.loads(v) if isinstance(v, str) else v
        return v if isinstance(v, dict) else {}
    except Exception as exc:  # noqa: BLE001
        log.warning("%s not readable (%s)", key, str(exc)[:80])
        return {}


def realised_vol(symbol: str, days: int = 30) -> float | None:
    """Annualised volatility of the last `days` daily returns, golden store."""
    try:
        from .daily_bars import load_bars
        df = load_bars(symbol, "1d", lookback_days=days * 3)
        if df is None or len(df) < days + 1:
            return None
        r = df["close"].astype(float).pct_change().dropna().tail(days)
        v = float(r.std()) * sqrt(252)
        return v if v > 0 else None
    except Exception as exc:  # noqa: BLE001
        log.warning("no realised volatility for %s (%s)", symbol, str(exc)[:80])
        return None


def segment_etfs(exposure: dict, mapped: dict | None) -> dict:
    out = dict(mapped or {})
    for s in exposure.get("segments") or []:
        name = str(s.get("segment"))
        if name not in out and name.strip().lower() in SECTOR_LABEL_ETF:
            out[name] = SECTOR_LABEL_ETF[name.strip().lower()]
    return out


def unrealised_from(art: dict, positions: list[dict] | None = None) -> dict:
    """Unrealised P&L by contract. The raw statement rows carry every leg; the
    published artifact carries the short legs and the shares only."""
    out: dict[str, float] = {}
    for p in positions or []:
        if p.get("unrealizedPnl") is not None:
            out[str(p.get("symbol") or "").upper()] = float(p["unrealizedPnl"])
    if positions:
        return out
    for key in ("positions", "calls", "equity"):
        for p in art.get(key) or []:
            c = str(p.get("contract") or p.get("symbol") or "").upper()
            if c and p.get("unrealised") is not None:
                out[c] = float(p["unrealised"])
    return out


def account_value(art: dict, rg: dict) -> tuple[float | None, str]:
    """The account value to start the scenarios from, and where it came from.

    The published book carries the value it was built with. When the owner
    has recorded a newer one since (18 Dec 2026: the book was three sessions
    old and its value nine days older), the newer one is used — otherwise a
    fresh figure would wait on a publish that may not come.
    """
    pub, when = art.get("nav_usd"), str(art.get("as_of_utc") or "")[:10]
    own, own_on = rg.get("account_value_usd"), str(rg.get("account_value_as_of") or "")[:10]
    if own and own_on and own_on > when:
        return float(own), f"owner-recorded account value of {own_on}, newer than the published book ({when or 'undated'})"
    return (float(pub) if pub is not None else None), str(art.get("nav_source") or "the published book")


def run(art: dict, base: str, token: str | None, *, positions: list[dict] | None = None,
        vol_for=realised_vol) -> dict:
    from .book_risk import book_risk
    ex = art.get("exposure") or {}
    if not ex.get("legs"):
        return {"error": "the live book carries no exposure legs — nothing to test"}
    rg, ie = _kv(base, token, "risk_guardrails"), _kv(base, token, "income_engine")
    stress = art.get("stress") or {}
    fx = float(ie.get("fx_gbp_per_usd_fallback") or stress.get("gbp_per_usd") or 0) or None
    floor = float(rg.get("account_floor_gbp") or stress.get("floor_gbp") or 0) or None
    have_iv = {str(l.get("symbol")).upper() for l in ex["legs"] if l.get("iv")}
    need = sorted({str(l.get("symbol")).upper() for l in ex["legs"]} - have_iv)
    vols = {s: v for s in need if (v := vol_for(s))}
    policy = {str(r.get("contract") or "").upper(): r.get("policy")
              for r in (art.get("put_book") or {}).get("rows") or [] if r.get("policy")}
    scen = rg.get("book_scenarios") if isinstance(rg.get("book_scenarios"), dict) and rg.get("book_scenarios") else None
    nav, nav_source = account_value(art, rg)
    out = book_risk(ex, nav_usd=nav, floor_gbp=floor, gbp_per_usd=fx, scenarios=scen,
                    segment_to_etf=segment_etfs(ex, rg.get("segment_hedge_etf")), vols=vols,
                    policy_of=policy, unrealised_of=unrealised_from(art, positions))
    out["inputs"] = {"account_value_source": nav_source,
                     "floor_source": "settings risk_guardrails.account_floor_gbp" if rg.get("account_floor_gbp") else "the stress block",
                     "scenarios_source": "settings risk_guardrails.book_scenarios" if scen else "built-in defaults",
                     "realised_volatility_used_for": sorted(vols)}
    return out
