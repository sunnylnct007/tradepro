"""Options Income Engine — defined-risk put credit spreads (INCOME_PUT_SPREADS_V1).

Spec: strategies/INCOME_PUT_SPREADS_V1.md (owner's other agent, 23 Nov 2026,
committed verbatim). Stages A–F (gates, expiry/strike, live pricing,
probabilities, sizing, ranking) and H (monitor) live here. Stage G — the IBKR
order instruction — is the other agent's; TradePro never creates or submits
an order on the live account.

Configuration = settings-kv `income_engine`; DEFAULTS below are §2 verbatim.
Every candidate carries the number each gate saw. A candidate is never shown
unless every gate was COMPUTED and passed; a gate we could not compute is a
rejection with reason (`stale_quote`, `no_bars`, `earnings_unknown`…), never
a pass.

Pure functions (gates, strike selection, pricing, probabilities, sizing,
score) take plain inputs so the §9 acceptance tests replay the ABBV trade
from §10 without a broker.
"""
from __future__ import annotations

import json

import logging
import math
from datetime import date, datetime, timedelta, timezone

import pandas as pd

log = logging.getLogger("tradepro.income_spreads")

STRATEGY = "income_put_spreads"
SPEC = "INCOME_PUT_SPREADS_V1"
SETTINGS_KEY = "income_engine"
RECORD_KEY = "income_put_spreads_manual_trades"   # the ledger (settings-kv, never the repo)
ARTIFACT_UNIVERSE = "income_put_spreads"

#: §2, verbatim. Overridden key-by-key from settings-kv `income_engine`.
DEFAULTS: dict = {
    "capital_gbp": 100_000, "target_annual_return": 0.10,
    "max_loss_per_trade_gbp": 3_000, "max_loss_per_sector_gbp": 6_000,
    "phase_1_total_max_loss_gbp": 6_000,
    "phase_1_exit_condition": "legacy short-put notional <= 50% of 23-Nov-2026 level",
    "universe_mix": {"index_share": 0.5, "single_name_share": 0.5},
    "index_symbols": ["QQQ", "SPY", "IWM"],   # XSP→SPY 30 Nov 2026: no XSP bars in the store; chain cannot read XSP spot
    "single_name_seed": ["JPM", "V", "JNJ", "ABBV", "XOM", "ACN", "GOOGL", "PG", "KO", "PEP", "MRK", "UNH", "HD", "CAT"],
    "sectors": {"JPM": "Financials", "V": "Financials", "JNJ": "Health Care", "ABBV": "Health Care",
                "XOM": "Energy", "ACN": "Information Technology", "GOOGL": "Communication Services",
                "PG": "Consumer Staples", "KO": "Consumer Staples", "PEP": "Consumer Staples",
                "MRK": "Health Care", "UNH": "Health Care", "HD": "Consumer Discretionary", "CAT": "Industrials"},
    "phase": 1,                                  # phase 1: single names only (§8)
    "excluded_sectors_phase_1": ["semiconductors", "memory_storage"],
    "no_two_names_same_sector": True,
    "dte_min": 25, "dte_max": 60,
    # Owner, 4 Dec 2026: "no earnings inside the trade is for cash secured put
    # and not spread". A spread's loss is capped at its width, so earnings inside
    # its life is named on the row, not a rejection; the cash-secured put
    # (loss to zero) still may not carry one. "forbidden" | "warn".
    "earnings_inside_spread": "warn",
    "earnings_inside_csp": "forbidden",
    "require_above_200dma": True, "require_above_ichimoku_cloud": True,
    "falling_knife_10d_return": -0.08,
    "short_strike_below_30d_low": True,
    "short_put_delta_range": [0.15, 0.30],
    # §2 lists [5, 10]; §4.2 takes the first width that works, which would
    # build the golden ABBV example as 270/265. The §9 golden replay demands
    # 270/260, so the acceptance test wins: 10 first. Owner to confirm.
    "spread_width_preference": [10, 5],
    "min_credit_to_width": 0.15, "min_pop_full_credit": 0.70,
    "min_credit_usd": 100,
    # OWNER SWITCH (29 Nov 2026): also scan the trade-fit scan's "strong stock in
    # a weak sector" names (PANW was missed). Off until the owner turns it on —
    # the RS-leader study found no directional edge; these are candidates for
    # the same gates, nothing more.
    "include_sector_leaders": False, "sector_leaders_max": 10,
    "max_leg_bid_ask_pct": 0.15, "min_open_interest_short_leg": 100,
    "take_profit_pct_of_credit": 0.50,
    "exit_rule": "close next session if underlying CLOSES below the 30d swing low used at entry",
    "avoid_names_already_held": True,
    "fx_source": "ibkr_account_balances",
    "fx_gbp_per_usd_fallback": 1 / 1.31,         # used ONLY when the live rate is unreadable; labelled
    "quote_max_age_s": 60,
    "earnings_store_window_days": 59,          # the API's earnings harvest looks this far ahead
    "score_weights": {"pop": 0.35, "credit": 0.25, "iv_hv": 0.20, "cushion": 0.10, "liquidity": 0.10},
    "max_candidates": 3,
    # Cash-secured put beside every spread (owner, 23 Nov 2026: "the spread
    # decreased the profit… provided cash permits"). Same short strike, no
    # long leg: the whole credit, the whole strike at risk. Sized by CASH, not
    # by the £3k loss cap (which a CSP cannot honour): notional per name and
    # in total, plus the same P(full profit) floor. The owner picks per trade.
    "csp_enabled": True,
    "csp_max_notional_per_name_gbp": 25_000,
    "csp_total_notional_gbp": 50_000,
    "csp_min_pop_full_credit": 0.75,
    "csp_max_open": 2,
    # ── Stage 2 scan fixes (options review item 12, 28 Nov 2026) ─────────
    # Two monthlies are tried, nearest first; the first that prices and clears
    # every gate is kept (one expiry only had V failing on thin credit at
    # 15 Jan where Feb would likely pass).
    "expiries_to_try": 2,
    # Index ETF options (the spec's 50% leg) are scanned when enabled; ETF
    # options must be CLOSED before expiry on this account (UK retail cannot
    # take the shares) — every ETF row says so.
    "index_scan_enabled": False,
    # ON-DEMAND SCANS ARE CAPPED PER CALL (30 Nov 2026): ~20 s a name, and up
    # to ~2 min for a name whose quotes are cold (3 × 120 s chain warm-ups).
    # The MCP client gives a tool 300 s; 12 names ran past it and the call was
    # abandoned with no result. More names → several calls of this many.
    "on_demand_max_names": 4,
    # Low-volatility names could never pass "strike ≤ 30-day low AND Δ ≥ 0.15".
    # off = ignore; shadow = annotate what the 20-day-low / Δ ≥ 0.10 variant
    # would have picked (the forward record shows it before it gates — house
    # rule); on = use it. Pre-registration: INCOME_PUT_SPREADS_V1.md §12.
    "low_vol_rule": "shadow",
    "low_vol_hv_threshold": 0.30,
    "low_vol_min_delta": 0.10,
    # Which credit/width minimum GATES: "engine" = min_credit_to_width (one
    # number); "owner_by_class" = risk_guardrails.credit_to_width_min by
    # volatility class (index / low-vol 20%, volatile ⅓). Owner switched to
    # owner_by_class on 28 Nov 2026; the row shows both either way.
    "credit_rule_source": "engine",
}


# ── config + ledger (settings-kv) ─────────────────────────────────────────

def _kv_get(base: str, token: str, key: str):
    import requests
    h = {"Authorization": f"Bearer {token}"} if token else {}
    r = requests.get(f"{base.rstrip('/')}/api/settings-kv/{key}", headers=h, timeout=15)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    j = r.json()
    return j.get("value", j) if isinstance(j, dict) else j


def settings(base: str, token: str) -> dict:
    s = dict(DEFAULTS)
    v = _kv_get(base, token, SETTINGS_KEY)
    if isinstance(v, dict):
        s.update({k: v[k] for k in v if k in DEFAULTS})
        s["source"] = f"settings-kv/{SETTINGS_KEY}"
    else:
        s["source"] = f"defaults (§2; settings-kv/{SETTINGS_KEY} absent)"
    return s


def record(base: str, token: str) -> dict:
    v = _kv_get(base, token, RECORD_KEY)
    return v if isinstance(v, dict) else {"trades": []}


# ── pure math (Stage D) ───────────────────────────────────────────────────

def _N(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def probabilities(spot: float, k_short: float, k_long: float, credit: float, dte: int, sigma: float) -> dict:
    """§4.4 — lognormal, risk-neutral, zero drift."""
    if min(spot, k_short, k_long, sigma) <= 0 or dte <= 0:
        return {"p_full_profit": None, "p_loss_any": None, "p_max_loss": None, "one_sd_move_pct": None, "breakeven": None}
    s = sigma * math.sqrt(dte / 365.0)
    be = k_short - credit
    return {"p_full_profit": round(1 - _N(math.log(k_short / spot) / s), 4),
            "p_loss_any": round(_N(math.log(be / spot) / s), 4),
            "p_max_loss": round(_N(math.log(k_long / spot) / s), 4),
            "one_sd_move_pct": round(s, 4), "breakeven": round(be, 2)}


def score(p_full_iv: float, credit_to_width: float, iv_hv: float | None, cushion_pct: float,
          one_sd: float | None, liquidity: float, w: dict) -> float:
    """§4.6."""
    cushion_term = min(cushion_pct / one_sd, 1.0) if one_sd else 0.0
    return round(w["pop"] * p_full_iv
                 + w["credit"] * min(credit_to_width / 0.30, 1.0)
                 + w["iv_hv"] * (min(iv_hv / 1.3, 1.0) if iv_hv else 0.0)
                 + w["cushion"] * cushion_term
                 + w["liquidity"] * liquidity, 4)


# ── Stage A inputs from settled bars ──────────────────────────────────────

def technicals(df: pd.DataFrame) -> dict:
    """200-DMA, Ichimoku cloud, RSI14, Bollinger %B, 10-day return, 30-day
    CLOSING low (§4.2) and HV30 — all on settled bars."""
    from .indicators import bollinger, rsi
    c = df["close"].astype(float)
    h = df["high"].astype(float) if "high" in df else c
    lo = df["low"].astype(float) if "low" in df else c
    last = float(c.iloc[-1])
    out = {"close": round(last, 2), "as_of": str(df.index[-1])[:10], "sessions": int(len(c))}
    if len(c) < 200:
        out["error"] = f"only {len(c)} sessions held; the 200-DMA needs 200"
        return out
    sma200 = float(c.tail(200).mean())
    # The cloud comes from the ONE Ichimoku definition (the equity trader's);
    # a second copy stops matching the day the periods change.
    from .paper.strategies._equity_trader_signal import compute_indicators
    ich = compute_indicators(pd.DataFrame({"High": h, "Low": lo, "Close": c}))
    cloud_top = float(ich["cloud_top"].iloc[-1])
    bb = bollinger(c, 20, 2.0).iloc[-1]
    pct_b = float(bb["percent_b"]) if bb["percent_b"] == bb["percent_b"] else None
    lr = (c / c.shift(1)).apply(math.log).dropna()
    out.update({
        "sma200": round(sma200, 2), "above_200dma": bool(last > sma200),
        "cloud_top": round(cloud_top, 2), "above_cloud": bool(last > cloud_top),
        "rsi14": round(float(rsi(c, 14).iloc[-1]), 1),
        "bb_pct_b": round(pct_b, 2) if pct_b is not None else None,
        "ret_10d": round(float(last / float(c.iloc[-11]) - 1), 4) if len(c) > 11 else None,
        "swing_low_30d": round(float(c.tail(30).min()), 2),
        "hv_30d": round(float(lr.tail(30).std() * math.sqrt(252)), 4) if len(lr) >= 20 else None,
        "swing_low_20d": round(float(c.tail(20).min()), 2),
    })
    return out


def stage_a(sym: str, bucket: str, tech: dict, next_earnings: str | None, earnings_basis: str,
            expiry: str, held: set[str], sector: str, sector_open_gbp: float, total_open_gbp: float,
            s: dict) -> tuple[list[str], list[str]]:
    """§4.1 — (hard rejections, warnings). Empty rejections = eligible. A gate
    that cannot be computed is a rejection too, never a pass."""
    hard, warn = [], []
    if tech.get("error"):
        return [f"no_bars: {tech['error']}"], warn
    if bucket == "single":
        if next_earnings is None:
            hard.append(f"earnings_unknown: {earnings_basis}")
        elif next_earnings <= expiry:
            msg = f"earnings_inside_expiry: reports {next_earnings}, expiry {expiry} ({earnings_basis})"
            if str(s.get("earnings_inside_spread") or "warn") == "forbidden":
                hard.append(msg)
            else:
                warn.append(msg + " — allowed for a spread (loss capped at the width); "
                            "the cash-secured alternative is not offered")
    if s["require_above_200dma"] and not tech["above_200dma"]:
        hard.append(f"below_200dma: close {tech['close']} < {tech['sma200']}")
    if s["require_above_ichimoku_cloud"] and not tech["above_cloud"]:
        (warn if bucket == "index" else hard).append(f"below_cloud: close {tech['close']} < cloud {tech['cloud_top']}")
    if tech.get("ret_10d") is not None and tech["ret_10d"] < float(s["falling_knife_10d_return"]) and not tech["above_200dma"]:
        hard.append(f"falling_knife: 10-day {tech['ret_10d']:+.1%} and below the 200-DMA")
    if s["avoid_names_already_held"] and sym in held:
        hard.append("already_held")
    if sector_open_gbp >= float(s["max_loss_per_sector_gbp"]):
        hard.append(f"sector_cap: {sector} already carries £{sector_open_gbp:,.0f}")
    if total_open_gbp >= float(s["phase_1_total_max_loss_gbp"]):
        hard.append(f"total_cap: £{total_open_gbp:,.0f} open against £{s['phase_1_total_max_loss_gbp']:,.0f}")
    return hard, warn


# ── Stage B ───────────────────────────────────────────────────────────────

def third_friday(y: int, m: int) -> date:
    d = date(y, m, 15)
    return d + timedelta(days=(4 - d.weekday()) % 7)


def pick_expiry(expiries: list[str], today: date, s: dict) -> tuple[str | None, str]:
    """§4.2 — the MONTHLY (third-Friday) expiry with DTE in [dte_min, dte_max];
    two qualify → the nearer. Expiries are 'YYYY-MM-DD' or 'YYYYMMDD'."""
    cands = []
    for e in expiries:
        e = str(e)
        d = date.fromisoformat(e) if "-" in e else date(int(e[:4]), int(e[4:6]), int(e[6:8]))
        dte = (d - today).days
        if int(s["dte_min"]) <= dte <= int(s["dte_max"]) and d == third_friday(d.year, d.month):
            cands.append((dte, d.isoformat()))
    if not cands:
        return None, f"no monthly expiry {s['dte_min']}–{s['dte_max']} days out (listed: {', '.join(map(str, expiries[:8]))})"
    cands.sort()
    return cands[0][1], f"monthly, {cands[0][0]} DTE"


def owner_credit_rule(hv_30d: float | None, kv: dict | None, bucket: str = "single") -> tuple[float | None, str]:
    """The owner's credit/width minimum by volatility class (settings-kv
    `risk_guardrails.credit_to_width_min`): index and low-volatility names
    20–25% (the lower bound is the rule), volatile names ⅓. Shown beside the
    engine's gate on every row; the engine's own gate is `min_credit_to_width`."""
    rule = (kv or {}).get("credit_to_width_min") or {}
    if not rule:
        return None, "owner credit rule not set (settings-kv risk_guardrails.credit_to_width_min)"
    thr = float(rule.get("hv30_volatile_threshold_pct") or 40) / 100.0
    if bucket == "index" or (hv_30d is not None and hv_30d < thr):
        return float(rule.get("index_or_low_vol") or 0.20), f"index/low-vol class (HV30 {hv_30d if hv_30d is None else round(hv_30d*100)}% < {thr:.0%})"
    return float(rule.get("volatile") or 1/3), f"volatile class (HV30 {round((hv_30d or 0)*100)}% ≥ {thr:.0%})"


def pick_expiries(expiries: list[str], today: date, s: dict) -> list[tuple[str, str]]:
    """Up to `expiries_to_try` MONTHLY expiries, nearest first: the spec's
    window [dte_min, dte_max] first, then the next monthly after it (item 12:
    a name failing on thin credit at the first monthly often prices at the
    next). Each carries its note."""
    n = max(1, int(s.get("expiries_to_try") or 1))
    first, why = pick_expiry(expiries, today, s)
    out: list[tuple[str, str]] = []
    if first:
        out.append((first, why))
    later = []
    for e in expiries:
        e = str(e)
        d = date.fromisoformat(e) if "-" in e else date(int(e[:4]), int(e[4:6]), int(e[6:8]))
        dte = (d - today).days
        if d == third_friday(d.year, d.month) and dte > int(s["dte_max"]) and dte <= int(s["dte_max"]) + 35 \
                and d.isoformat() not in [x[0] for x in out]:
            later.append((dte, d.isoformat()))
    for dte, iso in sorted(later):
        if len(out) >= n:
            break
        out.append((iso, f"next monthly, {dte} DTE (beyond the {s['dte_max']}-day window — tried second)"))
    return out[:n]


def pick_strikes(puts: list[dict], swing_low: float, s: dict, *, min_delta: float | None = None) -> tuple[dict | None, str]:
    """§4.2 — short = highest listed strike ≤ swing low with |delta| in range;
    long = short − width (nearest listed), trying each width in order.
    `min_delta` overrides the range's floor (the low-vol rule, item 12)."""
    lo_d, hi_d = (float(x) for x in s["short_put_delta_range"])
    if min_delta is not None:
        lo_d = float(min_delta)
    by_k = {float(p["strike"]): p for p in puts if p.get("strike") is not None}
    if not by_k:
        return None, "no_strikes"
    below = sorted((k for k in by_k if k <= swing_low), reverse=True)
    if not below:
        return None, f"no strike at or below the 30-day closing low {swing_low}"
    tried = []
    for k in below:
        d = by_k[k].get("delta")
        if d is None:
            tried.append(f"{k:g} (no delta)")
            continue
        if not (lo_d <= abs(float(d)) <= hi_d):
            tried.append(f"{k:g} (Δ {abs(float(d)):.2f})")
            continue
        for w in s["spread_width_preference"]:
            target = k - float(w)
            lower = [x for x in by_k if x < k]
            if not lower:
                continue
            long_k = min(lower, key=lambda x: abs(x - target))
            if abs(long_k - target) > float(w) * 0.5:
                continue
            return ({"short": by_k[k], "long": by_k[long_k], "short_strike": k, "long_strike": long_k,
                     "width": round(k - long_k, 2)},
                    f"short {k:g} Δ {abs(float(d)):.2f}, width {k - long_k:g}")
        tried.append(f"{k:g} (no long leg at a configured width)")
    return None, (f"no strike satisfies delta [{lo_d:.2f}, {hi_d:.2f}] at or below {swing_low} — tried "
                  + ", ".join(tried[:6]))


# ── Stage C ───────────────────────────────────────────────────────────────

def price_spread(short: dict, long: dict, s: dict, *, min_credit_to_width: float | None = None) -> tuple[dict | None, str]:
    """§4.3 — mids, natural, leg liquidity, OI, credit/width. Quotes must be
    present (stale ones are rejected BEFORE this by the fetcher)."""
    for name, leg in (("short", short), ("long", long)):
        if leg.get("bid") in (None, 0) or leg.get("ask") in (None, 0):
            return None, f"stale_quote: {name} leg has no bid/ask"
    mid_s = (float(short["bid"]) + float(short["ask"])) / 2
    mid_l = (float(long["bid"]) + float(long["ask"])) / 2
    sp_s = (float(short["ask"]) - float(short["bid"])) / mid_s
    sp_l = (float(long["ask"]) - float(long["bid"])) / mid_l
    width = float(short["strike"]) - float(long["strike"])
    out = {"short_bid": float(short["bid"]), "short_ask": float(short["ask"]),
           "long_bid": float(long["bid"]), "long_ask": float(long["ask"]),
           "credit_mid": round(mid_s - mid_l, 2), "credit_natural": round(float(short["bid"]) - float(long["ask"]), 2),
           "leg_spread_pct": {"short": round(sp_s, 3), "long": round(sp_l, 3)},
           "short_oi": short.get("open_interest", short.get("openInterest")),
           "liquidity_score": round(max(0.0, 1 - (sp_s + sp_l) / 2), 3)}
    out["credit_to_width"] = round(out["credit_mid"] / width, 4) if width else None
    mx = float(s["max_leg_bid_ask_pct"])
    # §4.3 says EACH leg ≤ 15%, but the §10 golden long leg (2.20/2.75) is 22%
    # wide — a far-OTM long leg usually is, in percent. The acceptance test
    # wins: the SHORT leg (the one the market fills against) is the hard gate;
    # a wide long leg is a warning and lowers the liquidity score. Owner to confirm.
    out["warnings"] = [f"wide_long_leg: {sp_l:.0%} > {mx:.0%}"] if sp_l > mx else []
    if sp_s > mx:
        return out, f"illiquid_leg: short leg spread {sp_s:.0%} > {mx:.0%}"
    oi = out["short_oi"]
    if oi is None:
        # Unknown is not low. The live chain route served no open interest
        # for KO on the first scheduled scan (24 Nov 2026) and the row read
        # "low_oi: None < 100" — a data gap reported as a failed gate.
        return out, "oi_unavailable: the chain served no open interest for the short leg (gate not computable)"
    if int(oi) < int(s["min_open_interest_short_leg"]):
        return out, f"low_oi: short leg OI {oi} < {s['min_open_interest_short_leg']}"
    if out["credit_mid"] <= 0:
        return out, "no_credit"
    floor = float(min_credit_to_width) if min_credit_to_width is not None else float(s["min_credit_to_width"])
    out["min_credit_to_width_applied"] = floor
    if out["credit_to_width"] < floor:
        return out, f"thin_credit: {out['credit_to_width']:.1%} of width < {floor:.0%}"
    return out, "priced"


# ── Stage E ───────────────────────────────────────────────────────────────

def size(width: float, credit: float, fx_gbp_per_usd: float, sector_open_gbp: float,
         total_open_gbp: float, s: dict) -> dict:
    """§4.5 — contracts = floor(cap_usd / max_loss_per_spread_usd), cap = the
    tightest of per-trade, sector room, total room."""
    per_spread = (width - credit) * 100
    rooms = {"per_trade": float(s["max_loss_per_trade_gbp"]),
             "sector": float(s["max_loss_per_sector_gbp"]) - sector_open_gbp,
             "total": float(s["phase_1_total_max_loss_gbp"]) - total_open_gbp}
    binding = min(rooms, key=rooms.get)
    cap_usd = max(0.0, rooms[binding]) / fx_gbp_per_usd
    n = int(math.floor(cap_usd / per_spread)) if per_spread > 0 else 0
    return {"contracts": n, "max_loss_per_spread_usd": round(per_spread, 2),
            "max_loss_usd": round(n * per_spread, 2), "max_loss_gbp": round(n * per_spread * fx_gbp_per_usd, 2),
            "income_usd": round(credit * 100 * n, 2), "binding_cap": binding,
            "room_gbp": round(rooms[binding], 2), "fx_gbp_per_usd": round(fx_gbp_per_usd, 4)}


# ── the cash-secured alternative (same short strike, no long leg) ─────────

def cash_secured_put(short: dict, spot: float, dte: int, iv: float | None, hv: float | None,
                     fx_gbp_per_usd: float, csp_open_notional_gbp: float, s: dict) -> dict:
    """The same short put sold cash-secured. Credit = the short leg's mid (no
    long leg to pay for); risk = the strike to zero, so it is sized by CASH:
    contracts = floor(min(per-name notional room, total notional room) ÷
    (strike × 100)). Shown beside the spread for the owner to choose."""
    k = float(short["strike"])
    bid, ask = short.get("bid"), short.get("ask")
    if bid in (None, 0) or ask in (None, 0):
        return {"eligible": False, "why": "stale_quote"}
    mid = (float(bid) + float(ask)) / 2
    per_name = float(s["csp_max_notional_per_name_gbp"]) / fx_gbp_per_usd
    total_room = max(0.0, float(s["csp_total_notional_gbp"]) - csp_open_notional_gbp) / fx_gbp_per_usd
    room_usd = min(per_name, total_room)
    n = int(math.floor(room_usd / (k * 100)))
    p = probabilities(spot, k, k, mid, dte, iv) if iv else {}
    out = {"structure": "cash_secured_put", "short_strike": k, "credit_mid": round(mid, 2),
           "credit_natural": float(bid), "breakeven": round(k - mid, 2),
           "notional_per_contract_usd": round(k * 100, 2), "contracts": n,
           "cash_required_usd": round(n * k * 100, 2), "cash_required_gbp": round(n * k * 100 * fx_gbp_per_usd, 2),
           "income_usd": round(mid * 100 * n, 2),
           "income_pct_of_cash": round(mid / k * 100, 2),
           "annualised_pct_of_cash": round(mid / k * 365 / max(dte, 1) * 100, 1),
           "max_loss_usd": round(n * (k - mid) * 100, 2),
           "p_full_profit_iv": p.get("p_full_profit"), "p_assignment_iv": p.get("p_loss_any"),
           "binding": "per_name" if per_name <= total_room else "total_notional",
           "room_gbp": round(room_usd * fx_gbp_per_usd, 2)}
    if n == 0:
        out.update(eligible=False, why=f"{out['binding']}_cap: £{out['room_gbp']:,.0f} buys no contract at {k:g}")
    elif p.get("p_full_profit") is not None and p["p_full_profit"] < float(s["csp_min_pop_full_credit"]):
        out.update(eligible=False, why=f"low_pop: {p['p_full_profit']:.0%} < {float(s['csp_min_pop_full_credit']):.0%} (CSP floor)")
    else:
        out.update(eligible=True, why="cash permits",
                   instruction_hint=f"SELL {n} × {short.get('symbol', '')} {k:g}P cash-secured, LMT {mid:.2f} (cash {n * k * 100:,.0f} $)")
    return out


# ── the whole evaluation of ONE underlying from plain inputs ─────────────

def evaluate(sym: str, *, bucket: str, sector: str, spot: float, tech: dict, expiries: list[str],
             puts_for, next_earnings: str | None, earnings_basis: str, held: set[str],
             sector_open_gbp: float, total_open_gbp: float, fx_gbp_per_usd: float, s: dict,
             today: date, csp_open_notional_gbp: float = 0.0) -> dict:
    """Stages A–F for one name. `puts_for(expiry) -> list[dict]` returns the
    put legs (strike, bid, ask, delta, iv, open_interest) for that expiry —
    live from the broker in production, the §10 table in the golden replay."""
    tries = pick_expiries(expiries, today, s)
    if not tries:
        _e, why_e = pick_expiry(expiries, today, s)
        return {"symbol": sym, "sector": sector, "bucket": bucket, "spot": spot, "gates": {}, "warnings": [],
                "rejected": [f"no_expiry: {why_e}"], "expiries_tried": []}
    attempts, rows_tried = [], []
    for expiry, why_e in tries:
        row = _evaluate_expiry(sym, expiry, why_e, bucket=bucket, sector=sector, spot=spot, tech=tech,
                               puts_for=puts_for, next_earnings=next_earnings, earnings_basis=earnings_basis,
                               held=held, sector_open_gbp=sector_open_gbp, total_open_gbp=total_open_gbp,
                               fx_gbp_per_usd=fx_gbp_per_usd, s=s, today=today,
                               csp_open_notional_gbp=csp_open_notional_gbp)
        attempts.append((expiry, list(row.get("rejected") or [])))
        rows_tried.append(row)
        if not row.get("rejected"):
            break
    # The spec's expiry is the primary: when no attempt passes, its row (and its
    # reasons) is what the reader sees; the later attempts are listed beside it.
    if row.get("rejected"):
        row = rows_tried[0]
    row["expiries_tried"] = [{"expiry": e, "rejected": r} for e, r in attempts]
    if bucket == "index":
        row.setdefault("warnings", []).append("etf_option_must_close_before_expiry: UK retail cannot take the ETF shares — close ≥ 5 trading days before expiry")
    return row


def _evaluate_expiry(sym: str, expiry: str, why_e: str, *, bucket: str, sector: str, spot: float, tech: dict,
                     puts_for, next_earnings: str | None, earnings_basis: str, held: set[str],
                     sector_open_gbp: float, total_open_gbp: float, fx_gbp_per_usd: float, s: dict,
                     today: date, csp_open_notional_gbp: float = 0.0) -> dict:
    row = {"symbol": sym, "sector": sector, "bucket": bucket, "spot": spot, "gates": {}, "rejected": [], "warnings": []}
    row["expiry"], row["expiry_note"] = expiry, why_e
    row["dte"] = (date.fromisoformat(expiry) - today).days
    o_min, o_why = owner_credit_rule(tech.get("hv_30d"), s.get("_risk_guardrails"), bucket)
    row["credit_rule_owner"] = {"min_credit_to_width": o_min, "class": o_why,
                                "engine_min_credit_to_width": float(s["min_credit_to_width"])}
    row["gates"] = {"earnings_ok": (next_earnings is not None and next_earnings > expiry) if bucket == "single" else None,
                    "next_earnings": next_earnings, "earnings_basis": earnings_basis,
                    "above_200dma": tech.get("above_200dma"), "sma200": tech.get("sma200"),
                    "above_cloud": tech.get("above_cloud"), "cloud_top": tech.get("cloud_top"),
                    "swing_low_30d": tech.get("swing_low_30d"), "rsi14": tech.get("rsi14"), "bb_pct_b": tech.get("bb_pct_b"),
                    "ret_10d": tech.get("ret_10d"), "hv_30d": tech.get("hv_30d"), "bars_as_of": tech.get("as_of")}
    hard, warn = stage_a(sym, bucket, tech, next_earnings, earnings_basis, expiry, held, sector,
                         sector_open_gbp, total_open_gbp, s)
    row["warnings"] = warn
    if hard:
        row["rejected"] = hard; return row
    puts = puts_for(expiry)
    if not puts:
        row["rejected"].append("stale_quote: no quoted put legs for the expiry"); return row
    legs, why_k = pick_strikes(puts, float(tech["swing_low_30d"]), s)
    row["strike_note"] = why_k
    mode = str(s.get("low_vol_rule") or "off")
    hv = tech.get("hv_30d")
    low_vol = hv is not None and hv < float(s.get("low_vol_hv_threshold") or 0.30) and bucket == "single"
    if low_vol and mode in ("shadow", "on") and tech.get("swing_low_20d") is not None:
        alt, why_alt = pick_strikes(puts, float(tech["swing_low_20d"]), s, min_delta=float(s.get("low_vol_min_delta") or 0.10))
        row["low_vol_rule"] = {"mode": mode, "hv_30d": hv, "swing_low_20d": tech["swing_low_20d"],
                               "would_pick": ({"short_strike": alt["short_strike"], "long_strike": alt["long_strike"]} if alt else None),
                               "note": why_alt}
        if legs is None and alt is not None:
            if mode == "on":
                legs, why_k = alt, f"low-vol rule: {why_alt}"
                row["strike_note"] = why_k
            else:
                row["warnings"].append(f"low_vol_rule_would_pass: 20-day low {tech['swing_low_20d']} / Δ ≥ {s.get('low_vol_min_delta')} picks {alt['short_strike']:g}/{alt['long_strike']:g} (shadow — not a gate until pre-registered)")
    if legs is None:
        row["rejected"].append(f"no_strike: {why_k}"); return row
    return _judge_legs(row, legs, sym=sym, expiry=expiry, spot=spot, tech=tech, s=s,
                       sector_open_gbp=sector_open_gbp, total_open_gbp=total_open_gbp,
                       fx_gbp_per_usd=fx_gbp_per_usd, csp_open_notional_gbp=csp_open_notional_gbp,
                       next_earnings=next_earnings)


def _csp_verdict(short: dict, *, spot: float, dte: int, tech: dict, expiry: str, next_earnings: str | None,
                 fx_gbp_per_usd: float, csp_open_notional_gbp: float, s: dict) -> dict:
    """The cash-secured put on this short strike, judged on its OWN terms (cash
    caps, CSP odds floor, the owner's earnings rule) — never on the spread's
    credit rule. Owner, 4 Dec 2026: show both structures side by side."""
    iv = short.get("iv")
    iv = float(iv) if iv else None
    if iv and iv > 3:
        iv = iv / 100.0
    out = cash_secured_put(short, spot, dte, iv, tech.get("hv_30d"), fx_gbp_per_usd, csp_open_notional_gbp, s)
    if (next_earnings is not None and next_earnings <= expiry
            and str(s.get("earnings_inside_csp") or "forbidden") == "forbidden"):
        out.update(eligible=False, why=f"earnings_inside_expiry: reports {next_earnings}, expiry {expiry} "
                                       "— a cash-secured put may not carry earnings (owner rule)")
        out.pop("instruction_hint", None)
    return out


def _long_for(puts_by_k: dict, short_strike: float, s: dict) -> float | None:
    """The spread alternative's long leg: short − each configured width in
    turn, nearest listed strike within half a width (pick_strikes' rule)."""
    lower = [k for k in puts_by_k if k < short_strike]
    for w in s["spread_width_preference"]:
        target = short_strike - float(w)
        if not lower:
            return None
        k = min(lower, key=lambda x: abs(x - target))
        if abs(k - target) <= float(w) * 0.5:
            return k
    return None


def _judge_legs(row: dict, legs: dict, *, sym: str, expiry: str, spot: float, tech: dict, s: dict,
                sector_open_gbp: float, total_open_gbp: float, fx_gbp_per_usd: float,
                csp_open_notional_gbp: float = 0.0, next_earnings: str | None = None) -> dict:
    """Stages C–F on a CHOSEN pair of legs: credit (the owner's class rule),
    odds, size, score. ONE definition — the engine calls it on the strikes it
    picks, and `judge_spread` calls it on a spread chosen elsewhere (the
    options board), so the two can never disagree about a spread."""
    legs["short"] = dict(legs["short"], symbol=sym)
    row.update({k: legs[k] for k in ("short_strike", "long_strike", "width")})
    gate_min = None
    if str(s.get("credit_rule_source") or "engine") == "owner_by_class" and row["credit_rule_owner"].get("min_credit_to_width") is not None:
        gate_min = float(row["credit_rule_owner"]["min_credit_to_width"])
        row["credit_rule_owner"]["gates"] = True
    px, why_p = price_spread(legs["short"], legs["long"], s, min_credit_to_width=gate_min)
    if px:
        row["warnings"] = row.get("warnings", []) + px.pop("warnings", [])
        row.update(px)
    if px and px.get("credit_to_width") is not None and row.get("credit_rule_owner", {}).get("min_credit_to_width") is not None:
        row["credit_rule_owner"]["pass"] = bool(px["credit_to_width"] >= row["credit_rule_owner"]["min_credit_to_width"])
        if not row["credit_rule_owner"]["pass"]:
            row["warnings"].append(f"below_owner_credit_rule: {px['credit_to_width']:.1%} of width < {row['credit_rule_owner']['min_credit_to_width']:.0%} ({row['credit_rule_owner']['class']})")
    if why_p != "priced":
        row["rejected"].append(why_p); return row
    iv = legs["short"].get("iv")
    iv = float(iv) if iv else None
    if iv and iv > 3:
        iv = iv / 100.0  # a percent field
    hv = tech.get("hv_30d")
    row["iv_short"], row["hv_30d"] = iv, hv
    row["iv_hv_ratio"] = round(iv / hv, 2) if iv and hv else None
    if not iv:
        row["rejected"].append("no_iv: short leg carries no implied volatility"); return row
    p_iv = probabilities(spot, legs["short_strike"], legs["long_strike"], px["credit_mid"], row["dte"], iv)
    p_hv = probabilities(spot, legs["short_strike"], legs["long_strike"], px["credit_mid"], row["dte"], hv) if hv else {}
    row.update({"breakeven": p_iv["breakeven"], "cushion_pct": round((spot - legs["short_strike"]) / spot, 4),
                "p_full_profit_iv": p_iv["p_full_profit"], "p_loss_any_iv": p_iv["p_loss_any"], "p_max_loss_iv": p_iv["p_max_loss"],
                "one_sd_move_pct": p_iv["one_sd_move_pct"],
                "p_full_profit_hv": p_hv.get("p_full_profit"), "p_max_loss_hv": p_hv.get("p_max_loss")})
    if p_iv["p_full_profit"] < float(s["min_pop_full_credit"]):
        row["rejected"].append(f"low_pop: P(full profit) {p_iv['p_full_profit']:.0%} < {float(s['min_pop_full_credit']):.0%}"); return row
    sz = size(legs["width"], px["credit_mid"], fx_gbp_per_usd, sector_open_gbp, total_open_gbp, s)
    row.update(sz)
    if sz["contracts"] == 0:
        row["rejected"].append(f"{sz['binding_cap']}_cap: room £{sz['room_gbp']:,.0f} buys no spread"); return row
    row["score"] = score(p_iv["p_full_profit"], px["credit_to_width"], row["iv_hv_ratio"], row["cushion_pct"],
                         p_iv["one_sd_move_pct"], px["liquidity_score"], s["score_weights"])
    # A CREDIT TOO SMALL TO BE WORTH A TICKET (agent feedback 28 Nov, item 18:
    # "INTC pays $48"). Settings-kv income_engine.min_credit_usd.
    _total_credit = float(px["credit_mid"]) * 100 * int(sz["contracts"])
    if _total_credit < float(s.get("min_credit_usd") or 0):
        row["rejected"].append(f"tiny_credit: ${_total_credit:,.0f} total < ${float(s['min_credit_usd']):,.0f}"); return row
    if s.get("csp_enabled"):
        row["csp"] = _csp_verdict(legs["short"], spot=spot, dte=row["dte"], tech=tech, expiry=expiry,
                                  next_earnings=next_earnings, fx_gbp_per_usd=fx_gbp_per_usd,
                                  csp_open_notional_gbp=csp_open_notional_gbp, s=s)
    row["id"] = f"{sym}-{expiry.replace('-', '')}-{legs['short_strike']:g}-{legs['long_strike']:g}"
    row["exit_rule"] = f"close next session if {sym} closes < {tech['swing_low_30d']}"
    row["take_profit_at"] = round(px["credit_mid"] * float(s["take_profit_pct_of_credit"]), 2)
    row["instruction_hint"] = (f"SELL {sz['contracts']} × {sym} {expiry} {legs['short_strike']:g}P / {legs['long_strike']:g}P combo, "
                               f"LMT {px['credit_mid']:.2f} credit (walk toward max({px['credit_natural']:.2f}, {0.85 * px['credit_mid']:.2f}))")
    return row



# ── the live book's limits and the owner's flags (agent feedback 28 Nov, item 16) ──

def book_blocks(sym: str, ctx: dict) -> list[str]:
    """Hard blocks from the LIVE book and the owner's flags, for any new short
    put on `sym`: the name's segment already past the sector cap (OWNER BASICS
    5), the owner's no-more list (risk_guardrails.want_to_own). The income
    ledger's own £/sector cap stays in stage_a."""
    out = []
    rg = (ctx.get("s") or {}).get("_risk_guardrails") or {}
    try:
        from .put_book import flag_for
        if flag_for(sym, rg.get("want_to_own") or {}) == "no_more":
            out.append(f"no_more_list: {sym} is on the owner's no-more list")
    except Exception:  # noqa: BLE001
        pass
    seg_of = ctx.get("segment_of") or {}
    seg = seg_of.get(sym.upper())
    share = (ctx.get("segment_share") or {}).get(seg) if seg else None
    cap = ctx.get("cap_pct")
    if seg and share is not None and cap is not None and share > cap:
        out.append(f"segment_over_cap: {seg} is {share:.0f}% of the book's gross long, cap {cap:.0f}%")
    return out


# ── the owner's rule for a cash-secured put (RISK_GUARDRAILS_V1, 27 Nov 2026) ──

def _above_50d(sym: str) -> bool | None:
    """Last settled close above the 50-day average; None when it cannot be read."""
    try:
        df = _bars(sym)
        if df is None or len(df) < 50:
            return None
        c = df["close"].astype(float)
        return bool(float(c.iloc[-1]) > float(c.tail(50).mean()))
    except Exception:  # noqa: BLE001
        return None


def csp_rule_inputs(live_art: dict | None, *, above_50d=_above_50d) -> dict:
    """The book-wide inputs of the cash-secured-put rule, read once per run:
    SPY and QQQ against their 50-day, and how many uncovered short puts the
    live book already holds. `sector_above_50d(etf)` is answered per name and
    cached. Anything unreadable stays None, and None is never a pass."""
    a = (live_art or {}).get("artifact", live_art) or {}
    pb = a.get("put_book")
    naked = (sum(1 for r in (pb.get("rows") or []) if r.get("structure") != "credit_spread")
             if isinstance(pb, dict) and "rows" in pb else None)
    cache: dict[str, bool | None] = {}

    def sector_above_50d(etf: str) -> bool | None:
        if etf not in cache:
            cache[etf] = above_50d(etf)
        return cache[etf]

    return {"spy_above_50d": above_50d("SPY"), "qqq_above_50d": above_50d("QQQ"),
            "naked_short_puts": naked, "sector_above_50d": sector_above_50d}


def owner_csp_rule(sym: str, strike: float | None, expiry: str | None, ctx: dict) -> list[str]:
    """Why a cash-secured put on `sym` is NOT allowed under the owner's written
    rule — "at most 2 open, want-to-own names only, cash covers assignment
    after the reserve, and only when SPY and QQQ are above their 50-day and the
    sector gate passes". Empty = allowed. An input that could not be read is a
    reason, never a pass: the screen offered an uncovered put on a name with no
    want-to-own flag, in a market below its 50-day, because the cash-secured
    verdict tested only the cash caps (7 Dec 2026)."""
    rule = ctx.get("csp_rule")
    if rule is None:
        return ["the cash-secured-put rule was not checked (market and book inputs not read)"]
    s = ctx.get("s") or {}
    rg = s.get("_risk_guardrails") or {}
    out: list[str] = []
    try:
        from .put_book import flag_for
        flag = flag_for(sym, rg.get("want_to_own") or {}, expiry=expiry, strike=strike)
    except Exception:  # noqa: BLE001
        flag = "unknown"
    if flag != "want":
        out.append(f"not on your want-to-own list (flag: {flag})")
    spy, qqq = rule.get("spy_above_50d"), rule.get("qqq_above_50d")
    if spy is None or qqq is None:
        out.append("SPY / QQQ against the 50-day could not be read")
    elif not (spy and qqq):
        out.append(f"market in a downtrend: SPY {'above' if spy else 'below'}, QQQ {'above' if qqq else 'below'} the 50-day")
    try:
        from .sector_rs import sector_etf_for
        etf = sector_etf_for(sym)[0]
    except Exception:  # noqa: BLE001
        etf = None
    sec = rule["sector_above_50d"](etf) if etf and rule.get("sector_above_50d") else None
    if sec is None:
        out.append(f"sector gate could not be read ({etf or 'no sector fund known'})")
    elif not sec:
        out.append(f"sector gate fails: {etf} is below its 50-day")
    naked, cap = rule.get("naked_short_puts"), int(s.get("csp_max_open") or 2)
    if naked is None:
        out.append("the live book's open puts could not be read")
    elif naked >= cap:
        out.append(f"{naked} uncovered short puts already open (limit {cap})")
    cash, reserve = rg.get("cash_available_usd"), rg.get("cash_reserve_usd") or 0
    if cash is None or strike is None:
        out.append("cash available is not recorded")
    elif float(cash) - float(reserve) < float(strike) * 100:
        out.append(f"free cash after the reserve does not cover ${float(strike) * 100:,.0f} for 100 shares")
    return out


def apply_owner_csp_rule(row: dict, sym: str, ctx: dict) -> dict:
    """Withdraw the cash-secured put from a judged row when the owner's rule
    does not allow it. The cash verdict stays on the row; the reasons lead."""
    csp = row.get("csp")
    if not csp or not csp.get("eligible"):
        return row
    fails = owner_csp_rule(sym, csp.get("short_strike"), row.get("expiry"), ctx)
    if fails:
        csp.update(eligible=False, cash_verdict=csp.get("why"),
                   why="owner_csp_rule: " + "; ".join(fails))
        csp.pop("instruction_hint", None)
    return row


def attach_events(row: dict, base: str, sym: str) -> dict:
    """Every dated event inside the spread's life on the row, and a warning that
    NAMES the macro ones (agent item 19: a spread across the 9 Dec FOMC and CPI
    must say so)."""
    if not row.get("expiry"):
        return row
    row["events"] = events_in_life(base, sym, row["expiry"])
    macro = [e for e in (row["events"].get("events") or [])
             if e.get("kind") in ("fomc", "cpi") or "FOMC" in str(e.get("title")) or "CPI" in str(e.get("title"))]
    if macro:
        row.setdefault("warnings", []).append(
            "macro_event_inside_expiry: " + " · ".join(f"{e.get('title')} {str(e.get('on'))[:10]}" for e in macro[:3]))
    if row["events"].get("verified") is False:
        row.setdefault("warnings", []).append("events_unverified: " + "; ".join(row["events"].get("gaps") or [])[:160])
    return row


def scan_context(base: str, token: str) -> dict:
    """What the engine needs to judge ANY spread: settings (with the owner's
    risk_guardrails), the ledger, fx, names held, open risk by sector, and the
    live book's segment exposure. Built once per run."""
    s = settings(base, token)
    rec = record(base, token)
    fx, fx_src = _fx_gbp_per_usd(base, token, s)
    per_sector, total = open_risk_gbp(rec, fx)
    try:
        kv = _kv_get(base, token, "risk_guardrails") or {}
        kv = kv.get("value", kv) if isinstance(kv, dict) else kv
        s["_risk_guardrails"] = json.loads(kv) if isinstance(kv, str) else (kv or {})
    except Exception:  # noqa: BLE001
        s["_risk_guardrails"] = {}
    seg_share, seg_of, cap = {}, {}, None
    live_art: dict = {}
    try:
        import requests
        h = {"Authorization": f"Bearer {token}"} if token else {}
        r = requests.get(f"{base.rstrip('/')}/api/today-setups/live-book-risk/latest", headers=h, timeout=30)
        live_art = (r.json().get("artifact") or {}) if r.status_code == 200 else {}
        expo = live_art.get("exposure") or {}
        cap = expo.get("cap_pct")
        for sg in expo.get("segments") or []:
            seg_share[sg.get("segment")] = sg.get("share_of_gross_long_pct")
        from .live_exposure import ExposureConfig
        cfg = ExposureConfig.from_kv(s["_risk_guardrails"])
        for seg, names in cfg.segments.items():
            for n in names:
                seg_of[n.upper()] = seg
    except Exception:  # noqa: BLE001 — without the live book the cap check is skipped AND said
        pass
    return {"s": s, "rec": rec, "fx": fx, "fx_src": fx_src, "held": held_names(base, token, rec),
            "per_sector": per_sector, "total": total, "csp_open": open_csp_notional_gbp(rec, fx),
            "segment_share": seg_share, "segment_of": seg_of, "cap_pct": cap,
            "live_book_read": bool(seg_share), "csp_rule": csp_rule_inputs(live_art)}


def judge_spread(base: str, token: str, sym: str, expiry: str, short_strike: float, long_strike: float | None,
                 ctx: dict, *, bucket: str | None = None, today: date | None = None) -> dict:
    """The income engine's verdict on a spread CHOSEN ELSEWHERE (the options
    board): the same stage A gates, book blocks, the owner's credit rule, odds,
    size and events. A naked put (no long strike) is not a defined-risk trade
    and is rejected by name."""
    today = today or date.today()
    s = ctx["s"]
    sym = sym.upper()
    bucket = bucket or ("index" if sym in set(s.get("index_symbols") or []) else "single")
    sector = s["sectors"].get(sym, "?") if bucket == "single" else "Index"
    row = {"symbol": sym, "sector": sector, "bucket": bucket, "expiry": expiry, "gates": {}, "rejected": [], "warnings": []}
    # A put with no long leg is NOT rejected as "naked" (it was, 29 Nov – 4 Dec,
    # which emptied the wheel board). Owner, 4 Dec 2026: show both structures
    # side by side — the spread alternative is built below and the cash-secured
    # put is judged on cash (OWNER BASICS 6: backed by cash, not margin).
    row["asked"] = "CASH_SECURED_PUT" if long_strike is None else "BULL_PUT_SPREAD"
    row["rejected"] += book_blocks(sym, ctx)
    seg_gap = None
    if bucket == "single" and ctx.get("live_book_read") and sym not in (ctx.get("segment_of") or {}):
        # A name in none of the owner's segments passes the sector cap by
        # default. Say so on the row rather than let the silence read as a pass.
        seg_gap = (f"segment_not_checked: {sym} is in none of your book segments (sector: {sector}) — "
                   f"the {ctx.get('cap_pct'):g}% sector cap was not checked for it" if ctx.get("cap_pct") is not None
                   else f"segment_not_checked: {sym} is in none of your book segments (sector: {sector})")
    df = _bars(sym)
    tech = technicals(df) if df is not None else {"error": "no settled daily bars held"}
    spot = float(tech.get("close") or 0)
    row["spot"] = spot
    nxt, basis = _earnings(base, token, sym, expiry, s) if bucket == "single" else (None, "index")
    row["dte"] = (date.fromisoformat(expiry) - today).days
    o_min, o_why = owner_credit_rule(tech.get("hv_30d"), s.get("_risk_guardrails"), bucket)
    row["credit_rule_owner"] = {"min_credit_to_width": o_min, "class": o_why,
                                "engine_min_credit_to_width": float(s["min_credit_to_width"])}
    hard, warn = stage_a(sym, bucket, tech, nxt, basis, expiry, ctx["held"], sector,
                         ctx["per_sector"].get(sector, 0.0), ctx["total"], s)
    row["warnings"] = warn + ([seg_gap] if seg_gap else [])
    row["rejected"] += hard
    attach_events(row, base, sym)
    if row["rejected"]:
        return with_structures(row)
    puts, _note = _live_chain(base, token, sym, expiry, s)
    by_k = {float(l["strike"]): l for l in puts if l.get("strike") is not None}
    sh = by_k.get(float(short_strike))
    if not sh:
        row["rejected"].append(f"stale_quote: short {short_strike:g} not quoted for {expiry} ({_note})")
        return with_structures(row)
    if long_strike is None:
        long_strike = _long_for(by_k, float(short_strike), s)
        row["spread_alternative"] = ({"long_strike": long_strike} if long_strike is not None else None)
    lg = by_k.get(float(long_strike)) if long_strike is not None else None
    if lg is None:
        row["rejected"].append(f"no_long_leg: no quoted long put at a configured width "
                               f"{s['spread_width_preference']} below {short_strike:g}" if long_strike is None
                               else f"stale_quote: long {long_strike:g} not quoted for {expiry} ({_note})")
    else:
        legs = {"short": dict(sh, symbol=sym), "long": lg, "short_strike": float(short_strike),
                "long_strike": float(long_strike), "width": float(short_strike) - float(long_strike)}
        row = _judge_legs(row, legs, sym=sym, expiry=expiry, spot=spot, tech=tech, s=s,
                          sector_open_gbp=ctx["per_sector"].get(sector, 0.0), total_open_gbp=ctx["total"],
                          fx_gbp_per_usd=ctx["fx"], csp_open_notional_gbp=ctx["csp_open"],
                          next_earnings=nxt)
    if "csp" not in row and s.get("csp_enabled"):
        # the spread stopped early (credit, odds, size …) — the cash-secured put
        # is still judged on its own terms
        row["csp"] = _csp_verdict(dict(sh, symbol=sym), spot=spot, dte=row["dte"], tech=tech, expiry=expiry,
                                  next_earnings=nxt, fx_gbp_per_usd=ctx["fx"],
                                  csp_open_notional_gbp=ctx["csp_open"], s=s)
    return with_structures(apply_owner_csp_rule(row, sym, ctx))


def with_structures(row: dict) -> dict:
    """Both verdicts in one place: `structures.spread` (the income rules) and
    `structures.csp` (cash). A gate before the chain (trend, held, caps, book)
    blocks both and says so."""
    csp = row.get("csp")
    row["structures"] = {
        "spread": {"eligible": not row["rejected"], "why": list(row["rejected"]),
                   "short_strike": row.get("short_strike"), "long_strike": row.get("long_strike"),
                   "credit_mid": row.get("credit_mid"), "credit_to_width": row.get("credit_to_width"),
                   "contracts": row.get("contracts"), "max_loss_gbp": row.get("max_loss_gbp")},
        "csp": ({"eligible": bool(csp.get("eligible")), "why": csp.get("why"),
                 "credit_mid": csp.get("credit_mid"), "contracts": csp.get("contracts"),
                 "cash_required_usd": csp.get("cash_required_usd"),
                 "annualised_pct_of_cash": csp.get("annualised_pct_of_cash")}
                if csp else {"eligible": False, "why": "not judged: " + (row["rejected"][0] if row["rejected"]
                                                                          else "cash-secured puts disabled")}),
    }
    return row

# ── live data adapters ────────────────────────────────────────────────────

def _bars(sym: str, sessions: int = 320) -> pd.DataFrame | None:
    from .daily_bars import load_bars
    df = load_bars(sym, "1d", lookback_days=int(sessions * 1.5), fetched_by=STRATEGY)
    return None if df is None or len(df) < 60 else df


def events_in_life(base: str, sym: str, expiry: str) -> dict:
    """Every known dated event between today and the expiry — the symbol's
    earnings and catalysts plus FOMC / CPI / jobs from the market calendar —
    as events.py reports them (`verified` + `gaps` carried, never dropped)."""
    try:
        from .events import window_for_contract
        return window_for_contract(sym, expiry, api_base=base).to_dict()
    except Exception as exc:  # noqa: BLE001 — a named gap, not a silent pass
        return {"events": [], "count": 0, "verified": False,
                "gaps": [f"events check failed: {str(exc)[:120]}"], "names": "events not checked"}


EARNINGS_ESTIMATE_MARGIN_DAYS = 7


def expected_report(past: list[str], today: str) -> tuple[str, str] | None:
    """Where the next report is likely to fall when none is scheduled yet:
    (estimated date, what it is estimated from). Companies report on a yearly
    rhythm, so the same quarter a year ago + 364 days (same weekday) is the
    estimate; with under a year of history, the last report + 91 days.
    An estimate, labelled as one everywhere it is shown."""
    past = sorted(d for d in past if d and d < today)
    if not past:
        return None
    for d in past:
        est = (date.fromisoformat(d) + timedelta(days=364)).isoformat()
        # that quarter has already been reported this year (a little early): not the next one
        done = (date.fromisoformat(est) - timedelta(days=45)).isoformat()
        # and it must be the NEXT quarter, not a later one (under a year of history)
        next_q = (date.fromisoformat(past[-1]) + timedelta(days=135)).isoformat()
        if today <= est <= next_q and not any(done <= x < today for x in past):
            return est, f"same quarter last year reported {d}"
    est = date.fromisoformat(past[-1])
    while est.isoformat() < today:
        est += timedelta(days=91)
    return est.isoformat(), f"last report {past[-1]}"


EARNINGS_SAME_COMPANY = {"GOOG": "GOOGL"}   # 25 Dec 2026: GOOG held no report date, so it could never be checked


def _earnings(base: str, token: str, sym: str, expiry: str | None = None, s: dict | None = None) -> tuple[str | None, str]:
    """Next report date. Honest answers only:
    1. a SCHEDULED date in the store → that date;
    2. none scheduled → an ESTIMATE from the name's own past report dates,
       labelled "estimated"; when the estimate falls within
       EARNINGS_ESTIMATE_MARGIN_DAYS after the expiry it is too close to rule
       out and the answer is unknown;
    3. no date ever held for the name → unknown.
    Unknown is never a pass. Until 7 Dec 2026 a name with nothing scheduled
    was read as "no report inside the store's window" and shown with the
    window's END as its next earnings date (2027-02-01 on 37 of 44 spread
    rows). Companies confirm a date only weeks ahead, so the calendar's
    silence about late January said nothing: the store held last January's
    dates for those same names. An absence is not a clearance."""
    import requests
    s = s or DEFAULTS
    h = {"Authorization": f"Bearer {token}"} if token else {}
    # Two share classes of one company report on one day; the store holds the dates under one of them.
    sym = EARNINGS_SAME_COMPANY.get(sym, sym)
    try:
        r = requests.get(f"{base.rstrip('/')}/api/earnings-calendar/{sym}", headers=h, timeout=30,
                         params={"back": 800, "ahead": 400})
        j = r.json() if r.status_code == 200 else {}
    except Exception as exc:  # noqa: BLE001
        return None, f"earnings store unreachable: {exc}"[:120]
    from .events import one_row_per_print
    ev = one_row_per_print(j.get("events") or [])        # one row per print — never a stale estimate beside it
    dates = sorted({str(e.get("report_date") or "")[:10] for e in ev if e.get("report_date")})
    return earnings_answer(dates, expiry, today=date.today().isoformat())


def earnings_answer(dates: list[str], expiry: str | None, *, today: str) -> tuple[str | None, str]:
    """Pure: the store's report dates for one name → (next date or None, basis)."""
    future = [d for d in dates if d >= today]
    if future:
        return future[0], "scheduled (earnings store)"
    guess = expected_report(dates, today)
    if guess is None:
        return None, "no report date held for this name, past or scheduled"
    est, src = guess
    if expiry and expiry < est <= (date.fromisoformat(expiry) + timedelta(days=EARNINGS_ESTIMATE_MARGIN_DAYS)).isoformat():
        return None, (f"not scheduled yet; expected about {est} ({src}), within "
                      f"{EARNINGS_ESTIMATE_MARGIN_DAYS} days after the expiry — too close to rule out")
    return est, f"estimated, not yet scheduled: {src}"


def _live_chain(base: str, token: str, sym: str, expiry: str, s: dict) -> tuple[list[dict], str]:
    """Live put legs for one expiry through the API's IBKR chain route. The
    quote cache is often cold on the first call (the known 'stream never
    warms' fault): warm up ×3, then report stale."""
    import time

    import requests
    h = {"Authorization": f"Bearer {token}"} if token else {}
    d = date.fromisoformat(expiry)
    month = d.strftime("%b%y").upper()
    legs, err = [], ""
    for _attempt in range(3):
        try:
            r = requests.get(f"{base.rstrip('/')}/api/ibkr/chain/{sym}",
                             params={"month": month, "right": "P", "maxStrikes": 40, "expiry": d.strftime("%Y%m%d")},
                             headers=h, timeout=120)
            j = r.json() if r.status_code == 200 else {}
            legs, err = j.get("legs") or [], str(j.get("error") or "")
        except Exception as exc:  # noqa: BLE001
            err = str(exc)[:120]
        if any(l.get("bid") is not None and l.get("ask") is not None for l in legs):
            break
        time.sleep(5)
    out = []
    for l in legs:
        iv = l.get("iv", l.get("impliedVolPct"))
        out.append({"strike": l.get("strike"), "bid": l.get("bid"), "ask": l.get("ask"), "delta": l.get("delta"),
                    "iv": (float(iv) / 100 if iv and float(iv) > 3 else iv),
                    "open_interest": l.get("openInterest", l.get("open_interest")), "conid": l.get("conId")})
    quoted = [l for l in out if l["bid"] is not None and l["ask"] is not None]
    return quoted, (err or ("live" if quoted else "cold quotes"))


def _expiries(base: str, token: str, sym: str, *, tries: int = 3, pause_s: float = 5.0) -> list[str]:
    """Monthly expiries (third Fridays) of the months the chain route lists.

    EMPTY IS A DATA ERROR, NOT AN ANSWER (owner spec, 4 Dec 2026): PG, KO, JNJ
    and six more came back "no monthly expiry (listed: )" — every one of them
    lists monthly options. An empty month list means the lookup failed, so it
    is retried, and if it stays empty the scan files the name under
    `retry_later` (see `classify_data_gaps`), never as a gate fail."""
    import time

    import requests
    h = {"Authorization": f"Bearer {token}"} if token else {}
    months: list = []
    for k in range(max(1, tries)):
        try:
            r = requests.get(f"{base.rstrip('/')}/api/ibkr/chain/{sym}/months", headers=h, timeout=60)
            months = (r.json().get("months") or []) if r.status_code == 200 else []
        except Exception:  # noqa: BLE001
            months = []
        if months:
            break
        if k + 1 < tries:
            time.sleep(pause_s * (k + 1))
    out = []
    for m in months:
        try:
            d = datetime.strptime(str(m), "%b%y")
            out.append(third_friday(d.year, d.month).isoformat())
        except ValueError:
            continue
    return out


# ── data gaps are not gate fails (owner spec P0, 4 Dec 2026) ──────────────
# On 4 Dec the 13:59 scan reported 0 of 25: 9 names "could not read spot",
# 9 more "no monthly expiry (listed: )". Both were missing INPUTS, filed as if
# the name had failed a rule. A row whose every rejection is one of these is
# "retry later", reported apart, and counted in `coverage`.
DATA_GAP_PREFIXES = ("stale_quote:", "data_error:")


def is_data_gap(reason: str) -> bool:
    r = str(reason or "")
    if r.startswith(DATA_GAP_PREFIXES):
        return True
    if r.startswith("no_expiry:") and "(listed: )" in r:
        return True
    return r.startswith("error:") and any(w in r.lower() for w in ("timeout", "timed out", "connection", "502", "503", "504"))


def classify_data_gaps(rows: list[dict]) -> tuple[list[dict], list[dict], dict]:
    """(gate_rejected, retry_later, coverage). A row is `retry_later` when it
    has rejections and EVERY one is a data gap; a single real gate fail (below
    the 200-day, earnings inside expiry) makes it an honest rejection."""
    gate, retry, priced = [], [], 0
    for r in rows:
        rej = list(r.get("rejected") or [])
        if not rej:
            priced += 1
        elif all(is_data_gap(x) for x in rej):
            retry.append(r)
        else:
            gate.append(r)
    n = len(rows)
    cov = {"names": n, "passed": priced, "gate_rejected": len(gate), "retry_later": len(retry),
           "inputs_read": n - len(retry),
           "inputs_read_pct": round(100 * (n - len(retry)) / n, 1) if n else None}
    return gate, retry, cov


def us_session_state(now_utc: datetime | None = None) -> dict:
    """Where the US session stands: options priced before the open are cold
    (the 4 Dec 13:59 UK scan). `minutes_since_open` is None outside a session."""
    from zoneinfo import ZoneInfo
    now = now_utc or datetime.now(timezone.utc)
    et = now.astimezone(ZoneInfo("America/New_York"))
    is_session = None
    try:
        from .bar_cache.asset_classes.us_etf import UsEtfPlugin
        is_session = et.date() in set(UsEtfPlugin().expected_session_dates(now - timedelta(days=1), now + timedelta(days=1)))
    except Exception:  # noqa: BLE001
        is_session = et.weekday() < 5
    open_et = et.replace(hour=9, minute=30, second=0, microsecond=0)
    close_et = et.replace(hour=16, minute=0, second=0, microsecond=0)
    if not is_session:
        return {"state": "closed_day", "minutes_since_open": None, "et": et.isoformat(timespec="minutes")}
    if et < open_et:
        return {"state": "pre_open", "minutes_since_open": None, "et": et.isoformat(timespec="minutes")}
    if et >= close_et:
        return {"state": "after_close", "minutes_since_open": None, "et": et.isoformat(timespec="minutes")}
    return {"state": "open", "minutes_since_open": int((et - open_et).total_seconds() // 60),
            "et": et.isoformat(timespec="minutes")}


def ibkr_session_status(base: str, token: str) -> dict:
    """IBKR's own flags at scan time, so a run with missing quotes says whether
    THIS session held the account's market-data slot (competing/connected)."""
    import requests
    h = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        r = requests.get(f"{base.rstrip('/')}/api/integrations/ibkr/status", headers=h, timeout=45)
        j = r.json() if r.status_code == 200 else {}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)[:120]}
    return {k: j.get(k) for k in ("authenticated", "competing", "connected", "marketDataSessionHeld", "authStatusAtUtc")}


def _fx_gbp_per_usd(base: str, token: str, s: dict) -> tuple[float, str]:
    """GBP per USD. §2 says live from IBKR balances; no route serves the pair
    yet, so the fallback is used and LABELLED on the artifact."""
    return float(s["fx_gbp_per_usd_fallback"]), "fallback (no live IBKR GBP/USD route yet)"


def held_names(base: str, token: str, rec: dict) -> set[str]:
    """Names with existing stock or option exposure in the LIVE account: Flex
    positions, the live-book artifact and the ledger's open trades."""
    import requests
    h = {"Authorization": f"Bearer {token}"} if token else {}
    held = {str(t.get("symbol")).upper() for t in rec.get("trades") or [] if t.get("status") == "open"}
    try:
        r = requests.get(f"{base.rstrip('/')}/api/integrations/ibkr/flex/positions", headers=h, timeout=60)
        for p in (r.json().get("positions") or []) if r.status_code == 200 else []:
            held.add(str(p.get("symbol") or "").upper())
    except Exception as exc:  # noqa: BLE001
        log.warning("Flex positions unreadable for already_held: %s", exc)
    try:
        r = requests.get(f"{base.rstrip('/')}/api/today-setups/live-book-risk/latest", headers=h, timeout=30)
        art = (r.json().get("artifact") or {}) if r.status_code == 200 else {}
        for key in ("positions", "equity", "calls"):
            for p in art.get(key) or []:
                held.add(str(p.get("symbol") or "").upper())
    except Exception as exc:  # noqa: BLE001
        log.warning("live book unreadable for already_held: %s", exc)
    held.discard("")
    return held


def held_live_as_of(base: str, token: str) -> dict:
    """When the live book that fed `held_live` was read, and the statement
    date it describes — so a stale held list is visible on the scan (item 12:
    two names closed on 27 Nov still read as held on the 28th)."""
    import requests
    h = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        r = requests.get(f"{base.rstrip('/')}/api/today-setups/live-book-risk/latest", headers=h, timeout=30)
        art = (r.json().get("artifact") or {}) if r.status_code == 200 else {}
        return {"report_date": art.get("report_date"), "read_at_utc": art.get("as_of_utc"),
                "note": "Flex is end-of-day: positions closed today still read as held until tomorrow's statement"}
    except Exception as exc:  # noqa: BLE001
        return {"report_date": None, "read_at_utc": None, "note": f"live book unreadable: {str(exc)[:80]}"}


def open_csp_notional_gbp(rec: dict, fx_gbp_per_usd: float) -> float:
    return sum(float(t.get("cash_required_usd") or 0) * fx_gbp_per_usd for t in rec.get("trades") or []
               if t.get("status") == "open" and t.get("structure") == "cash_secured_put")


def open_risk_gbp(rec: dict, fx_gbp_per_usd: float) -> tuple[dict[str, float], float]:
    per_sector: dict[str, float] = {}
    total = 0.0
    for t in rec.get("trades") or []:
        if t.get("status") != "open" or t.get("role") == "hedge":
            continue
        loss = float(t.get("max_loss_usd") or 0) * fx_gbp_per_usd
        per_sector[t.get("sector") or "?"] = per_sector.get(t.get("sector") or "?", 0.0) + loss
        total += loss
    return per_sector, total


# ── Stage F: the scan ─────────────────────────────────────────────────────

def rank(rows: list[dict], s: dict) -> list[dict]:
    """Top candidates by score, one per sector when configured; the rest are
    marked rejected with the reason."""
    cands = sorted((r for r in rows if not r.get("rejected")), key=lambda r: -r.get("score", 0))
    if s["no_two_names_same_sector"]:
        seen, picked = set(), []
        for r in cands:
            if r["sector"] in seen:
                r["rejected"] = ["same_sector_as_a_higher_ranked_candidate"]; continue
            seen.add(r["sector"]); picked.append(r)
        cands = picked
    for r in cands[int(s["max_candidates"]):]:
        r["rejected"] = ["ranked_below_top_candidates"]
    return cands[: int(s["max_candidates"])]


def sector_leader_names(base: str, token: str, s: dict, already: set[str]) -> list[tuple[str, str, str]]:
    """(symbol, "single", sector) for the trade-fit scan's sector leaders, when
    the owner switch `include_sector_leaders` is on. The sector is the
    universe's GICS label, so the £/sector cap groups them correctly."""
    if not s.get("include_sector_leaders"):
        return []
    import requests
    h = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        r = requests.get(f"{base.rstrip('/')}/api/today-setups/trade-fit/latest", headers=h, timeout=30)
        leaders = (((r.json().get("artifact") or {}).get("sector_leaders") or {}).get("leaders") or []) if r.status_code == 200 else []
    except Exception:  # noqa: BLE001
        return []
    try:
        from .universe import load_universe
        gics = {str(x.get("symbol")).upper(): x.get("sector") for x in load_universe(strict=False).get("symbols") or [] if isinstance(x, dict)}
    except Exception:  # noqa: BLE001
        gics = {}
    out = []
    for L in leaders[: int(s.get("sector_leaders_max") or 10)]:
        sym = str(L.get("symbol") or "").upper()
        if sym and sym not in already:
            out.append((sym, "single", s["sectors"].get(sym) or gics.get(sym) or "?"))
    return out


def scan(base: str, token: str, *, only: set[str] | None = None, today: date | None = None) -> dict:
    today = today or date.today()
    session = us_session_state()
    s = settings(base, token)
    rec = record(base, token)
    fx, fx_src = _fx_gbp_per_usd(base, token, s)
    held = held_names(base, token, rec)
    per_sector, total = open_risk_gbp(rec, fx)
    csp_open = open_csp_notional_gbp(rec, fx)
    names = [(x, "single", s["sectors"].get(x, "?")) for x in s["single_name_seed"]]
    if int(s.get("phase", 1)) >= 2 or bool(s.get("index_scan_enabled")):
        names += [(x, "index", "Index") for x in s["index_symbols"]]
    names += sector_leader_names(base, token, s, {n for n, _, _ in names})
    _ctx = scan_context(base, token)
    s["_risk_guardrails"] = _ctx["s"].get("_risk_guardrails") or {}
    book_ctx = dict(_ctx, s=s)
    rows = []
    for sym, bucket, sector in names:
        if only and sym not in only:
            continue
        try:
            df = _bars(sym)
            tech = technicals(df) if df is not None else {"error": "no settled daily bars held"}
            spot = float(tech.get("close") or 0)
            exps = _expiries(base, token, sym)
            if not exps:
                rows.append({"symbol": sym, "sector": sector, "bucket": bucket, "spot": spot,
                             "rejected": ["data_error: the option month list came back empty after 3 tries — "
                                          "a failed lookup (the name lists monthlies), not a gate fail"]})
                continue
            exp_guess, _ = pick_expiry(exps, today, s)
            nxt, basis = _earnings(base, token, sym, exp_guess, s) if bucket == "single" else (None, "index")
            quote_notes: dict = {}

            def puts_for(expiry, _sym=sym, _notes=quote_notes):
                legs, note = _live_chain(base, token, _sym, expiry, s)
                _notes[expiry] = note
                return legs

            row = evaluate(sym, bucket=bucket, sector=sector, spot=spot, tech=tech, expiries=exps,
                           puts_for=puts_for, next_earnings=nxt, earnings_basis=basis, held=held,
                           sector_open_gbp=per_sector.get(sector, 0.0), total_open_gbp=total,
                           fx_gbp_per_usd=fx, s=s, today=today, csp_open_notional_gbp=csp_open)
            row["quote_source"] = quote_notes
            row["spot_basis"] = f"settled close {tech.get('as_of')}"
            # EVENTS INSIDE THE LIFE (options review item 3, 28 Nov 2026): the
            # earnings gate above is the pre-registered rule; FOMC / CPI / jobs
            # and the symbol's own catalysts are SHOWN on the row and raise a
            # warning, so a spread across the 9 Dec FOMC is never proposed
            # silently. Not a gate until pre-registered (house rule).
            attach_events(row, base, sym)
            # THE LIVE BOOK'S LIMITS (agent item 16): a name whose segment is
            # past the cap, or on the owner's no-more list, is not proposed.
            _bb = book_blocks(sym, book_ctx)
            if _bb:
                row["rejected"] = list(row.get("rejected") or []) + _bb
            apply_owner_csp_rule(row, sym, book_ctx)
        except Exception as exc:  # noqa: BLE001 — one name's failure is named, never hidden
            row = {"symbol": sym, "sector": sector, "bucket": bucket, "rejected": [f"error: {exc}"[:200]]}
        rows.append(row)
    top = rank(rows, s)
    gate_rows, retry_rows, coverage = classify_data_gaps(rows)
    ibkr = ibkr_session_status(base, token) if retry_rows else None
    coverage["note"] = (f"{coverage['inputs_read']} of {coverage['names']} names had their option inputs read"
                        + (f"; {coverage['retry_later']} are RETRY LATER (data missing, not a rule fail)" if retry_rows else ""))
    if session.get("state") != "open":
        coverage["note"] += f" — run while the US market was {session.get('state')}: option quotes are cold before the open"
    return {"strategy": STRATEGY, "spec": SPEC, "as_of_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "market_session": session, "coverage": coverage, "ibkr_session": ibkr,
            "retry_later": [{"symbol": r["symbol"], "reasons": r["rejected"], "quote_source": r.get("quote_source")}
                            for r in retry_rows],
            "settings": s, "fx": {"gbp_per_usd": fx, "source": fx_src},
            "caps": {"open_total_gbp": round(total, 2), "open_by_sector_gbp": {k: round(v, 2) for k, v in per_sector.items()},
                     "total_cap_gbp": s["phase_1_total_max_loss_gbp"], "sector_cap_gbp": s["max_loss_per_sector_gbp"],
                     "csp_open_notional_gbp": round(csp_open, 2), "csp_total_notional_gbp": s["csp_total_notional_gbp"]},
            "candidates": top,
            "rejected": [{"symbol": r["symbol"], "reasons": r["rejected"], "gates": r.get("gates"), "warnings": r.get("warnings"),
                          "expiry": r.get("expiry"), "short_strike": r.get("short_strike"), "long_strike": r.get("long_strike"),
                          "credit_mid": r.get("credit_mid"), "p_full_profit_iv": r.get("p_full_profit_iv"),
                          "quote_source": r.get("quote_source"), "events": r.get("events")}
                         for r in gate_rows],
            "held_live": sorted(held), "held_live_as_of": held_live_as_of(base, token), "placed_orders": 0,
            "note": "TradePro creates no order. Stage G (the IBKR instruction) is on approval, by the owner's agent."}


# ── Stage H: monitor + ledger summary ─────────────────────────────────────

def monitor_trade(t: dict, close: float | None, close_as_of: str | None, spread_mid: float | None,
                  debit_natural: float | None, s: dict, today: date) -> dict:
    """§4.8 for ONE open trade from plain inputs (testable). Alerts carry a
    stable `key` so the sender can de-duplicate ("generated once")."""
    row = {"id": t.get("id"), "symbol": t.get("symbol"), "role": t.get("role", "income"), "expiry": t.get("expiry"),
           "short_strike": t.get("short_strike"), "long_strike": t.get("long_strike"), "contracts": t.get("contracts"),
           "credit": t.get("credit_per_spread"), "close": close, "close_as_of": close_as_of, "alerts": []}
    try:
        row["dte"] = (date.fromisoformat(str(t.get("expiry"))) - today).days
    except Exception:  # noqa: BLE001
        row["dte"] = None
    exit_level = t.get("swing_low_at_entry") or (t.get("gates_at_entry") or {}).get("swing_low_30d_close")
    row["exit_level"] = exit_level
    if close is not None and exit_level and close < float(exit_level):
        row["alerts"].append({"kind": "EXIT_NEXT_SESSION", "key": f"{t.get('id')}:exit:{close_as_of}",
                              "detail": f"{t.get('symbol')} closed {close:.2f} < {exit_level} on {close_as_of}"
                                        + (f"; debit to close ≈ {debit_natural:.2f}" if debit_natural is not None else "")})
    if close is not None and row["dte"] is not None and row["dte"] <= 7 and t.get("short_strike") \
            and abs(close / float(t["short_strike"]) - 1) <= 0.02:
        row["alerts"].append({"kind": "GAMMA_RISK", "key": f"{t.get('id')}:gamma:{close_as_of}",
                              "detail": f"{row['dte']} DTE and the short strike is within 2% of spot"})
    credit = float(t.get("credit_per_spread") or 0)
    if spread_mid is not None:
        row["spread_mid"] = round(spread_mid, 2)
        row["debit_to_close_natural"] = debit_natural
        if credit:
            row["mark_pct_of_credit"] = round(spread_mid / credit, 3)
            tp = credit * float(s["take_profit_pct_of_credit"])
            if spread_mid <= tp:
                row["alerts"].append({"kind": "TAKE_PROFIT", "key": f"{t.get('id')}:tp",
                                      "detail": f"spread mid {spread_mid:.2f} ≤ {tp:.2f}; buy back at ≈ {spread_mid:.2f}"})
    return row


def last_settled_session(now_utc: datetime | None = None) -> date | None:
    """The last US session whose close has passed (the exchange calendar the
    bar store uses: holidays, half-days, DST)."""
    try:
        from .bar_cache.asset_classes.us_etf import UsEtfPlugin
        p = UsEtfPlugin()
        now = now_utc or datetime.now(timezone.utc)
        for d in reversed(p.expected_session_dates(now - timedelta(days=10), now + timedelta(days=1))):
            close = p.session_close_utc(d)
            if close is not None and close <= now:
                return d
    except Exception:  # noqa: BLE001
        return None
    return None


def monitor(rec: dict, base: str, token: str, s: dict, *, today: date | None = None,
            now_utc: datetime | None = None) -> list[dict]:
    today = today or date.today()
    settled = last_settled_session(now_utc)
    out = []
    for t in rec.get("trades") or []:
        if t.get("status") != "open":
            continue
        df = _bars(str(t.get("symbol")), 120)
        close = float(df["close"].iloc[-1]) if df is not None else None
        close_as_of = str(df.index[-1])[:10] if df is not None else None
        mid = natural = None
        note = None
        if t.get("role", "income") == "income" and t.get("expiry") and t.get("short_strike") and t.get("long_strike"):
            legs, qnote = _live_chain(base, token, str(t["symbol"]), str(t["expiry"]), s)
            by_k = {float(l["strike"]): l for l in legs if l.get("strike") is not None}
            sh, lg = by_k.get(float(t["short_strike"])), by_k.get(float(t["long_strike"]))
            mark_source = None
            if sh and lg:
                mid = (float(sh["bid"]) + float(sh["ask"])) / 2 - (float(lg["bid"]) + float(lg["ask"])) / 2
                natural = round(float(sh["ask"]) - float(lg["bid"]), 2)
            else:
                cap = captured_spread_mark(base, token, str(t["symbol"]), str(t["expiry"]),
                                           float(t["short_strike"]), float(t["long_strike"]), today)
                if cap:
                    mid, natural, mark_source = cap["mid"], cap["natural"], cap["source"]
                    note = (f"live quotes unavailable ({qnote}) — marked from TradePro's own in-session "
                            f"capture: {cap['source']}")
                else:
                    note = f"spread not priced ({qnote}; no in-session capture for today either)"
        row = monitor_trade(t, close, close_as_of, mid, natural, s, today)
        if note:
            row["mark_note"] = note
        if t.get("role", "income") == "income" and mid is not None:
            row["mark_source"] = mark_source or "live IBKR chain"
        if df is None:
            row["note"] = "no settled bars for the exit check"
        elif settled and close_as_of and close_as_of < settled.isoformat():
            # STALE CLOSE, SAID (agent feedback 28 Nov, item 6): the monitor
            # ran at 21:15 London, before the 21:30 daily harvest wrote the
            # session, and graded the exit on the session before.
            row["close_stale"] = (f"close is from {close_as_of}; the last session was {settled.isoformat()} — "
                                  "the daily bar was not in the store yet (harvest 21:30 London); the exit check is a session late")
        out.append(row)
    return out


def captured_spread_mark(base: str, token: str, sym: str, expiry: str, short_k: float, long_k: float,
                         today: date) -> dict | None:
    """The spread priced from TODAY's own in-session option capture
    (option_quote_daily, IBKR chain rows only).

    The monitor runs after the US close; IBKR serves no option quotes then, so
    a held spread came back "spread not priced" on 27 Nov and 1 Dec while the
    capture lane had stored both legs, two-sided, that afternoon. A mark
    from the capture is labelled with its source; one from another day, or
    from the yfinance fallback, is not used."""
    import requests
    h = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        r = requests.get(f"{base.rstrip('/')}/api/options/quotes-daily/{sym.upper()}",
                         params={"days": 1}, headers=h, timeout=30)
        rows = (r.json() or {}).get("quotes") or [] if r.status_code == 200 else []
    except Exception:  # noqa: BLE001 — no capture is a stated gap, not an error
        return None
    legs: dict[float, dict] = {}
    for q in rows:
        if (str(q.get("expiry"))[:10] == expiry and str(q.get("right")).upper() == "P"
                and str(q.get("capture_date"))[:10] == today.isoformat()
                and str(q.get("source") or "").startswith("g3")
                and q.get("bid") is not None and q.get("ask") is not None):
            legs[float(q["strike"])] = q
    sh, lg = legs.get(float(short_k)), legs.get(float(long_k))
    if not sh or not lg:
        return None
    mid = (float(sh["bid"]) + float(sh["ask"])) / 2 - (float(lg["bid"]) + float(lg["ask"])) / 2
    return {"mid": round(mid, 4), "natural": round(float(sh["ask"]) - float(lg["bid"]), 2),
            "source": f"option_quote_daily {today.isoformat()} ({sh.get('source')})"}


def unmonitored_positions(trades: list[dict], legs: list[dict]) -> list[dict]:
    """Multi-leg option positions on the live book that the ledger does not
    hold — so the monitor is NOT watching them (agent feedback 28 Nov, item 6:
    a QQQ call spread and a four-leg SMH position were simply absent).

    `legs` = the live-risk exposure legs (contract in OCC form, qty signed).
    A group of ≥ 2 legs on one (underlying, expiry) is a combo; a group the
    ledger already records (same symbol and expiry) is monitored. Single short
    legs belong to the put book / covered-call manager and are not listed."""
    from .quant_engine.options.manage import parse_occ
    recorded = {(str(t.get("symbol") or "").upper(), str(t.get("expiry") or "")[:10])
                for t in trades if t.get("status") == "open"}
    groups: dict[tuple[str, str], list[dict]] = {}
    for l in legs:
        occ = parse_occ(str(l.get("contract") or ""))
        if not occ:
            continue
        root, exp, right = occ[0], str(occ[1])[:10], occ[2]
        groups.setdefault((root.upper(), exp), []).append(
            {"contract": l.get("contract"), "right": right, "strike": occ[3] if len(occ) > 3 else None, "qty": l.get("qty")})
    out = []
    for (root, exp), g in sorted(groups.items()):
        if len(g) < 2 or (root, exp) in recorded:
            continue
        out.append({"symbol": root, "expiry": exp, "legs": sorted(g, key=lambda x: (x["right"], x["strike"] or 0)),
                    "note": f"{len(g)}-leg position on the live book, not in the income ledger — not monitored "
                            "(record it in income_put_spreads_manual_trades to get exit / take-profit alerts)"})
    return out


# ── the ledger checked against IBKR, every monitor run ────────────────────
#
# 28 Dec 2026, owner: "The income ledger is out of date." A spread closed on
# the 23rd was still open in the ledger on the 28th, and the monitor was
# still raising TAKE_PROFIT on it. The ledger was hand-kept and nothing
# compared it with the account. Two witnesses, both read-only:
#   * the live book's option legs (the nightly Flex statement the live-risk
#     lane already publishes): is the position still held, in the same size?
#   * the Flex trades report: the closing fills, for the close price.
# A position that is gone AND whose closing fills are all in the report is
# marked closed from the fills. A position that is gone without them is a
# stated mismatch, and its price alerts are withheld: an alert on a position
# the account does not hold is not one to act on.

def _ledger_legs(t: dict) -> list[tuple[float, str, float]]:
    """(strike, right, signed contracts) the ledger says is held."""
    n = float(t.get("contracts") or 0)
    right = str(t.get("right") or "P").upper()[:1]
    out = []
    if t.get("short_strike") is not None:
        out.append((float(t["short_strike"]), right, -n))
    if t.get("long_strike") is not None:
        out.append((float(t["long_strike"]), right, n))
    return out


def _occ_key(contract: str) -> tuple[str, str, str, float] | None:
    from .quant_engine.options.manage import parse_occ
    occ = parse_occ(str(contract or ""))
    if not occ or len(occ) < 4:
        return None
    return (str(occ[0]).upper(), str(occ[1])[:10], str(occ[2]).upper()[:1], float(occ[3]))


def ledger_vs_book(trades: list[dict], legs: list[dict], report_date: str | None) -> list[dict]:
    """Each OPEN ledger trade against the live book's option legs.

    book = "held" (every leg, same size) · "not_held" (no leg) ·
    "quantity_differs" · "not_checked" (no statement, or the trade was opened
    after the statement's day: an absence there says nothing)."""
    held: dict[tuple[str, str, str, float], float] = {}
    for l in legs or []:
        k = _occ_key(l.get("contract"))
        if k:
            held[k] = held.get(k, 0.0) + float(l.get("qty") or 0)
    out = []
    for t in trades or []:
        if t.get("status") != "open":
            continue
        sym, exp = str(t.get("symbol") or "").upper(), str(t.get("expiry") or "")[:10]
        row = {"id": t.get("id"), "symbol": sym, "expiry": exp, "book_as_of": report_date}
        want = _ledger_legs(t)
        if not report_date:
            out.append({**row, "book": "not_checked", "detail": "the live book was not readable; the ledger is unchecked"})
            continue
        if not want or not exp:
            out.append({**row, "book": "not_checked", "detail": "the ledger row names no strikes or no expiry"})
            continue
        if str(t.get("opened") or "")[:10] > report_date:
            out.append({**row, "book": "not_checked",
                        "detail": f"opened {t.get('opened')}, after the statement of {report_date}"})
            continue
        legs_out = [{"strike": k, "right": r, "ledger_qty": q, "book_qty": held.get((sym, exp, r, k), 0.0)}
                    for k, r, q in want]
        row["legs"] = legs_out
        if all(abs(l["book_qty"] - l["ledger_qty"]) < 1e-9 for l in legs_out):
            out.append({**row, "book": "held", "detail": f"on the live book of {report_date}, same size"})
        elif all(abs(l["book_qty"]) < 1e-9 for l in legs_out):
            out.append({**row, "book": "not_held",
                        "detail": f"the ledger holds it as open; the live book of {report_date} holds none of its legs"})
        else:
            parts = ", ".join(f"{l['strike']:g}{l['right']} ledger {l['ledger_qty']:+g} / book {l['book_qty']:+g}" for l in legs_out)
            out.append({**row, "book": "quantity_differs",
                        "detail": f"sizes differ on the live book of {report_date}: {parts}"})
    return out


def closing_fills(t: dict, fills: list[dict]) -> dict:
    """The fills that CLOSE one ledger trade: a buy of the leg it is short, a
    sale of the leg it is long, on or after the day it was opened.

    complete = every leg closed in exactly the ledger's size. Anything else
    (part closed, more traded than the ledger holds) is not a close this
    function will price."""
    sym, exp = str(t.get("symbol") or "").upper(), str(t.get("expiry") or "")[:10]
    opened = str(t.get("opened") or "")[:10]
    legs, cash, commission, n_fills, last = [], 0.0, 0.0, 0, None
    for strike, right, qty in _ledger_legs(t):
        side = "BUY" if qty < 0 else "SELL"
        done = 0.0
        for f in fills or []:
            if str(f.get("assetCategory") or "").upper() != "OPT" or _occ_key(f.get("symbol")) != (sym, exp, right, strike):
                continue
            day = str(f.get("tradeTimeUtc") or "")[:10]
            if not str(f.get("buySell") or "").upper().startswith(side) or (opened and day and day < opened):
                continue
            q = abs(float(f.get("quantity") or 0))
            done += q
            cash += float(f.get("price") or 0) * q * (1 if side == "SELL" else -1)
            commission += float(f.get("commission") or 0)
            n_fills += 1
            last = max(last or day, day)
        legs.append({"strike": strike, "right": right, "side": side, "closed": done, "needed": abs(qty)})
    n = float(t.get("contracts") or 0)
    complete = bool(legs) and n > 0 and all(abs(l["closed"] - l["needed"]) < 1e-9 for l in legs)
    return {"complete": complete, "legs": legs, "fills": n_fills, "closed": last,
            "net_per_spread": round(cash / n, 4) if complete else None,      # negative = a debit paid
            "commission_usd": round(commission, 2)}


def reconcile_ledger(rec: dict, legs: list[dict], report_date: str | None,
                     fills: list[dict] | None, fills_meta: dict | None, *, now_utc: datetime | None = None) -> tuple[dict, dict]:
    """(the ledger after the check, the check). Pure: nothing is written here.

    The only change it makes is closing a trade the book no longer holds
    whose closing fills are ALL in the fills report."""
    fm = dict(fills_meta or {"read": False, "error": "fills report not read"})
    opt = [f for f in fills or [] if str(f.get("assetCategory") or "").upper() == "OPT"]
    fm["option_fills"] = len(opt) if fm.get("read") else None
    if not fm.get("read"):
        covers = f"the fills report was not read ({fm.get('error') or 'no reason given'})"
    elif fm.get("period_from") or fm.get("period_to"):
        covers = f"the fills report covers {fm.get('period_from') or '?'} to {fm.get('period_to') or '?'} and holds no such close"
    else:
        covers = "the fills report does not say which days it covers and holds no such close"
    rows = ledger_vs_book(rec.get("trades") or [], legs, report_date)
    by_id = {r["id"]: r for r in rows}
    trades, closed_now, mismatches = [], [], []
    for t in rec.get("trades") or []:
        r = by_id.get(t.get("id"))
        if not r or r["book"] in ("held", "not_checked"):
            trades.append(t)
            continue
        m = closing_fills(t, opt) if fm.get("read") else {"complete": False}
        if r["book"] == "not_held" and m.get("complete"):
            n, net = float(t["contracts"]), float(m["net_per_spread"])
            basis = float(t.get("credit_per_spread") or 0) - float(t.get("debit_per_spread") or 0)
            closed = {**t, "status": "closed", "closed": m["closed"],
                      "close_net_per_spread": net, "close_commission_usd": m["commission_usd"],
                      "realised_usd": round((basis + net) * 100 * n, 2),
                      "realised_note": "entry price plus the closing fills' net price, times contracts; commissions not included",
                      "closed_source": f"IBKR fills (Flex trades report), {m['fills']} fills; not on the live book of {report_date}"}
            if net < 0:
                closed["close_debit_per_spread"] = round(-net, 4)
            trades.append(closed)
            r.update({"book": "closed_from_fills", "detail": f"closed {m['closed']} from {m['fills']} IBKR fills at a net "
                      f"{'debit' if net < 0 else 'credit'} of {abs(net):.2f} a spread; realised {closed['realised_usd']:+.2f} USD before commissions"})
            closed_now.append({"id": t.get("id"), "symbol": t.get("symbol"), "closed": m["closed"],
                               "net_per_spread": net, "realised_usd": closed["realised_usd"]})
            continue
        trades.append(t)
        why = r["detail"] + ("" if r["book"] == "quantity_differs" else f"; {covers}")
        r["detail"] = why
        mismatches.append({"id": t.get("id"), "symbol": t.get("symbol"), "book": r["book"], "detail": why})
    check = {"checked_at_utc": (now_utc or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
             "book_as_of": report_date, "fills": fm, "rows": rows,
             "mismatches": mismatches, "closed_from_fills": closed_now,
             "agrees": bool(report_date) and not mismatches and all(r["book"] != "not_checked" for r in rows),
             "note": "the ledger against the live book's legs (end-of-day Flex statement) and the Flex trades report; read-only"}
    return {**rec, "trades": trades}, check


def apply_ledger_check(rows: list[dict], check: dict) -> list[dict]:
    """Monitor rows with the check's findings as alerts. A trade the book does
    not hold keeps NO price alert (take-profit, exit, gamma): only the mismatch."""
    by_id = {m["id"]: m for m in check.get("mismatches") or []}
    for row in rows:
        m = by_id.get(row.get("id"))
        if not m:
            continue
        alert = {"kind": "LEDGER_MISMATCH", "key": f"{row.get('id')}:ledger:{check.get('book_as_of')}", "detail": m["detail"]}
        if m["book"] == "not_held":
            row["alerts_withheld"] = [a["kind"] for a in row.get("alerts") or []]
            row["alerts"] = [alert]
        else:
            row.setdefault("alerts", []).append(alert)
        row["book"] = m["book"]
    return rows


def flex_fills(base: str, token: str) -> tuple[list[dict], dict]:
    """The Flex trades report through the API's one Flex client (its cache and
    its refusal hold apply). The account id is dropped from every row."""
    import requests
    h = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        r = requests.get(f"{base.rstrip('/')}/api/integrations/ibkr/flex/trades", headers=h, timeout=200)
        r.raise_for_status()
        j = r.json() or {}
    except Exception as exc:  # noqa: BLE001 — an unread report is a stated gap
        return [], {"read": False, "error": str(exc)[:160]}
    if not j.get("enabled") or j.get("error"):
        return [], {"read": False, "error": str(j.get("error") or "Flex trades query not configured")[:200]}
    rows = [{k: v for k, v in t.items() if k != "account"} for t in j.get("trades") or []]
    return rows, {"read": True, "error": None, "period_from": j.get("periodFrom"), "period_to": j.get("periodTo"),
                  "period_name": j.get("periodName"), "fetched_at_utc": j.get("fetchedAtUtc")}


def _kv_put(base: str, token: str, key: str, value) -> None:
    import requests
    h = {"Authorization": f"Bearer {token}"} if token else {}
    r = requests.put(f"{base.rstrip('/')}/api/settings-kv/{key}", json=value, headers=h, timeout=30)
    r.raise_for_status()


def record_summary(rec: dict, s: dict, fx_gbp_per_usd: float | None = None) -> dict:
    fx = fx_gbp_per_usd or float(s["fx_gbp_per_usd_fallback"])
    trades = rec.get("trades") or []
    income = [t for t in trades if t.get("role", "income") == "income"]
    closed = [t for t in income if t.get("status") == "closed"]
    open_ = [t for t in income if t.get("status") == "open"]
    realised = sum(float(t.get("realised_usd") or 0) for t in closed)
    wins = [t for t in closed if float(t.get("realised_usd") or 0) > 0]
    out = {"n_closed": len(closed), "n_open": len(open_),
           "win_rate_pct": round(len(wins) / len(closed) * 100, 1) if closed else None,
           "realised_usd": round(realised, 2),
           "open_credit_usd": round(sum(float(t.get("credit_usd") or 0) for t in open_), 2),
           "open_max_loss_usd": round(sum(float(t.get("max_loss_usd") or 0) for t in open_), 2),
           "open_max_loss_gbp": round(sum(float(t.get("max_loss_usd") or 0) for t in open_) * fx, 2),
           "capital_gbp": s["capital_gbp"], "target_pct_per_year": round(float(s["target_annual_return"]) * 100, 1),
           "target_gbp_per_month": round(float(s["capital_gbp"]) * float(s["target_annual_return"]) / 12, 0)}
    opened = sorted(str(t.get("opened")) for t in income if t.get("opened"))
    out["annualised_pct_on_capital"] = None
    if opened and closed:
        days = max(1, (date.today() - date.fromisoformat(opened[0])).days)
        out["income_ytd_gbp"] = round(realised * fx, 2)
        out["annualised_pct_on_capital"] = round(realised * fx / float(s["capital_gbp"]) * 365 / days * 100, 2)
    out["verdict"] = ("too few (needs 30 closed)" if len(closed) < 30 else
                      ("PASS" if (out.get("annualised_pct_on_capital") or 0) >= out["target_pct_per_year"] else "FAIL"))
    return out
