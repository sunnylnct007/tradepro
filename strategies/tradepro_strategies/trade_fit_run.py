"""Gathering for the trade-fit panel and the sector-leaders list.

Scoring stays pure in trade_fit.py; this module only assembles its inputs —
the live book, settings-kv, income rows, events, bars — for three callers:

  full   after the daily harvest (Fargate: warm disk, no 900 s ceiling) — every
         harvested name + the owner's extra symbols + held names + proxies,
         published as today-setups/trade-fit with the sector leaders.
  held   inside the live-risk lane (Lambda, 900 s): only held names and the
         proxies are re-scored, MERGED into the latest full artifact, so the
         book-dependent blocks stay current without re-scoring 200 names.
  one    one symbol on demand (MCP trade_fit for a name not in the artifact).

29 Nov 2026: PANW was harvested and liquid but unmapped, so the old hand-built
universe never scored it — the agent found it, TradePro did not.
"""
from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from typing import Optional

import requests

log = logging.getLogger(__name__)

LEADERS_TOP_N = 15


def _kv(base: str, token: str | None, key: str) -> dict:
    from .income_spreads import _kv_get
    try:
        v = _kv_get(base, token or "", key) or {}
        v = v.get("value", v) if isinstance(v, dict) else v
        return json.loads(v) if isinstance(v, str) else (v if isinstance(v, dict) else {})
    except Exception:  # noqa: BLE001
        return {}


def _latest(base: str, token: str | None, universe: str) -> dict:
    H = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        r = requests.get(f"{base.rstrip('/')}/api/today-setups/{universe}/latest", headers=H, timeout=(5, 30))
        return (r.json().get("artifact") or {}) if r.status_code == 200 else {}
    except Exception:  # noqa: BLE001
        return {}


def extra_symbols(kv_trade_fit: dict) -> list[str]:
    """Symbols the owner (or the reviewing agent, via set_owner_input) asked to
    be scored whatever the universe says."""
    return sorted({str(x).upper().strip() for x in (kv_trade_fit.get("extra_symbols") or []) if str(x).strip()})


def _benchmark_etfs() -> set[str]:
    try:
        from .universe import BENCHMARK_EXTRAS, _sector_benchmarks
        return _sector_benchmarks() | set(BENCHMARK_EXTRAS)
    except Exception:  # noqa: BLE001
        return set()


def sector_leaders(symbols: dict[str, dict], *, top_n: int = LEADERS_TOP_N) -> dict:
    """STRONG STOCKS IN WEAK SECTORS (agent feedback 29 Nov: "the scan has no
    way to spot a strong stock in a weak sector" — PANW). A name qualifies when
    it is above its 50- and 200-day, its 63-day relative strength against its
    sector ETF is positive, and that ETF is BELOW its own 50-day. Ranked by
    relative strength.

    EVIDENCE: SELLOFF_TECHNICALS_V1 (22 Nov) found RS leaders on sell-off days
    had NO directional edge (−0.35%/trade vs null +0.44%). So this is a list of
    CANDIDATES for the income engine's gates (strength = cushion under a short
    put), never a buy signal."""
    rows = []
    for sym, r in symbols.items():
        t, sr = r.get("tech") or {}, r.get("sector_regime") or {}
        rs, c, s50, s200 = t.get("rs63_vs_etf_pts"), t.get("close"), t.get("sma50"), t.get("sma200")
        if None in (rs, c, s50, s200) or sr.get("above_50d") is not False:
            continue
        # A sector fund is not "a strong stock in a weak sector": names with no
        # real sector benchmark (compared with SPY) and the benchmark ETFs
        # themselves are left out (first full scan, 29 Nov: XLP, XLV, XLF… vs SPY).
        if not sr.get("etf") or sr.get("etf") == "SPY" or sym in _benchmark_etfs():
            continue
        if c > s50 and c > s200 and rs > 0:
            rows.append({"symbol": sym, "rs63_vs_etf_pts": rs, "ret63_pct": t.get("ret63_pct"), "close": c,
                         "sector_etf": sr.get("etf"), "sector_ret63_pct": sr.get("ret63_pct"),
                         "segment": r.get("segment"), "best_fit": r.get("best_fit")})
    rows.sort(key=lambda x: -x["rs63_vs_etf_pts"])
    return {"leaders": rows[:top_n], "count": len(rows),
            "rule": "above 50- and 200-day · RS vs sector ETF over 63 days > 0 · sector ETF below its 50-day; ranked by RS",
            "evidence": "SELLOFF_TECHNICALS_V1: RS leaders had no directional edge — a candidate list for the income "
                        "engine's gates, not a buy signal"}


def score(live_art: dict | None, base: str, token: str | None, *, mode: str = "full",
          symbols: list[str] | None = None, budget_seconds: float | None = None) -> dict:
    """Assemble inputs and score. live_art = the live-book-risk artifact (or
    its {"artifact": …} envelope)."""
    from . import trade_fit as TF
    from .daily_pack import MARKET_PROXIES
    from .events import events_between
    from .live_exposure import ExposureConfig
    from .put_book import flag_for
    from .sector_rs import sector_etf_for

    a = (live_art or {}).get("artifact", live_art) or {}
    rg = _kv(base, token, "risk_guardrails")
    tf_kv = _kv(base, token, "trade_fit")
    kv = {"trade_fit": dict(tf_kv, **({"budget_seconds": budget_seconds} if budget_seconds else {}))}
    shares = {str(e.get("symbol") or "").upper(): float(e.get("qty") or 0) for e in a.get("equity") or [] if (e.get("qty") or 0) > 0}
    short_puts = {str(r.get("symbol") or "").upper() for r in a.get("positions") or []}
    naked = sum(1 for r in ((a.get("put_book") or {}).get("rows") or []) if r.get("structure") != "credit_spread")
    income_rows: dict[str, dict] = {}
    ia = _latest(base, token, "income_put_spreads")
    for row in (ia.get("rejected") or []) + (ia.get("candidates") or []):   # candidates win
        income_rows[str(row.get("symbol") or "").upper()] = row
    cc = {str(p.get("symbol") or "").upper(): p for p in ((a.get("covered_calls") or {}).get("proposals") or [])}
    expo = a.get("exposure") or {}
    seg_share = {s["segment"]: s.get("share_of_gross_long_pct") for s in expo.get("segments") or []}
    try:
        from .cli.live_risk import _sector_map
        sector_of = _sector_map()
    except Exception:  # noqa: BLE001
        sector_of = {}
    cfg = ExposureConfig.from_kv(rg, sector_of=sector_of)
    want = rg.get("want_to_own") or {}
    today = date.today()
    try:
        from .universe import load_universe
        urows = load_universe(strict=False).get("symbols") or []
    except Exception:  # noqa: BLE001
        urows = []
    etf_cache: dict[str, tuple[str, str]] = {}

    def etf_for(sym: str) -> str:
        if sym not in etf_cache:
            etf_cache[sym] = sector_etf_for(sym, universe_rows=urows)
        return etf_cache[sym][0]

    def events_for(sym: str) -> list[dict]:
        try:
            return events_between(sym, today, today + timedelta(days=45), api_base=base, include_market=False).to_dict().get("events") or []
        except Exception:  # noqa: BLE001
            return []

    def bars_for(sym: str):
        from .daily_bars import load_bars
        return load_bars(sym, "1d", lookback_days=420, fetched_by="trade_fit")

    def last_print_for(sym: str, df):
        try:
            from .earnings import _calendar_store_events
            d = _calendar_store_events(sym, base, timeout=10.0, back=20, ahead=1) or {}
            past = sorted(str(e.get("report_date"))[:10] for e in d.get("events") or [] if str(e.get("report_date"))[:10] < today.isoformat())
            return TF.last_print_gap(past[-1], df) if past else None
        except Exception:  # noqa: BLE001
            return None

    H = {"Authorization": f"Bearer {token}"} if token else {}

    def iv_for(sym: str) -> dict | None:
        """Latest row of the daily implied-vol store (one GET per name)."""
        try:
            r = requests.get(f"{base.rstrip('/')}/api/options/iv-daily/{sym}", params={"days": 10}, headers=H, timeout=(5, 15))
            rows = r.json() if r.status_code == 200 else []
            rows = rows if isinstance(rows, list) else (rows.get("rows") or [])
            rows = [x for x in rows if x.get("iv") is not None]
            return max(rows, key=lambda x: str(x.get("trade_date"))) if rows else None
        except Exception:  # noqa: BLE001
            return None

    held = sorted(set(shares) | short_puts)
    extras = extra_symbols(tf_kv)
    try:
        from .universe import harvest_symbols
        harvested = {str(x).upper() for x in harvest_symbols()}
    except Exception:  # noqa: BLE001
        harvested = None
    if mode == "one":
        universe = [s.upper() for s in (symbols or [])]
    elif mode == "held":
        universe = sorted(set(held) | set(MARKET_PROXIES))
    else:
        universe = sorted((harvested or set()) | set(want) | set(income_rows) | set(MARKET_PROXIES) | set(extras) | set(held))
    # ONLY WHAT WE CAN TRUST: outside the harvest, bars stop the day a name left
    # it. Held names and the owner's extras are scored anyway (and said).
    keep = set(held) | set(extras) | (set(universe) if mode == "one" else set())
    not_harvested = sorted(x for x in universe if harvested is not None and x not in harvested and x not in keep)
    universe = [x for x in universe if x not in not_harvested]
    out = TF.build(universe, kv=kv, held_first=held if mode != "one" else [], bars_for=bars_for,
                   intraday_for=TF.intraday_read, events_for=events_for, etf_for=etf_for,
                   book_for=lambda s: {"shares": shares.get(s, 0.0), "short_put_open": s in short_puts,
                                       "naked_short_puts": naked, "cash_available_usd": rg.get("cash_available_usd"),
                                       "cash_reserve_usd": rg.get("cash_reserve_usd")},
                   income_rows=income_rows, covered_calls=cc, segment_for=cfg.segment_for, segment_share=seg_share,
                   cap_pct=expo.get("cap_pct"), want_for=lambda s: flag_for(s, want), today=today,
                   last_print_for=last_print_for, iv_for=iv_for)
    for sym, r in (out.get("symbols") or {}).items():
        etf, src = etf_cache.get(sym, (None, None))
        if src:
            r["sector_etf_source"] = src
    out["mode"] = mode
    out["not_harvested"] = not_harvested
    out["held_not_harvested"] = sorted(x for x in held if harvested is not None and x not in harvested)
    out["extra_symbols"] = extras
    return out


def merge_into_latest(fresh: dict, latest: dict | None) -> dict:
    """The held-mode pass replaces its rows inside the latest FULL artifact and
    keeps everything else (dated per row by `as_of`)."""
    if not latest or not latest.get("symbols"):
        return fresh
    merged = dict(latest)
    syms = dict(latest.get("symbols") or {})
    syms.update(fresh.get("symbols") or {})
    merged["symbols"] = syms
    merged["held_refreshed_at_utc"] = fresh.get("as_of_utc")
    merged["held_not_harvested"] = fresh.get("held_not_harvested")
    merged["counts"] = {"scored": len(syms), "skipped": len(latest.get("skipped_over_budget") or []),
                        "best_fit": sum(1 for r in syms.values() if r.get("best_fit"))}
    merged["sector_leaders"] = sector_leaders(syms)
    return merged


def finalise(out: dict) -> dict:
    out["sector_leaders"] = sector_leaders(out.get("symbols") or {})
    return out
