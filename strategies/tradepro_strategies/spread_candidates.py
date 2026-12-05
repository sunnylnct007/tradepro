"""Spread candidates — the owner's price rule run across every captured chain.

5 Dec 2026. The income scan (INCOME_PUT_SPREADS_V1) published an empty list for
days while the owner's agent found passing spreads by hand with `spread_check`.
Two rule sets: the scan gates on trend, a strike below the 30-day low and a
delta band; `spread_check` asks only whether the credit beats what the distance
has cost (owner rule, 4 Dec 2026). This runs the SECOND rule over every name
whose option chain was captured, and lists each name's best passing put spread.

  * PASS/FAIL is `spread_check.verdict`, unchanged, and the numbers are the same
    replay (`history_odds`).
  * Everything else — trend, earnings inside the life, a name already held,
    Yahoo-sourced quotes, thin similar-vol history — is a WARNING on the row.
    The owner judges; the list is never empty for a reason the row hides.
  * Quotes are the nightly capture (option_quote_daily), so the list exists
    with the market shut. Every row names its quote source and capture date;
    a chain older than the last settled session is not used.

Places nothing. Not a tested strategy: a screen of an owner rule.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from typing import Any

import numpy as np

from . import spread_check as SC

STRATEGY = "spread_candidates"
ARTIFACT_UNIVERSE = "spread_candidates"
MIN_DTE, MAX_DTE = 14, 60
MIN_DIST, MAX_DIST = 0.03, 0.25        # short strike 3%–25% below the close
MAX_LONGS = 4                          # long leg: one of the next 4 quoted strikes down
BE_FLOOR = 0.02                        # a break-even under 2% of width is treated as 2% when ranking
ALT_KEEP = 3


def _two_sided(q: dict) -> bool:
    b, a = q.get("bid"), q.get("ask")
    return b is not None and a is not None and float(b) > 0 and float(a) >= float(b)


def latest_put_chains(quotes: list[dict]) -> tuple[str | None, dict[str, dict[float, dict]]]:
    """(latest capture date, {expiry: {strike: quote}}) for two-sided puts.
    An IBKR row replaces a Yahoo row for the same strike."""
    days = [str(q.get("capture_date"))[:10] for q in quotes if q.get("capture_date")]
    if not days:
        return None, {}
    last = max(days)
    out: dict[str, dict[float, dict]] = {}
    for q in quotes:
        if str(q.get("capture_date"))[:10] != last or str(q.get("right")).upper() != "P" or not _two_sided(q):
            continue
        e, k = str(q.get("expiry"))[:10], float(q["strike"])
        cur = out.setdefault(e, {}).get(k)
        if cur is None or (str(q.get("source") or "").startswith("g3") and not str(cur.get("source") or "").startswith("g3")):
            out[e][k] = q
    return last, out


def _margin(ctw: float, parts: list[float]) -> float:
    return min(ctw / max(b, BE_FLOOR) for b in parts)


def best_spreads(c: np.ndarray, h: np.ndarray, l: np.ndarray, index, chains: dict[str, dict[float, dict]],
                 as_of: date, rule: dict, fx: float) -> tuple[list[dict], dict | None, int]:
    """Every passing put spread, best first, and the nearest miss when none pass."""
    spot = float(c[-1])
    mid_i = len(c) // 2
    passing: list[dict] = []
    near: dict | None = None
    skipped_wide = 0
    for expiry, legs in chains.items():
        dte = (date.fromisoformat(expiry) - as_of).days
        if not MIN_DTE <= dte <= MAX_DTE:
            continue
        sess = SC.sessions_between(as_of, date.fromisoformat(expiry))
        strikes = sorted(legs)
        for ks in strikes:
            sd = (spot - ks) / spot
            if not MIN_DIST <= sd <= MAX_DIST:
                continue
            lower = [k for k in strikes if k < ks][-MAX_LONGS:]
            for kl in lower:
                width = ks - kl
                sh, lg = legs[ks], legs[kl]
                mid = (float(sh["bid"]) + float(sh["ask"])) / 2 - (float(lg["bid"]) + float(lg["ask"])) / 2
                if mid <= 0 or mid >= width:
                    continue
                # A CREDIT NOBODY CAN GET IS NOT A CREDIT. On far strikes the
                # stored bid/ask is so wide that the mid of two legs is noise
                # (a $5-wide spread "worth" 1.20 at mid and −6.60 at the bid/ask).
                # A pair counts only if selling the bid and buying the ask still
                # pays something.
                if float(sh["bid"]) - float(lg["ask"]) <= 0:
                    skipped_wide += 1
                    continue
                ctw = mid / width
                ld = (spot - kl) / spot
                full = SC.history_odds(c, h, l, right="P", short_dist=sd, long_dist=ld, sessions=sess)
                if not full.get("n"):
                    continue
                loss = full.pop("_loss")
                halves = []
                for a, b in ((0, mid_i), (mid_i, len(c))):
                    hh = SC.history_odds(c[a:b], h[a:b], l[a:b], right="P", short_dist=sd, long_dist=ld, sessions=sess)
                    hh.pop("_loss", None)
                    hh.update({"from": str(index[a])[:10], "to": str(index[b - 1])[:10]})
                    halves.append(hh)
                v, why = SC.verdict(ctw, full, halves, width=width, rule=rule, fx_gbp_per_usd=fx)
                bes = [float(x["avg_loss_share_of_width"]) for x in [full, *halves] if x.get("n")]
                row = {"expiry": expiry, "dte": dte, "sessions_to_expiry": sess,
                       "short_strike": ks, "long_strike": kl, "width": round(width, 2),
                       "short_distance_pct": round(sd * 100, 1),
                       "credit_mid": round(mid, 2),
                       "credit_natural": round(float(sh["bid"]) - float(lg["ask"]), 2),
                       "credit_share_of_width": round(ctw, 3),
                       "breakeven_share_of_width": full["avg_loss_share_of_width"],
                       "required_share_of_width": round(float(rule["expectancy_multiple"]) * max(bes), 4),
                       "margin_over_breakeven": round(_margin(ctw, bes), 2),
                       "p_short_finished_itm": full["p_short_finished_itm"], "p_full_loss": full["p_full_loss"],
                       "n_independent": full["n_independent"],
                       "halves_breakeven": [x.get("avg_loss_share_of_width") for x in halves],
                       "max_loss_usd": round((width - mid) * 100, 0),
                       "max_loss_gbp": round((width - mid) * 100 * fx, 0),
                       "short_delta": sh.get("delta"), "short_open_interest": sh.get("open_interest"),
                       "short_mid": round((float(sh["bid"]) + float(sh["ask"])) / 2, 2),
                       "long_mid": round((float(lg["bid"]) + float(lg["ask"])) / 2, 2),
                       "short_iv": sh.get("iv"), "long_iv": lg.get("iv"),
                       "quote_source": "IBKR" if all(str(x.get("source") or "").startswith("g3") for x in (sh, lg)) else "Yahoo",
                       "_loss": loss}
                if v == "PASS":
                    passing.append(row)
                elif near is None or row["margin_over_breakeven"] > near["margin_over_breakeven"]:
                    near = {**{k: row[k] for k in ("expiry", "short_strike", "long_strike", "credit_share_of_width",
                                                   "required_share_of_width", "margin_over_breakeven")},
                            "why": why[:2]}
    passing.sort(key=lambda r: (-r["margin_over_breakeven"], -r["credit_share_of_width"]))
    return passing, near, skipped_wide


def trend_of(c: np.ndarray) -> dict | None:
    """Where the last close sits against its own averages — facts, not a gate.
    `label`: up = above the 50-day and the 200-day, down = below both, mixed = one of each."""
    if c is None or len(c) < 200:
        return None
    close = float(c[-1])
    a20, a50, a200 = (float(c[-n:].mean()) for n in (20, 50, 200))
    up, dn = close > a50 and close > a200, close < a50 and close < a200
    return {"label": "up" if up else "down" if dn else "mixed",
            "vs_20d_pct": round((close / a20 - 1) * 100, 1), "vs_50d_pct": round((close / a50 - 1) * 100, 1),
            "vs_200d_pct": round((close / a200 - 1) * 100, 1),
            "ret_20d_pct": round((close / float(c[-21]) - 1) * 100, 1)}


def warnings_for(row: dict, *, c: np.ndarray, similar: dict, multiple: float, held: bool,
                 next_earnings: str | None, earnings_basis: str | None, bars_as_of: str, capture_date: str) -> list[str]:
    w: list[str] = []
    close = float(c[-1])
    below = [f"{n}-day average {float(c[-n:].mean()):.2f}" for n in (200, 50) if len(c) >= n and close < float(c[-n:].mean())]
    if below:
        w.append(f"trend: close {close:.2f} is below its " + " and its ".join(below))
    if next_earnings and next_earnings <= row["expiry"] and (earnings_basis or "").startswith("scheduled"):
        w.append(f"earnings inside the life: reports {next_earnings}, expiry {row['expiry']}")
    elif next_earnings is None and earnings_basis:
        w.append(f"earnings date not known ({earnings_basis})")
    if held:
        w.append("already held: the live book has exposure in this name")
    if row["quote_source"] != "IBKR":
        w.append("quotes are Yahoo end-of-day, not IBKR — confirm with spread_check in the session before placing")
    if row["credit_natural"] < 0.5 * row["credit_mid"]:
        w.append(f"wide market: natural credit {row['credit_natural']:.2f} is under half the mid {row['credit_mid']:.2f}")
    be_v = similar.get("avg_loss_share_of_width")
    if be_v is not None and row["credit_share_of_width"] < multiple * be_v:
        w.append(f"thin when vol is like today's: on similar-vol days the break-even was {be_v:.1%} of width, "
                 f"so the credit is {row['credit_share_of_width'] / max(be_v, 1e-9):.1f}× (rule {multiple:g}×)")
    r = similar.get("hv30_now_vs_median")
    if r is not None and r >= 2.0:
        w.append(f"volatility is {r:g}× this name's usual level — the history is mostly calmer days")
    oi = row.get("short_open_interest")
    if oi is not None and float(oi) < 50:
        w.append(f"low open interest on the short strike ({int(float(oi))})")
    if bars_as_of != capture_date:
        w.append(f"bars end {bars_as_of} but the chain was captured {capture_date}")
    return w


def judge_symbol(sym: str, quotes: list[dict], bars, *, settled: date | None, rule: dict, fx: float,
                 held: bool = False, earnings: tuple[str | None, str] | None = None) -> dict:
    """One symbol → {"candidate": row} or {"not_shown": reason}. Pure: no I/O."""
    cap, chains = latest_put_chains(quotes)
    if cap is None:
        return {"symbol": sym, "not_shown": "no option chain captured", "kind": "no_chain"}
    if settled is not None and cap < settled.isoformat():
        return {"symbol": sym, "not_shown": f"chain last captured {cap}, before the last session {settled}", "kind": "stale_chain"}
    if not chains:
        return {"symbol": sym, "not_shown": f"no put with both a bid and an ask in the {cap} capture", "kind": "no_quotes"}
    if bars is None or len(bars) < 250:
        return {"symbol": sym, "not_shown": "under a year of settled daily bars", "kind": "no_history"}
    c = bars["close"].to_numpy(float)
    h, l = bars["high"].to_numpy(float), bars["low"].to_numpy(float)
    in_window = [e for e in chains if MIN_DTE <= (date.fromisoformat(e) - date.fromisoformat(cap)).days <= MAX_DTE]
    if not in_window:
        return {"symbol": sym, "not_shown": f"no captured expiry {MIN_DTE}–{MAX_DTE} days out (held: {', '.join(sorted(chains))})",
                "kind": "no_expiry"}
    passing, near, wide = best_spreads(c, h, l, bars.index, chains, date.fromisoformat(cap), rule, fx)
    if not passing:
        if near is None and wide:
            return {"symbol": sym, "kind": "quotes_too_wide",
                    "not_shown": f"{wide} strike pairs 3–25% below the close, none pays anything at the bid/ask (quotes too wide)"}
        if near:
            return {"symbol": sym, "kind": "none_pass", "nearest": near,
                    "not_shown": (f"no spread passes the price rule; nearest {near['short_strike']:g}/{near['long_strike']:g} "
                                  f"{near['expiry']}: credit {near['credit_share_of_width']:.0%} of width, "
                                  f"needs {near['required_share_of_width']:.0%}")}
        return {"symbol": sym, "kind": "none_pass", "not_shown": "no spread with a positive credit 3–25% below the close"}
    best = passing[0]
    similar = SC.similar_vol_breakeven(c, best.pop("_loss"))
    for p in passing[1:]:
        p.pop("_loss", None)
    nxt, basis = earnings if earnings is not None else (None, None)
    best.update(symbol=sym, spot=round(float(c[-1]), 2), bars_as_of=str(bars.index[-1])[:10],
                history_from=str(bars.index[0])[:10], capture_date=cap,
                similar_vol={k: similar.get(k) for k in ("avg_loss_share_of_width", "n", "episodes", "hv30_now_vs_median", "note")},
                next_earnings=nxt, earnings_basis=basis, passing_spreads=len(passing),
                pairs_skipped_too_wide=wide,
                alternatives=[{k: p[k] for k in ("expiry", "short_strike", "long_strike", "credit_mid",
                                                 "credit_share_of_width", "margin_over_breakeven", "max_loss_gbp")}
                              for p in passing[1:1 + ALT_KEEP]])
    best["trend"] = trend_of(c)
    best["warnings"] = warnings_for(best, c=c, similar=similar, multiple=float(rule["expectancy_multiple"]), held=held,
                                    next_earnings=nxt, earnings_basis=basis, bars_as_of=best["bars_as_of"], capture_date=cap)
    return {"symbol": sym, "candidate": best}


# ── I/O ────────────────────────────────────────────────────────────────────

def universe() -> tuple[list[str], str]:
    from .cli.option_chain_capture import _income_universe
    from .cli.options_screen import DEFAULT_UNIVERSE
    income, note = _income_universe()
    return list(income) + [x for x in DEFAULT_UNIVERSE if x not in income], note


def _quotes(base: str, token: str, sym: str) -> list[dict]:
    import requests
    h = {"Authorization": f"Bearer {token}"} if token else {}
    r = requests.get(f"{base.rstrip('/')}/api/options/quotes-daily/{sym}", params={"days": 6}, headers=h, timeout=60)
    r.raise_for_status()
    return (r.json() or {}).get("quotes") or []


def scan(base: str, token: str, *, only: set[str] | None = None, workers: int = 8) -> dict[str, Any]:
    from . import income_spreads as I
    from .daily_bars import load_bars
    syms, uni_note = universe()
    if only:
        syms = [s for s in syms if s in only] + sorted(only - set(syms))
    settled = I.last_settled_session()
    try:
        raw = I._kv_get(base, token, "spread_rule") or {}
        raw = raw.get("value", raw) if isinstance(raw, dict) else raw
        import json as _json
        rule_kv = _json.loads(raw) if isinstance(raw, str) else (raw or {})
    except Exception:  # noqa: BLE001 — unreadable kv: the defaults, and the artifact says so
        rule_kv = {}
    rule, rule_src = SC.rule_from_kv(rule_kv)
    s = I.settings(base, token)
    try:
        fx, fx_src = I._fx_gbp_per_usd(base, token, s)
    except Exception:  # noqa: BLE001
        fx, fx_src = float(I.DEFAULTS["fx_gbp_per_usd_fallback"]), "fallback constant"
    try:
        held, held_note = I.held_names(base, token, I.record(base, token)), None
    except Exception as exc:  # noqa: BLE001
        held, held_note = set(), f"held names not read: {str(exc)[:100]}"

    from functools import lru_cache
    from .sector_rs import sector_etf_for

    @lru_cache(maxsize=None)
    def etf_trend(etf: str) -> dict | None:
        try:
            b = load_bars(etf, "1d", lookback_days=500, fetched_by=STRATEGY)
            t = trend_of(b["close"].to_numpy(float)) if b is not None else None
            return {**t, "bars_as_of": str(b.index[-1])[:10]} if t else None
        except Exception:  # noqa: BLE001 — a missing ETF series is "no sector trend", shown as such
            return None

    def one(sym: str) -> dict:
        try:
            q = _quotes(base, token, sym)
            cap, chains = latest_put_chains(q)
            bars = None
            if cap and chains and not (settled and cap < settled.isoformat()):
                bars = load_bars(sym, "1d", lookback_days=365 * 12, fetched_by=STRATEGY)
            out = judge_symbol(sym, q, bars, settled=settled, rule=rule, fx=fx, held=sym in held)
            cand = out.get("candidate")
            if cand:
                nxt, basis = I._earnings(base, token, sym, cand["expiry"], s)
                cand.update(next_earnings=nxt, earnings_basis=basis)
                c = bars["close"].to_numpy(float)
                # the warnings depend on the earnings date: rebuild them with it
                sim = dict(cand["similar_vol"])
                cand["warnings"] = warnings_for(cand, c=c, similar=sim, multiple=float(rule["expectancy_multiple"]),
                                                held=sym in held, next_earnings=nxt, earnings_basis=basis,
                                                bars_as_of=cand["bars_as_of"], capture_date=cand["capture_date"])
                etf, etf_src = sector_etf_for(sym)
                cand["sector"] = {"etf": etf, "etf_source": etf_src, **(etf_trend(etf) or {"label": None})}
                ev = I.events_in_life(base, sym, cand["expiry"])
                cand["events"] = {"names": ev.get("names"), "count": ev.get("count"), "verified": ev.get("verified"),
                                  "gaps": ev.get("gaps")}
            return out
        except Exception as exc:  # noqa: BLE001 — one name's failure is named, never hidden
            return {"symbol": sym, "kind": "error", "not_shown": f"error: {str(exc)[:160]}"}

    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(one, syms))
    cands = sorted((r["candidate"] for r in results if r.get("candidate")),
                   key=lambda r: (len(r["warnings"]), -r["margin_over_breakeven"]))
    not_shown = [{k: r.get(k) for k in ("symbol", "kind", "not_shown", "nearest")} for r in results if not r.get("candidate")]
    kinds: dict[str, int] = {}
    for r in not_shown:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    caps = sorted({c["capture_date"] for c in cands})
    return {"strategy": STRATEGY, "as_of_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "last_settled_session": settled.isoformat() if settled else None,
            "chain_capture_dates": caps,
            "market": {"etf": "SPY", **(etf_trend("SPY") or {"label": None})},
            "rule": {**rule, "source": rule_src, "fx_gbp_per_usd": fx, "fx_source": fx_src},
            "search": {"dte": [MIN_DTE, MAX_DTE], "short_distance_pct": [MIN_DIST * 100, MAX_DIST * 100],
                       "long_leg": f"one of the next {MAX_LONGS} quoted strikes down", "right": "P"},
            "coverage": {"names": len(syms), "candidates": len(cands), "not_shown": kinds,
                         "universe_note": uni_note, "held_note": held_note},
            "candidates": cands, "not_shown": not_shown, "placed_orders": 0,
            "how_to_read": [
                "PASS means the owner's price rule only: credit ≥ 1.5× the average historical loss at this distance, "
                "in the full record and each half; ≥ 10% of width and ≥ $1; max loss ≤ £3,000.",
                "Warnings are not blocks. Trend, earnings, held names and quote quality are for the owner to judge.",
                "Quotes are the nightly capture. Re-check a row live with spread_check before placing.",
                "A screen of a rule, not a tested strategy. History is hold-to-expiry on daily bars.",
            ]}
