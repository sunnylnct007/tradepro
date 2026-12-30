"""Tool implementations — separated from the FastMCP registration so
each tool is unit-testable without an MCP server running.

Every tool returns a dict that includes a `_source` field. This is the
URI the LLM is required to cite when claiming a fact from the output.
The verifier (verify_answer) walks the citations and confirms the
claimed numbers actually exist at the cited paths.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import datetime, timezone
from typing import Any

import requests

import logging
log = logging.getLogger(__name__)


def _api_base() -> str:
    """API to read live state from. Defaults to the local container;
    override with TRADEPRO_API_URL for the deployed instance."""
    return os.environ.get("TRADEPRO_API_URL", "http://localhost:5080").rstrip("/")


class ApiUnreachable(RuntimeError):
    """Raised by _get when the TradePro API can't be contacted at all
    (DNS failure, connection refused, timeout). Distinct from a 4xx/5xx
    response so the caller can build a fail-closed error envelope that
    tells the LLM to stop, not fall back to web search."""

    def __init__(self, url: str, cause: Exception):
        super().__init__(f"TradePro API unreachable at {url}: {cause}")
        self.url = url
        self.cause = cause


def _default_timeout() -> float:
    """Per-call HTTP timeout for the MCP layer. Default 30s — generous
    enough to survive a worker mid-refresh + cold compare cache, tight
    enough that Claude Desktop doesn't sit on a dead tool call. Tune
    via `TRADEPRO_MCP_TIMEOUT` env if a deployment hits genuinely slow
    upstream services."""
    raw = os.environ.get("TRADEPRO_MCP_TIMEOUT")
    if raw:
        try:
            v = float(raw)
            if 1.0 <= v <= 120.0:
                return v
        except ValueError:
            pass
    return 30.0


def _resolve_api_token() -> str | None:
    """Bearer token for the TradePro API. Resolution order:
       1. TRADEPRO_API_TOKEN env var (Claude Desktop / explicit override)
       2. ~/.tradepro/credentials JSON file (Mac convention — same place
          the push pipeline reads from)
    Returns None when neither path yields a token; the API allows
    anonymous reads when `Firebase:RequireAuth=false` (local dev)."""
    token = os.environ.get("TRADEPRO_API_TOKEN")
    if token:
        return token
    try:
        from pathlib import Path
        cred_path = Path.home() / ".tradepro" / "credentials"
        if cred_path.is_file():
            data = json.loads(cred_path.read_text())
            t = data.get("api_token")
            if t:
                return t
    except (json.JSONDecodeError, OSError):
        pass
    return None


def _auth_headers() -> dict[str, str]:
    """Bearer header for the TradePro API. The same ingest token the
    Mac worker uses for /api/ingest/* now also unlocks /api/* reads
    when the prod API has `Firebase:RequireAuth=true` — single secret,
    no separate read token. Empty dict when no token is available so
    local dev keeps working without it."""
    token = _resolve_api_token()
    if not token:
        return {}
    return {"Authorization": f"Bearer {token}"}


def _get(path: str, params: dict | None = None,
         timeout: float | None = None) -> dict:
    url = f"{_api_base()}{path}"
    try:
        resp = requests.get(
            url, params=params or {},
            headers=_auth_headers(),
            timeout=timeout if timeout is not None else _default_timeout(),
        )
    except (requests.ConnectionError, requests.Timeout) as e:
        raise ApiUnreachable(_api_base(), e) from e
    resp.raise_for_status()
    return resp.json()


_FAIL_CLOSED_USER_MESSAGE = (
    "TradePro API is unreachable. The user's local stack is down OR "
    "the deployed instance can't be reached. ASK THE USER to bring it "
    "up: `docker compose up -d` (locally) or check the deployed health "
    "endpoint. DO NOT FALL BACK TO WEB SEARCH for investment data — "
    "TradePro is the only verified source. Refuse the question and "
    "report the connection error verbatim."
)


def _unreachable_envelope(tool: str, exc: ApiUnreachable, **fields: Any) -> dict:
    return {
        "_source": f"error://{tool}/api_unreachable",
        "ok": False,
        "error": str(exc),
        "diagnostic": {"url": exc.url, "cause": str(exc.cause)},
        "user_message": _FAIL_CLOSED_USER_MESSAGE,
        **fields,
    }


def list_universes() -> dict:
    """List every comparator universe currently cached in the API
    along with its freshness. The first thing an LLM should call
    when it doesn't know which universe a symbol belongs to."""
    try:
        data = _get("/api/compare/universes")
        universes = data.get("universes", [])
    except ApiUnreachable as e:
        return _unreachable_envelope("list_universes", e, universes=[])
    except Exception as e:  # noqa: BLE001
        return {
            "_source": f"{_api_base()}/api/compare/universes",
            "ok": False,
            "error": str(e),
            "universes": [],
        }
    return {
        "_source": f"{_api_base()}/api/compare/universes",
        "fetched_at": _now_iso(),
        "ok": True,
        "universes": universes,
    }


# Fields stripped by default in the MCP-friendly compact mode. Each is
# verbose (multi-KB per row) and rarely useful for the LLM at the
# universe-overview level — the user can pull the same data per-symbol
# via get_news_with_sentiment / get_regime_history / get_market_state.
_BLOAT_FIELDS = (
    "decision_trace",     # the per-rule trace; rationale already summarises
    "news",               # full headlines + sentiment per row
    "rationale",          # 5-paragraph LLM block per row
    "sentiment_summary",  # rolling sentiment object
    "regimes",            # per-row regime stats
    "external_consensus", # analyst consensus block
    "fundamentals",       # full quoteSummary
    "historical_earnings",# 5y earnings dates list
    "closes_30d",         # 30-element close array (chart input)
    "swing_score",        # detailed swing scorer block
    "horizon_classification",  # multi-horizon verdict block
)


def get_compare(
    universe: str,
    top_n: int | None = None,
    fields: str | list[str] | None = None,
    strip_bloat: bool = False,
) -> dict:
    """Full ranked-comparison payload for a universe. Each row has its
    own `_source` substring so a claim like 'QQQ Sharpe 0.94' can be
    cited as `tradepro://compare/etf_us_core/rows[0]/stats/sharpe`.

    Optional shape controls so callers (especially MCP, which has a
    tool-result size limit) can downsize the payload:

      top_n: keep only the first N rows after ranking. None = all.
      fields: comma-separated string OR list of row-field names to
        KEEP. Everything else is dropped. None = keep all.
      strip_bloat: drop the standard "verbose" fields
        (decision_trace, news, rationale, etc.) — overridden by
        `fields` if also set.
    """
    if not universe:
        return _err("get_compare", "universe is required")
    try:
        data = _get("/api/compare/latest", params={"universe": universe})
    except ApiUnreachable as e:
        return _unreachable_envelope("get_compare", e, universe=universe)
    except Exception as e:  # noqa: BLE001
        return _err("get_compare", str(e), universe=universe)

    # Annotate each row with its citation path so the LLM can quote
    # individual cells without re-hashing.
    rows = data.get("payload", {}).get("rows", []) or []
    seen_symbols: set[str] = set()
    for i, row in enumerate(rows):
        sym = row.get("symbol", "")
        row["_source"] = f"tradepro://compare/{universe}/rows[{i}]"
        # First row per symbol is the "best by rank" row — surface that
        # cleanly for the LLM to locate it.
        if sym and sym not in seen_symbols:
            row["_source_symbol_best"] = f"tradepro://compare/{universe}/best/{sym}"
            seen_symbols.add(sym)

    # Apply top_n FIRST so any bloat stripping only iterates the rows
    # we're keeping.
    original_count = len(rows)
    truncated = False
    if isinstance(top_n, int) and top_n > 0 and original_count > top_n:
        rows = rows[:top_n]
        truncated = True

    # Field whitelisting / bloat stripping.
    if fields is not None:
        if isinstance(fields, str):
            field_set = {f.strip() for f in fields.split(",") if f.strip()}
        else:
            field_set = set(fields)
        # Always preserve identity + citation fields so the LLM can
        # still cite back to source.
        field_set |= {"symbol", "strategy", "_source", "_source_symbol_best"}
        rows = [
            {k: v for k, v in row.items() if k in field_set}
            for row in rows
        ]
    elif strip_bloat:
        rows = [
            {k: v for k, v in row.items() if k not in _BLOAT_FIELDS}
            for row in rows
        ]

    # Mutate the envelope's rows array in place so the rest of the
    # payload (universe meta, errors, market_context) stays intact.
    if "payload" in data and isinstance(data["payload"], dict):
        data["payload"]["rows"] = rows

    return {
        "_source": f"tradepro://compare/{universe}",
        "fetched_at": _now_iso(),
        "universe": universe,
        "ok": True,
        "envelope": data,
        "row_count_returned": len(rows),
        "row_count_total": original_count,
        "truncated": truncated,
    }


def get_market_state(symbol: str, lookback_days: int = 365) -> dict:
    """Compute the current decision_trace for any ticker on demand.
    Doesn't need the symbol to be in a universe — fetches prices,
    builds market_state, returns the rule chain."""
    if not symbol:
        return _err("get_market_state", "symbol is required")
    try:
        # Lazy imports so importing the mcp package is cheap.
        from datetime import timedelta
        from ..ibkr_bars import golden_daily
        from ..market_state import market_state
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=max(lookback_days, 365))
        prices = golden_daily(symbol, start, end, fetched_by="mcp:get_market_state")
        state = market_state(symbol, prices)
    except Exception as e:  # noqa: BLE001
        return _err("get_market_state", str(e), symbol=symbol)
    out = state.to_dict()
    out["_source"] = f"live://market_state/{symbol}"
    out["fetched_at"] = _now_iso()
    out["bars_used"] = int(len(prices))
    return out


def get_news_with_sentiment(symbol: str, limit: int = 8) -> dict:
    """Recent headlines for a symbol with LLM-scored sentiment.
    Each item is citable individually so the LLM can quote a specific
    headline + its score."""
    if not symbol:
        return _err("get_news_with_sentiment", "symbol is required")
    try:
        from ..news import read_news
        from ..news_sentiment import score_news, summarise_recent
        read = read_news(symbol, limit=limit)
        items = read.items
        if read.failed:
            # A read that failed is NOT a quiet tape (20 Nov 2026: zero
            # headlines for NVDA/AMD/SPY in an AI sell-off, every source down).
            return {"_source": f"live://news/{symbol}", "fetched_at": _now_iso(),
                    "symbol": symbol, "ok": False, "items": [],
                    "error": "news could not be read — this is NOT 'no news'",
                    "news_read": read.to_dict()}
        scored = score_news(items)
        summary = summarise_recent(scored, items, days=7)
    except Exception as e:  # noqa: BLE001
        return _err("get_news_with_sentiment", str(e), symbol=symbol)
    from .. import headline_scores as HS
    stored: dict = {}
    if any(s.sentiment is None for s in scored):
        stored, _ = _stored_headline_scores(symbol.strip().upper())
    enriched = []
    for i, (raw, s) in enumerate(zip(items, scored)):
        d = raw.to_dict()
        d.update({
            "sentiment": s.sentiment,
            "themes": s.themes,
            "material": s.material,
            "model": s.model,
            "error": s.error,
            "_source": f"live://news/{symbol}/items[{i}]",
        })
        st = stored.get(d.get("id") or HS.feed_id(d.get("title"))) if s.sentiment is None else None
        if st:
            # The Mac's stored score: shown to a reader, used by no rule.
            d.update({"sentiment": st["sentiment"], "themes": st["themes"], "material": st["material"],
                      "model": st["model"], "error": None, "about": st["about"],
                      "score_from": "stored", "score_use": HS.USE})
        d["insider_filing"] = HS.is_insider_filing(d.get("title"))
        enriched.append(d)
    return {
        "_source": f"live://news/{symbol}",
        "fetched_at": _now_iso(),
        "symbol": symbol,
        "ok": True,
        "items": enriched,
        "summary_7d": summary.to_dict(),
        "news_read": read.to_dict(),
    }


def get_ibkr_fyi(max_items: int = 20) -> dict:
    """IBKR FYIs (Web API v1.0 /fyi/notifications): IBKR's own alerts about the
    session's holdings — analyst rating changes, corporate actions, account
    notices. NOT a general news feed. `account` says whose holdings (PAPER for
    TradePro's session). ok=false with a reason means it could NOT be read."""
    try:
        d = _get("/api/integrations/ibkr/fyi", params={"max": max_items})
    except Exception as e:  # noqa: BLE001
        return _err("get_ibkr_fyi", str(e))
    out = {"_source": "live://ibkr/fyi", "fetched_at": _now_iso(),
           "account": d.get("account"), "count": d.get("count", 0)}
    if d.get("error") or not d.get("enabled", True):
        return {**out, "ok": False, "items": [],
                "error": f"IBKR FYIs could not be read — this is NOT 'no FYIs': "
                         f"{d.get('error') or 'IBKR disabled'}"}
    items = [{**it, "_source": f"live://ibkr/fyi/items[{i}]"}
             for i, it in enumerate(d.get("items") or [])]
    return {**out, "ok": True, "items": items}


def get_intraday_setups() -> dict:
    """Intraday setups forming: the two intraday rules' CONDITIONS (in play,
    gap, opening range, VWAP side, RS vs QQQ, triggered-at) as of the last
    harvested 5m bar, for the 29-name intraday universe. NOT a signal — both
    rules failed their backtests; `verdicts` carries the forward record's
    grade. `as_of_bar` + `data_age_note` say how old the bars are."""
    try:
        d = _get("/api/today-setups/intraday-setups/latest")
    except Exception as e:  # noqa: BLE001
        return _err("get_intraday_setups", str(e))
    art = d.get("artifact") or {}
    if not art:
        return _err("get_intraday_setups", "intraday-setups has never been published — NOT 'no setups'")
    # the artifact's own "stale" is a LIST of symbols with old bars; the
    # top-level "stale" is the list-freshness verdict every list tool carries
    art = {("stale_symbols" if k == "stale" else k): v for k, v in art.items()}
    return {"_source": "live://today-setups/intraday-setups", "fetched_at": _now_iso(), "ok": True,
            **art, **_freshness(d)}


def get_shadow_books() -> dict:
    """SHADOW_BOOKS_V1 scoreboard: frozen rules (swing, momentum pullback, the
    defensive rotation, the SPY<200d intraday tag, and the relative-drop book
    with its names) replayed nightly on settled
    bars from the date each was frozen, NO orders. Verdicts are against
    pre-registered marks; 'too few' means exactly that. The pullback/swing
    'record' is CLOSED trades — read `open`/`caveat` beside it."""
    try:
        d = _get("/api/today-setups/shadow-books/latest")
    except Exception as e:  # noqa: BLE001
        return _err("get_shadow_books", str(e))
    art = d.get("artifact") or {}
    if not art:
        return _err("get_shadow_books", "shadow-books has never been published — this is NOT an empty record")
    return {"_source": "live://today-setups/shadow-books", "fetched_at": _now_iso(), "ok": True,
            "as_of_utc": art.get("as_of_utc"), "version": art.get("version"), "placed_orders": art.get("placed_orders"),
            "scoreboard": art.get("scoreboard"), "errors": art.get("errors"),
            "books": {k: {kk: vv for kk, vv in b.items() if kk not in ("closed_recent", "open", "dropped")}
                      for k, b in ((art.get("daily") or {}).get("books") or {}).items()},
            "rotation_defensive": art.get("rotation_defensive"), "intraday_gate": art.get("intraday_gate"),
            # the names ARE the point of this one: tonight's paper buys, what is open, how each ended
            "relative_drop": art.get("relative_drop"),
            "how": art.get("how")}


_CHOICE_KEYS = ("expiry", "dte", "short_strike", "long_strike", "width", "short_distance_pct", "credit_mid",
                "credit_natural", "credit_share_of_width", "margin_over_breakeven", "max_loss_gbp", "quote_source",
                "pop_implied", "pop_historical")


def _slim_spread_candidates(art: dict, max_loss_gbp: float | None = None) -> dict:
    """The published artifact, small enough for one tool reply. With a loss
    budget, each name shows its best-ranked pair that fits it."""
    from ..spread_candidates import DEFAULT_BUDGET_GBP, pick_within
    if max_loss_gbp is None:
        max_loss_gbp = DEFAULT_BUDGET_GBP
    drop = ("alternatives", "halves_breakeven", "sessions_to_expiry", "history_from", "pairs_skipped_too_wide")
    cands, over = [], []
    for c in art.get("candidates") or []:
        row = pick_within(c, max_loss_gbp)
        if row is None:
            smallest = min([c, *(c.get("choices") or [])], key=lambda r: r["max_loss_gbp"])
            over.append(f"{c.get('symbol')} {'call' if c.get('side') == 'C' else 'put'}: no passing pair within £{max_loss_gbp:,.0f} "
                        f"(smallest max loss £{smallest['max_loss_gbp']:,.0f})")
            continue
        row = {k: v for k, v in row.items() if k not in drop}
        row["choices"] = [{k: ch.get(k) for k in _CHOICE_KEYS} for ch in c.get("choices") or []]
        cands.append(row)
    cands.sort(key=lambda r: (len(r.get("warnings") or []), -r["margin_over_breakeven"]))
    from ..spread_candidates import build_top
    top = build_top(cands, art.get("not_shown")) if "top" in art else {}
    return {"as_of_utc": art.get("as_of_utc"), "last_settled_session": art.get("last_settled_session"),
            "chain_capture_dates": art.get("chain_capture_dates"), "quote_sessions": art.get("quote_sessions"), "market": art.get("market"), "rule": art.get("rule"),
            "search": art.get("search"), "coverage": art.get("coverage"),
            "max_loss_gbp_applied": max_loss_gbp, **top, "near_high_pct": art.get("near_high_pct"), "candidates": cands,
            "not_shown": over + [f"{r.get('symbol')}: {r.get('not_shown')}" for r in art.get("not_shown") or []],
            "not_shown_calls": {"by_reason": (art.get("coverage") or {}).get("not_shown_calls"),
                                "near_misses": [f"{r.get('symbol')}: {r.get('not_shown')}" for r in art.get("not_shown_calls") or []
                                                if r.get("kind") != "call_timing"]},
            "how_to_read": art.get("how_to_read"), "placed_orders": 0}


def _spy_move_today() -> dict | None:
    """SPY's move against the last settled close, from the rotation board's
    stamped intraday gauge (5-minute bars). None when it is not there."""
    try:
        art = (_get("/api/today-setups/momentum_rotation/latest") or {}).get("artifact") or {}
        g = next((x for x in art.get("gauges") or [] if x.get("symbol") == "SPY"), None)
        if g and g.get("today_pct") is not None:
            return {"pct": g["today_pct"], "as_of": g.get("today_as_of")}
    except Exception:  # noqa: BLE001 — the move is extra; the notice stands without it
        pass
    return None


def _live_spread_list(now=None) -> tuple[dict | None, str]:
    """(the live list, why) when it may be served as THE list: a real live run, under 3 hours
    old, while the session is open by the exchange calendar. Else (None, the reason)."""
    from datetime import datetime, timezone
    from .. import spread_candidates_live as _l
    now = now or datetime.now(timezone.utc)
    try:
        out = _get(f"/api/today-setups/{_l.ARTIFACT_UNIVERSE}/latest")
        art = (out or {}).get("artifact") if isinstance(out, dict) else None
    except Exception as e:  # noqa: BLE001 — the nightly list is still served, with the reason
        return None, f"the live list could not be read: {str(e)[:100]}"
    try:
        from ..cli.paper_spread_book import session_now
        sess = session_now(now)
        is_open = bool(sess.get("open")) and (not isinstance(art, dict) or art.get("session") == sess.get("session"))
    except Exception:  # noqa: BLE001 — no calendar here: weekday hours only
        from ..spread_candidates import us_session_open
        is_open = us_session_open(now)
    ok, why = _l.is_fresh(art, now, is_open)
    return (art if ok else None), why


def _live_read_note(live: dict | None = None, session: str | None = None) -> dict:
    """How complete the session's last live price read was, for any reply built on it:
    `live_read` (names priced of names asked, tries, whether another try is due) and, when
    under three quarters were priced or the scan failed, `warning`. {} when there is none."""
    try:
        if live is None:
            from .. import spread_candidates_live as _l
            out = _get(f"/api/today-setups/{_l.ARTIFACT_UNIVERSE}/latest")
            live = (out or {}).get("artifact") if isinstance(out, dict) else None
        if not isinstance(live, dict) or (session and str(live.get("session")) != str(session)):
            return {}
        g = live.get("read_grade")
        if not g:
            return {}
        note = {"live_read": {"at_utc": live.get("as_of_utc"), **g}}
        if live.get("scan_failed"):
            note["warning"] = f"WARNING: {live.get('headline')}. No row here is on prices from that scan."
        elif live.get("warning"):
            note["warning"] = live["warning"]
        return note
    except Exception:  # noqa: BLE001 — the note is extra: the list is still served
        return {}


def spread_candidates(symbols: str | None = None, max_loss_gbp: float | None = None) -> dict:
    """Credit spreads — puts (side P) and calls (side C) in one list — that pass the owner's PRICE rule (spread_check's
    verdict: credit ≥ 1.5× the average historical loss at that distance, in
    the full record and each half; ≥ 10% of width and ≥ $1; max loss ≤ £3,000)
    — the best one per name, over every name whose chain the nightly capture
    stored. Trend, earnings inside the life, names already held, Yahoo-sourced
    quotes and thin similar-vol history are WARNINGS on the row, not
    blocks; `not_shown` gives every other name's reason on the put side.
    Call spreads (short call 3–25% above the close) are listed only when the
    close is within 2% under its 20- or 50-day average after an up day or a
    3-session bounce (`timing` on the row; a stated condition, not a tested
    signal); `not_shown_calls` counts the rest by reason. The pair per name is
    the one with the highest credit ÷ break-even (`margin_over_breakeven`), not
    the largest credit; `why_this_pair` says so on each row and `choices` lists
    the same name at a smaller max loss. `max_loss_gbp`: each name shows its
    best-ranked pair whose max loss fits that budget — default £1,500 (the
    owner's per-trade size); pass 3000 for the rule's ceiling. Only the
    expiries the capture stored are searched (`expiries_searched`). No `symbols`: the
    last published list. `symbols` (comma list, ≤ 8): run now for those names.
    `top` (at most 5 rows) is the list's own order with the rows the owner
    would drop left out: a put within `near_high_pct` (5%, a starting value) of
    its 52-week high, in a daily downtrend by the desk verdict, with earnings
    before expiry, or with its short strike above the nearest 3-month swing
    low; a call with earnings before expiry or its short strike below the
    nearest swing high. Every row carries `below_52w_high_pct`, `desk_verdict`,
    `swing`, `next_earnings` and `left_out_of_top` (the reasons; empty = in
    top's pool). An empty top says `nothing passes today` with
    `nearest_misses` and the credit each needs. Labels, not the price rule.
    `list` says which list this is. While the US session is open and the live
    run (09:50, 11:30 and 14:30 New York) published under 3 hours ago, it is `live`:
    IBKR quotes read in this session for up to 45 names (`names_read`,
    `left_out_by_the_limit`), each row with its `quote_time_utc`, judged by the
    same rule with the live price as the last close. Otherwise it is `nightly`
    (stored closing quotes, not live — re-check a row with spread_recheck) and
    `live_list` says why the live one is not served. `warning` and `live_read`
    say when the live read was short: read them before saying nothing passes. `coverage.owner_names` says how many of the owner's own
    names (a stored copy of his lists) the scan priced and names every one it
    did not, with the reason: read it first. A row from under 3 years of bars
    carries a `short history` warning. A screen of a rule, not a tested
    strategy. Places nothing."""
    from .. import spread_candidates as _c
    try:
        if symbols and symbols.strip():
            only = {x.strip().upper() for x in symbols.split(",") if x.strip()}
            if len(only) > 8:
                return _err("spread_candidates", "at most 8 symbols per call; no symbols = the published list of every name")
            art = _c.scan(_api_base(), _resolve_api_token() or "", only=only)
            return {"_source": "live://spread_candidates/scan(on_demand)", "fetched_at": _now_iso(), "ok": True,
                    **_slim_spread_candidates(art, max_loss_gbp)}
        live, live_why = _live_spread_list()
        if live is not None:
            return {**_live_read_note(live), "list": "live", "freshness_note": f"LIVE LIST: {live.get('headline')}. IBKR quotes read in this session; "
                                                      "only the names in names_read were read.",
                    "session": live.get("session"), "names_read": live.get("names_read"),
                    "left_out_by_the_limit": live.get("left_out_by_the_limit"),
                    "nightly_list_as_of": live.get("nightly_list_as_of"),
                    "_source": "live://today-setups/spread_candidates_live", "fetched_at": _now_iso(), "ok": True,
                    **_slim_spread_candidates(live, max_loss_gbp)}
        out = _get(f"/api/today-setups/{_c.ARTIFACT_UNIVERSE}/latest")
        art = (out or {}).get("artifact") if isinstance(out, dict) else None
        if not isinstance(art, dict):
            return _err("spread_candidates", "no published list yet — the nightly job `spread_candidates` has not run",
                        detail=(out or {}).get("error") if isinstance(out, dict) else None)
        from ..income_spreads import last_settled_session
        settled = last_settled_session()
        caps = art.get("chain_capture_dates") or []
        stale = bool(settled and (not caps or max(caps) < settled.isoformat()))
        notice = _c.in_session_notice((max(art.get("quote_sessions") or []) if art.get("quote_sessions") else None)
                                      or (settled.isoformat() if settled else None),
                                      market_move=_spy_move_today())
        return {"list": "nightly", "live_list": f"not served: {live_why}", "stale": stale,
                **({"in_session_notice": notice} if notice else {}),
                "freshness_note": (f"STALE: chains captured {max(caps) if caps else 'never'}, last session {settled}. "
                                   "Do not read it as today's list." if stale
                                   else notice["read_this_first"] if notice
                                   else f"chains captured {max(caps) if caps else '?'} = the last completed session"),
                "_source": f"live://today-setups/{_c.ARTIFACT_UNIVERSE}", "fetched_at": _now_iso(), "ok": True,
                **_slim_spread_candidates(art, max_loss_gbp)}
    except Exception as e:  # noqa: BLE001
        return _err("spread_candidates", str(e)[:200])


_TRADE_LIST_NO_KEYS = ("symbol", "side", "result", "reason", "failed_check", "list", "price_now", "earnings_date")


def _trade_list_reply(art: dict, now, session_open: bool, symbols: set[str] | None = None, all_rows: bool = False) -> dict:
    """The published trade list as one reply. A READY row is only as good as its quote: when the
    list is over 3 hours old or the session is shut, READY is shown as CHECK and says so."""
    from datetime import datetime, timedelta
    from .. import trade_list as _t
    age = now - datetime.fromisoformat(str(art["as_of_utc"]).replace("Z", "+00:00"))
    fresh = art.get("mode") == "live" and session_open and age <= timedelta(hours=3)
    rows, demoted = [], 0
    for r in art.get("rows") or []:
        if symbols and r.get("symbol") not in symbols:
            continue
        r = dict(r)
        if r.get("result") == _t.READY and not fresh:
            demoted += 1
            r.update(result=_t.CHECK, reason=f"was READY at {str(art['as_of_utc'])[11:16]} UTC on {str(art['as_of_utc'])[:10]}; "
                                             f"that quote is no longer current: needs a quote from the session")
        if r["result"] == _t.NO:
            if not (symbols or all_rows or r.get("list") == "your lists"):
                continue
            r = {k: r.get(k) for k in _TRADE_LIST_NO_KEYS}
        rows.append(r)
    rows = _t.sort_rows(rows)
    mine = {r["symbol"] for r in rows if r.get("list") == "your lists"}
    return {"label": art.get("label"), "note": art.get("note"), "mode": art.get("mode"), "session": art.get("session"),
            "as_of_utc": art.get("as_of_utc"),
            "freshness_note": (f"LIVE: built {str(art['as_of_utc'])[11:16]} UTC from quotes read in this session" if fresh
                               else f"NOT LIVE (built {str(art['as_of_utc'])[:16]} UTC, {art.get('mode')}): nothing is READY"
                                    + (f"; {demoted} row(s) that were READY are shown as CHECK" if demoted else "")),
            "headline": art.get("headline"), "counts_when_built": art.get("counts"), "no_by_check": art.get("no_by_check"),
            "version": art.get("version"), "frozen": art.get("frozen"), "similar_movers": art.get("similar_movers"), "names": art.get("names"),
            "your_names_returned": len(mine), "sources": art.get("sources"), "record": art.get("record"),
            "record_note": art.get("record_note"),
            "bid_credit_record": art.get("bid_credit_record"),
            "bid_credit_passes": [x for x in art.get("bid_credit_passes") or [] if not symbols or x.get("symbol") in symbols],
            "bid_credit_note": ("paper record only (BID_CREDIT_RECORD_V1): pairs that pass the price rule at the bid/ask credit, "
                                "each with its similar-movers reading. It does not change any row's result; the live rule "
                                "still judges the midpoint credit until the 29 Jan 2027 review"),
            "rows_note": ("every row" if all_rows or symbols else
                          "every row for the names on your lists, and every READY, CLOSE and CHECK row for the rest; "
                          "all_rows=true adds the other names' NO rows"),
            "rows": rows, "placed_orders": 0}


def _trade_list_shortlist(art: dict, now, session_open: bool, symbols: set[str] | None = None, get=None) -> dict:
    """The shortlist reply: the published list's best pairs with their stored contract IDs.
    The pairs are chosen before any contract read, so a contract read that fails costs the
    IDs of that name only and never the list."""
    from datetime import datetime, timedelta
    from .. import trade_list as _t
    get = get or _get
    age = now - datetime.fromisoformat(str(art["as_of_utc"]).replace("Z", "+00:00"))
    fresh = art.get("mode") == "live" and session_open and age <= timedelta(hours=3)
    rows = [r for r in art.get("rows") or [] if not symbols or r.get("symbol") in symbols]
    picked = _t.shortlist(rows, {})
    contracts, faults = {}, []
    for sym in sorted({r["symbol"] for r in picked}):
        try:
            out = get(f"/api/options/contracts/{sym}", {"minDte": 14, "maxDte": 60})
            contracts[sym] = (out or {}).get("contracts") or [] if isinstance(out, dict) else []
        except Exception as exc:  # noqa: BLE001
            faults.append(f"{sym}: {str(exc)[:60]}")
    pairs = _t.shortlist(rows, contracts)
    for r in pairs:
        if r.get("result") == _t.READY and not fresh:
            r.update(result=_t.CHECK, reason=f"was READY at {str(art['as_of_utc'])[11:16]} UTC on {str(art['as_of_utc'])[:10]}: needs a quote from the session")
    import json as _json_size
    if len(_json_size.dumps(pairs, default=str)) > 8_800:     # the reply stays under 10 KB: reasons go first, never a pair
        for r in pairs:
            r["reason"] = None
    return {"version": art.get("version"), "mode": art.get("mode"), "session": art.get("session"),
            "as_of_utc": art.get("as_of_utc"),
            "freshness_note": (f"LIVE: built {str(art['as_of_utc'])[11:16]} UTC from quotes read in this session" if fresh
                               else f"NOT LIVE (built {str(art['as_of_utc'])[:16]} UTC, {art.get('mode')}): credits are as last read; price the IDs before relying on any"),
            "shortlist_note": ("most credit over minimum credit first; min_credit_by_price = [share price, credit needed] at the "
                               "reference price and 1% and 2% either side (null = no answer there); reasons are cut short, "
                               "the full ones are on the main list; IDs are from the nightly store, not prices"),
            "pairs_with_both_ids": sum(1 for r in pairs if r.get("short_conid") and r.get("long_conid")),
            "contract_read_faults": (f"{len(faults)} name(s) not read, e.g. {faults[0]}" if faults else None),
            "pairs": pairs, "placed_orders": 0}


def option_contracts(symbol: str | None = None) -> dict:
    """Stored IBKR option contract IDs (LIVE_QUOTES_FAST_READ_V1 Part A). The chain reads
    keep every contract IBKR resolves in `option_contract`, so a live read does not look
    them up again and an API restart loses nothing. No `symbol`: one row per name and
    side for expiries 14 to 60 days out (contracts, expiries, the newest and oldest
    confirmation, how many were confirmed in the last 20 hours) plus `owner_names`:
    how many of the owner's names hold IDs on both sides and which do not. With
    `symbol`: every stored contract for that name 14 to 60 days out (expiry, strike,
    right, conid, trading class, multiplier, when confirmed). An ID older than 4 days
    is not used by a read. These are identifiers, not prices. Places nothing."""
    try:
        if symbol:
            out = _get(f"/api/options/contracts/{symbol.strip().upper()}", {"minDte": 14, "maxDte": 60})
            if not isinstance(out, dict) or "contracts" not in out:
                return _err("option_contracts", "stored contracts not read", detail=str(out)[:200])
            return {"_source": "live://options/contracts", "fetched_at": _now_iso(), "ok": True, **out}
        out = _get("/api/options/contracts", {"minDte": 14, "maxDte": 60})
        if not isinstance(out, dict) or "rows" not in out:
            return _err("option_contracts", "stored contracts not read", detail=str(out)[:200])
        reply = {"_source": "live://options/contracts", "fetched_at": _now_iso(), "ok": True, **out}
        try:
            from .. import spread_candidates as _c
            kv = _get(f"/api/settings-kv/{_c.OWNER_NAMES_KEY}")
            names = _c.parse_owner_names((kv or {}).get("value") if isinstance(kv, dict) else None)
            sides: dict[str, set] = {}
            for r in out["rows"]:
                sides.setdefault(str(r.get("symbol")), set()).add(str(r.get("right")))
            both = [n for n in names if sides.get(n, set()) >= {"P", "C"}]
            reply["owner_names"] = {"names": len(names), "both_sides_held": len(both),
                                    "missing": [{"symbol": n, "held": "".join(sorted(sides.get(n, set()))) or "nothing"}
                                                for n in names if n not in both]}
        except Exception as exc:  # noqa: BLE001 — the table itself is still the answer
            reply["owner_names"] = {"note": f"owner names not read: {str(exc)[:80]}"}
        return reply
    except Exception as e:  # noqa: BLE001
        return _err("option_contracts", str(e)[:200])


def trade_list(symbols: str | None = None, all_rows: bool = False, shortlist: bool = False) -> dict:
    """The one trade list for credit spreads (TRADE_LIST_V2, frozen until the 29 Jan
    2027 review): every name on the owner's two lists, then the rest of the spread
    scan's names, then the stored IBKR screen names, each with a put row and a call
    row carrying ONE result and ONE reason. Four checks in order, the same for puts
    and calls, the first failure names the row: 1 data (200 daily closes, the last
    from the last session), 2 earnings (none on or before expiry; unknown = CHECK),
    3 the existing price rule, unchanged, 4 similar movers (the credit is at least
    1.5 times the average share of the width lost by every scan name, on dates from
    January 2021 when its 30-day volatility was within 25% of this stock's today,
    for the same distance, width and sessions; `similar_movers` gives avg_loss, rows
    and months; under 300 rows or 24 months = CHECK). Results: READY (all four, on
    IBKR quotes read in the current session), CLOSE (fails only check 3 or 4 on
    price with at least 80% of the credit needed; the reason gives the credit that
    would make it READY), CHECK (a quote, an earnings date or enough history is
    missing, or it passes on last night's prices), NO (the failed check in one
    line). Outside US hours nothing is READY. `min_credit` is the higher of checks
    3 and 4. `info` on each row (trend, swing high and low, distance to the 20-,
    50- and 200-day averages and the 12-month high, desk verdict, news, strike
    distance in normal moves, 30-day volatility over its one-year median) is for
    information only: it never passes, rejects or ranks a row. Order: READY first,
    then credit over the similar-mover loss. Built after the nightly scan and after
    each live spread run (09:50, 11:30 and 14:30 New York). `sources` names any source that
    was down. `warning` and `live_read`, when present, come first: the session's
    live price read was short (names priced of names asked, tries made, whether
    another try is due); with a `warning`, "nothing READY" does NOT mean nothing
    is available. `record` counts the rows stored for grading at expiry.
    `bid_credit_passes` / `bid_credit_record` (BID_CREDIT_RECORD_V1, paper only):
    the pairs that pass the price rule at the bid/ask credit, each with its
    similar-movers reading, and the settled count; they change no row. Screening
    rules, not a proven edge. `symbols` = only those names. `shortlist=true`
    (LIVE_QUOTES_FAST_READ_V1 Part C) returns instead at most 15 pairs an
    assistant can price on its own when TradePro's prices are dark: the most
    credit over the minimum credit first, each with short_conid, long_conid and
    underlying_conid from the stored contract IDs, the result and reason as last
    built, the last credit with its quote time and source, earnings date, max
    loss, take-profit, and `min_credit_by_price`: the credit checks 3 and 4 need
    (the higher of the two) at the reference price and 1% and 2% either side,
    as [price, credit] pairs. It reads the last published list, so it answers
    when the live run has failed; `freshness_note` says how old that list is.
    No pair with earnings on or before expiry is included. Places nothing."""
    from datetime import datetime, timezone
    from .. import trade_list as _t
    try:
        out = _get(f"/api/today-setups/{_t.ARTIFACT_UNIVERSE}/latest")
        art = (out or {}).get("artifact") if isinstance(out, dict) else None
        if not isinstance(art, dict):
            return _err("trade_list", "no trade list published yet: it is built after the nightly spread list and after each live run",
                        detail=(out or {}).get("error") if isinstance(out, dict) else None)
        now = datetime.now(timezone.utc)
        try:
            from ..cli.paper_spread_book import session_now
            sess = session_now(now)
            is_open = bool(sess.get("open")) and art.get("session") == sess.get("session")
        except Exception:  # noqa: BLE001 — no calendar here: weekday hours only
            from ..spread_candidates import us_session_open
            is_open = us_session_open(now)
        want = {x.strip().upper() for x in (symbols or "").split(",") if x.strip()} or None
        if shortlist:
            return {**_live_read_note(session=art.get("session")),
                    "_source": f"live://today-setups/{_t.ARTIFACT_UNIVERSE}", "fetched_at": _now_iso(), "ok": True,
                    **_trade_list_shortlist(art, now, is_open, want)}
        return {**_live_read_note(session=art.get("session")),
                "_source": f"live://today-setups/{_t.ARTIFACT_UNIVERSE}", "fetched_at": _now_iso(), "ok": True,
                **_trade_list_reply(art, now, is_open, want, all_rows)}
    except Exception as e:  # noqa: BLE001
        return _err("trade_list", str(e)[:200])


def put_repair() -> dict:
    """Repair scanner: for every live short put that is underwater, the call
    credit spreads at the put's expiry whose worst case is covered by the
    premium the put brought in (best by credit ÷ width, and the smallest max
    loss), with timing flags (green or red close, near the 20/50-day average,
    long-term hold, earnings inside) and outcomes at expiry against the put
    alone. 'none passes' is an answer. The last published list. Places nothing."""
    from .. import put_repair as _r
    try:
        out = _get(f"/api/today-setups/{_r.ARTIFACT_UNIVERSE}/latest")
        art = (out or {}).get("artifact") if isinstance(out, dict) else None
        if not isinstance(art, dict):
            return _err("put_repair", "no published list yet — it is built by the nightly `spread_candidates` job, after the option capture",
                        detail=(out or {}).get("error") if isinstance(out, dict) else None)
        return {**_book_head({"report_date": art.get("live_book_as_of")}), "_source": f"api://today-setups/{_r.ARTIFACT_UNIVERSE}/latest", "fetched_at": _now_iso(), "ok": True, **art}
    except Exception as e:  # noqa: BLE001
        return _err("put_repair", str(e)[:200])


def desk_verdicts(symbols: str = "") -> dict:
    """Desk verdicts (DESK_VERDICT_V1): one BUY / WAIT / NO / CANNOT TELL per
    candidate with a level, a stop, targets and a one-line reason. Judgement
    rules, not a tested edge. The nightly list; a name asked for that is not on
    it is judged on demand. Places nothing."""
    from .. import desk_verdict as _d
    want = [x.strip().upper() for x in (symbols or "").split(",") if x.strip()]
    try:
        out = _get(f"/api/today-setups/{_d.ARTIFACT_UNIVERSE}/latest")
    except Exception as e:  # noqa: BLE001
        out = {"error": str(e)[:200]}
    art = (out or {}).get("artifact") or {} if isinstance(out, dict) else {}
    if not art and not want:
        return _err("desk_verdicts", "no published list yet — it is built nightly by the daily harvest's follow-ups")
    rows = [r for r in art.get("rows") or [] if not want or r.get("symbol") in want]
    extra = [s for s in want if s not in {r.get("symbol") for r in rows}]
    note = None
    if extra:
        try:
            live = _d.scan(_api_base(), _resolve_api_token(), symbols=extra, with_record=False)
            rows += [{**r, "judged": "on demand, not on the nightly list",
                      **({"how_to_fix": "this name is not on the nightly bar load, so its history stopped. Load it with "
                                        f"data_reload(resolution='1d', from_date=<the last stored date>, to_date=<the last session>, symbols='{r.get('symbol')}') "
                                        "and ask again; to keep it current every night the owner adds it to his stored lists"}
                         if r.get("verdict") == _d.UNKNOWN and "missing" in str(r.get("reason")) else {})}
                     for r in live["rows"]]
        except Exception as e:  # noqa: BLE001 — no answer is never a BUY
            rows += [{"symbol": s, "verdict": _d.UNKNOWN, "label": _d.LABEL, "reason": f"could not be judged on demand: {str(e)[:120]}"} for s in extra]
            note = "some names could not be judged on demand"
    rows.sort(key=lambda r: (_d.ORDER.get(r.get("verdict"), 9), str(r.get("symbol"))))
    head = art.get("headline") if not want else ", ".join(f"{r['symbol']} {r['verdict']}" for r in rows) + f". Judgement rules, {_d.LABEL}."
    # The paper account's orders for the BUY rows (amendment 3). Named when unread, never an empty book.
    try:
        ob = _get("/api/today-setups/desk-verdict-orders/latest")
        paper_orders = ({**_freshness(ob), **ob["artifact"]} if (ob or {}).get("artifact")
                        else {"error": "never published — this is NOT an empty book"})
    except Exception as e:  # noqa: BLE001
        # A 404 is the lane's record not written yet, which is not a fault before its first run.
        paper_orders = ({"error": "no record yet — this is NOT an empty book. The paper lane writes it on its first run of a "
                                  "weekday (from 09:00 New York) and sends its orders at the US open (09:30 New York)"}
                        if "404" in str(e) else {"error": f"not readable: {str(e)[:120]}"})
    return {"headline": head, "_source": f"api://today-setups/{_d.ARTIFACT_UNIVERSE}/latest", "fetched_at": _now_iso(), "ok": True,
            "label": _d.LABEL, "status": "judgement rules, not a tested edge. A signal list: the owner's live book is NOT read, and whether to trade a row in the live account is his decision",
            "rule": "Do not give a BUY that this list shows as WAIT or NO without saying why.",
            "bars_as_of": art.get("bars_as_of"), "published_utc": art.get("as_of_utc"), "rows": rows, "note": note,
            "book": art.get("book"), "forward_record": art.get("forward_record"), "spec": _d.SPEC,
            "paper_book": art.get("paper_lane"), "paper_orders": paper_orders,
            "paper_note": "BUY rows are bought in the IBKR PAPER account at the next open (desk_verdict_ibkr). Nothing is placed or prepared for the live account.",
            "placed_orders": 0}


def get_market_light() -> dict:
    """The desk's market light (GREEN / AMBER / RED, "not proven") with every
    input, its value and the close that flips it, and the watchlist momentum
    top 10. Built each evening on the last close (desk_market.py). Display
    only; places nothing."""
    try:
        out = _get("/api/today-setups/desk-market/latest")
    except Exception as e:  # noqa: BLE001
        return _err("get_market_light", "no record yet: it is built each evening after the daily harvest" if "404" in str(e) else str(e)[:200])
    art = (out or {}).get("artifact") or {}
    return {"_source": "api://today-setups/desk-market/latest", "fetched_at": _now_iso(), "ok": True, **_freshness(out),
            "headline": (art.get("light") or {}).get("line"), **art}


def core_candidates() -> dict:
    """Core-building candidates (CORE_CANDIDATES_V1): names above their 50-
    and 200-day averages whose sector fund is above its 50-day, left out when
    their segment of the live book is past its cap or they are already held;
    dip and earnings flags; today's market state. Labelled with what is tested
    and what is only context. A nightly list; places nothing."""
    from .. import core_candidates as _c
    try:
        out = _get(f"/api/today-setups/{_c.ARTIFACT_UNIVERSE}/latest")
    except Exception as e:  # noqa: BLE001
        return _err("core_candidates", str(e))
    art = (out or {}).get("artifact") or {}
    if not art:
        return _err("core_candidates", "no published list yet — it is built nightly after the option capture, by the `spread_candidates` job")
    return {"headline": art.get("headline"), "_source": f"api://today-setups/{_c.ARTIFACT_UNIVERSE}/latest",
            "fetched_at": _now_iso(), "ok": True, **{k: v for k, v in art.items() if k != "headline"}}


def put_floors() -> dict:
    """Floors for every live short put whose life contains an earnings report:
    the cost of a lower put of the same expiry at two or three strikes, the
    loss before and after at a −20% and a −35% gap, the cost per dollar of
    loss removed, what closing outright costs, and a timing status (ready on a
    green close; do it today inside 10 sessions of the report). Earnings dates
    say whether they are the calendar's or an estimate. The last published
    list (built after the nightly capture). Places nothing."""
    from .. import put_floors as _f
    try:
        out = _get(f"/api/today-setups/{_f.ARTIFACT_UNIVERSE}/latest")
        art = (out or {}).get("artifact") if isinstance(out, dict) else None
        if not isinstance(art, dict):
            return _err("put_floors", "no published list yet — it is built by the nightly `spread_candidates` job, after the option capture",
                        detail=(out or {}).get("error") if isinstance(out, dict) else None)
        return {**_book_head({"report_date": art.get("live_book_as_of")}), "_source": f"api://today-setups/{_f.ARTIFACT_UNIVERSE}/latest", "fetched_at": _now_iso(), "ok": True, **art}
    except Exception as e:  # noqa: BLE001
        return _err("put_floors", str(e)[:200])


def spread_recheck(symbol: str, side: str, expiry: str, short_strike: float, long_strike: float) -> dict:
    """Re-price ONE spread from the candidates list at IBKR's live chain and run
    the list's own rule over it: does it still pass NOW? The list is built once
    a night from stored closing quotes, so a row can pass on the list and fail
    at today's prices (or the reverse). side = P or C; expiry = YYYY-MM-DD.
    Returns verdict (PASSES / DOES NOT PASS / NOT CHECKED), the reasons, the
    live price and credit, and whether the US session is open. Read-only."""
    from .. import spread_candidates as _c
    try:
        from ..cli.push_to_api import load_credentials
        base, token = load_credentials()
        out = _c.recheck(base, token, symbol=symbol, side=side, expiry=str(expiry)[:10],
                         short_strike=float(short_strike), long_strike=float(long_strike))
        return {"_source": "live://spread_candidates/recheck", "fetched_at": _now_iso(), "ok": True, **out}
    except Exception as e:  # noqa: BLE001
        return _err("spread_recheck", str(e)[:200])


def income_scan(mode: str = "latest", symbols: str | None = None) -> dict:
    """Options Income Engine (INCOME_PUT_SPREADS_V1, spec §6 `income_scan`).
    mode="latest": the last scheduled scan (15:00 and 20:00 UTC — after the US open,
    never before it) as published
    — top candidates with every gate's number, the rejected list with reasons,
    the caps, and the cash-secured alternative beside each spread.
    mode="on_demand": run the scan NOW for `symbols` (comma list; all seed
    names if empty) with live IBKR quotes through the API — slow (≈20 s a
    name), never places an order. Candidates are shown only when every gate
    was computed and passed; a gate we could not compute is a rejection."""
    if mode == "on_demand":
        try:
            from .. import income_spreads as I
            only = {x.strip().upper() for x in (symbols or "").split(",") if x.strip()} or None
            base, token = _api_base(), _resolve_api_token() or ""
            cap = int(I.settings(base, token).get("on_demand_max_names") or 4)
            if only is None or len(only) > cap:
                # Refuse up front, with the batches to send — a call that runs
                # past the client's 300 s limit returns NOTHING (30 Nov 2026).
                names = sorted(only) if only else None
                return _err("income_scan", (
                    f"on_demand scans at most {cap} names per call (~20 s a name, up to ~2 min when quotes are "
                    f"cold; the client gives a tool 300 s). "
                    + (f"Send these as separate calls: {[','.join(names[i:i + cap]) for i in range(0, len(names), cap)]}"
                       if names else "Name the symbols (comma list); mode='latest' has the scheduled scan of every name.")
                    + " Settings: income_engine.on_demand_max_names."), mode=mode)
            art = I.scan(base, token, only=only)
        except Exception as e:  # noqa: BLE001
            return _err("income_scan", str(e), mode=mode)
        return {"_source": "live://income_spreads/scan(on_demand)", "fetched_at": _now_iso(), "ok": True,
                "mode": "on_demand", "placed_orders": 0, **{k: art[k] for k in
                ("as_of_utc", "coverage", "market_session", "retry_later", "ibkr_session",
                 "candidates", "rejected", "caps", "fx", "held_live", "note")},
                "settings_source": art["settings"].get("source")}
    try:
        d = _get("/api/today-setups/income_put_spreads/latest")
    except Exception as e:  # noqa: BLE001
        if "404" in str(e):
            return _err("income_scan", "no scheduled scan has been published yet (first at 15:00 UTC on a "
                        "US trading day); use mode='on_demand' for a live run — this is NOT 'no candidates'", mode=mode)
        return _err("income_scan", str(e), mode=mode)
    art = d.get("artifact") or {}
    if not art:
        return _err("income_scan", "no scan has been published yet — this is NOT 'no candidates'", mode=mode)
    return {"_source": "live://today-setups/income_put_spreads", "fetched_at": _now_iso(), "ok": True,
            "mode": "latest", "published_at_utc": d.get("asOfUtc"), "placed_orders": 0, **_freshness(d),
            **{k: art.get(k) for k in ("as_of_utc", "coverage", "market_session", "retry_later", "ibkr_session",
                 "candidates", "rejected", "caps", "fx", "held_live", "note")},
            "settings_source": (art.get("settings") or {}).get("source")}


# The live-risk lane's publish times (Lambda schedules: refresh 07:20 and
# 13:30 London, the mailed run 22:50, weekdays). A missing block says when it
# can next appear instead of only "not yet" (agent feedback 28 Nov, item 8).
_LIVE_RISK_PUBLISH_LONDON = ((7, 20), (13, 30), (22, 50))


def _next_live_risk_publish(now=None) -> str:
    from datetime import datetime as _dt, timedelta as _td
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/London")
    now = (now or _dt.now(tz)).astimezone(tz)
    for add in range(0, 8):
        d = (now + _td(days=add)).date()
        if d.weekday() >= 5:
            continue
        for h, m in _LIVE_RISK_PUBLISH_LONDON:
            t = _dt(d.year, d.month, d.day, h, m, tzinfo=tz)
            if t > now:
                return t.strftime("%a %d %b %H:%M London")
    return "the next weekday run"


def _book_head(art: dict) -> dict:
    """First fields of every answer built from the live book: a headline that
    says STALE when a statement was missed, and the age in sessions."""
    from ..book_age import book_age
    a = book_age(art.get("report_date"))
    return {"headline": a["headline"], "stale": a["stale"], "age_sessions": a["age_sessions"],
            "missed_statements": a["missed_statements"]}


def covered_calls() -> dict:
    """Covered-call manager (review item 4): every share lot's cover, roll
    flags on the short calls (roll up/out at Δ≥0.5 or within 5% of the strike,
    roll down at 50% captured), and a ~0.30Δ proposal into strength on the
    next monthly that clears events, with the strike shown against cost
    basis and the premium per month against the floor. Read-only."""
    try:
        d = _get("/api/today-setups/live-book-risk/latest")
    except Exception as e:  # noqa: BLE001
        return _err("covered_calls", str(e))
    art = d.get("artifact") or {}
    cc = art.get("covered_calls")
    if not cc:
        return _err("covered_calls", "the latest live-risk artifact carries no covered_calls block yet" + f" — it appears at the next live-risk publish ({_next_live_risk_publish()})",
                    as_of_utc=art.get("as_of_utc"), report_date=art.get("report_date"))
    return {**_book_head(art), "_source": "api://today-setups/live-book-risk/latest#covered_calls", "fetched_at": _now_iso(), "ok": True,
            "as_of_utc": art.get("as_of_utc"), "report_date": art.get("report_date"), "covered_calls": cc, "placed_orders": 0}
def _kv_value(key: str):
    """settings-kv value, or None when the key does not exist (404)."""
    try:
        d = _get(f"/api/settings-kv/{key}")
    except requests.HTTPError as e:  # noqa: PERF203
        if e.response is not None and e.response.status_code == 404:
            return None
        raise
    v = d.get("value", d) if isinstance(d, dict) else d
    return json.loads(v) if isinstance(v, str) else v


def _kv_store(key: str, value) -> None:
    try:
        _put(f"/api/settings-kv/{key}", value)
    except requests.HTTPError as e:
        if e.response is None or e.response.status_code != 404:
            raise
        _post("/api/settings-kv/", {"key": key, "value": value, "valueType": "json", "category": "Owner inputs",
                                    "label": key.replace("_", " "),
                                    "description": "Owner input written over MCP set_owner_input (owner_inputs.py); display-only."})


def owner_inputs() -> dict:
    """The owner inputs the desk is waiting on, with the date each was last
    set and the recent changes: cash available (put-book ACCEPT test and the
    cash calendar), FOMC hike odds (stress test), per-contract put decisions
    (put book). Read-only; write them with set_owner_input."""
    from .. import owner_inputs as OI
    try:
        rg, macro = _kv_value("risk_guardrails") or {}, _kv_value("macro") or {}
        ovr, log = _kv_value("put_overrides") or {}, _kv_value(OI.LOG_KEY) or {}
    except Exception as e:  # noqa: BLE001
        return _err("owner_inputs", str(e))
    as_of = rg.get("cash_available_as_of")
    return {"_source": "api://settings-kv (risk_guardrails, macro, put_overrides, owner_inputs_log)", "fetched_at": _now_iso(), "ok": True,
            "cash_available_usd": {"value": rg.get("cash_available_usd"), "as_of": as_of, "age_days": OI.staleness_days(as_of),
                                   "stale": (OI.staleness_days(as_of) or 99) > 3 if rg.get("cash_available_usd") is not None else None},
            "fomc_hike_odds_pct": {"value": macro.get("fomc_hike_odds_pct"), "as_of": macro.get("fomc_hike_odds_as_of")},
            "put_overrides": ovr,
            "recent_changes": (log.get("entries") or [])[-20:] if isinstance(log, dict) else [],
            "fields": {k: v["read_by"] for k, v in OI.FIELDS.items()},
            "how": "set_owner_input(field, value, reason, contract=None): field in cash_available_usd | fomc_hike_odds_pct | trade_fit_symbol | put_override "
                   "(value ACCEPT/CLOSE/HOLD/ROLL/CLEAR, contract = the put-book row's contract) | price_level "
                   "(value 'SKHY >= 137' or 'CANCEL <id>'; the reason is the note the alert carries; read them with price_levels)"}


def price_levels() -> dict:
    """The owner's stored price levels: the active ones, the recently reached
    ones, and how to set or cancel one. The 15-minute watcher emails once when
    a level is reached in the US regular session. An alert, not a signal;
    nothing is placed. Read-only."""
    from .. import price_levels as PL
    try:
        doc = _kv_value(PL.KEY) or {}
    except Exception as e:  # noqa: BLE001
        return _err("price_levels", str(e))
    lv = PL.levels_of(doc)
    by = lambda st: sorted(({"id": k, **v} for k, v in lv.items() if v.get("status") == st),  # noqa: E731
                           key=lambda v: v.get("fired_at_utc") or v.get("set_at_utc") or "", reverse=True)
    return {"_source": "api://settings-kv/price_levels", "fetched_at": _now_iso(), "ok": True,
            "active": by("active"), "reached": by("fired")[:30], "cancelled": by("cancelled")[:10],
            "watcher": "every 15 minutes in the US regular session (09:30–16:00 New York); one email per level; "
                       "IBKR price first, Yahoo as the labelled fallback",
            "how_to_set": "set_owner_input(field='price_level', value='SKHY >= 137', reason='what the level is for'); "
                          "cancel with value='CANCEL <id>'",
            "note": PL.NOT_A_SIGNAL, "placed_orders": 0}


def levels_board(symbols: str = "") -> dict:
    """Where each name sits against its 20-, 50- and 200-day averages, its
    trend description, RSI(14), the day's move against its sector fund, the
    price now, and the owner's stored levels with how far away each is.
    Names: those with a level, the want-to-own list, plus any given
    (comma-separated). FACTS, not buy signals — no technical entry rule has
    passed a pre-registered test here. Computed on demand; read-only."""
    from .. import price_levels as PL
    try:
        doc = _kv_value(PL.KEY) or {}
        rg = _kv_value("risk_guardrails") or {}
        wto = rg.get("want_to_own") or {}
        extra = [x.strip().upper() for x in (symbols or "").split(",") if x.strip()][:PL.MAX_BOARD_NAMES]
        names = list(dict.fromkeys([v["symbol"] for v in PL.active(doc).values()] + extra + sorted(wto)))[:PL.MAX_BOARD_NAMES]
        quotes = PL.quotes_for(names, base=_api_base(), token=_resolve_api_token()) if names else {}
        art = PL.board(doc, want_to_own=sorted(wto) if isinstance(wto, (dict, list)) else [], extra=extra, quotes=quotes)
    except Exception as e:  # noqa: BLE001
        return _err("levels_board", str(e))
    return {"_source": "computed on demand: golden daily bars + settings-kv price_levels + live quotes",
            "fetched_at": _now_iso(), "ok": True, **art}


def set_owner_input(field: str, value: Any, reason: str, contract: str | None = None) -> dict:
    """Record one OWNER input (the reviewing agent's route for the owner's
    answers). Allowed: cash_available_usd, account_value_usd, account_floor_gbp, fomc_hike_odds_pct, trade_fit_symbol,
    spread_rule, put_override, price_level.
    Display-only — nothing that places or sizes an order reads them. Requires
    a reason; dated; every change appended to settings-kv owner_inputs_log."""
    from .. import owner_inputs as OI
    try:
        return {"_source": "api://settings-kv", "fetched_at": _now_iso(),
                **OI.apply(field, value, reason=reason, contract=contract, read=_kv_value, write=_kv_store, via="mcp")}
    except OI.OwnerInputError as e:
        return _err("set_owner_input", str(e))
    except Exception as e:  # noqa: BLE001
        return _err("set_owner_input", f"not written: {e}")


def daily_pack(section: str | None = None, symbol: str | None = None) -> dict:
    """The daily analysis pack (review item 18) — pre-market, midday and after
    the close: decisions needed (most urgent first), book exposure and stress,
    every position with effective cost / stop / class / events / owner
    decision, technicals + relative strength + sector regime for every held
    and watched symbol, volatility context, every trigger fired, income
    candidates and alerts, data freshness, owner inputs. Composition of the
    blocks that own each number — read it, do not rebuild it. `section` =
    decisions | book | positions | symbols | volatility | triggers | income |
    freshness | owner_inputs; `symbol` = one symbol's row. Read-only."""
    from .. import daily_pack as DP
    try:
        d = _get("/api/today-setups/daily-pack/latest")
    except Exception as e:  # noqa: BLE001
        return _err("daily_pack", f"{e} — the pack appears at the next live-risk publish ({_next_live_risk_publish()})")
    pack = d.get("artifact") or {}
    if not pack:
        return _err("daily_pack", f"no pack published yet — next live-risk publish {_next_live_risk_publish()}")
    try:
        body = DP.section(pack, section, symbol)
    except KeyError as e:
        return _err("daily_pack", str(e))
    if symbol and body is None:
        return _err("daily_pack", f"{symbol.upper()} is not in the pack (held, want-to-own, sector-mapped universe, income scan)",
                    as_of_utc=pack.get("as_of_utc"))
    stale = [f["note"] for f in pack.get("freshness") or [] if f.get("stale") and f.get("note")]
    return {"_source": "api://today-setups/daily-pack/latest", "fetched_at": _now_iso(), "ok": True,
            "as_of_utc": pack.get("as_of_utc"), "last_session": pack.get("last_session"), "counts": pack.get("counts"),
            "stale_sources": stale, "section": section or ("symbol" if symbol else "all"), "pack": body, "placed_orders": 0}


def trade_fit(symbol: str) -> dict:
    """Trade-fit panel (review item 19): one symbol scored against every setup
    type — income put spread, call spread at resistance, covered call,
    momentum long, intraday, short, cash-secured put — each condition with its
    number and a tick or cross, the best fit (or "no trade"), trade maths for
    it, the evidence status per setup (a failed study cannot be the best fit)
    and the sector-cap block. Arithmetic only, display only. Read-only."""
    sym = (symbol or "").upper().strip()
    try:
        d = _get("/api/today-setups/trade-fit/latest")
    except Exception as e:  # noqa: BLE001
        return _err("trade_fit", str(e))
    art = d.get("artifact") or {}
    row = (art.get("symbols") or {}).get(sym)
    if not row:
        # ANY SYMBOL (agent feedback 29 Nov: "trade fit refused to score PANW").
        # Not in the published artifact → score it now with the same gathering
        # and the same pure scorer, and say that it was computed on demand.
        try:
            from .. import trade_fit_run as R
            live = _get("/api/today-setups/live-book-risk/latest")
            one = R.score(live, _api_base(), _resolve_api_token() or "", mode="one", symbols=[sym])
            row = (one.get("symbols") or {}).get(sym)
            if row and not row.get("error"):
                return {"_source": "computed on demand (trade_fit_run, mode=one)", "fetched_at": _now_iso(), "ok": True,
                        "as_of_utc": one.get("as_of_utc"), "trade_fit": row, "how": one.get("how"), "placed_orders": 0,
                        "note": "not in the published scan — scored now on the golden store's bars; add it with "
                                "set_owner_input(field='trade_fit_symbol', value=SYMBOL) to have it scored and harvested daily"}
            if row and row.get("error"):
                return _err("trade_fit", f"{sym} not scored — {row['error']}; add it with "
                            "set_owner_input(field='trade_fit_symbol', value=SYMBOL) so the daily harvest fetches its bars",
                            as_of_utc=art.get("as_of_utc"))
        except Exception as exc:  # noqa: BLE001
            log.warning("on-demand trade fit for %s failed: %s", sym, str(exc)[:120])
        why = ("over the time budget on the last run" if sym in (art.get("skipped_over_budget") or [])
               else "not in the daily harvest scope — its bars are not kept current, so it is not scored"
               if sym in (art.get("not_harvested") or [])
               else "not in the scored list (held names, want-to-own, the sector-mapped universe, the income scan)")
        return _err("trade_fit", f"{sym} not scored — {why}", as_of_utc=art.get("as_of_utc"))
    return {"_source": "api://today-setups/trade-fit/latest", "fetched_at": _now_iso(), "ok": True,
            "as_of_utc": art.get("as_of_utc"), "trade_fit": row, "how": art.get("how"), "placed_orders": 0}


def fomc_stress() -> dict:
    """The live book through base / hawkish shock / dovish relief (review
    item 14): per-segment P&L (delta and gamma terms), net liquidation after
    each against the owner's floor, the next FOMC/CPI/jobs dates, the index
    implied move to just after the next FOMC, and the hike odds if the owner
    has entered them. Read-only; from the latest live-risk publish."""
    try:
        d = _get("/api/today-setups/live-book-risk/latest")
    except Exception as e:  # noqa: BLE001
        return _err("fomc_stress", str(e))
    art = d.get("artifact") or {}
    st = art.get("stress")
    if not st:
        return _err("fomc_stress", "the latest live-risk artifact carries no stress block yet" + f" — it appears at the next live-risk publish ({_next_live_risk_publish()})",
                    as_of_utc=art.get("as_of_utc"), report_date=art.get("report_date"))
    return {**_book_head(art), "_source": "api://today-setups/live-book-risk/latest#stress", "fetched_at": _now_iso(), "ok": True,
            "as_of_utc": art.get("as_of_utc"), "report_date": art.get("report_date"), "stress": st, "placed_orders": 0}


def book_risk() -> dict:
    """Daily book risk check (BOOK_RISK_V1): each segment's typical one-day
    move and share of daily risk; named falls and a rally against the owner's
    floor with every option repriced at raised volatility; the fall that first
    breaches the floor; the first trims that restore it, and the scenarios
    again after those trims. Proposals only. From the latest live-risk
    publish; computed now from that book when the publish predates this check."""
    try:
        d = _get("/api/today-setups/live-book-risk/latest")
    except Exception as e:  # noqa: BLE001
        return _err("book_risk", str(e))
    art = d.get("artifact") or {}
    br, src = art.get("book_risk"), "api://today-setups/live-book-risk/latest#book_risk"
    if not br or br.get("error"):
        try:
            from .. import book_risk_run as _run
            br, src = _run.run(art, _api_base(), _resolve_api_token()), "computed now from the latest live-risk publish"
        except Exception as e:  # noqa: BLE001
            return {**_book_head(art), **_err("book_risk", str(e)[:300], report_date=art.get("report_date"))}
    if br.get("error"):
        return {**_book_head(art), **_err("book_risk", br["error"], report_date=art.get("report_date"))}
    head = _book_head(art)
    head["headline"] = (head["headline"] + " " if head["stale"] else "") + str(br.get("headline") or "")
    return {**head, "_source": src, "fetched_at": _now_iso(), "ok": True,
            "as_of_utc": art.get("as_of_utc"), "report_date": art.get("report_date"), "book_risk": br, "placed_orders": 0}


def put_book() -> dict:
    """The owner's assignment-or-repair policy on every live short put
    (review item 17): effective cost, gap, conviction flag, policy
    (CLOSE / REPAIR / HOLD-ACCEPT / HOLD) with its rule, cheap-exit triggers,
    floor proposals, the cash calendar by expiry month against the reserve,
    and the hedge coverage gap. Read-only; from the latest live-risk publish."""
    try:
        d = _get("/api/today-setups/live-book-risk/latest")
    except Exception as e:  # noqa: BLE001
        return _err("put_book", str(e))
    art = d.get("artifact") or {}
    pb = art.get("put_book")
    if not pb:
        return _err("put_book", "the latest live-risk artifact carries no put_book block yet" + f" — it appears at the next live-risk publish ({_next_live_risk_publish()})",
                    as_of_utc=art.get("as_of_utc"), report_date=art.get("report_date"))
    return {**_book_head(art), "_source": "api://today-setups/live-book-risk/latest#put_book", "fetched_at": _now_iso(), "ok": True,
            "as_of_utc": art.get("as_of_utc"), "report_date": art.get("report_date"), "put_book": pb,
            "placed_orders": 0}


def pre_trade_check(trade: str, done_today: str = "", price: float = 0, stop: float = 0,
                    purpose: str = "", override_reason: str = "") -> dict:
    """One proposed trade against the LIVE book (pre_trade.py): the purpose
    (hedge or bet), the daily structure, uncovered short calls, opening a short,
    earnings, short-put limits, group exposure,
    size at the stop. STOP is final; an override is logged. Places nothing."""
    from datetime import date as _date

    from .. import pre_trade as _pt
    from .. import pre_trade_overrides as _po
    try:
        out = _pt.check(trade, done_today=done_today, price=float(price or 0), stop=float(stop or 0),
                        purpose=purpose or "", base=_api_base(), token=_resolve_api_token())
    except Exception as e:  # noqa: BLE001 — no answer is never a pass
        return {**_err("pre_trade_check", str(e)[:300], trade=trade), "verdict": "CANNOT TELL", "placed_orders": 0}
    out.update(_po.apply(_api_base(), _resolve_api_token(), out, override_reason, _date.fromisoformat(out["today"])))
    return {"_source": "api://today-setups/live-book-risk/latest + desk verdict + events", "fetched_at": _now_iso(), "ok": True, **out}


def live_book_exposure() -> dict:
    """Live (real, read-only) book in dollar-delta by segment — options review
    item 1 (28 Nov 2026): gross long, hedges, net, net % of NAV, a 1%-move
    figure, per-segment long/hedge/net with the sector-cap flag, and the
    GAPS (legs whose delta or spot could not be obtained — listed, not
    zeroed). Read from the latest live-risk publish (07:20 / 13:30 UTC)."""
    try:
        d = _get("/api/today-setups/live-book-risk/latest")
    except Exception as e:  # noqa: BLE001
        return _err("live_book_exposure", str(e))
    art = d.get("artifact") or {}
    ex = art.get("exposure")
    if not ex:
        return _err("live_book_exposure", "the latest live-risk artifact carries no exposure block yet "
                    "(published before 28 Nov 2026, or the lane has not run since)",
                    as_of_utc=art.get("as_of_utc"), report_date=art.get("report_date"))
    return {**_book_head(art), "_source": "api://today-setups/live-book-risk/latest#exposure", "fetched_at": _now_iso(), "ok": True,
            "as_of_utc": art.get("as_of_utc"), "report_date": art.get("report_date"),
            "statement_note": "positions at IBKR's close of report_date (end-of-day Flex statement)",
            "exposure": ex, "placed_orders": 0}


def income_monitor(mode: str = "latest") -> dict:
    """Income engine stage H (spec §6 `income_monitor`): every open spread
    in the ledger with its settled close, exit level (the 30-day closing low
    at entry), live spread mid as % of the credit, and ALERTS — TAKE_PROFIT,
    EXIT_NEXT_SESSION, GAMMA_RISK — each with a stable key. mode="latest"
    reads the 22:15 UTC publish (after the daily harvest); mode="now" recomputes with live quotes."""
    if mode == "now":
        try:
            from .. import income_spreads as I
            base, tok = _api_base(), _resolve_api_token() or ""
            s = I.settings(base, tok); rec = I.record(base, tok)
            rows = I.monitor(rec, base, tok, s)
        except Exception as e:  # noqa: BLE001
            return _err("income_monitor", str(e), mode=mode)
        return {"_source": "live://income_spreads/monitor(now)", "fetched_at": _now_iso(), "ok": True,
                "open_spreads": rows, "alerts": [dict(a, symbol=r["symbol"]) for r in rows for a in r["alerts"]],
                "placed_orders": 0}
    try:
        d = _get("/api/today-setups/income_put_spreads-monitor/latest")
    except Exception as e:  # noqa: BLE001
        if "404" in str(e):
            return _err("income_monitor", "no monitor run has been published yet (22:15 UTC); use mode='now' "
                        "— this is NOT 'no alerts'", mode=mode)
        return _err("income_monitor", str(e), mode=mode)
    art = d.get("artifact") or {}
    if not art:
        return _err("income_monitor", "no monitor run has been published yet — this is NOT 'no alerts'", mode=mode)
    return {"_source": "live://today-setups/income_put_spreads-monitor", "fetched_at": _now_iso(), "ok": True,
            "published_at_utc": d.get("asOfUtc"),
            **{k: art.get(k) for k in ("open_spreads", "alerts", "record", "ledger_check", "placed_orders", "unmonitored",
                                       "unmonitored_error", "live_book_as_of")}}


def income_ledger() -> dict:
    """Income engine ledger (spec §6 `income_ledger`): the owner's recorded
    spreads and hedges (settings-kv, never the repo), open max loss by
    sector, realised income against the 10%/yr target on the registered
    capital, and the verdict rule (needs 30 closed trades)."""
    try:
        from .. import income_spreads as I
        base, tok = _api_base(), _resolve_api_token() or ""
        s = I.settings(base, tok); rec = I.record(base, tok)
        fx = float(s["fx_gbp_per_usd_fallback"])
        per_sector, total = I.open_risk_gbp(rec, fx)
        summary = I.record_summary(rec, s, fx)
    except Exception as e:  # noqa: BLE001
        return _err("income_ledger", str(e))
    # The last check of this ledger against IBKR (live book legs + fills), from
    # the monitor's publish. None = no check has been published: NOT "agrees".
    try:
        d = _get("/api/today-setups/income_put_spreads-monitor/latest")
        ledger_check = (d.get("artifact") or {}).get("ledger_check")
    except Exception:  # noqa: BLE001
        ledger_check = None
    return {"_source": "live://settings-kv/income_put_spreads_manual_trades", "fetched_at": _now_iso(), "ok": True,
            "ledger_check": ledger_check,
            "ledger_check_note": None if ledger_check else "no check against IBKR has been published yet; this ledger is unverified",
            "trades": rec.get("trades") or [], "open_max_loss_by_sector_gbp": {k: round(v, 2) for k, v in per_sector.items()},
            "open_max_loss_total_gbp": round(total, 2), "summary": summary,
            "caps": {k: s[k] for k in ("max_loss_per_trade_gbp", "max_loss_per_sector_gbp", "phase_1_total_max_loss_gbp",
                                       "csp_max_notional_per_name_gbp", "csp_total_notional_gbp")},
            "settings_source": s.get("source"), "fx_note": "GBP/USD is the labelled fallback until a live balances route exists"}


def _ibkr_news_read_view(d: dict) -> dict:
    last = d.get("lastRun") or {}
    return {"request": d.get("request"), "requested_at_utc": d.get("requestedAtUtc"),
            "request_lives_minutes": d.get("requestLivesMinutes"),
            "last_run": {"finished_at_utc": last.get("finishedAtUtc"), "ok": last.get("ok"),
                         "detail": last.get("detail"), "names": last.get("names"),
                         "headlines": last.get("headlines")} if last else None}


def get_ibkr_headlines(symbol: str, limit: int = 50) -> dict:
    """IBKR headlines for one name, as stored: no scoring, no other feed mixed
    in. `route` says how they were read (`web_api` live, or `gateway` = the
    stored read taken before the US open, with `read_at_utc`). Only names on
    the candidate lists are read over the Gateway. ok=false with a reason means
    they could NOT be read; that is not a quiet tape."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return _err("get_ibkr_headlines", "symbol is required")
    src = f"live://ibkr/headlines/{sym}"
    try:
        d = _get(f"/api/integrations/ibkr/news/{sym}", params={"limit": max(1, min(int(limit), 100))})
    except Exception as e:  # noqa: BLE001
        return _err("get_ibkr_headlines", str(e), symbol=sym)
    out = {"_source": src, "fetched_at": _now_iso(), "symbol": sym, "account": d.get("account"),
           "route": d.get("route"), "read_at_utc": d.get("readAtUtc"), "note": d.get("note")}
    if not d.get("ok"):
        return {**out, "ok": False, "items": [],
                "error": f"IBKR headlines for {sym} could not be read — this is NOT 'no news': "
                         f"{d.get('reason') or 'no reason given'}"}
    from .. import headline_scores as HS
    kept, counts = HS.clean(d.get("items") or [])
    scores, scores_note = _stored_headline_scores(sym)
    items = [{"headline": r.get("headline"), "published_at": r.get("publishedAt"),
              "source": r.get("provider") or r.get("sourceCode"), "source_code": r.get("sourceCode"),
              "id": r.get("id"), "url": r.get("link"), "repeats": r.get("repeats"),
              "score": HS.stored_score(r, scores), "_source": f"{src}/items[{i}]"}
             for i, r in enumerate(kept)]
    return {**out, "ok": True, "count": len(items), **counts,
            "scored": sum(1 for i in items if i["score"]), "score_use": HS.USE, "scores_note": scores_note,
            "items": items}


def _stored_headline_scores(sym: str) -> tuple[dict, str | None]:
    """Scores the Mac's local model stored for a name, by headline id, and a
    note when they could not be read. For display only (headline_scores.USE)."""
    try:
        d = _get(f"/api/integrations/ibkr/news-scores/{sym}")
    except Exception as e:  # noqa: BLE001 — headlines are still worth returning unscored
        return {}, f"stored scores could not be read: {str(e)[:120]}"
    if not d.get("ok"):
        return {}, f"stored scores could not be read: {d.get('reason') or 'no reason given'}"
    return ({r["id"]: {"sentiment": r.get("sentiment"), "direction": r.get("direction"), "about": r.get("about"),
                       "material": r.get("material"), "themes": [t for t in str(r.get("themes") or "").split(",") if t],
                       "model": r.get("model"), "prompt": r.get("prompt"), "scored_at_utc": r.get("scoredAtUtc")}
             for r in d.get("items") or [] if r.get("id")}, None)


def get_ibkr_news_read_status() -> dict:
    """The Gateway headline read: the last run's outcome and whether a
    requested read is waiting."""
    try:
        d = _get("/api/integrations/ibkr/news-read")
    except Exception as e:  # noqa: BLE001
        return _err("get_ibkr_news_read_status", str(e))
    return {"_source": "live://ibkr/news-read", "fetched_at": _now_iso(), "ok": True,
            **_ibkr_news_read_view(d)}


def request_ibkr_news_read(now_utc: "datetime | None" = None) -> dict:
    """Ask for a fresh Gateway headline read. This only leaves a request: the
    owner's Mac picks it up within about two minutes, takes the PAPER login
    from the API for a few minutes, reads the candidate lists and reports.
    Mid-session it is allowed for a short read, but refused within 45 minutes
    of the US open or close and around timed jobs that need the API. Nothing is read from the live account and no order path is touched."""
    from ..cli.news_ibkr_gateway import read_block
    src = "live://ibkr/news-read"
    why = read_block(now_utc or datetime.now(timezone.utc), intraday=True)
    if why:
        return {"_source": src, "fetched_at": _now_iso(), "ok": False, "requested": False,
                "error": f"read not requested: {why}. Ask again after the window; "
                         f"the stored headlines stay readable with get_ibkr_headlines."}
    try:
        d = _post("/api/integrations/ibkr/news-read/request")
    except Exception as e:  # noqa: BLE001
        return _err("request_ibkr_news_read", str(e))
    return {"_source": src, "fetched_at": _now_iso(), "ok": True, "requested": True,
            "next": "the Mac polls every 2 minutes and a read takes about 3; call "
                    "get_ibkr_news_read_status until last_run.finished_at_utc is later "
                    "than requested_at_utc. If the Mac is off the request expires unread.",
            **_ibkr_news_read_view(d)}


def get_market_news(category: str = "general", limit: int = 20) -> dict:
    """Market-wide news through the TradePro API. `briefing` is the
    Briefing.com market column from IBKR, full text (NEWS_IBKR_V1); `top` is
    IBKR's top headlines; any other category is Finnhub's (general, forex,
    crypto, merger). A failed read returns ok=false with the reason, never an
    empty list."""
    cat = (category or "general").strip().lower()
    if cat in ("briefing", "top"):
        src = f"live://market_news/{cat}"
        try:
            d = _get("/api/integrations/ibkr/market-news", params={"category": cat, "limit": max(1, min(limit, 100))})
        except Exception as e:  # noqa: BLE001
            return _err("get_market_news", str(e), category=cat)
        if not d.get("ok"):
            return {"_source": src, "fetched_at": _now_iso(), "ok": False, "category": cat, "items": [],
                    "error": f"IBKR {cat} could not be read — this is NOT 'no news': {d.get('reason') or 'no reason given'}"}
        if cat == "briefing":
            return {"_source": src, "fetched_at": _now_iso(), "ok": True, "category": cat,
                    "source_label": "IBKR · " + (d.get("provider") or "Briefing.com"), "source_code": d.get("sourceCode"),
                    "title": d.get("title"), "published_at": d.get("publishedAt"), "text": d.get("text"),
                    "route": d.get("route"), "read_at_utc": d.get("readAtUtc"),
                    # A stored column says so first: it is not the current one.
                    "note": d.get("note") or (None if d.get("publishedAt") else "IBKR sent no time with this column; read the first line for its date")}
        items = [{"headline": r.get("headline"), "source": r.get("provider") or r.get("sourceCode"),
                  "source_code": r.get("sourceCode"), "source_label": "IBKR · " + (r.get("provider") or r.get("sourceCode") or "source not named"),
                  "id": r.get("id"), "url": r.get("link"), "related": r.get("symbol"), "published_at": r.get("publishedAt"),
                  "_source": f"{src}/items[{i}]"} for i, r in enumerate(d.get("items") or [])]
        return {"_source": src, "fetched_at": _now_iso(), "ok": True, "category": cat, "count": len(items), "items": items}
    try:
        d = _get("/api/integrations/finnhub/market-news", params={"category": category})
    except Exception as e:  # noqa: BLE001
        return _err("get_market_news", str(e), category=category)
    if d.get("error"):
        return {"_source": f"live://market_news/{category}", "fetched_at": _now_iso(),
                "ok": False, "items": [],
                "error": f"market news could not be read — this is NOT 'no news': {d['error']}"}
    items = []
    for i, row in enumerate((d.get("items") or [])[:max(1, min(limit, 100))]):
        ts = row.get("datetime")
        items.append({"headline": row.get("headline"), "summary": row.get("summary"),
                      "source": row.get("source"), "url": row.get("url"),
                      "related": row.get("related"),
                      "published_at": (datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
                                       if ts else None),
                      "_source": f"live://market_news/{category}/items[{i}]"})
    return {"_source": f"live://market_news/{category}", "fetched_at": _now_iso(),
            "ok": True, "category": category, "count": len(items), "items": items}


def get_regime_history(universe: str, symbol: str, strategy: str | None = None) -> dict:
    """Per-historical-regime stats for one (symbol, strategy) cell.
    Pulls from the cached comparator output rather than re-running —
    fastest answer to 'how did this survive 2008?'."""
    if not universe or not symbol:
        return _err("get_regime_history", "universe and symbol are required")
    try:
        data = _get("/api/compare/latest", params={"universe": universe})
    except Exception as e:  # noqa: BLE001
        return _err("get_regime_history", str(e),
                    universe=universe, symbol=symbol)
    rows = data.get("payload", {}).get("rows", []) or []
    # Pick the matching row by symbol + (optionally) strategy. If no
    # strategy is specified, pick the best-Sharpe strategy for this
    # symbol — not the comparator's overall rank, which can favour
    # buy_and_hold on universe-level momentum metrics (Bug #15). The
    # regime question is "which strategy survived the bad periods best?"
    # — that's a per-symbol Sharpe answer, not a universe rank.
    matching = [r for r in rows if r.get("symbol") == symbol]
    if strategy:
        matching = [r for r in matching if r.get("strategy") == strategy]
    if not matching:
        return _err("get_regime_history",
                    f"no row for symbol={symbol} strategy={strategy} in {universe}")

    def _sharpe(r: dict) -> float:
        s = (r.get("stats") or {}).get("sharpe")
        try:
            return float(s) if s is not None else float("-inf")
        except (TypeError, ValueError):
            return float("-inf")

    if not strategy:
        matching.sort(key=_sharpe, reverse=True)
    row = matching[0]
    return {
        "_source": f"tradepro://compare/{universe}/best/{symbol}/regimes",
        "fetched_at": _now_iso(),
        "universe": universe,
        "symbol": symbol,
        "strategy_used": row.get("strategy"),
        "regimes": row.get("regimes", []),
        "stats": row.get("stats", {}),
    }


def get_strategy_leaderboard(
    universe: str,
    symbol: str,
    metric: str = "sharpe",
) -> dict:
    """Ranked per-strategy leaderboard for one symbol.

    Answers "which strategy is doing best on AVGO?" directly — sorts
    every strategy with a row for ``symbol`` in ``universe`` by
    ``metric`` (default ``sharpe``) and projects the columns a human
    would scan: action today, position state, the backtest stats, and
    a delta vs the buy-and-hold null model.

    The ``action_label`` field collapses ``current_action`` +
    ``in_position`` into one of BUY / SELL / HOLD-IN / HOLD-OUT so the
    LLM has a single value to reason with — same vocabulary the
    Backtest page header uses post-2026-05-18.

    Metrics: ``sharpe`` (default), ``cagr_pct``, ``max_drawdown_pct``.
    For drawdown, smaller (less negative) is better — the ranking
    treats it as an absolute value for the sort.

    Cite an entry as
    ``tradepro://compare/<universe>/leaderboard/<symbol>/strategies[<i>]``.
    """
    if not universe or not symbol:
        return _err("get_strategy_leaderboard",
                    "universe and symbol are required")
    if metric not in ("sharpe", "cagr_pct", "max_drawdown_pct"):
        return _err("get_strategy_leaderboard",
                    f"unsupported metric {metric!r}; use sharpe | cagr_pct | max_drawdown_pct")
    try:
        data = _get("/api/compare/latest", params={"universe": universe})
    except ApiUnreachable as e:
        return _unreachable_envelope(
            "get_strategy_leaderboard", e,
            universe=universe, symbol=symbol, strategies=[])
    except Exception as e:  # noqa: BLE001
        return _err("get_strategy_leaderboard", str(e),
                    universe=universe, symbol=symbol)

    rows = data.get("payload", {}).get("rows", []) or []
    matching = [r for r in rows if r.get("symbol") == symbol]
    if not matching:
        return _err("get_strategy_leaderboard",
                    f"no rows for symbol={symbol} in {universe}",
                    universe=universe, symbol=symbol)

    def _metric(r: dict) -> float:
        s = (r.get("stats") or {}).get(metric)
        try:
            v = float(s) if s is not None else None
        except (TypeError, ValueError):
            return float("-inf")
        if v is None:
            return float("-inf")
        # For drawdown, less-negative is better — sort by absolute
        # distance from zero (descending = "best first").
        if metric == "max_drawdown_pct":
            return -abs(v)
        return v

    def _action_label(r: dict) -> str:
        action = (r.get("current_action") or "HOLD").upper()
        if action == "HOLD":
            return "HOLD-IN" if r.get("in_position") else "HOLD-OUT"
        return action

    # Find the buy_and_hold null model for this symbol so each row
    # can show its sharpe delta vs the do-nothing baseline.
    bh_row = next((r for r in matching if r.get("strategy") == "buy_and_hold"), None)
    bh_sharpe = ((bh_row or {}).get("stats") or {}).get("sharpe")

    matching.sort(key=_metric, reverse=True)
    # Pull the first row's factor / exclusion metadata; the compare
    # engine writes the same values to every row of a given symbol.
    first = matching[0] if matching else {}
    factor_type = first.get("factor_type")
    excluded_strategies = first.get("consensus_excluded_strategies") or []
    leaderboard = []
    for i, r in enumerate(matching):
        stats = r.get("stats") or {}
        sharpe = stats.get("sharpe")
        delta_vs_bh = None
        if sharpe is not None and bh_sharpe is not None:
            try:
                delta_vs_bh = round(float(sharpe) - float(bh_sharpe), 3)
            except (TypeError, ValueError):
                delta_vs_bh = None
        leaderboard.append({
            "_source": (
                f"tradepro://compare/{universe}/leaderboard/{symbol}"
                f"/strategies[{i}]"
            ),
            "rank": i + 1,
            "strategy": r.get("strategy"),
            "strategy_label": r.get("strategy_label"),
            "action": r.get("current_action"),
            "in_position": bool(r.get("in_position")),
            "action_label": _action_label(r),
            "position_since": r.get("position_since"),
            "sharpe": _safe_num(sharpe),
            "cagr_pct": _safe_num(stats.get("cagr_pct")),
            "max_drawdown_pct": _safe_num(stats.get("max_drawdown_pct")),
            "win_rate": _safe_num(stats.get("win_rate")),
            "delta_vs_buy_and_hold": delta_vs_bh,
            "is_top": i == 0,
            "is_baseline": r.get("strategy") == "buy_and_hold",
            # Phase 6.5 instrument-strategy fit. When True, this
            # strategy was excluded from the consensus count for
            # structural-incompatibility reasons (e.g. RSI MR on
            # a momentum-factor ETF). The Sharpe is still valid as
            # backtest history; it just shouldn't influence "should
            # I buy today?".
            "excluded_for_fit": bool(r.get("excluded_for_fit")),
            "excluded_reason": r.get("excluded_reason"),
        })
    return {
        "_source": f"tradepro://compare/{universe}/leaderboard/{symbol}",
        "fetched_at": _now_iso(),
        "universe": universe,
        "symbol": symbol,
        "metric": metric,
        "factor_type": factor_type,
        "incompatible_strategies": list(excluded_strategies),
        "buy_and_hold_sharpe": _safe_num(bh_sharpe),
        "strategies": leaderboard,
    }


def get_instrument_fit(symbol: str) -> dict:
    """Instrument classification + which strategies suit this symbol.

    Returns the symbol's factor classification (momentum / value /
    quality / low_vol / broad_equity / bond / commodity / crypto /
    single_stock / ...) and the list of TradePro strategies that are
    structurally incompatible with that classification. The MTUM /
    RSI-mean-reversion contradiction is the canonical example —
    elevated RSI is what a momentum ETF is *designed* to have, so
    the mean-reversion strategy produces structurally-wrong SELL
    signals on MTUM regardless of its Sharpe on backtest.

    Call this before recommending or excluding a strategy on a
    specific symbol — the consensus engine already uses this to
    filter incompatible votes, but the user-facing answer should
    explain *why* a strategy was suppressed. Cite the classification
    as ``tradepro://instruments/<symbol>/factor_type``.
    """
    if not symbol:
        return _err("get_instrument_fit", "symbol is required")
    from ..factor_types import (
        factor_type_for, incompatible_strategies_for,
        STRATEGIES, INCOMPATIBLE_STRATEGIES,
    )
    ft = factor_type_for(symbol)
    incompatible = incompatible_strategies_for(symbol)
    compatible = tuple(s for s in STRATEGIES if s not in incompatible)
    # Human-readable rationale for the classification.
    reason = {
        "momentum": "Tracks an MSCI Momentum index — holds assets with elevated RSI by construction. Mean-reversion strategies see this as 'overbought' but the asset is doing exactly what it's designed to do.",
        "value": "Tilts toward low PE / cheap fundamentals. Trend strategies are slow but not structurally wrong — value plays can underperform momentum-followers in a momentum regime.",
        "quality": "Diversified high-ROE / low-debt names. Broad strategy fit.",
        "low_vol": "Min-vol construction means the std-dev is bounded by design. Breakout strategies (Donchian, Ichimoku) need volatility to fire meaningfully and tend to false-start on these.",
        "size": "Small-cap tilt — vol is higher and trends/reversions both happen. Broad strategy fit.",
        "growth": "High-growth tech / momentum-adjacent. Broad strategy fit (lean trend-following).",
        "broad_equity": "Market-cap weighted; no factor tilt within. The bread-and-butter case where every strategy is appropriate.",
        "broad_sector": "Sector concentration without a factor tilt within. Broad strategy fit.",
        "country": "Region / country exposure. Broad strategy fit.",
        "bond": "Fixed-income instrument. Donchian breakouts fire rarely on bonds (price tightly bounded by duration / coupon math) and RSI-MR fires on a different timescale than yield moves.",
        "commodity": "Real assets — can trend (oil) or chop (gold). Broad strategy fit; pick by recent regime.",
        "currency_pair": "FX — generally mean-reverting but with regime shifts. Broad strategy fit.",
        "crypto": "Extreme volatility breaks mean-reversion thresholds; 'oversold' RSI readings persist for weeks without the reversion that mean-reversion strategies require.",
        "single_stock": "Individual equity — depends on the stock's regime. Default to broad strategy fit.",
        "unclassified": "Not in the classification table. All strategies vote by default.",
    }.get(ft, "")
    return {
        "_source": f"tradepro://instruments/{symbol}/factor_type",
        "fetched_at": _now_iso(),
        "symbol": symbol,
        "factor_type": ft,
        "classification_reason": reason,
        "compatible_strategies": list(compatible),
        "incompatible_strategies": list(incompatible),
        "incompatibility_table_size": len(INCOMPATIBLE_STRATEGIES),
    }


def get_portfolio() -> dict:
    """User's open Trading 212 positions with computed unrealised
    P&L per row + cross-reference to today's compare verdict.

    Off when Trading 212 isn't configured — returns
    {ok: true, enabled: false, positions: []} so the LLM can
    cleanly say "T212 isn't wired" without needing to handle a
    network error.

    Each position carries:
      ticker / yahooSymbol / instrumentName / currency / isin
      quantity / averagePricePaid / currentPrice
      unrealisedPct / unrealisedAbs / createdAt

    The yahooSymbol field bridges to the cached compare rows so
    follow-up calls can pull today's bucket / swing score for the
    same symbol via get_compare or evaluate_symbols.
    """
    try:
        # fresh=true: an agent cross-checking the desk must not be answered
        # from the same cache the desk itself reads.
        data = _get("/api/integrations/trading212/positions",
                    params={"fresh": "true"})
    except ApiUnreachable as e:
        return _unreachable_envelope("get_portfolio", e)
    except Exception as e:  # noqa: BLE001
        return _err("get_portfolio", str(e))
    enabled = bool(data.get("enabled"))
    positions = data.get("positions") or []
    return {
        # fresh-exempt: provenance label, not a request.
        "_source": f"{_api_base()}/api/integrations/trading212/positions",
        "fetched_at": _now_iso(),
        "ok": True,
        "enabled": enabled,
        "message": data.get("message"),
        "positionCount": data.get("positionCount", len(positions)),
        "positions": positions,
        "fetchedAtUtc": data.get("fetchedAtUtc"),
    }


def get_portfolio_status() -> dict:
    """Trading 212 connection health probe — confirms the API key
    pair reaches the broker. Useful diagnostic before get_portfolio
    when positions look unexpected.

    Returns: {configured, mode (demo|live|disabled), reachable,
    authenticated, detail, rateLimitRemaining}.
    """
    try:
        data = _get("/api/integrations/trading212/status")
    except ApiUnreachable as e:
        return _unreachable_envelope("get_portfolio_status", e)
    except Exception as e:  # noqa: BLE001
        return _err("get_portfolio_status", str(e))
    return {
        "_source": f"{_api_base()}/api/integrations/trading212/status",
        "fetched_at": _now_iso(),
        "ok": True,
        **data,
    }


def get_portfolio_signals(horizon: str = "1y") -> dict:
    """Per-position BUY_MORE / HOLD / TRIM recommendation across the
    user's T212 portfolio.

    Combines `get_portfolio` (positions) with the cached compare
    payload (per-symbol bucket + swing score + market_state) and
    runs `analyse_holding` per position. The same engine the email
    digest and dashboard use, so all three surfaces hand out
    identical advice.

    Args:
        horizon: One of "6mo" / "1y" / "3y" / "5y". Picks the
            threshold profile — 6mo reacts fastest, 5y rides through
            short-term noise. Default "1y" matches the dashboard.

    Returns: list of recommendations with action, narrative, evidence,
    and (for BUY_MORE) the new average cost basis after an equal
    tranche.
    """
    from ..holdings import HORIZON_PROFILES, analyse_holding

    if horizon not in HORIZON_PROFILES:
        return _err(
            "get_portfolio_signals",
            f"unknown horizon {horizon!r}; valid: "
            f"{sorted(HORIZON_PROFILES.keys())}",
        )

    # Pull positions first — without them there's nothing to score.
    portfolio = get_portfolio()
    if not portfolio.get("ok") or not portfolio.get("enabled"):
        return {
            "_source": "get_portfolio_signals",
            "fetched_at": _now_iso(),
            "ok": True,
            "enabled": portfolio.get("enabled", False),
            "message": portfolio.get("message")
                or "Trading 212 not configured — set Trading212__Mode + ApiKey.",
            "horizon": horizon,
            "recommendations": [],
        }
    positions = portfolio.get("positions") or []
    if not positions:
        return {
            "_source": "get_portfolio_signals",
            "fetched_at": _now_iso(),
            "ok": True,
            "enabled": True,
            "horizon": horizon,
            "recommendations": [],
            "message": "No open positions in your T212 account.",
        }

    # Collect every cached compare row across universes — same logic
    # the dashboard uses. Best-rank wins per symbol. Fetched in
    # parallel because Claude Desktop's per-tool timeout doesn't
    # tolerate N serial round-trips when N gets to 5+ universes.
    from concurrent.futures import ThreadPoolExecutor, as_completed

    universes_envelope = list_universes()
    universes = universes_envelope.get("universes") or []
    universe_names = [
        (u.get("universe") if isinstance(u, dict) else u)
        for u in universes
    ]
    universe_names = [n for n in universe_names if n]

    def _fetch_one(name: str):
        try:
            return name, _get("/api/compare/latest", params={"universe": name})
        except Exception:  # noqa: BLE001
            return name, None

    verdict_by_symbol: dict[str, dict] = {}
    if universe_names:
        with ThreadPoolExecutor(max_workers=min(8, len(universe_names))) as ex:
            futures = [ex.submit(_fetch_one, n) for n in universe_names]
            for fut in as_completed(futures):
                _, payload_env = fut.result()
                rows = ((payload_env or {}).get("payload") or {}).get("rows") or []
                for r in rows:
                    sym = (r.get("symbol") or "").upper()
                    if not sym:
                        continue
                    existing = verdict_by_symbol.get(sym)
                    if not existing or (r.get("rank") or 1e9) < (existing.get("rank") or 1e9):
                        verdict_by_symbol[sym] = r

    recommendations = []
    for p in positions:
        yahoo = (p.get("yahooSymbol") or p.get("ticker") or "").upper()
        row = verdict_by_symbol.get(yahoo)
        rec = analyse_holding(p, row, horizon=horizon)
        recommendations.append({
            **rec.to_dict(),
            "yahooSymbol": yahoo,
            "ticker": p.get("ticker"),
            "instrumentName": p.get("instrumentName"),
            "currency": p.get("currency"),
            "quantity": p.get("quantity"),
            "averagePricePaid": p.get("averagePricePaid"),
            "currentPrice": p.get("currentPrice"),
            "unrealisedPct": p.get("unrealisedPct"),
            "unrealisedAbs": p.get("unrealisedAbs"),
            "today_bucket": (row or {}).get("bucket"),
            "today_swing_score": ((row or {}).get("swing_score") or {}).get("total"),
        })

    # Sort to match the dashboard / email digest ordering: TRIM →
    # BUY_MORE → HOLD, then by |P&L %| desc.
    priority = {"TRIM": 0, "BUY_MORE": 1, "HOLD": 2}
    recommendations.sort(
        key=lambda r: (
            priority.get(r["action"], 9),
            -abs(float(r.get("unrealisedPct") or 0.0)),
        ),
    )

    counts = {a: 0 for a in ("BUY_MORE", "HOLD", "TRIM")}
    for r in recommendations:
        counts[r["action"]] = counts.get(r["action"], 0) + 1

    return {
        "_source": "get_portfolio_signals",
        "fetched_at": _now_iso(),
        "ok": True,
        "enabled": True,
        "horizon": horizon,
        "counts": counts,
        "recommendations": recommendations,
    }


def get_hypothetical_return(
    symbol: str,
    from_date: str,
    to_date: str | None = None,
    quantity: float | None = None,
) -> dict:
    """Answers "if I'd bought ``symbol`` on ``from_date``, what would
    my return be as of ``to_date`` (default: today)?".

    Uses split-adjusted closes from the TradePro candles endpoint, so
    a stock that 4-for-1 split between the buy and sell dates produces
    the right number — total return reflects the position you'd
    actually hold today, not the headline price.

    Inputs:
        symbol     — ticker (e.g. AAPL, VOO, BARC.L, VWRP.L)
        from_date  — YYYY-MM-DD; if the market was closed that day,
                     the first trading day at or after this date is
                     used (and the response says so).
        to_date    — YYYY-MM-DD or None for "today's most recent close"
        quantity   — optional number of shares to also report a dollar
                     return on. Omit for percent-only.

    Returns: buy/sell prices, total return %, total dollar return (if
    quantity given), peak/trough between the two dates, max drawdown,
    annualised return (when the holding period is >= 30 days).

    Cite as ``tradepro://hypothetical/<symbol>/<from>/<to>``.
    """
    if not symbol or not from_date:
        return _err("get_hypothetical_return", "symbol and from_date are required")
    try:
        candles_resp = _get("/api/marketdata/candles", params={
            "symbol": symbol,
            "from": from_date,
            "to": to_date or _now_iso()[:10],
            "interval": "1d",
        })
    except ApiUnreachable as e:
        return _unreachable_envelope("get_hypothetical_return", e,
                                     symbol=symbol, from_date=from_date)
    except Exception as e:  # noqa: BLE001
        return _err("get_hypothetical_return", str(e),
                    symbol=symbol, from_date=from_date)

    candles = candles_resp.get("candles") or []
    if not candles:
        return _err("get_hypothetical_return",
                    f"no candles for {symbol} between {from_date} and {to_date or 'today'} "
                    f"— check the symbol spelling and the date range",
                    symbol=symbol, from_date=from_date, to_date=to_date)

    # Find first trading day on/after from_date, and last on/before to_date.
    # We use adjOrClose throughout (split + dividend adjusted) so the math
    # is total-return correct.
    def _close(c: dict) -> float | None:
        v = c.get("adjOrClose") or c.get("adjustedClose") or c.get("close")
        try:
            return float(v) if v is not None else None
        except (TypeError, ValueError):
            return None

    first = candles[0]
    last = candles[-1]
    buy_price = _close(first)
    sell_price = _close(last)
    if buy_price is None or sell_price is None or buy_price <= 0:
        return _err("get_hypothetical_return",
                    "candles present but no usable adjusted close found",
                    symbol=symbol)

    return_pct = round(((sell_price / buy_price) - 1.0) * 100, 3)

    # Holding-period stats: peak, trough, max drawdown from peak to
    # subsequent trough. Useful for "how much pain along the way" —
    # a +30% return with -25% mid-period drawdown is a different
    # experience than +30% in a straight line.
    closes = [_close(c) for c in candles if _close(c) is not None]
    peak_idx = 0
    peak = closes[0]
    max_dd_pct = 0.0
    for i, c in enumerate(closes):
        if c > peak:
            peak = c
            peak_idx = i
        elif peak > 0:
            dd = (c / peak - 1.0) * 100
            if dd < max_dd_pct:
                max_dd_pct = dd
    peak_val = max(closes)
    trough_val = min(closes)

    # Annualise when the window is long enough to be meaningful.
    from datetime import datetime
    fmt = "%Y-%m-%dT%H:%M:%S%z"
    first_ts = first.get("timestamp")
    last_ts = last.get("timestamp")
    days_held = None
    annualised_return_pct = None
    try:
        if first_ts and last_ts:
            d0 = datetime.fromisoformat(first_ts.replace("Z", "+00:00"))
            d1 = datetime.fromisoformat(last_ts.replace("Z", "+00:00"))
            days_held = max(1, (d1 - d0).days)
            if days_held >= 30:
                years = days_held / 365.25
                annualised_return_pct = round(
                    ((sell_price / buy_price) ** (1.0 / years) - 1.0) * 100, 3)
    except Exception:  # noqa: BLE001
        days_held = None

    qty_return = None
    if quantity is not None:
        try:
            qty = float(quantity)
            qty_return = round((sell_price - buy_price) * qty, 2)
        except (TypeError, ValueError):
            qty_return = None

    return {
        "_source": f"tradepro://hypothetical/{symbol}/{from_date}/{to_date or 'today'}",
        "fetched_at": _now_iso(),
        "ok": True,
        "symbol": symbol,
        "from_date": from_date,
        "to_date": to_date,
        "first_trading_day": first.get("timestamp"),
        "last_trading_day": last.get("timestamp"),
        "days_held": days_held,
        "buy_price": round(buy_price, 4),
        "sell_price": round(sell_price, 4),
        "return_pct": return_pct,
        "annualised_return_pct": annualised_return_pct,
        "peak_close": round(peak_val, 4),
        "trough_close": round(trough_val, 4),
        "max_drawdown_pct": round(max_dd_pct, 3),
        "quantity": quantity,
        "dollar_return": qty_return,
        "adjustment_note": (
            "Prices are split + dividend adjusted (adjOrClose). A 4-for-1 split "
            "between buy and sell dates is already baked in — return reflects "
            "the position you'd hold today, not the headline price."
        ),
    }


def get_horizon_signals(symbol: str) -> dict:
    """Three independent horizon verdicts (swing / long-term / passive)
    for a single symbol — TRADEPRO-SPEC-001 §6.3.

    Looks up the symbol's most-recent compare row across cached
    universes (best-rank wins, same as the dashboard) and runs
    `classify_horizons` on it. Returns each horizon's signal grade
    (BUY / WATCH / AVOID / N/A), 0-8 score, reasons list, optional
    entry note, plus the `range_pct` percentile.

    When the symbol isn't in any cached universe, falls back to a
    fresh on-demand evaluate via the existing `evaluate_symbols`
    pathway so the tool can still answer for one-offs.

    Target: returns in <2s per spec acceptance criterion.
    """
    if not symbol or not symbol.strip():
        return _err("get_horizon_signals", "symbol is required")
    sym_u = symbol.strip().upper()

    # Walk cached universes for the best-rank row. Reuses the same
    # logic get_portfolio_signals uses — single source of truth.
    from concurrent.futures import ThreadPoolExecutor, as_completed
    universes_envelope = list_universes()
    universes = universes_envelope.get("universes") or []
    universe_names = [
        (u.get("universe") if isinstance(u, dict) else u)
        for u in universes
    ]
    universe_names = [n for n in universe_names if n]

    def _fetch(name: str):
        try:
            return _get("/api/compare/latest", params={"universe": name})
        except Exception:  # noqa: BLE001
            return None

    best_row: dict | None = None
    best_rank = 1e9
    found_universe: str | None = None
    if universe_names:
        with ThreadPoolExecutor(max_workers=min(8, len(universe_names))) as ex:
            future_to_name = {
                ex.submit(_fetch, n): n for n in universe_names
            }
            for fut in as_completed(future_to_name):
                payload_env = fut.result()
                rows = ((payload_env or {}).get("payload") or {}).get("rows") or []
                for r in rows:
                    if (r.get("symbol") or "").upper() != sym_u:
                        continue
                    rank = r.get("rank") or 1e9
                    if rank < best_rank:
                        best_rank = rank
                        best_row = r
                        found_universe = future_to_name[fut]

    if best_row is None:
        return {
            "_source": "get_horizon_signals",
            "fetched_at": _now_iso(),
            "ok": True,
            "symbol": sym_u,
            "in_cache": False,
            "message": (
                f"{sym_u} isn't in any cached universe. Run "
                f"evaluate_symbols([\"{sym_u}\"]) for an ad-hoc verdict, "
                f"then re-call this tool."
            ),
            "horizons": None,
        }

    # Use the row's existing horizon_classification field when the
    # comparator already attached one — saves a recompute. Fall back
    # to live classification when running against an old cache.
    payload: dict
    if best_row.get("horizon_classification"):
        payload = best_row["horizon_classification"]
    else:
        from ..horizons import classify_horizons
        payload = classify_horizons(best_row).to_dict()

    return {
        "_source": "get_horizon_signals",
        "fetched_at": _now_iso(),
        "ok": True,
        "symbol": sym_u,
        "in_cache": True,
        "universe": found_universe,
        "rank_in_universe": best_row.get("rank"),
        "today_bucket": best_row.get("bucket"),
        "today_swing_score": (best_row.get("swing_score") or {}).get("total"),
        "horizons": payload,
    }


def search_t212_instruments(query: str, limit: int = 10) -> dict:
    """Search the cached Trading 212 instruments registry by ticker /
    short-name / full-name. Used to verify whether a symbol is
    actually tradeable in the user's T212 account before recommending
    it. Off when T212 isn't configured."""
    if not query or not query.strip():
        return _err("search_t212_instruments", "query is required")
    try:
        data = _get(
            "/api/integrations/trading212/instruments",
            params={"q": query.strip(), "limit": max(1, min(int(limit), 50))},
        )
    except ApiUnreachable as e:
        return _unreachable_envelope("search_t212_instruments", e, query=query)
    except Exception as e:  # noqa: BLE001
        return _err("search_t212_instruments", str(e), query=query)
    return {
        "_source": f"{_api_base()}/api/integrations/trading212/instruments",
        "fetched_at": _now_iso(),
        "ok": True,
        "query": query,
        **data,
    }


def get_health() -> dict:
    """API, deployed build and database. The Mac worker is retired; data
    freshness is get_data_readiness, not this."""
    try:
        return {
            "_source": f"{_api_base()}/health/details",
            "fetched_at": _now_iso(),
            "ok": True,
            "data": _get("/health/details"),
        }
    except ApiUnreachable as e:
        return _unreachable_envelope("get_health", e)
    except Exception as e:  # noqa: BLE001
        return _err("get_health", str(e))


def get_process_status(days: int = 7) -> dict:
    """Every process that writes the run log, one row each: host, last run,
    its status and message, last clean run, and runs not ok in 24 hours.
    Rows that are not ok come first. Nightly steps appear as process
    'harvest-daily' with the step as `kind`. A process that stopped writing
    drops out after `days`: absence is not shown here."""
    try:
        d = _get("/api/run-log/status", params={"days": max(1, min(int(days or 7), 30))})
        rows = d.get("rows") or []
        bad = [r for r in rows if r.get("status") != "ok"]
        return {"_source": f"{_api_base()}/api/run-log/status", "fetched_at": _now_iso(), "ok": True,
                "headline": (f"{len(bad)} of {len(rows)} processes not ok on their last run: "
                             + ", ".join(sorted({f"{r['process']}/{r['kind']}" for r in bad}))
                             if bad else f"all {len(rows)} processes ok on their last run"),
                "data": d}
    except ApiUnreachable as e:
        return _unreachable_envelope("get_process_status", e)
    except Exception as e:  # noqa: BLE001
        return _err("get_process_status", str(e))


def dark_spells(rows: list[dict]) -> list[dict]:
    """Health-check rows (any order) → dark spells, oldest first. A check is dark when it is
    not ok and its message says no price was served. Pure."""
    def at(r):
        return str(r.get("finished_at_utc") or r.get("created_at_utc") or "")
    checks = sorted((r for r in rows if r.get("kind") == "probe" and at(r)), key=at)
    spells, cur, last_ok = [], None, None
    for r in checks:
        st = r.get("status")
        dark = st != "ok" and "dark" in f"{r.get('error')} {r.get('summary')}".lower()
        if dark:
            if cur is None:
                cur = {"last_ok_before_utc": last_ok, "first_dark_check_utc": at(r), "checks_dark": 0, "checks_failed_another_way": 0,
                       "reason": str(r.get("error") or "")[:160]}
            cur["checks_dark"] += 1
            cur["last_dark_check_utc"] = at(r)
        elif st in ("ok", "closed"):
            # Only a good check, or the market closing, ends a spell: a check that failed some
            # other way in the middle (a sign-in error) says nothing about prices being back.
            if cur is not None:
                cur["first_ok_after_utc"] = at(r) if st == "ok" else None
                cur["ended_by"] = "a good check" if st == "ok" else "the market closing: still dark at the last check of the session"
                spells.append(cur)
                cur = None
            if st == "ok":
                last_ok = at(r)
        elif cur is not None:
            cur["checks_failed_another_way"] += 1
    if cur is not None:
        cur["first_ok_after_utc"], cur["ended_by"] = None, "still dark at the last check"
        spells.append(cur)
    for s in spells:
        from datetime import datetime
        a = datetime.fromisoformat(s["first_dark_check_utc"].replace("Z", "+00:00"))
        b = datetime.fromisoformat((s["first_ok_after_utc"] or s["last_dark_check_utc"]).replace("Z", "+00:00"))
        s["minutes_at_least"] = round((b - a).total_seconds() / 60)
    return spells


def ibkr_feed_dark_spells(days: int = 7) -> dict:
    """Dark spells of the IBKR paper feed from the health check's run log."""
    from collections import Counter
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo
    try:
        days = max(1, min(int(days or 7), 10))
        d = _get("/api/run-log/recent", params={"process": "ibkr-health", "limit": 1000})
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        rows = [r for r in d.get("rows") or [] if str(r.get("finished_at_utc") or r.get("created_at_utc") or "") >= since[:19]]
        spells = dark_spells(rows)
        ny = ZoneInfo("America/New_York")
        by_hour, dark_by_hour = Counter(), Counter()
        for r in rows:
            if r.get("kind") != "probe":
                continue
            h = datetime.fromisoformat(str(r.get("finished_at_utc") or r.get("created_at_utc")).replace("Z", "+00:00")).astimezone(ny).hour
            by_hour[h] += 1
            if r.get("status") != "ok" and "dark" in f"{r.get('error')} {r.get('summary')}".lower():
                dark_by_hour[h] += 1
        n, n_dark = sum(by_hour.values()), sum(dark_by_hour.values())
        return {"_source": f"{_api_base()}/api/run-log/recent?process=ibkr-health", "fetched_at": _now_iso(), "ok": True,
                "headline": f"{len(spells)} dark spells in {days} days: {n_dark} of {n} health checks served no price",
                "days": days, "checks": n, "checks_dark": n_dark, "spells": spells,
                "dark_share_by_new_york_hour": {f"{h:02d}:00": f"{dark_by_hour[h]} of {by_hour[h]}" for h in sorted(by_hour) if dark_by_hour[h]},
                "how_to_read": ["The check runs every 15 minutes, so each time is a bound: a spell began between last_ok_before_utc and "
                                "first_dark_check_utc and ended between last_dark_check_utc and first_ok_after_utc.",
                                "The cause is not recorded here. Compare the spells with when the live IBKR login, or any other program "
                                "on the paper login, was in use."]}
    except ApiUnreachable as e:
        return _unreachable_envelope("ibkr_feed_dark_spells", e)
    except Exception as e:  # noqa: BLE001
        return _err("ibkr_feed_dark_spells", str(e)[:200])


def get_strategy_trades(book: str = "", date_from: str = "", date_to: str = "", forward: bool = True,
                        by: str = "spy_state", filters: str = "", rows: int = 50) -> dict:
    """The one trade log for every recorded strategy (SHADOW_BOOKS_V1_TRADE_LOG):
    each trade with the market, sector and stock conditions at its signal session
    (EVALUATION_CONDITIONS_V2). No orders. `summary` gives, per book, the whole
    record and one cell per value of the label `by` (market_trend, volatility,
    day_type, sector_selloff, spy_state, spy_vol_third, sector_trend, atr_third,
    stock_trend, earnings_near), or `by="gate_on"`: the entry gate of
    GATED_DIP_PAPER_V1 (SPY trending with medium or high volatility at the
    session BEFORE the signal; `gate_date` on each row is that session), cells
    on / off / not set, filled for the swing and swing_5_session books only. A cell under 30 closed trades shows a count
    only; signal dates are shown beside trades because one day's trades are
    close to one event. `forward` true (default) is trades signalled after the
    rule was frozen AND the log started (22 Dec 2026); false is history; the two
    are never added together. `filters` is "label=value,label=value". A strong
    cell is a lead to name at the monthly review, not proof; a book that fails
    overall is not rescued by its best cell. Books: swing, swing_5_session (the swing trades with a 5-session limit, see get_swing_exit_pairs), pullback,
    relative_drop, rule7_breakout (both sides) and rule2_gap_short (intraday,
    labelled from the session before), downtrend_short (FAILED ITS BACKTEST;
    recorded as the one bearish daily book), rotation, rotation_defensive,
    playbook_fast, playbook_trend, desk_verdict. Not yet written:
    sector_washout (no basket has opened) and put-spread results (none closed)."""
    from .. import strategy_trades as ST
    if by not in ST.TEXT_LABELS + ("gate_on",):
        return _err("get_strategy_trades", f"`by` must be one of {', '.join(ST.TEXT_LABELS + ('gate_on',))}")
    params: dict = {"forward": "true" if forward else "false", "limit": 20000}
    if book.strip():
        params["book"] = book.strip()
    if date_from.strip():
        params["from"] = date_from.strip()
    if date_to.strip():
        params["to"] = date_to.strip()
    for part in [x for x in filters.split(",") if x.strip()]:
        k, sep, v = part.partition("=")
        if not sep or k.strip() not in ST.TEXT_LABELS + ("status", "side", "kind", "symbol"):
            return _err("get_strategy_trades", f"filter {part!r} is not label=value on a known label")
        params[k.strip()] = v.strip()
    try:
        d = _get("/api/strategy-trades", params=params)
    except ApiUnreachable as e:
        return _unreachable_envelope("get_strategy_trades", e)
    except Exception as e:  # noqa: BLE001
        return _err("get_strategy_trades", str(e))
    got = d.get("rows") or []
    books = d.get("books") or []
    n = max(0, min(int(rows or 0), 500))
    return {"_source": f"{_api_base()}/api/strategy-trades", "fetched_at": _now_iso(), "ok": True,
            "headline": (f"{len(got)} {'forward' if forward else 'history'} trade(s)" + (f" in {book}" if book.strip() else "")
                         + (f"; the log holds {sum(int(b.get('trades') or 0) for b in books)} trades in {len(books)} book(s)"
                            if books else "; the log holds no trades yet (first written by the nightly run)")),
            "set": "forward" if forward else "history", "by": by, "min_cell": ST.MIN_CELL,
            "summary": ST.summary(got, by), "books": books,
            "revisions": d.get("revisions") or [],
            "rows": got[-n:] if n else [], "rows_shown": min(n, len(got)), "rows_total": len(got),
            "placed_orders": 0}


def get_swing_exit_pairs(forward: bool = True) -> dict:
    """The swing book's trades under two exits, in pairs (GATED_DIP_PAPER_V1 section
    5b). Each swing trade is recorded twice with the same entry: book `swing` with
    the live exits (20-day mean, 8% stop, 20 sessions) and book `swing_5_session`
    with those exits or the close of the fifth session held, whichever comes
    first, sold at the next open. `pairs` compares trades closed under BOTH exits:
    each exit's average, the difference (5-session minus live) and how often the
    5-session exit was better; under 30 pairs it is a count only. `by_gate` gives
    the same split by the entry gate (on / off / not set). `forward` true
    (default) is trades signalled from 30 Dec 2026, when this record started;
    false is history, replayed on trades already seen, and the two are never
    added together. The live rule keeps its 20 sessions until the verdict. A
    record only: no orders."""
    from .. import shadow_books as SB
    from .. import strategy_trades as ST
    got = {}
    try:
        for book in ("swing", SB.FIVE_SESSION_BOOK):
            got[book] = (_get("/api/strategy-trades", params={"book": book, "limit": 20000}).get("rows")) or []
    except ApiUnreachable as e:
        return _unreachable_envelope("get_swing_exit_pairs", e)
    except Exception as e:  # noqa: BLE001
        return _err("get_swing_exit_pairs", str(e))
    second = [r for r in got[SB.FIVE_SESSION_BOOK] if bool(r.get("forward")) == bool(forward)]
    keys = {(r["symbol"], str(r["signal_date"])[:10]) for r in second}
    live = [r for r in got["swing"] if (r["symbol"], str(r["signal_date"])[:10]) in keys]
    p = ST.pairs(live, second)
    gate = lambda r: ST.GATE_LABEL.get(r.get("gate_on"), "not set")   # noqa: E731
    return {"_source": f"{_api_base()}/api/strategy-trades", "fetched_at": _now_iso(), "ok": True,
            "headline": (f"{p['closed_under_both']} {'forward' if forward else 'history'} swing trade(s) closed under both exits"
                         + (f": 5-session {p['second_avg_pct']:+.2f}% against live {p['live_avg_pct']:+.2f}%"
                            if "diff_pct" in p else "; " + p["note"]) if second else
                         "the 5-session record holds no such trades yet (first written by the nightly run)"),
            "set": "forward" if forward else "history", "record_start": SB.FIVE_SESSION_START,
            "limit_sessions": SB.FIVE_SESSION_LIMIT, "min_cell": ST.MIN_CELL, "pairs": p,
            "by_gate": {g: ST.pairs([r for r in live if gate(r) == g], [r for r in second if gate(r) == g])
                        for g in sorted({gate(r) for r in second})},
            "placed_orders": 0}


def get_paper_spread_book() -> dict:
    """The paper put-spread book (PAPER_SPREAD_BOOK_V1): put credit spreads the
    frozen rule would have opened, priced once a session from in-session IBKR
    quotes, with NO orders. Returns today's signals (the top two RULE spreads by
    IV rank), everything entered today, open spreads with their last mark, the
    record by arm (RULE / CONTROL / UNRANKED) x exit (X1 half the credit, X2
    three times the credit, X3 expiry) x fill (mid / q25 / natural), how far the
    first read (30 closed RULE spreads under X1) and the verdict (100 closed
    across 12 independent expiries) are, days the run missed and why, and the
    share of marks missing, and under `iv_history` the IV readings held per
    name and the names that cannot be ranked yet. The rule it copies FAILED its test on captured
    quotes (IV_RANK_NO_EARNINGS_V1); this is a forward record, not a call to
    trade. Money figures appear only when the owner's maximum loss is set.
    Each row's `iv_source` says where its volatility reading came from (the live
    IBKR snapshot, or the latest stored daily reading when IBKR served none) and
    `ranked_late_utc` is set on a row ranked after the fact (the 22 Dec 2026
    rows). A day whose summary status is `failed` stored no new rows because no
    reading could be had for any of them."""
    try:
        d = _get("/api/today-setups/paper_spread_book/latest")
    except Exception as e:  # noqa: BLE001
        return _err("get_paper_spread_book", str(e))
    art = d.get("artifact") or {}
    if not art:
        return _err("get_paper_spread_book", "never published — this is NOT an empty book")
    return {"_source": "api://today-setups/paper_spread_book/latest", "fetched_at": _now_iso(), "ok": True,
            **_freshness(d), **art}


def get_fundamentals(symbol: str) -> dict:
    """Fundamentals snapshot for a single ticker — expense ratio, AUM,
    dividend yield, top-10 holdings, sector weights, fund family,
    inception date, summary text. ETF-flavoured fields (distribution
    yield) and bond-flavoured fields (YTM, duration) populate when
    Yahoo has them. Pulls live; no caching beyond the request scope.

    Use this to answer the long-term-investing questions the BUY/WAIT
    classifier deliberately doesn't: 'is this fund expensive?', 'what
    am I actually exposed to?', 'is the dividend yield holding up?'.
    """
    if not symbol or not symbol.strip():
        return _err("get_fundamentals", "symbol is required")
    sym = symbol.strip().upper()
    try:
        from ..fundamentals import fetch_fundamentals
        f = fetch_fundamentals(sym)
    except Exception as e:  # noqa: BLE001
        return _err("get_fundamentals", str(e), symbol=sym)
    out = f.to_dict()
    out["_source"] = f"live://fundamentals/{sym}"
    return out


def get_returns(symbols_csv: str, periods: str = "1d,5d,30d,90d,ytd") -> dict:
    """Multi-period total returns for a basket — fast (no backtest, just
    price math). Use this to surface DISPERSION across uncorrelated
    proxies when answering 'what's the impact of <event>?'. Returns a
    sorted table per period so the LLM (and the user) can see who's
    up, who's down, and by how much.

    `symbols_csv` is comma-separated. `periods` is comma-separated from
    {1d, 5d, 30d, 90d, 180d, 1y, ytd}.
    """
    if not symbols_csv or not symbols_csv.strip():
        return _err("get_returns", "symbols_csv is required")
    symbols = [s.strip().upper() for s in symbols_csv.split(",") if s.strip()]
    period_codes = [p.strip().lower() for p in periods.split(",") if p.strip()]
    if not symbols:
        return _err("get_returns", "no symbols parsed")
    if not period_codes:
        period_codes = ["1d", "5d", "30d", "90d", "ytd"]

    try:
        from datetime import timedelta
        from ..ibkr_bars import golden_daily
        from ..watchlists import macro_axis_for
    except Exception as e:  # noqa: BLE001
        return _err("get_returns", f"import failed: {e}")

    end = datetime.now(timezone.utc)
    # Pull enough history to compute a 1y or ytd return regardless of
    # which periods the caller wants — cheap relative to a backtest.
    start = end - timedelta(days=400)

    rows: list[dict] = []
    for sym in symbols:
        try:
            prices = golden_daily(sym, start, end, fetched_by="mcp:get_returns")
        except Exception as e:  # noqa: BLE001
            rows.append({
                "_source": f"error://returns/{sym}",
                "symbol": sym, "ok": False,
                "error": f"price fetch failed: {e}",
            })
            continue
        if prices.empty:
            rows.append({
                "_source": f"error://returns/{sym}",
                "symbol": sym, "ok": False,
                "error": "no price data",
            })
            continue
        series = prices["adj_close"] if "adj_close" in prices.columns else prices["close"]
        last = float(series.iloc[-1])
        last_dt = prices.index[-1]
        out: dict = {
            "_source": f"live://returns/{sym}",
            "symbol": sym, "ok": True,
            "macro_axis": macro_axis_for(sym),
            "as_of": last_dt.isoformat(),
            "last_price": last,
        }
        for code in period_codes:
            ref = _ref_price(series, code, last_dt)
            if ref is None or ref == 0:
                out[f"return_{code}_pct"] = None
            else:
                out[f"return_{code}_pct"] = (last - ref) / ref * 100.0
        rows.append(out)

    return {
        "_source": "live://returns",
        "fetched_at": _now_iso(),
        "ok": True,
        "symbols": symbols,
        "periods": period_codes,
        "rows": rows,
    }


def _ref_price(series, code: str, last_dt) -> float | None:
    """Look up the reference close for a period code. Walks backwards
    on weekends/holidays so a Saturday request still anchors on
    Friday's bar."""
    from datetime import timedelta
    if code == "ytd":
        # First trading day of the current calendar year.
        year = last_dt.year
        ytd = series[series.index.year == year]
        return float(ytd.iloc[0]) if not ytd.empty else None
    days_map = {
        "1d": 1, "5d": 5, "30d": 30, "90d": 90, "180d": 180, "1y": 365,
    }
    n = days_map.get(code)
    if n is None:
        return None
    target = last_dt - timedelta(days=n)
    # Pick the closest bar at or before the target date.
    sub = series[series.index <= target]
    if sub.empty:
        return None
    return float(sub.iloc[-1])


def evaluate_symbols(symbols_csv: str, lookback_years: int = 5) -> dict:
    """Run every available strategy against any one or more tickers —
    no universe required. Mirrors what the Compare page shows for a
    universe row, but ad-hoc and for symbols Claude Desktop names on
    the fly. ~10-15s per symbol (5 backtests + market_state per ticker).
    News, sentiment, fundamentals, and consensus are intentionally
    skipped here — they're slow and need not block the multi-strategy
    bucket vote, which is the primary signal an investor cares about.
    """
    if not symbols_csv or not symbols_csv.strip():
        return _err("evaluate_symbols", "symbols_csv is required (e.g. 'VWRP.L,SWDA.L')")
    symbols = [s.strip().upper() for s in symbols_csv.split(",") if s.strip()]
    if not symbols:
        return _err("evaluate_symbols", "no symbols parsed from input")

    try:
        from datetime import timedelta
        from ..backtest import BacktestConfig, FeeModel, run_backtest
        from ..ibkr_bars import golden_daily
        from ..compare import compute_bucket
        from ..market_state import market_state
        from ..regimes import all_regime_stats
        from ..strategies import available as available_strategies
        from ..strategies import resolve as resolve_strategy
    except Exception as e:  # noqa: BLE001
        return _err("evaluate_symbols", f"import failed: {e}")

    end = datetime.now(timezone.utc)
    start = end - timedelta(days=365 * max(int(lookback_years), 1))
    fees = FeeModel(commission_per_trade=0.0, stamp_duty_rate=0.0)
    bt_cfg = BacktestConfig(
        initial_capital=10_000.0, currency="USD", fees=fees,
    )
    strategy_names = available_strategies()

    results: list[dict] = []
    for sym in symbols:
        try:
            prices = golden_daily(sym, start, end, fetched_by="mcp:evaluate_symbols")
        except Exception as e:  # noqa: BLE001
            results.append({
                "_source": f"error://evaluate/{sym}",
                "symbol": sym, "ok": False,
                "error": f"price fetch failed: {e}",
            })
            continue

        if prices.empty:
            results.append({
                "_source": f"error://evaluate/{sym}",
                "symbol": sym, "ok": False,
                "error": "no price data returned (invalid ticker?)",
            })
            continue

        ms = market_state(sym, prices)
        # run_backtest applies the close <- adj_close swap internally;
        # the latest-signal recompute below has to mirror it so what
        # we report as 'in_position' is what the executor saw.
        adjusted = (
            prices.assign(close=prices["adj_close"])
            if "adj_close" in prices.columns else prices
        )

        strat_rows: list[dict] = []
        for sname in strategy_names:
            try:
                signal_fn = resolve_strategy(sname, {})
                bt = run_backtest(prices, signal_fn, bt_cfg)
                signals = (
                    signal_fn(adjusted).reindex(adjusted.index)
                    .fillna(0).astype(int)
                )
                latest = int(signals.iloc[-1]) if not signals.empty else 0
                nonzero = signals[signals != 0]
                in_pos = bool(nonzero.iloc[-1] == 1) if not nonzero.empty else False
                position_since = nonzero.index[-1].isoformat() if not nonzero.empty else None
                # Regime stats per strategy run — same view get_regime_history
                # would surface for a universe member. Attaching here makes
                # ad-hoc tickers stress-testable without a pre-built universe
                # cache, which was the gap that pushed Claude Desktop to
                # web search when asked about VUKE.L's regime history.
                regime_rows: list[dict] = []
                try:
                    regime_df = all_regime_stats(bt.equity_curve)
                    for r in regime_df.to_dict(orient="records"):
                        bars = int(r.get("bars") or 0)
                        if bars <= 0:
                            continue
                        regime_rows.append({
                            "key": r.get("regime_key"),
                            "name": r.get("regime_name"),
                            "kind": r.get("kind"),
                            "bars": bars,
                            "return_pct": _safe_num(r.get("return_pct")),
                            "max_drawdown_pct": _safe_num(r.get("max_drawdown_pct")),
                            "_source": (
                                f"live://evaluate/{sym}/strategies/{sname}"
                                f"/regimes/{r.get('regime_key')}"
                            ),
                        })
                except Exception:  # noqa: BLE001
                    # Regime stats are nice-to-have, never gate the row.
                    regime_rows = []
                strat_rows.append({
                    "_source": f"live://evaluate/{sym}/strategies/{sname}",
                    "strategy": sname,
                    "in_position": in_pos,
                    "position_since": position_since,
                    "latest_signal": latest,
                    "stats": {
                        k: (float(v) if isinstance(v, (int, float)) else v)
                        for k, v in (bt.stats or {}).items()
                    },
                    "regimes": regime_rows,
                    "error": None,
                })
            except Exception as e:  # noqa: BLE001
                strat_rows.append({
                    "_source": f"error://evaluate/{sym}/strategies/{sname}",
                    "strategy": sname,
                    "in_position": False,
                    "error": str(e),
                })

        long_count = sum(1 for r in strat_rows if r.get("in_position"))
        total = len(strat_rows)
        bucket, bucket_reason = compute_bucket(
            price_verdict=ms.entry_signal,
            price_reason=ms.entry_reason,
            long_count=long_count,
            total=total,
        )
        # Apply the range veto here too — evaluate_symbols is the
        # ad-hoc analogue of the comparator pipeline, so its bucket
        # should match what compare emits as far as data allows. Full
        # sentiment / horizon demotion requires news + horizon
        # classification which we don't pull on the fast path; this
        # at least catches "BUY at the 52w high" cases.
        from ..compare import apply_horizon_and_range_demotion as _veto
        bucket, bucket_reason, horizon_demoted = _veto(
            bucket=bucket, reason=bucket_reason,
            horizon_classification=None,
            range_pct=ms.range_position_pct,
        )
        # Conviction classification + BUG-001 veto. Mirror compare.py
        # so MCP output carries the same shape.
        from ..compare import (
            cap_bucket_at_low_conviction as _cap_low,
            compute_conviction as _conviction,
            enforce_coherence as _enforce_coherence,
        )
        ms_dict_pre = ms.to_dict()
        conviction, conviction_reason = _conviction(
            bucket=bucket,
            market_state=ms_dict_pre,
            sentiment_demoted=False,
            horizon_demoted=horizon_demoted,
        )
        bucket, bucket_reason, conviction_demoted = _cap_low(
            bucket=bucket, reason=bucket_reason, conviction=conviction,
        )
        # Coherence enforcement (BUG-002 fix). Reuse the same helper
        # compare.py uses so MCP output matches the comparator row
        # shape exactly: market_state.entry_signal == bucket, plus a
        # top-level `coherence` block with raw_entry_signal preserved
        # for diagnostics.
        row = {
            "symbol": sym,
            "market_state": ms_dict_pre,
        }
        # MCP fast path doesn't compute sentiment demotion, so flag
        # as False; supersede_reason will fall through to
        # consensus_or_factor_fit if the bucket diverges from the raw
        # entry_signal here.
        _enforce_coherence(
            row, bucket=bucket, sentiment_demoted=False, horizon_demoted=horizon_demoted,
        )
        ms_dict = row["market_state"]
        coherence = row["coherence"]
        results.append({
            "_source": f"live://evaluate/{sym}",
            "symbol": sym,
            "ok": True,
            "bucket": bucket,
            "bucket_reason": bucket_reason,
            "conviction": conviction,
            "conviction_reason": conviction_reason,
            "conviction_demoted": conviction_demoted,
            "long_count": long_count,
            "total_strategies": total,
            "market_state": ms_dict,
            "coherence": coherence,
            "strategies": strat_rows,
        })

    return {
        "_source": "live://evaluate",
        "fetched_at": _now_iso(),
        "ok": True,
        "lookback_years": lookback_years,
        "symbols": symbols,
        "results": results,
    }


def _load_push_credentials() -> tuple[str | None, str | None, str]:
    """Resolve (base_url, token, source) for /api/ingest/* pushes.
    Order: ~/.tradepro/credentials JSON file → TRADEPRO_API_URL +
    TRADEPRO_API_TOKEN env. `source` describes which path won so the
    return envelope can cite it ('file' / 'env' / 'none')."""
    import json as _json
    from pathlib import Path
    base: str | None = None
    token: str | None = None
    source = "none"
    cred_path = Path.home() / ".tradepro" / "credentials"
    if cred_path.is_file():
        try:
            data = _json.loads(cred_path.read_text())
            base = data.get("api_base_url")
            token = data.get("api_token")
            if base or token:
                source = "file"
        except (_json.JSONDecodeError, OSError):
            pass
    if not base:
        base = os.environ.get("TRADEPRO_API_URL")
        if base and source == "none":
            source = "env"
    if not token:
        token = os.environ.get("TRADEPRO_API_TOKEN")
        if token and source != "file":
            source = "env" if source == "none" else source
    return (base.rstrip("/") if base else None, token, source)


def _push_compare(payload: dict) -> dict:
    """POST a compare payload to /api/ingest/compare so the UI sees
    the refresh on its next page load. Returns a structured envelope
    instead of raising; caller stitches it into the run_comparison
    response."""
    base, token, source = _load_push_credentials()
    if not base or not token:
        return {
            "ok": False,
            "skipped": True,
            "reason": (
                "no push credentials — set TRADEPRO_API_URL + "
                "TRADEPRO_API_TOKEN in the MCP env, or write "
                "~/.tradepro/credentials as JSON. The comparison still "
                "ran and the payload is in the response; only the "
                "cache push was skipped."
            ),
            "source": source,
        }
    url = f"{base}/api/ingest/compare"
    try:
        resp = requests.post(
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=30,
        )
    except requests.RequestException as e:
        return {
            "ok": False,
            "url": url,
            "source": source,
            "error": str(e),
        }
    return {
        "ok": 200 <= resp.status_code < 300,
        "url": url,
        "http_status": resp.status_code,
        "response_preview": (resp.text or "")[:200],
        "source": source,
    }


def run_comparison(
    universe: str,
    rank_metric: str = "sharpe",
    strategies: list[str] | None = None,
    push: bool = False,
) -> dict:
    """Fire a fresh comparator run and return the new payload. Slow
    (10–60s depending on universe size). Use sparingly — usually the
    cached `get_compare` is enough.

    When `push=True`, the resulting payload is also POSTed to
    /api/ingest/compare so the Compare page reflects the refresh
    on its next load (otherwise the run is ephemeral to the MCP
    process). Push uses the same creds path as `tradepro-push`."""
    if not universe:
        return _err("run_comparison", "universe is required")
    try:
        from datetime import timedelta
        from ..backtest import FeeModel
        from ..compare import CompareConfig, StrategySpec, compare
        from ..strategies import available
        from ..watchlists import resolve as resolve_watchlist
        symbols = resolve_watchlist(universe)
        all_strats = strategies or available()
        specs = [StrategySpec(name=n) for n in all_strats]
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=365 * 5)
        cfg = CompareConfig(
            provider="yahoo",
            initial_capital=10_000.0,
            currency="USD",
            rank_metric=rank_metric,
            fees=FeeModel(commission_per_trade=0.0, stamp_duty_rate=0.0),
        )
        payload = compare(symbols, specs, start, end, cfg)
    except Exception as e:  # noqa: BLE001
        return _err("run_comparison", str(e), universe=universe)

    push_result: dict | None = None
    if push:
        push_result = _push_compare(payload)
    return {
        "_source": f"live://compare/{universe}/run",
        "fetched_at": _now_iso(),
        "universe": universe,
        "ok": True,
        "row_count": len(payload.get("rows", [])),
        "best_overall": payload.get("best_overall"),
        "push_result": push_result,
        "envelope": payload,
    }


# --- helpers ---------------------------------------------------------------


def _post(path: str, json_body: dict | None = None, params: dict | None = None,
          timeout: float | None = None) -> dict:
    """POST to the TradePro API. Used by control-plane MCP tools
    (approve / reject paper orders, signal scans, hitrate runs)."""
    url = f"{_api_base()}{path}"
    try:
        resp = requests.post(
            url, params=params or {}, json=json_body or {},
            headers=_auth_headers(),
            timeout=timeout if timeout is not None else _default_timeout(),
        )
    except (requests.ConnectionError, requests.Timeout) as e:
        raise ApiUnreachable(_api_base(), e) from e
    resp.raise_for_status()
    if not resp.text:
        return {}
    try:
        return resp.json()
    except ValueError:
        return {"raw": resp.text}


def _put(path: str, json_body: dict, timeout: float | None = None) -> dict:
    url = f"{_api_base()}{path}"
    try:
        resp = requests.put(
            url, json=json_body,
            headers=_auth_headers(),
            timeout=timeout if timeout is not None else _default_timeout(),
        )
    except (requests.ConnectionError, requests.Timeout) as e:
        raise ApiUnreachable(_api_base(), e) from e
    resp.raise_for_status()
    return resp.json() if resp.text else {}


# ---------------------------------------------------------------------------
# Paper trading: pending orders, fills, snapshots, backtest reports
# ---------------------------------------------------------------------------

def get_pending_orders() -> dict:
    """Paper orders awaiting human approval (manual placement mode).
    Each row carries `orderId`, `symbol`, `side`, `quantity`,
    `barAtEmitClose`, `t212Ticker`, the strategy that emitted it,
    and `state` (Pending / Placed / Failed / Rejected).

    Use to answer "what trades is the system asking me to confirm?" —
    pair with approve_paper_order / reject_paper_order to act on them.

    Cite as `tradepro://paper/pending-orders`.
    """
    try:
        rows = _get("/api/paper/pending-orders/")
    except ApiUnreachable as e:
        return _unreachable_envelope("get_pending_orders", e)
    except Exception as e:  # noqa: BLE001
        return _err("get_pending_orders", str(e))
    items = rows if isinstance(rows, list) else (rows.get("items") if isinstance(rows, dict) else [])
    pending = [r for r in (items or []) if (r.get("state") or "").lower() == "pending"]
    return {
        "_source": "tradepro://paper/pending-orders",
        "fetched_at": _now_iso(),
        "ok": True,
        "total": len(items or []),
        "pending_count": len(pending),
        "orders": items or [],
    }


def approve_paper_order(order_id: str) -> dict:
    """Approve a Pending paper order — places the market order against
    Trading 212 using the backend's own T212 client and records the
    risk-decision event on the orders log. Returns the post-approval
    order row (`state` becomes Placed or Failed depending on T212).

    Destructive in the sense that it actually places a real order in
    the T212 account configured on the server (demo or live, depending
    on Trading212__Mode). Only call after the user has confirmed.

    Cite as `tradepro://paper/pending-orders/{order_id}/approve`.
    """
    if not order_id:
        return _err("approve_paper_order", "order_id is required")
    try:
        resp = _post(f"/api/paper/pending-orders/{order_id}/approve")
    except ApiUnreachable as e:
        return _unreachable_envelope("approve_paper_order", e, order_id=order_id)
    except Exception as e:  # noqa: BLE001
        return _err("approve_paper_order", str(e), order_id=order_id)
    return {
        "_source": f"tradepro://paper/pending-orders/{order_id}/approve",
        "fetched_at": _now_iso(),
        "ok": True,
        "order": resp,
    }


def reject_paper_order(order_id: str, reason: str | None = None) -> dict:
    """Reject a Pending paper order. Records `reject` on the orders
    log with the supplied reason. No T212 call is made. Use when the
    system emitted a trade you disagree with — the orders table keeps
    the trail so we can audit the rejection later.

    Cite as `tradepro://paper/pending-orders/{order_id}/reject`.
    """
    if not order_id:
        return _err("reject_paper_order", "order_id is required")
    params = {"reason": reason} if reason else None
    try:
        resp = _post(f"/api/paper/pending-orders/{order_id}/reject", params=params)
    except ApiUnreachable as e:
        return _unreachable_envelope("reject_paper_order", e, order_id=order_id)
    except Exception as e:  # noqa: BLE001
        return _err("reject_paper_order", str(e), order_id=order_id)
    return {
        "_source": f"tradepro://paper/pending-orders/{order_id}/reject",
        "fetched_at": _now_iso(),
        "ok": True,
        "order": resp,
    }


def list_orders(symbol: str | None = None, limit: int = 100) -> dict:
    """Most-recent orders from the event-sourced orders log. Filter
    by symbol or fetch the global feed. Each row carries the strategy,
    side, quantity, emit timestamp, and `decision_trace` — the
    auditable record of what data supported the order.

    Cite as `tradepro://orders` or `tradepro://orders/{symbol}`.
    """
    params: dict[str, Any] = {"limit": max(1, min(int(limit or 100), 500))}
    if symbol:
        params["symbol"] = symbol
    try:
        rows = _get("/api/orders/", params=params)
    except ApiUnreachable as e:
        return _unreachable_envelope("list_orders", e, symbol=symbol)
    except Exception as e:  # noqa: BLE001
        return _err("list_orders", str(e), symbol=symbol)
    return {
        "_source": f"tradepro://orders{'/'+symbol if symbol else ''}",
        "fetched_at": _now_iso(),
        "ok": True,
        "symbol": symbol,
        "count": len(rows) if isinstance(rows, list) else None,
        "orders": rows if isinstance(rows, list) else (rows.get("items") if isinstance(rows, dict) else []),
    }


def get_order(order_id: str) -> dict:
    """Single order + its fills, joined. Returns the order header
    (strategy, side, qty, decision_trace) and the fill list with
    actual broker prices. Use to drill into an order the system
    emitted and trace why it fired.

    Cite as `tradepro://orders/{order_id}`.
    """
    if not order_id:
        return _err("get_order", "order_id is required")
    try:
        payload = _get(f"/api/orders/{order_id}")
    except ApiUnreachable as e:
        return _unreachable_envelope("get_order", e, order_id=order_id)
    except Exception as e:  # noqa: BLE001
        return _err("get_order", str(e), order_id=order_id)
    return {
        "_source": f"tradepro://orders/{order_id}",
        "fetched_at": _now_iso(),
        "ok": True,
        **(payload if isinstance(payload, dict) else {"payload": payload}),
    }


def get_paper_snapshot(session_label: str | None = None) -> dict:
    """Latest paper-engine snapshot for one session (positions +
    recent fills + P&L), or the list of recent sessions when
    `session_label` is None. Powers the Live tab on the Paper page.

    Cite as `tradepro://paper/snapshots` or
    `tradepro://paper/snapshots/{session_label}`.
    """
    try:
        if not session_label:
            rows = _get("/api/paper/snapshots/")
            return {
                "_source": "tradepro://paper/snapshots",
                "fetched_at": _now_iso(),
                "ok": True,
                "count": len(rows) if isinstance(rows, list) else None,
                "sessions": rows,
            }
        payload = _get(f"/api/paper/snapshots/{session_label}")
        return {
            "_source": f"tradepro://paper/snapshots/{session_label}",
            "fetched_at": _now_iso(),
            "ok": True,
            "session_label": session_label,
            **(payload if isinstance(payload, dict) else {"payload": payload}),
        }
    except ApiUnreachable as e:
        return _unreachable_envelope("get_paper_snapshot", e, session_label=session_label)
    except Exception as e:  # noqa: BLE001
        return _err("get_paper_snapshot", str(e), session_label=session_label)


def get_paper_backtest_reports(report_id: str | None = None, limit: int = 50) -> dict:
    """When `report_id` is None, list the most-recent paper-trading
    backtest reports (newest first). When given, returns the full
    report payload (per-strategy results, equity curve, drawdown).

    The Backtest page uses these to compare strategies side-by-side
    on the same symbol+date range.

    Cite as `tradepro://paper/backtest/reports[/{report_id}]`.
    """
    try:
        if report_id:
            payload = _get(f"/api/paper/backtest/reports/{report_id}")
            return {
                "_source": f"tradepro://paper/backtest/reports/{report_id}",
                "fetched_at": _now_iso(),
                "ok": True,
                "report_id": report_id,
                **(payload if isinstance(payload, dict) else {"payload": payload}),
            }
        rows = _get("/api/paper/backtest/reports", params={"limit": int(limit or 50)})
        return {
            "_source": "tradepro://paper/backtest/reports",
            "fetched_at": _now_iso(),
            "ok": True,
            "count": len(rows) if isinstance(rows, list) else None,
            "reports": rows,
        }
    except ApiUnreachable as e:
        return _unreachable_envelope("get_paper_backtest_reports", e, report_id=report_id)
    except Exception as e:  # noqa: BLE001
        return _err("get_paper_backtest_reports", str(e), report_id=report_id)


def list_paper_strategies() -> dict:
    """Catalog of registered paper-trading strategies the Mac engine
    has pushed (`tradepro-paper-strategies-push`). 404-shaped envelope
    when the Mac hasn't pushed yet — UI shows a hint to run the push.

    Cite as `tradepro://paper/strategies`.
    """
    try:
        payload = _get("/api/paper/strategies/")
    except ApiUnreachable as e:
        return _unreachable_envelope("list_paper_strategies", e)
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code == 404:
            return {
                "_source": "tradepro://paper/strategies",
                "fetched_at": _now_iso(),
                "ok": True,
                "registered": False,
                "message": "Mac hasn't run tradepro-paper-strategies-push yet — catalog empty.",
                "strategies": [],
            }
        return _err("list_paper_strategies", str(e))
    except Exception as e:  # noqa: BLE001
        return _err("list_paper_strategies", str(e))
    return {
        "_source": "tradepro://paper/strategies",
        "fetched_at": _now_iso(),
        "ok": True,
        "registered": True,
        **(payload if isinstance(payload, dict) else {"payload": payload}),
    }


# ---------------------------------------------------------------------------
# Track-record validation: hitrate, signal scan, evaluate one signal
# ---------------------------------------------------------------------------

def list_hitrate_strategies() -> dict:
    """The technical-indicator strategy names accepted by `get_hitrate`'s
    `strategy` argument. A DIFFERENT, smaller vocabulary from paper-strategy
    ids (see list_paper_strategies) or COMPASS/CATALYST signal sources —
    passing one of those to get_hitrate instead of one of these 400s."""
    from ..strategies import available as _available_hitrate_strategies
    return {
        "_source": "tradepro://hitrate/strategies",
        "fetched_at": _now_iso(),
        "ok": True,
        "strategies": _available_hitrate_strategies(),
    }


def get_hitrate(
    symbol: str,
    strategy: str,
    lookback_years: int = 5,
    horizon_days: int = 20,
) -> dict:
    """Historical hit-rate for one (symbol, strategy) — out of N past
    signal firings, how many would have made money over the next
    `horizon_days`? Answers "does this strategy actually work on this
    symbol?" with backtested evidence, not just current signal value.

    `strategy` must be one of the technical-indicator names returned by
    `list_hitrate_strategies` (buy_and_hold, sma_crossover, rsi_mean_reversion,
    macd_signal_cross, donchian_breakout, ichimoku_cloud, bollinger_bounce) —
    a DIFFERENT vocabulary from paper-strategy ids (list_paper_strategies) or
    COMPASS/CATALYST signal sources. Passing one of those instead 400s.

    Cite as `tradepro://hitrate/{symbol}/{strategy}`.
    """
    if not symbol or not strategy:
        return _err("get_hitrate", "symbol and strategy are required")
    from ..strategies import available as _available_hitrate_strategies
    _valid = _available_hitrate_strategies()
    if strategy not in _valid:
        return _err(
            "get_hitrate",
            f"unknown strategy {strategy!r}. Valid values: {', '.join(_valid)} "
            "(call list_hitrate_strategies to fetch this list programmatically)",
            symbol=symbol, strategy=strategy,
        )
    body = {
        "symbol": symbol,
        "strategy": strategy,
        "lookbackYears": int(lookback_years),
    }
    try:
        payload = _post("/api/signals/hitrate", json_body=body)
    except ApiUnreachable as e:
        return _unreachable_envelope("get_hitrate", e, symbol=symbol, strategy=strategy)
    except Exception as e:  # noqa: BLE001
        return _err("get_hitrate", str(e), symbol=symbol, strategy=strategy)
    return {
        "_source": f"tradepro://hitrate/{symbol}/{strategy}",
        "fetched_at": _now_iso(),
        "ok": True,
        "symbol": symbol,
        "strategy": strategy,
        **(payload if isinstance(payload, dict) else {"payload": payload}),
    }


def get_option_expirations(symbol: str) -> dict:
    """Underlying conid + listed option expiration months for a symbol
    (e.g. "AUG26", "SEP26"). Cheap first call — use before
    get_option_chain to pick a real `month` value rather than guessing."""
    if not symbol:
        return _err("get_option_expirations", "symbol is required")
    sym = symbol.strip().upper()
    try:
        data = _get(f"/api/ibkr/chain/{sym}/months")
    except ApiUnreachable as e:
        return _unreachable_envelope("get_option_expirations", e, symbol=sym)
    except Exception as e:  # noqa: BLE001
        return _err("get_option_expirations", str(e), symbol=sym)
    return {
        "_source": f"tradepro://ibkr/chain/{sym}/months",
        "fetched_at": _now_iso(),
        "ok": data.get("error") is None,
        **data,
    }


def get_option_chain(
    symbol: str,
    month: str | None = None,
    right: str | None = None,
    max_strikes: int = 20,
) -> dict:
    """Live IBKR option chain for one symbol/expiration — real bid/ask/
    delta/gamma/theta/vega/open-interest per contract (TradePro's G3 chain
    feed, TRADEPRO_SPEC_V2.md). This is a LIVE proxy to Interactive Brokers,
    not a cached/backtested number — use for "what strike/premium is
    available right now" questions (CSP/covered-call candidate sizing),
    not for historical analysis.

    `month`: one of the values from get_option_expirations (e.g. "SEP26");
      omitted = nearest listed expiration.
    `right`: "C", "P", or omitted for both calls and puts.
    `max_strikes`: cap on strikes returned PER side, nearest to spot first
      — keeps the response small and bounds live IBKR call volume; the
      full chain is available by passing a large value.

    NOT YET VERIFIED end-to-end against a live IBKR session as of the
    initial G3 build — if bid/ask/greeks come back all null, that's the
    field-code mapping needing a live check, not "no market" for that
    contract; say so rather than presenting nulls as zero/no-interest."""
    if not symbol:
        return _err("get_option_chain", "symbol is required")
    sym = symbol.strip().upper()
    params: dict[str, Any] = {"maxStrikes": max_strikes}
    if month:
        params["month"] = month
    if right:
        params["right"] = right.strip().upper()
    try:
        data = _get(f"/api/ibkr/chain/{sym}", params=params)
    except ApiUnreachable as e:
        return _unreachable_envelope("get_option_chain", e, symbol=sym)
    except Exception as e:  # noqa: BLE001
        return _err("get_option_chain", str(e), symbol=sym)
    legs = data.get("legs") or []
    # legs_with_quotes counts legs carrying ANY market data (bid/ask/delta).
    # A chain can come back structurally fine (real strikes/conids) with every
    # quote field null — cold IBKR quote cache or market closed. The backend
    # now sets `error` for the all-null case (so ok flips false), but surface
    # the count regardless: leg_count alone reads as "20 tradeable contracts"
    # when the truth may be "20 strikes, 3 with a live quote".
    with_quotes = sum(
        1 for l in legs
        if l.get("bid") is not None or l.get("ask") is not None or l.get("delta") is not None
    )
    return {
        "_source": f"tradepro://ibkr/chain/{sym}",
        "fetched_at": _now_iso(),
        "ok": data.get("error") is None and len(legs) > 0,
        "symbol": sym,
        "leg_count": len(legs),
        "legs_with_quotes": with_quotes,
        **data,
    }


def evaluate_signal(
    symbol: str,
    strategy: str,
    lookback_years: int = 5,
) -> dict:
    """Run one strategy against one symbol right now and return the
    decision (BUY / HOLD / SELL + supporting indicators). Use when
    the user asks "what does RSI mean reversion say about AAPL?"
    or to verify the cache against a fresh compute.

    Cite as `tradepro://signals/{symbol}/{strategy}`.
    """
    if not symbol or not strategy:
        return _err("evaluate_signal", "symbol and strategy are required")
    body = {
        "symbol": symbol,
        "strategy": strategy,
        "lookbackYears": int(lookback_years),
    }
    try:
        payload = _post("/api/signals/evaluate", json_body=body)
    except ApiUnreachable as e:
        return _unreachable_envelope("evaluate_signal", e, symbol=symbol, strategy=strategy)
    except Exception as e:  # noqa: BLE001
        return _err("evaluate_signal", str(e), symbol=symbol, strategy=strategy)
    return {
        "_source": f"tradepro://signals/{symbol}/{strategy}",
        "fetched_at": _now_iso(),
        "ok": True,
        **(payload if isinstance(payload, dict) else {"payload": payload}),
    }


def run_signal_scan(
    strategy: str,
    universe: str | None = None,
    symbols_csv: str | None = None,
) -> dict:
    """Run one strategy across many symbols at once — either a whole
    universe (e.g. "uk-etfs") or a comma-separated symbol list. Use
    to find current BUY candidates ("which uk-etfs are firing
    bollinger_bounce today?").

    Cite as `tradepro://scan/{strategy}`.
    """
    if not strategy:
        return _err("run_signal_scan", "strategy is required")
    body: dict[str, Any] = {"strategy": strategy}
    if universe:
        body["universe"] = universe
    if symbols_csv:
        body["symbols"] = [s.strip() for s in symbols_csv.split(",") if s.strip()]
    try:
        payload = _post("/api/signals/scan", json_body=body)
    except ApiUnreachable as e:
        return _unreachable_envelope("run_signal_scan", e, strategy=strategy)
    except Exception as e:  # noqa: BLE001
        return _err("run_signal_scan", str(e), strategy=strategy)
    return {
        "_source": f"tradepro://scan/{strategy}",
        "fetched_at": _now_iso(),
        "ok": True,
        "strategy": strategy,
        **(payload if isinstance(payload, dict) else {"payload": payload}),
    }


# ---------------------------------------------------------------------------
# Event awareness: earnings, analyst recommendations, analyst upgrades
# ---------------------------------------------------------------------------

def _get_earnings_calendar_finnhub_legacy(symbol: str, days: int = 30) -> dict:
    """SUPERSEDED (13 Aug 2026) by the store-backed get_earnings_calendar
    below — kept only as the raw Finnhub-proxy path. Not registered as an
    MCP tool; it was shadowing (and being shadowed by) the newer function.

    Upcoming earnings dates for `symbol` over the next `days`
    (default 30, max 90). Returns the empty-but-ok envelope when
    Finnhub isn't configured server-side. Use to flag "MSFT reports
    in 5 days — position-into-earnings volatility risk".

    Cite as `tradepro://finnhub/earnings/{symbol}`.
    """
    if not symbol:
        return _err("get_earnings_calendar", "symbol is required")
    try:
        payload = _get(
            "/api/integrations/finnhub/earnings-calendar",
            params={"symbol": symbol, "days": int(days)},
        )
    except ApiUnreachable as e:
        return _unreachable_envelope("get_earnings_calendar", e, symbol=symbol)
    except Exception as e:  # noqa: BLE001
        return _err("get_earnings_calendar", str(e), symbol=symbol)
    return {
        "_source": f"tradepro://finnhub/earnings/{symbol}",
        "fetched_at": _now_iso(),
        "ok": True,
        **(payload if isinstance(payload, dict) else {"payload": payload}),
    }


def get_analyst_recommendations(symbol: str) -> dict:
    """Monthly buy/hold/sell counts from sell-side analysts (last
    ~12 months). Includes a pre-computed `momChange` — positive
    means analysts are turning bullish month-over-month. Returns
    enabled=false when Finnhub isn't configured.

    Cite as `tradepro://finnhub/recommendations/{symbol}`.
    """
    if not symbol:
        return _err("get_analyst_recommendations", "symbol is required")
    try:
        payload = _get(
            "/api/integrations/finnhub/recommendations",
            params={"symbol": symbol},
        )
    except ApiUnreachable as e:
        return _unreachable_envelope("get_analyst_recommendations", e, symbol=symbol)
    except Exception as e:  # noqa: BLE001
        return _err("get_analyst_recommendations", str(e), symbol=symbol)
    return {
        "_source": f"tradepro://finnhub/recommendations/{symbol}",
        "fetched_at": _now_iso(),
        "ok": True,
        **(payload if isinstance(payload, dict) else {"payload": payload}),
    }


def get_analyst_upgrades(symbol: str, days: int = 30) -> dict:
    """Recent analyst upgrade/downgrade events for `symbol` over
    the last `days` (1-180, default 30). Includes summary counts
    (`upgradeCount`, `downgradeCount`, `netDelta`) so a caller
    can decide "are analysts piling in or fleeing?" in one read.

    ⚠ Plan note: the underlying Finnhub endpoint (/stock/upgrade-downgrade)
    requires a paid Finnhub plan. Free-tier API keys return an empty list.
    When `planGated` is True in the response it means upgrade data is not
    available on the current plan — not that there were zero analyst actions.
    Use `get_analyst_recommendations` for monthly buy/hold/sell counts which
    DO work on the free tier.

    Cite as `tradepro://finnhub/upgrades/{symbol}`.
    """
    if not symbol:
        return _err("get_analyst_upgrades", "symbol is required")
    try:
        payload = _get(
            "/api/integrations/finnhub/upgrades",
            params={"symbol": symbol, "days": int(days)},
        )
    except ApiUnreachable as e:
        return _unreachable_envelope("get_analyst_upgrades", e, symbol=symbol)
    except Exception as e:  # noqa: BLE001
        return _err("get_analyst_upgrades", str(e), symbol=symbol)
    data = payload if isinstance(payload, dict) else {"payload": payload}
    # Attach a human-readable note when the plan gate is active so the
    # calling LLM doesn't interpret silence as "no analyst activity".
    if data.get("planGated"):
        data["_note"] = (
            "No per-event upgrade data returned. This Finnhub endpoint "
            "requires a paid plan; free-tier keys always return an empty "
            "list. Use get_analyst_recommendations for free-tier buy/hold/"
            "sell counts, or upgrade the Finnhub plan to unlock per-event "
            "upgrade/downgrade history."
        )
    return {
        "_source": f"tradepro://finnhub/upgrades/{symbol}",
        "fetched_at": _now_iso(),
        "ok": True,
        **data,
    }


# ---------------------------------------------------------------------------
# Raw market data: candles
# ---------------------------------------------------------------------------

#: Columns get_candles can return, short name -> candle field.
_CANDLE_FIELDS = {"t": "timestamp", "o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"}
#: Indicators get_candles can compute server-side over the FULL fetched series.
_CANDLE_INDICATORS = ("ema20", "ema50", "ema200", "sma50", "sma200", "rsi14", "atr14")
#: Default bar cap (2 Dec 2026). Five years of daily rows came back as
#: 250-330 KB per call — more than an agent's context can hold, so every
#: backtest needed a scratch script. A capped reply says so (truncated_from).
CANDLES_DEFAULT_MAX_BARS = 500


def _candle_indicators(df, names: list[str]):
    """Indicators on split-ADJUSTED prices, computed over the whole series so
    the last bars carry fully warmed-up values. EMA: span n, adjust=False;
    RSI and ATR: Wilder smoothing (alpha 1/n)."""
    import pandas as pd
    out = {}
    c, h, l = df["c"], df["h"], df["l"]
    for name in names:
        if name.startswith("ema"):
            out[name] = c.ewm(span=int(name[3:]), adjust=False).mean()
        elif name.startswith("sma"):
            out[name] = c.rolling(int(name[3:])).mean()
        elif name == "rsi14":
            d = c.diff()
            up = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
            dn = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
            out[name] = 100 - 100 / (1 + up / dn)
        elif name == "atr14":
            tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
            out[name] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    return out


def get_candles(
    symbol: str,
    from_date: str,
    to_date: str | None = None,
    interval: str = "1d",
    provider: str | None = None,
    format: str = "rows",
    fields: str = "",
    max_bars: int = CANDLES_DEFAULT_MAX_BARS,
    indicators: str = "",
    adjusted: bool = False,
) -> dict:
    """OHLCV candles for one symbol between two dates. Default interval `1d`.

    Size controls (2 Dec 2026 — full rows ran to 250-330 KB):
      format="columnar"   one array per field instead of one object per bar
      fields="t,c"        subset of t,o,h,l,c,v (columnar only)
      max_bars=N          keep the LAST N bars (default 500; 0 = no cap);
                          a cut reply carries `truncated_from`
      indicators="ema20,ema50,ema200,sma50,sma200,rsi14,atr14"
                          computed server-side over the WHOLE fetched range,
                          returned for the kept bars (implies columnar)
      adjusted=True       split-adjust o/h/l/c by adjOrClose/close

    For a backtest, ask for 6+ years and indicators with max_bars small, or
    use a backtest tool — do not page raw history into context.

    Cite as `tradepro://candles/{symbol}/{from}/{to}`.
    """
    if not symbol or not from_date:
        return _err("get_candles", "symbol and from_date are required")
    fmt = (format or "rows").strip().lower()
    if fmt not in ("rows", "columnar"):
        return _err("get_candles", "format must be 'rows' or 'columnar'")
    want_ind = [x.strip().lower() for x in (indicators or "").split(",") if x.strip()]
    bad = [x for x in want_ind if x not in _CANDLE_INDICATORS]
    if bad:
        return _err("get_candles", f"unknown indicator(s) {bad}; known: {list(_CANDLE_INDICATORS)}")
    want_fields = [x.strip().lower() for x in (fields or "").split(",") if x.strip()]
    badf = [x for x in want_fields if x not in _CANDLE_FIELDS]
    if badf:
        return _err("get_candles", f"unknown field(s) {badf}; known: {list(_CANDLE_FIELDS)}")
    if want_ind:
        fmt = "columnar"
    params: dict[str, Any] = {
        "symbol": symbol,
        "from": from_date,
        "to": to_date or _now_iso()[:10],
        "interval": interval or "1d",
    }
    if provider:
        params["provider"] = provider
    try:
        payload = _get("/api/marketdata/candles", params=params)
    except ApiUnreachable as e:
        return _unreachable_envelope("get_candles", e, symbol=symbol)
    except requests.HTTPError as e:   # 400 = a request the store cannot serve: the reason is in the body
        try:
            reason = (e.response.json() or {}).get("error")
        except (ValueError, AttributeError):
            reason = None
        return _err("get_candles", reason or str(e), symbol=symbol)
    except Exception as e:  # noqa: BLE001
        return _err("get_candles", str(e), symbol=symbol)
    candles = payload.get("candles") if isinstance(payload, dict) else None
    candles = candles if isinstance(candles, list) else []
    n_all = len(candles)
    cap = int(max_bars or 0)
    out: dict[str, Any] = {
        "_source": f"tradepro://candles/{symbol}/{from_date}/{to_date or 'today'}",
        "fetched_at": _now_iso(),
        "ok": True,
        "symbol": symbol,
        "from_date": from_date,
        "to_date": to_date,
        "interval": interval,
        "format": fmt,
        "adjusted": bool(adjusted),
    }
    if fmt == "rows" and not adjusted:
        kept = candles[-cap:] if cap and n_all > cap else candles
        out.update(count=len(kept), candles=kept)
        if len(kept) < n_all:
            out["truncated_from"] = n_all
            out["note"] = f"kept the LAST {len(kept)} of {n_all} bars (max_bars); pass max_bars=0 for all"
        return out

    import pandas as pd
    df = pd.DataFrame({
        "t": [str(x.get("timestamp")) for x in candles],
        "o": [x.get("open") for x in candles],
        "h": [x.get("high") for x in candles],
        "l": [x.get("low") for x in candles],
        "c": [x.get("close") for x in candles],
        "v": [x.get("volume") for x in candles],
        "adj": [x.get("adjOrClose") if x.get("adjOrClose") is not None else x.get("close") for x in candles],
    })
    for col in ("o", "h", "l", "c", "v", "adj"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    if adjusted and n_all:
        f = (df["adj"] / df["c"]).where(df["c"] > 0, 1.0).fillna(1.0)
        for col in ("o", "h", "l", "c"):
            df[col] = df[col] * f
    ind = _candle_indicators(df, want_ind) if want_ind else {}
    keep_from = n_all - cap if cap and n_all > cap else 0
    if (interval or "1d").endswith("d"):
        df["t"] = df["t"].str[:10]

    def _col(series):
        return [None if pd.isna(x) else round(float(x), 4) for x in series.iloc[keep_from:]]

    if fmt == "rows":   # adjusted rows
        kept = df.iloc[keep_from:]
        rows = [{"timestamp": r.t, "open": r.o, "high": r.h, "low": r.l, "close": r.c, "volume": r.v}
                for r in kept.itertuples()]
        out.update(count=len(rows), candles=rows)
    else:
        cols = want_fields or list(_CANDLE_FIELDS)
        data: dict[str, Any] = {}
        for k in cols:
            data[k] = list(df["t"].iloc[keep_from:]) if k == "t" else _col(df[k])
        for k, series in ind.items():
            data[k] = _col(series)
        out.update(count=n_all - keep_from, columns=data)
    if keep_from:
        out["truncated_from"] = n_all
        out["note"] = (f"kept the LAST {n_all - keep_from} of {n_all} bars (max_bars); indicators were "
                       f"computed over all {n_all}" if ind else
                       f"kept the LAST {n_all - keep_from} of {n_all} bars (max_bars); pass max_bars=0 for all")
    return out


# ---------------------------------------------------------------------------
# Settings + control plane
# ---------------------------------------------------------------------------

def get_settings() -> dict:
    """Live application settings — sentiment thresholds, paper-trading
    placement mode (auto|manual). Use before recommending settings
    changes so you read the current values, not a stale assumption.

    Cite as `tradepro://settings`.
    """
    try:
        payload = _get("/api/settings")
    except ApiUnreachable as e:
        return _unreachable_envelope("get_settings", e)
    except Exception as e:  # noqa: BLE001
        return _err("get_settings", str(e))
    return {
        "_source": "tradepro://settings",
        "fetched_at": _now_iso(),
        "ok": True,
        **(payload if isinstance(payload, dict) else {"payload": payload}),
    }


def set_paper_placement_mode(mode: str) -> dict:
    """Flip paper-trading placement between `auto` (engine places
    orders directly) and `manual` (orders queue as pending for the
    user to approve). Read existing settings, swap the Paper block's
    placementMode, PUT back.

    Destructive: this changes how the Mac engine will behave on the
    NEXT run. Confirm with the user before flipping live.

    Cite as `tradepro://settings/paper/placementMode`.
    """
    mode = (mode or "").strip().lower()
    if mode not in ("auto", "manual"):
        return _err("set_paper_placement_mode", "mode must be 'auto' or 'manual'")
    try:
        current = _get("/api/settings")
        if not isinstance(current, dict):
            return _err("set_paper_placement_mode", "settings response was not an object")
        paper = dict(current.get("paper") or {})
        paper["placementMode"] = mode
        updated_body = {**current, "paper": paper}
        updated = _put("/api/settings", json_body=updated_body)
    except ApiUnreachable as e:
        return _unreachable_envelope("set_paper_placement_mode", e, mode=mode)
    except Exception as e:  # noqa: BLE001
        return _err("set_paper_placement_mode", str(e), mode=mode)
    return {
        "_source": "tradepro://settings/paper/placementMode",
        "fetched_at": _now_iso(),
        "ok": True,
        "mode": mode,
        "settings": updated,
    }


def list_watchlists() -> dict:
    """Names of every watchlist registered on the server. Use to
    discover what symbol groups exist before drilling into one
    with `get_watchlist`.

    Cite as `tradepro://watchlists`.
    """
    try:
        payload = _get("/api/watchlists/")
    except ApiUnreachable as e:
        return _unreachable_envelope("list_watchlists", e)
    except Exception as e:  # noqa: BLE001
        return _err("list_watchlists", str(e))
    return {
        "_source": "tradepro://watchlists",
        "fetched_at": _now_iso(),
        "ok": True,
        **(payload if isinstance(payload, dict) else {"payload": payload}),
    }


def get_watchlist(name: str) -> dict:
    """Members of one watchlist by name. 404-shaped envelope when the
    name doesn't exist — caller should pick a name from list_watchlists.

    Cite as `tradepro://watchlists/{name}`.
    """
    if not name:
        return _err("get_watchlist", "name is required")
    try:
        payload = _get(f"/api/watchlists/{name}")
    except ApiUnreachable as e:
        return _unreachable_envelope("get_watchlist", e, name=name)
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code == 404:
            return _err("get_watchlist",
                        f"no watchlist named '{name}' — call list_watchlists to see the available names",
                        name=name)
        return _err("get_watchlist", str(e), name=name)
    except Exception as e:  # noqa: BLE001
        return _err("get_watchlist", str(e), name=name)
    return {
        "_source": f"tradepro://watchlists/{name}",
        "fetched_at": _now_iso(),
        "ok": True,
        "name": name,
        **(payload if isinstance(payload, dict) else {"payload": payload}),
    }


# ---------------------------------------------------------------------------
# Alpha engine: COMPASS scorer, sector RS, EPS revision, macro regime, ledger
# ---------------------------------------------------------------------------

def get_compass_score(symbol: str) -> dict:
    """Compute the full 6-factor COMPASS score for a symbol on demand.

    Builds the required row dict from live price data (via golden_daily +
    market_state), yfinance fundamentals, sector RS (compute_sector_rs), and
    EPS revision (eps_tracker). Analyst and sentiment factors default to
    neutral when not pre-scored. Takes ~4–8s (price + fundamentals fetches).

    Cite as ``live://compass/<SYMBOL>``.
    """
    if not symbol or not symbol.strip():
        return _err("get_compass_score", "symbol is required")
    sym = symbol.strip().upper()
    try:
        from datetime import timedelta
        from ..ibkr_bars import golden_daily
        from ..market_state import market_state as _market_state
        from ..compass_scorer import compute_compass_score
        from ..sector_rs import compute_sector_rs
        from .. import eps_tracker as _eps_tracker

        end = datetime.now(timezone.utc)
        start = end - timedelta(days=400)
        prices = golden_daily(sym, start, end, fetched_by="mcp:get_compass_score")
        if prices.empty:
            return _err("get_compass_score", "no price data — invalid symbol?", symbol=sym)

        ms = _market_state(sym, prices)
        ms_dict = ms.to_dict()

        # Fetch yfinance fundamentals for valuation + quality factors.
        fund_dict: dict = {}
        try:
            import yfinance as yf
            info = yf.Ticker(sym).info or {}
            fund_dict = {
                "forward_pe":       info.get("forwardPE"),
                "free_cashflow":    info.get("freeCashflow"),
                "legal_type":       info.get("legalType"),
                "returnOnEquity":   info.get("returnOnEquity"),
                "debtToEquity":     info.get("debtToEquity"),
            }
        except Exception:  # noqa: BLE001
            pass

        # Minimal row dict expected by compute_compass_score.
        row: dict = {
            "symbol": sym,
            "market_state": ms_dict,
            "fundamentals": fund_dict,
            "stats": {},             # sharpe unknown without backtest → neutral quality
            "external_consensus": {},  # analyst data not pre-scored on-demand
            "sentiment_summary": {},   # news sentiment not pre-scored on-demand
        }

        sector_rs = compute_sector_rs(sym)

        eps_rev: dict | None = None
        try:
            eps_rev = _eps_tracker.get_eps_revision(sym)
        except Exception:  # noqa: BLE001
            pass

        result = compute_compass_score(sym, row, sector_rs_result=sector_rs, eps_revision=eps_rev)
        out = result.to_dict()
        out["_source"] = f"live://compass/{sym}"
        out["fetched_at"] = _now_iso()
        out["sector_rs"] = sector_rs
        out["eps_revision"] = eps_rev
        return out
    except Exception as e:  # noqa: BLE001
        return _err("get_compass_score", str(e), symbol=sym)


def get_sector_rs(symbol: str) -> dict:
    """12-week sector relative strength for a symbol vs its benchmark ETF.

    Returns ``rs_score`` (0–10), ``rs_12w_pct`` (raw outperformance pct),
    the sector ETF used, and whether SPY fallback was applied.

    Cite as ``live://sector_rs/<SYMBOL>``.
    """
    if not symbol or not symbol.strip():
        return _err("get_sector_rs", "symbol is required")
    sym = symbol.strip().upper()
    try:
        from ..sector_rs import compute_sector_rs
        result = compute_sector_rs(sym)
        result["_source"] = f"live://sector_rs/{sym}"
        result["fetched_at"] = _now_iso()
        result["ok"] = result.get("error") is None
        return result
    except Exception as e:  # noqa: BLE001
        return _err("get_sector_rs", str(e), symbol=sym)


def get_eps_revision(symbol: str) -> dict:
    """EPS revision direction from locally-stored weekly snapshots.

    Reports whether analyst EPS estimates have been raised (up), lowered
    (down), or held flat over the last ~90 days. Requires that
    ``tradepro-refresh --eps-snapshot`` has run at least twice for the
    symbol so there is a comparison point.

    Cite as ``live://eps_revision/<SYMBOL>``.
    """
    if not symbol or not symbol.strip():
        return _err("get_eps_revision", "symbol is required")
    sym = symbol.strip().upper()
    try:
        from .. import eps_tracker as _eps
        result = _eps.get_eps_revision(sym)
        result["_source"] = f"live://eps_revision/{sym}"
        result["fetched_at"] = _now_iso()
        result["ok"] = result.get("direction") != "insufficient_data"
        return result
    except Exception as e:  # noqa: BLE001
        return _err("get_eps_revision", str(e), symbol=sym)


def get_macro_regime() -> dict:
    """Current macro risk mode — GREEN (1), AMBER (2), or RED (3).

    Computed from live VIX, 10Y treasury yield change, and HYG credit
    spread via yfinance. Responses are day-keyed LRU cached so repeat
    calls within the same calendar day are free.

    Size multipliers: GREEN=1.0×  AMBER=0.6×  RED=0.0× (no new longs).

    Cite as ``live://macro_regime``.
    """
    try:
        from ..macro_regime import regime_summary, get_risk_mode, risk_mode_label, size_multiplier
        mode = get_risk_mode()
        summary = regime_summary()
        return {
            "_source": "live://macro_regime",
            "fetched_at": _now_iso(),
            "ok": True,
            "risk_mode": mode,
            "label": risk_mode_label(mode),
            "size_multiplier": size_multiplier(mode),
            "summary": summary,
        }
    except Exception as e:  # noqa: BLE001
        return _err("get_macro_regime", str(e))


def get_signal_ledger_stats(
    source: str | None = None,
    symbol: str | None = None,
    lookback_days: int | None = None,
) -> dict:
    """Performance stats from the local signal ledger.

    The ledger is an append-only JSONL file at
    ``~/.tradepro/signal_ledger.jsonl`` written as each COMPASS signal
    fires. Stats include hit rate, expectancy, total closed, avg holding
    days, and avg return — optionally filtered by source (COMPASS /
    CATALYST), symbol, and lookback window.

    Cite as ``live://signal_ledger/stats``.
    """
    try:
        from ..signal_ledger import SignalLedger
        ledger = SignalLedger()
        stats = ledger.compute_stats(source=source, symbol=symbol,
                                     lookback_days=lookback_days)
        open_count = len(ledger.load_open())
        return {
            "_source": "live://signal_ledger/stats",
            "fetched_at": _now_iso(),
            "ok": True,
            "filter": {
                "source": source,
                "symbol": symbol,
                "lookback_days": lookback_days,
            },
            "open_signals": open_count,
            **stats,
        }
    except Exception as e:  # noqa: BLE001
        return _err("get_signal_ledger_stats", str(e),
                    source=source, symbol=symbol)


def get_symbol_analysis(
    symbol: str,
    universe: str | None = None,
    drawdown_pct: float | None = None,
) -> dict:
    """Unified Symbol Analysis Card — fuses TECHNICAL (compare-row
    bucket / conviction / coherence / exit framework / RR gate / sizing
    / IBKR instructions / earnings + news context) with FUNDAMENTAL
    (Quality Scorecard ★, Valuation Layer ATTRACTIVE/FAIR/STRETCHED,
    Dividend Dashboard STRONG/STEADY/UNDER_PRESSURE, Entry Timing
    ACCUMULATE/WATCH/NEUTRAL, and long-term A-F grade from the
    multi-year fundamental engine).

    Returns a single ``primary_horizon_recommendation`` token answering
    "is this short / medium / long-term?":

      AVOID            grade F OR (technical AVOID + valuation STRETCHED)
      LONG_TERM_HOLD   grade A/B + valuation not STRETCHED + dividend STRONG/STEADY
      MEDIUM_TERM_ADD  entry_timing ACCUMULATE
      SHORT_TERM_TRADE technical BUY + conviction HIGH/MEDIUM + RR gate passed
      WATCH            technical WAIT OR quality < ★★★
      INSUFFICIENT     fallthrough — see warnings

    Inputs:
      symbol        — ticker (yfinance form: AAPL, HDFCBANK.NS, etc.)
      universe      — when supplied, pulls the compare-row from
                      /api/compare/latest for the technical block.
                      None → fundamental-only card.
      drawdown_pct  — current % off 52w high (drives Entry Timing
                      ACCUMULATE). When None, Entry Timing reads
                      INSUFFICIENT.

    Cite as ``live://symbol_analysis/<SYMBOL>``. This is the platform's
    single source of truth for "show me both lenses on this symbol".
    """
    if not symbol or not symbol.strip():
        return _err("get_symbol_analysis", "symbol is required")
    sym = symbol.strip().upper()
    compare_row: dict | None = None
    if universe:
        try:
            data = _get("/api/compare/latest", params={"universe": universe})
            rows = data.get("payload", {}).get("rows", []) or []
            matches = [r for r in rows if (r.get("symbol") or "").upper() == sym]
            if matches:
                # Prefer the best-Sharpe row when multiple strategies
                # cover this symbol — that's the row whose technical
                # block deserves to be the headline.
                def _sharpe(r: dict) -> float:
                    s = (r.get("stats") or {}).get("sharpe")
                    try:
                        return float(s) if s is not None else float("-inf")
                    except (TypeError, ValueError):
                        return float("-inf")
                matches.sort(key=_sharpe, reverse=True)
                compare_row = matches[0]
        except Exception as e:  # noqa: BLE001
            return _err("get_symbol_analysis",
                        f"compare-row fetch failed: {e}",
                        symbol=sym, universe=universe)

    try:
        from ..core_portfolio import build_symbol_analysis_card
        card = build_symbol_analysis_card(
            sym,
            compare_row=compare_row,
            drawdown_pct=drawdown_pct,
        )
    except Exception as e:  # noqa: BLE001
        return _err("get_symbol_analysis", str(e), symbol=sym)

    out = card.to_dict()
    out["_source"] = f"live://symbol_analysis/{sym}"
    out["fetched_at"] = _now_iso()
    out["ok"] = True
    out["compare_row_source"] = (
        f"tradepro://compare/{universe}/best/{sym}" if compare_row else None
    )
    return out


def fundamentals_as_of(symbol: str, as_of: str = "") -> dict:
    """Reported fundamentals as they were KNOWN on a day (FUNDAMENTALS_PIT_V1):
    trailing-twelve-month sales, net income, operating income, operating cash
    flow, capital spending and diluted EPS; latest equity, assets, cash, debt
    and shares — each with the date it was filed; margins, return on equity,
    free cash flow; and P/E, price to sales, price to book and free-cash-flow
    yield at that day's close. Nothing filed after `as_of` (YYYY-MM-DD,
    default today) is used. From the SEC's company facts; US filers only."""
    from datetime import date as _date

    from .. import fundamentals_pit as _f
    sym = (symbol or "").strip().upper()
    if not sym:
        return _err("fundamentals_as_of", "symbol is required")
    try:
        day = _date.fromisoformat(as_of[:10]) if as_of else _date.today()
    except ValueError:
        return _err("fundamentals_as_of", f"as_of must be YYYY-MM-DD, got {as_of!r}")
    if day > _date.today():
        return _err("fundamentals_as_of", "as_of is in the future")
    try:
        facts, why = _f.fetch(sym)
    except Exception as e:  # noqa: BLE001
        return _err("fundamentals_as_of", f"the SEC could not be read: {str(e)[:200]}", symbol=sym)
    if facts is None:
        return _err("fundamentals_as_of", f"{sym}: {why}", symbol=sym)
    snap = _f.as_of(facts, day)
    price, price_day = None, None
    try:
        from ..daily_bars import load_daily
        df = load_daily(sym, lookback_days=max(30, (_date.today() - day).days + 30), fetched_by="fundamentals-as-of")
        if df is not None and len(df):
            c = df["close"].dropna()
            c = c[[str(x)[:10] <= day.isoformat() for x in c.index]]
            if len(c) and (day - _date.fromisoformat(str(c.index[-1])[:10])).days <= 7:
                price, price_day = float(c.iloc[-1]), str(c.index[-1])[:10]
    except Exception as exc:  # noqa: BLE001
        log.warning("no stored close for %s on %s (%s)", sym, day, str(exc)[:80])
    val = _f.valuation(snap, price)
    if val.get("available"):
        val["price_day"] = price_day
        val["price_source"] = ("the bar store's close; for a day in the past this close may be adjusted for later "
                               "splits and dividends, while the share count and EPS are as filed")
    head = (f"{snap.get('entity') or sym}: figures as known on {day.isoformat()}, latest period "
            f"{snap.get('latest_period_end') or 'unknown'}"
            + (" — STALE: no report within 200 days of that day" if snap["stale"] else "")
            + (f"; not found: {', '.join(sorted(snap['missing']))}" if snap["missing"] else ""))
    return {"headline": head, "_source": f"sec://companyfacts/{sym}", "fetched_at": _now_iso(), "ok": True, "symbol": sym,
            **snap, "valuation": val, "placed_orders": 0}


def get_long_term_fundamentals(symbol: str, years: int = 5) -> dict:
    """Multi-year fundamental analysis: revenue CAGR, margin trends,
    ROE, FCF conversion, D/E, quality verdict, peer comparison, and
    sector-specific KPI gaps.

    Pulls annual income stmt / balance sheet / cash flow from yfinance
    (typically 4 annual periods available).  Results include:

    - ``trends``        — computed metrics (CAGR, margins, ROE, FCF)
    - ``quality``       — grade A-F + positive / negative signals
    - ``info_snapshot`` — valuation multiples (P/E, P/B, EV/EBITDA)
    - ``peers``         — abbreviated metrics for up to 3 known peers
    - ``template``      — sector-specific KPI guidance + data gaps
    - ``warnings``      — data quality notes (e.g. ADR FX drag,
                          sparse yfinance coverage)

    Cite as ``live://fundamentals/longterm/<SYMBOL>``.

    For Indian banking / IT stocks use the NSE ticker (e.g. HDFCBANK.NS,
    TCS.NS) for INR-denominated figures.  yfinance does not provide NIM,
    GNPA, CASA or TCV — the ``template.yfinance_gaps`` list names each
    missing metric and where to find it instead.
    """
    try:
        from ..fundamental_analysis import analyse_long_term
        return analyse_long_term(symbol, years=years)
    except Exception as e:  # noqa: BLE001
        return _err("get_long_term_fundamentals", str(e), symbol=symbol)


def run_portfolio_metrics(returns_list: list[float], equity_list: list[float]) -> dict:
    """Compute Sharpe, Sortino, MaxDD, Calmar, Omega for a returns series."""
    try:
        import pandas as pd
        from ..quant_engine.portfolio_metrics import summarise
        r = pd.Series(returns_list)
        eq = pd.Series(equity_list)
        return summarise(eq, r)
    except Exception as e:  # noqa: BLE001
        return _err("run_portfolio_metrics", str(e))


def run_monte_carlo(returns_list: list[float], years: int = 10, n_sims: int = 1000,
                    initial: float = 10_000.0) -> dict:
    """Block-bootstrap Monte Carlo projection from a daily returns series."""
    try:
        import pandas as pd
        from ..quant_engine.monte_carlo import MonteCarloSimulator
        r = pd.Series(returns_list)
        mc = MonteCarloSimulator(r)
        result = mc.run(initial=initial, years=years, n_sims=n_sims)
        return {"summary": result.summary, "n_sims": result.n_sims, "years": result.years}
    except Exception as e:  # noqa: BLE001
        return _err("run_monte_carlo", str(e))


def run_walk_forward(returns_list: list[float], dates_list: list[str],
                     target_vol: float = 0.12, max_leverage: float = 1.5) -> dict:
    """Walk-forward OOS validation on a daily returns series with dates."""
    try:
        import pandas as pd
        from ..quant_engine.walk_forward import WalkForwardValidator
        r = pd.Series(returns_list, index=pd.to_datetime(dates_list))
        _, windows = WalkForwardValidator(r, target_vol=target_vol, max_leverage=max_leverage).run()
        return {"windows": [w.__dict__ for w in windows], "n_windows": len(windows)}
    except Exception as e:  # noqa: BLE001
        return _err("run_walk_forward", str(e))


# ── Paper trading: strategy config & LLM gate ─────────────────────────

def get_paper_strategy_status() -> dict:
    """Status of the paper strategies as the API knows them — the SAME list
    `list_paper_strategies` returns, so the two tools cannot disagree.

    Until 24 Nov 2026 this read a host-local registry (~/.tradepro/
    strategy_configs.json): on the laptop it listed the lanes, in the MCP
    container it listed nothing, and a reviewer found "0 strategies" beside
    a list of 3. The host registry is reported, not relied on."""
    out = list_paper_strategies()
    if not out.get("ok", True) or out.get("error"):
        return out
    note = "host-local override registry not consulted (host-specific; the lanes run on AWS)"
    try:
        from ..paper.strategy_config import StrategyConfigRegistry
        configs = StrategyConfigRegistry().all_configs()
        note = f"host-local override registry holds {len(configs)} config(s) — informational only"
    except Exception:  # noqa: BLE001
        pass
    out["local_registry"] = note
    return out


def update_paper_strategy_config(strategy_name: str, params: dict) -> dict:
    """Update a strategy's parameters. Changes take effect at next session start."""
    try:
        from ..paper.strategy_config import StrategyConfigRegistry
        reg = StrategyConfigRegistry()
        updated = reg.update_params(strategy_name, params or {})
        return {
            "strategy_name": updated.strategy_name,
            "params": updated.params,
            "updated_at": updated.updated_at,
        }
    except Exception as e:  # noqa: BLE001
        return _err("update_paper_strategy_config", str(e))


def configure_paper_llm_gate(
    strategy_name: str,
    enabled: bool = True,
    sentiment_veto_below: float = -0.4,
    sentiment_boost_above: float = 0.5,
    boost_multiplier: float = 1.25,
    provider_purpose: str = "sentiment",
    max_headlines: int = 5,
    fail_open: bool = True,
) -> dict:
    """Configure the LLM signal gate for a strategy. Changes are live immediately."""
    try:
        from ..paper.llm_gate import LLMGateConfig
        from ..paper.strategy_config import StrategyConfigRegistry
        gate_cfg = LLMGateConfig(
            enabled=enabled,
            provider_purpose=provider_purpose,
            sentiment_veto_below=sentiment_veto_below,
            sentiment_boost_above=sentiment_boost_above,
            boost_multiplier=boost_multiplier,
            max_headlines=max_headlines,
            fail_open=fail_open,
        )
        reg = StrategyConfigRegistry()
        updated = reg.update_llm_gate(strategy_name, gate_cfg)
        return {
            "strategy_name": strategy_name,
            "llm_gate": updated.llm_gate,
            "updated_at": updated.updated_at,
        }
    except Exception as e:  # noqa: BLE001
        return _err("configure_paper_llm_gate", str(e))


def apply_paper_override(
    strategy_name: str,
    action: str,
    symbol: str | None = None,
    price: float | None = None,
    qty: int | None = None,
    note: str = "",
) -> dict:
    """Apply a manual override to a paper trading strategy.

    Actions: PAUSE, RESUME, VETO_ORDER, PRICE_OVERRIDE, SIZE_OVERRIDE, FORCE_CLOSE
    """
    try:
        from ..paper.overrides import OverrideAction, OverrideRegistry, StrategyOverride
        try:
            act = OverrideAction(action.upper())
        except ValueError:
            return _err(
                "apply_paper_override",
                f"Unknown action {action!r}. Valid: {[a.value for a in OverrideAction]}",
            )
        params: dict[str, Any] = {}
        if price is not None:
            params["price"] = price
        if qty is not None:
            params["quantity"] = qty
        reg = OverrideRegistry()
        reg.apply(StrategyOverride(
            strategy_name=strategy_name,
            action=act,
            symbol=symbol,
            params=params,
            note=note,
        ))
        return {
            "strategy_name": strategy_name,
            "action": action,
            "symbol": symbol,
            "applied": True,
        }
    except Exception as e:  # noqa: BLE001
        return _err("apply_paper_override", str(e))


def get_paper_override_history(strategy_name: str) -> dict:
    """Return all active overrides for a strategy."""
    try:
        from ..paper.overrides import OverrideRegistry
        reg = OverrideRegistry()
        overrides = reg.all_overrides(strategy_name)
        return {
            "strategy_name": strategy_name,
            "overrides": [
                {
                    "action": o.action.value,
                    "symbol": o.symbol,
                    "params": o.params,
                    "created_at": o.created_at,
                    "note": o.note,
                }
                for o in overrides
            ],
            "count": len(overrides),
        }
    except Exception as e:  # noqa: BLE001
        return _err("get_paper_override_history", str(e))


# ---------------------------------------------------------------------------
# Paper session runner (MCP tool — launches tradepro-paper locally)
# ---------------------------------------------------------------------------

# Map run_id → Popen so the LLM can poll status after launching.
_PAPER_RUNS: dict[str, subprocess.Popen] = {}


def run_paper_session(
    strategy: str = "ichimoku_equity",
    symbols: list[str] | None = None,
    capital_usd: float = 100_000.0,
    broker: str = "t212",
    placement_mode: str = "manual",
    interval: str | None = None,
) -> dict:
    """Launch tradepro-paper as a subprocess. Returns immediately with
    a run_id so the caller can poll get_paper_run_status(run_id)."""
    import sys as _sys

    run_id = f"paper_{int(time.time())}_{strategy}"
    syms = symbols or ["AAPL", "MSFT", "NVDA"]
    started_at = _now_iso()

    args: list[str] = [
        _sys.executable, "-m", "tradepro_strategies.cli.paper_session",
        "--broker", broker,
        "--strategy", strategy,
        "--symbols", ",".join(syms),
        "--capital-usd", str(capital_usd),
        "--placement-mode", placement_mode,
        "--push",
    ]
    if interval:
        args += ["--interval", interval]

    try:
        proc = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
    except OSError as exc:
        return _err("run_paper_session", f"failed to launch subprocess: {exc}")

    _PAPER_RUNS[run_id] = proc

    return {
        "_source": f"paper://run/{run_id}",
        "run_id": run_id,
        "strategy": strategy,
        "symbols": syms,
        "capital_usd": capital_usd,
        "broker": broker,
        "placement_mode": placement_mode,
        "interval": interval,
        "started_at": started_at,
        "state": "running",
        "pid": proc.pid,
    }


def get_paper_run_status(run_id: str) -> dict:
    """Check the status of a running or completed paper session."""
    proc = _PAPER_RUNS.get(run_id)
    if proc is None:
        return _err("get_paper_run_status", f"run_id not found: {run_id}")

    exit_code = proc.poll()  # None = still running, int = finished

    if exit_code is None:
        state = "running"
    elif exit_code == 0:
        state = "completed"
    else:
        state = "failed"

    return {
        "_source": f"paper://run/{run_id}",
        "run_id": run_id,
        "state": state,
        "exit_code": exit_code,
        "pid": proc.pid,
    }


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _freshness(d: dict | None) -> dict:
    """The API's freshness verdict for a /today-setups/{x}/latest envelope, in
    the tool's own keys. The API owns the definition (TodaySetupsEndpoints.
    Freshness); this only relays it. An envelope from an API without the field
    says so, rather than implying "fresh"."""
    d = d or {}
    f = d.get("freshness") or {}
    if "stale" not in d:
        return {"stale": None, "age_sessions": None,
                "freshness_note": "the API did not report freshness; check as_of_utc yourself"}
    out = {"stale": bool(d.get("stale")), "age_sessions": d.get("ageSessions"),
           "freshness_note": f.get("note") or d.get("status")}
    if d.get("retired"):
        out["retired"] = True
        out["status"] = d.get("status")
    return out


def _with_freshness(d: dict) -> dict:
    """Put the freshness verdict FIRST in a whole-envelope response."""
    return {**_freshness(d), **d} if isinstance(d, dict) else d


def _safe_num(x: Any) -> float | None:
    """Coerce a numeric to a JSON-safe float; returns None for NaN /
    inf / non-numeric values so the regime envelope never breaks JSON
    serialisation downstream."""
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    import math as _math
    if _math.isnan(f) or _math.isinf(f):
        return None
    return f


def _err(tool: str, message: str, **fields: Any) -> dict:
    return {
        "_source": f"error://{tool}",
        "fetched_at": _now_iso(),
        "ok": False,
        "error": message,
        **fields,
    }


# ───────────────────────────────────────────────────────────────────────
# Bar cache tools (Phase B-4 MCP surface)
#
# Expose the trustworthy data layer's read paths to AI agents. The
# write path (BarStore.get) is intentionally NOT exposed via MCP — bar
# fetches can be expensive (multi-MB HTTP roundtrips, rate-limit risk)
# and an AI agent triggering them in a tight loop would be its own
# class of operational hazard. Read paths (health, events, what's
# configured) are safe by construction and the LLM can use them to
# answer "is the data layer healthy?" without side effects.
#
# When Phase C ships the data-worker queue, an MCP enqueue_backfill
# tool would be the right shape for AI-driven backfill — kicking the
# queue, not the fetch itself. That's deferred to its own PR.
# ───────────────────────────────────────────────────────────────────────


def bar_cache_health(
    canonical: str | None = None,
    asset_class: str | None = None,
) -> dict:
    """Per-symbol snapshot from bar_cache_health (Phase B-1).
    Empty rows array when nothing has been fetched yet."""
    try:
        params: dict[str, str] = {}
        if canonical:
            params["canonical"] = canonical
        if asset_class:
            params["asset_class"] = asset_class
        body = _get("/api/admin/data-trust/bar-cache/health", params=params)
        rows = body.get("health") or []
        return {
            "_source": (
                f"tradepro://bar-cache/health"
                + (f"/{canonical}" if canonical else "")
            ),
            "fetched_at": _now_iso(),
            "ok": True,
            "filter": {"canonical": canonical, "asset_class": asset_class},
            "count": len(rows),
            "rows": rows,
        }
    except ApiUnreachable as e:
        return _unreachable_envelope(
            "bar_cache_health", e,
            canonical=canonical, asset_class=asset_class,
        )
    except Exception as e:  # noqa: BLE001
        return _err("bar_cache_health", str(e),
                    canonical=canonical, asset_class=asset_class)


def bar_cache_events(
    canonical: str | None = None,
    asset_class: str | None = None,
    result: str | None = None,
    limit: int = 50,
) -> dict:
    """Recent fetch telemetry from bar_cache_events. Use this to
    answer "did SPY data refresh today?" or "are we seeing rate
    limits from yfinance?".

    ``result`` filter accepts any of: complete, fetched_complete,
    fetched_partial, manifest_violation, provider_error, rate_limited,
    no_provider.

    ``limit`` caps at 1000 server-side; default 50 keeps the LLM
    context bounded for the common case."""
    try:
        params: dict[str, str | int] = {"limit": max(1, min(int(limit), 1000))}
        if canonical:
            params["canonical"] = canonical
        if asset_class:
            params["asset_class"] = asset_class
        if result:
            params["result"] = result
        body = _get("/api/admin/data-trust/bar-cache/events", params=params)
        rows = body.get("events") or []
        return {
            "_source": (
                f"tradepro://bar-cache/events"
                + (f"/{canonical}" if canonical else "")
            ),
            "fetched_at": _now_iso(),
            "ok": True,
            "filter": {
                "canonical": canonical,
                "asset_class": asset_class,
                "result": result,
                "limit": params["limit"],
            },
            "count": len(rows),
            "events": rows,
        }
    except ApiUnreachable as e:
        return _unreachable_envelope(
            "bar_cache_events", e,
            canonical=canonical, asset_class=asset_class, result=result,
        )
    except Exception as e:  # noqa: BLE001
        return _err("bar_cache_events", str(e),
                    canonical=canonical, asset_class=asset_class)


def bar_cache_provider_preferences(
    asset_class: str | None = None,
    resolution: str | None = None,
) -> dict:
    """Current data_source_preferences table — the provider chain per
    (asset_class, resolution) the Phase B-3 BarStore consults on every
    fetch. Without filter args, returns the whole table. Filter args
    do post-fetch narrowing (the underlying endpoint returns all rows;
    we filter client-side to keep the MCP shape friendly).

    Includes ``valid_providers`` so an LLM can validate a proposed
    chain edit before suggesting it."""
    try:
        body = _get("/api/admin/data-trust/preferences")
        all_rows = body.get("preferences") or []
        if asset_class or resolution:
            rows = [
                r for r in all_rows
                if (not asset_class or r.get("asset_class") == asset_class)
                and (not resolution or r.get("resolution") == resolution)
            ]
        else:
            rows = all_rows
        return {
            "_source": "tradepro://bar-cache/provider_preferences",
            "fetched_at": _now_iso(),
            "ok": True,
            "filter": {"asset_class": asset_class, "resolution": resolution},
            "valid_providers": body.get("validProviders") or [],
            "count": len(rows),
            "preferences": rows,
        }
    except ApiUnreachable as e:
        return _unreachable_envelope(
            "bar_cache_provider_preferences", e,
            asset_class=asset_class, resolution=resolution,
        )
    except Exception as e:  # noqa: BLE001
        return _err(
            "bar_cache_provider_preferences", str(e),
            asset_class=asset_class, resolution=resolution,
        )


def bar_cache_list_asset_classes() -> dict:
    """Asset-class plugins the local Python process has registered.
    Today: us_etf. Phase B-4 adds us_equity + fx_spot. Adding a new
    asset class is a single-file plugin — see
    ``strategies/tradepro_strategies/bar_cache/asset_classes/``."""
    try:
        from tradepro_strategies.bar_cache.asset_class import (
            get_asset_class,
            list_asset_classes,
        )
        # Ensure built-ins are imported (their side-effect registers).
        from tradepro_strategies.bar_cache import asset_classes  # noqa: F401

        names = list_asset_classes()
        rows = []
        for name in names:
            plugin = get_asset_class(name)
            rows.append({
                "name": plugin.name,
                "display_name": plugin.display_name,
                "schema_version": plugin.schema.schema_version,
                "supported_resolutions": list(plugin.supported_resolutions()),
                "column_order": list(plugin.schema.column_order),
                "required_columns": sorted(plugin.schema.required_columns),
            })
        return {
            "_source": "tradepro://bar-cache/asset_classes",
            "fetched_at": _now_iso(),
            "ok": True,
            "count": len(rows),
            "asset_classes": rows,
        }
    except Exception as e:  # noqa: BLE001
        return _err("bar_cache_list_asset_classes", str(e))


def bar_cache_list_providers() -> dict:
    """Provider plugins the local Python process has registered with
    BarStore. Registered: yfinance, ig, ibkr. The list is per-process
    — operator changes to the preferences table reference providers by
    name. ibkr requires TWS / IB Gateway running locally."""
    try:
        from tradepro_strategies.bar_cache.providers import (
            list_providers,
            get_provider,
            register_provider,
        )
        # Trigger registration side-effects of all built-in providers.
        from tradepro_strategies.bar_cache import providers  # noqa: F401

        names = list_providers()
        # Defensive: if a prior test cleared the registry (or a fresh
        # process imported the package indirectly), re-register all
        # built-in providers so list_providers reflects what the BarStore
        # would actually use in production.
        if not names:
            from tradepro_strategies.bar_cache.providers.yfinance_provider \
                import YFinanceProvider
            from tradepro_strategies.bar_cache.providers.ibkr_provider \
                import IBKRProvider
            register_provider(YFinanceProvider())
            register_provider(IBKRProvider())
            names = list_providers()
        rows = []
        for name in names:
            try:
                p = get_provider(name)
                # Probe documented resolutions for max_history. This is
                # cheap (returns timedelta or None); helps the LLM
                # explain depth ceilings.
                resolutions = []
                for r in ("1m", "5m", "15m", "30m", "1h", "1d"):
                    try:
                        if p.supports_resolution(r):
                            md = p.max_history(r)
                            resolutions.append({
                                "resolution": r,
                                "max_history_days": (
                                    md.days if md is not None else None
                                ),
                            })
                    except Exception:  # noqa: BLE001
                        pass
                rows.append({
                    "name": p.name,
                    "resolutions": resolutions,
                })
            except Exception:  # noqa: BLE001
                rows.append({"name": name, "resolutions": []})
        return {
            "_source": "tradepro://bar-cache/providers",
            "fetched_at": _now_iso(),
            "ok": True,
            "count": len(rows),
            "providers": rows,
        }
    except Exception as e:  # noqa: BLE001
        return _err("bar_cache_list_providers", str(e))


def bar_cache_get_bars(
    canonical: str,
    asset_class: str,
    resolution: str,
    from_date: str,
    to_date: str | None = None,
    allow_partial: bool = False,
    summary_only: bool = True,
) -> dict:
    """Fetch bars through the trustworthy cache. Returns a summary by
    default (rows count, coverage, partitions, provider used); set
    ``summary_only=False`` to also include up to the first + last 5
    rows as samples (most LLM contexts don't want the full frame).

    ``from_date`` / ``to_date`` are YYYY-MM-DD; ``to_date`` defaults
    to today. ``allow_partial=True`` opts into partial reads — by
    default a coverage gap raises a structured error (the
    trustworthy-data contract). The full BarFrame stays on disk; the
    cockpit's Bar cache activity panel shows the fetch event.

    Use this when the user asks "is SPY's data available for 2024?".
    Repeated calls hit the cache — second invocation in the same
    request typically completes in tens of ms."""
    try:
        from datetime import date, datetime as _dt, timezone as _tz
        from pathlib import Path
        from tradepro_strategies.bar_cache import BarFetchError, BarStore
        from tradepro_strategies.bar_cache.asset_classes import (  # noqa: F401
            UsEtfPlugin,
        )
        from tradepro_strategies.bar_cache.providers import (  # noqa: F401
            YFinanceProvider,
        )
        from tradepro_strategies.bar_cache.telemetry import TelemetrySink

        def _parse(s: str) -> _dt:
            return _dt.strptime(s, "%Y-%m-%d").replace(tzinfo=_tz.utc)

        start = _parse(from_date)
        end = (
            _parse(to_date) if to_date
            else _dt.now(_tz.utc).replace(
                hour=0, minute=0, second=0, microsecond=0,
            )
        )

        base_dir = Path.home() / ".tradepro" / "bar_cache"
        base_dir.mkdir(parents=True, exist_ok=True)
        store = BarStore(
            base_dir=base_dir,
            telemetry=TelemetrySink(base_dir=base_dir),
        )

        try:
            frame = store.get(
                canonical=canonical,
                asset_class=asset_class,
                resolution=resolution,
                start=start,
                end=end,
                allow_partial=allow_partial,
                fetched_by="mcp",
            )
        except BarFetchError as exc:
            return {
                "_source": (
                    f"tradepro://bar-cache/bars/{canonical}/{asset_class}/"
                    f"{resolution}/{from_date}_{to_date or 'today'}"
                ),
                "fetched_at": _now_iso(),
                "ok": False,
                "error_class": exc.error_class,
                "retry_strategy": exc.retry_strategy,
                "error": str(exc),
                "expected": exc.expected,
                "actual": exc.actual,
                "remediation": (
                    "Set allow_partial=True to accept the gap, or "
                    "use bar_cache_events to see what the provider "
                    "returned. CURRENT_BACKTEST_LIMITATIONS.md §L1 "
                    "covers the 1m 7-day ceiling on yfinance."
                ),
            }

        result: dict[str, Any] = {
            "_source": (
                f"tradepro://bar-cache/bars/{canonical}/{asset_class}/"
                f"{resolution}/{from_date}_{to_date or 'today'}"
            ),
            "fetched_at": _now_iso(),
            "ok": True,
            "request": {
                "canonical": canonical,
                "asset_class": asset_class,
                "resolution": resolution,
                "from": from_date,
                "to": to_date or end.date().isoformat(),
            },
            "summary": {
                "rows_returned": frame.rows_returned,
                "rows_expected": frame.rows_expected,
                "coverage_complete": frame.coverage_complete,
                "partitions_used": frame.partitions_used,
                "provider_chain_tried": frame.provider_chain_tried,
                "provider_used": frame.provider_used,
                "schema_version": frame.schema_version,
                "fetched_at_utc": frame.fetched_at_utc,
            },
        }
        if not summary_only and not frame.df.empty:
            head = frame.df.head(5).reset_index().to_dict(orient="records")
            tail = frame.df.tail(5).reset_index().to_dict(orient="records")
            result["sample"] = {
                "first_5": [
                    {k: str(v) for k, v in row.items()} for row in head
                ],
                "last_5": [
                    {k: str(v) for k, v in row.items()} for row in tail
                ],
            }
        return result
    except Exception as e:  # noqa: BLE001
        return _err(
            "bar_cache_get_bars", str(e),
            canonical=canonical, asset_class=asset_class,
            resolution=resolution,
        )






# ─── IBKR live passthrough ───────────────────────────────────────────────
# Thin wrappers over the TradePro API's /api/integrations/ibkr/* endpoints so
# an LLM can query the live IBKR account + the harvested store on the fly:
# positions, orders, account balances, real candles (harvested or on-demand),
# and the harvest coverage board. TradePro is the broker-agnostic brain; these
# expose IBKR — the hands — through it, with the same auth + fail-loud envelope.

def _ibkr_passthrough(tool: str, path: str, params: dict | None = None) -> dict:
    """Shared helper: GET a TradePro IBKR endpoint, wrap in the standard
    envelope, and fail loud (never fabricate) on unreachable/error."""
    try:
        body = _get(path, params=params or {})
        return {"_source": f"tradepro://{path}", "fetched_at": _now_iso(), "ok": True, **({} if not isinstance(body, dict) else body), **({"data": body} if not isinstance(body, dict) else {})}
    except ApiUnreachable as e:
        return _unreachable_envelope(tool, e, **(params or {}))
    except Exception as e:  # noqa: BLE001
        return _err(tool, str(e), **(params or {}))


def get_ibkr_positions() -> dict:
    """Live IBKR account positions (the golden source): symbol, quantity
    (negative = short), average cost, current price, unrealised P&L, currency.
    Use for 'what do I hold at IBKR?', 'am I short anything?', 'IBKR P&L'."""
    # fresh=true: this is the tool an agent uses to CROSS-CHECK the desk, so it
    # must not be answered from the same cache that misled the desk (1 Oct:
    # cached "ESNT 118" vs real -2,596).
    return _ibkr_passthrough("get_ibkr_positions",
                             "/api/integrations/ibkr/positions?fresh=true")


def get_ibkr_orders(limit: int = 100) -> dict:
    """Recent IBKR orders (open + terminal) with side, qty, state, broker id.
    Use for 'what IBKR orders are open/filled?'."""
    return _ibkr_passthrough("get_ibkr_orders", "/api/integrations/ibkr/orders",
                             {"limit": max(1, min(int(limit), 500))})


def get_ibkr_account_summary() -> dict:
    """IBKR account balances/summary: net liquidation, cash, buying power, etc.
    Use for 'IBKR account value / NLV / cash'."""
    return _ibkr_passthrough("get_ibkr_account_summary", "/api/integrations/ibkr/account-summary")


def get_ibkr_price_history(symbol: str, period: str = "1y", bar: str = "1d") -> dict:
    """ON-DEMAND IBKR price history via the Web API (live fetch, any US symbol) —
    use when a symbol isn't in the harvested store, or for a longer/ad-hoc range
    than harvested. `period` e.g. '1d','1m','1y'; `bar` e.g. '1m','1h','1d'."""
    return _ibkr_passthrough("get_ibkr_price_history", "/api/integrations/ibkr/price-history",
                             {"symbol": symbol, "period": period, "bar": bar})




def get_reconciliation_status() -> dict:
    """Golden-source OMS reconciliation status per broker: open sells checked,
    auto-settled, and fail-loud DRIFT (positions the reconciler couldn't safely
    settle). Use for 'is the OMS in sync with the brokers?'."""
    return _ibkr_passthrough("get_reconciliation_status", "/api/oms/reconciliation/status")


def get_ibkr_quote(symbol: str, fields: str | None = None) -> dict:
    """Live L1 + rich IBKR snapshot for a symbol (resolves symbol→conid at IBKR):
    last, bid/ask (+sizes), change, volume, day range, 52w range, IV/IV-rank,
    dividend yield — the 'latest quote / orderbook'. Use for 'what's AAPL trading
    at right now / bid-ask / IV'. Returns 404 if IBKR can't find the symbol, 502
    if the market-data snapshot is unavailable (never a fabricated price)."""
    params = {"symbol": symbol}
    if fields:
        params["fields"] = fields
    return _ibkr_passthrough("get_ibkr_quote", "/api/integrations/ibkr/quote", params)


def list_watchlists() -> dict:
    """Names of all TradePro watchlists."""
    return _ibkr_passthrough("list_watchlists", "/api/watchlists")


def get_watchlist(name: str) -> dict:
    """Symbols in one TradePro watchlist by name."""
    return _ibkr_passthrough("get_watchlist", f"/api/watchlists/{name}")


def serialize(obj: Any) -> str:
    """Strict JSON serialisation that the FastMCP layer can hand back
    to the LLM. Handles dataclasses + datetime defensively."""
    return json.dumps(obj, default=str, ensure_ascii=False)


# ════════════════════════════════════════════════════════════════════
# Systematic-trading MCP tools — read surfaces for the slow loop +
# trade plan + risk module + cost honesty. Every step of the
# systematic-trading roadmap ships its tool here so the LLM can
# answer "what does the algo want to hold tomorrow?", "what trades
# would ship?", "what got blocked today?", etc.
# ════════════════════════════════════════════════════════════════════


def _systematic_envelope(tool: str, data: dict | None, **fields: Any) -> dict:
    """Standard wrapper so each tool returns predictable shape +
    citation source path the LLM can quote."""
    if data is None:
        return _err(tool, "endpoint returned 404 / no data", **fields)
    return {
        "_source": f"tradepro://{tool}",
        "fetched_at": _now_iso(),
        "ok": True,
        **fields,
        **data,
    }


def get_target_portfolio(strategy: str = "ichimoku_equity") -> dict:
    """Return the algo's latest target portfolio (slow-loop output).

    Use this to answer 'what does the algo want me to hold tomorrow?'.
    Returns the most-recent strategy_runs row + per-symbol decisions
    with target weights, signal values, regime pass state, and the
    Ichimoku indicator context that drove each decision.
    """
    try:
        return _systematic_envelope(
            "get_target_portfolio",
            _get(f"/api/live-portfolio/{strategy}/latest"),
            strategy=strategy,
        )
    except ApiUnreachable as e:
        return _unreachable_envelope("get_target_portfolio", e, strategy=strategy)
    except Exception as e:  # noqa: BLE001
        return _err("get_target_portfolio", str(e), strategy=strategy)


def get_trade_plan(strategy: str = "ichimoku_equity") -> dict:
    """Return the trades needed to move current broker positions to
    the algo's target portfolio.

    Use this to answer 'what would ship if I approved today's plan?'.
    Returns per-intent { symbol, side, qty, target $, current $, diff,
    reason }. Includes risk_class once the RiskGate multi-indicator
    vetoes are wired (currently null).
    """
    try:
        return _systematic_envelope(
            "get_trade_plan",
            _get(f"/api/trade-plan/{strategy}"),
            strategy=strategy,
        )
    except ApiUnreachable as e:
        return _unreachable_envelope("get_trade_plan", e, strategy=strategy)
    except Exception as e:  # noqa: BLE001
        return _err("get_trade_plan", str(e), strategy=strategy)


def get_current_positions(account: str = "demo") -> dict:
    """Return the positions the broker currently shows.

    Broker-as-golden per the systematic-trading design — this is the
    authoritative answer to 'what do I hold right now?'. T212 demo
    today; IBKR later.
    """
    try:
        return _systematic_envelope(
            "get_current_positions",
            _get("/api/integrations/trading212/positions",
                     params={"account": account, "fresh": "true"}),
            broker=f"t212_{account}",
        )
    except ApiUnreachable as e:
        return _unreachable_envelope("get_current_positions", e, account=account)
    except Exception as e:  # noqa: BLE001
        return _err("get_current_positions", str(e), account=account)


def get_position_drift(unresolved_only: bool = True) -> dict:
    """Return open broker-vs-internal position drift events.

    Use this to answer 'is the broker disagreeing with my records?'.
    Critical drift means broker holds something we don't know about
    OR vice versa — review before placing trades.
    """
    try:
        return _systematic_envelope(
            "get_position_drift",
            _get("/api/positions/drift",
                 params={"unresolved": str(unresolved_only).lower(), "limit": 50}),
        )
    except ApiUnreachable as e:
        return _unreachable_envelope("get_position_drift", e)
    except Exception as e:  # noqa: BLE001
        return _err("get_position_drift", str(e))


def list_risk_events(decision: str | None = None, since: str | None = None) -> dict:
    """List today's pre-trade risk-gate decisions.

    Use this to answer 'what got blocked today?' or 'which gate is
    firing?'. decision filter: ALLOWED / BLOCKED / KILL_SWITCH /
    SIZE_ADJUSTED. since= ISO timestamp for explicit historical lookup.
    """
    params: dict[str, Any] = {"limit": 100}
    if decision:
        params["decision"] = decision
    if since:
        params["since"] = since
    try:
        return _systematic_envelope(
            "list_risk_events",
            _get("/api/risk/events", params=params),
        )
    except ApiUnreachable as e:
        return _unreachable_envelope("list_risk_events", e)
    except Exception as e:  # noqa: BLE001
        return _err("list_risk_events", str(e))


def get_risk_summary() -> dict:
    """Aggregate of today's risk-gate decisions — allowed vs blocked,
    which gates fired most. Useful for 'is the gate doing anything?'."""
    try:
        return _systematic_envelope("get_risk_summary", _get("/api/risk/summary"))
    except ApiUnreachable as e:
        return _unreachable_envelope("get_risk_summary", e)
    except Exception as e:  # noqa: BLE001
        return _err("get_risk_summary", str(e))


def get_system_state() -> dict:
    """Current system trading state — normal / frozen / panic.

    Use this to answer 'are we trading right now?' or to explain why
    approvals are failing. Includes reason + who set it + when.
    """
    try:
        return _systematic_envelope("get_system_state", _get("/api/system/state"))
    except ApiUnreachable as e:
        return _unreachable_envelope("get_system_state", e)
    except Exception as e:  # noqa: BLE001
        return _err("get_system_state", str(e))


def get_cost_feedback(strategy: str = "ichimoku_equity") -> dict:
    """Live execution cost vs the backtest's 5bps assumption.

    Use this to answer 'is my live system still consistent with the
    backtest?'. When materiallyDiverged=true, the backtest validation
    numbers should not be trusted at face value.
    """
    try:
        return _systematic_envelope(
            "get_cost_feedback",
            _get(f"/api/cost-feedback/{strategy}"),
            strategy=strategy,
        )
    except ApiUnreachable as e:
        return _unreachable_envelope("get_cost_feedback", e, strategy=strategy)
    except Exception as e:  # noqa: BLE001
        return _err("get_cost_feedback", str(e), strategy=strategy)


def get_validation_summary(strategy: str = "ichimoku_equity") -> dict:
    """Latest equity-pipeline backtest summary — Sharpe / CAGR /
    MaxDD for in-sample, walk-forward OOS, and SPY benchmark.

    Use this when answering 'is this strategy validated?'. Returns
    only the summary stats (not the full charts/MC data) so the
    response stays compact.
    """
    try:
        full = _get(f"/api/equity-pipeline/{strategy}/latest")
        if not full:
            return _err("get_validation_summary",
                        "no validation artifact yet — run tradepro-equity-pipeline --push",
                        strategy=strategy)
        artifact = full.get("artifact") or {}
        return {
            "_source": f"tradepro://get_validation_summary/{strategy}",
            "fetched_at": _now_iso(),
            "ok": True,
            "strategy": strategy,
            "as_of_utc": full.get("asOfUtc"),
            "window": {
                "start": artifact.get("config", {}).get("start_date"),
                "end":   artifact.get("config", {}).get("end_date"),
            },
            "sleeves": artifact.get("sleeves_meta") or [],
            "in_sample": artifact.get("in_sample") or {},
            "walk_forward_summary": (artifact.get("walk_forward") or {}).get("summary") or {},
            "spy_benchmark": artifact.get("spy_benchmark") or {},
            "monte_carlo_summary": (
                (artifact.get("monte_carlo") or {}).get("summary") or {}
                if artifact.get("monte_carlo") else None
            ),
        }
    except ApiUnreachable as e:
        return _unreachable_envelope("get_validation_summary", e, strategy=strategy)
    except Exception as e:  # noqa: BLE001
        return _err("get_validation_summary", str(e), strategy=strategy)


# ── Options-desk data (13 Aug 2026 — owner: the new stores must be
# reachable from any Claude session via MCP) ────────────────────────────

def get_wheel_board() -> dict:
    """Latest wheel screen board — every candidate with premium source
    (live/carried, labeled), vega gate, eligibility + blocks, and the
    short-dated tier evaluation where the standard band conflicted with a
    confirmed earnings date."""
    try:
        d = _get("/api/options/candidates")
    except ApiUnreachable as exc:
        return _unreachable_envelope("get_wheel_board", exc)
    return {
        "ok": True,
        "generated_at_utc": d.get("generated_at_utc"),
        "market_open": d.get("market_open"),
        "eligible_count": d.get("eligible_count"),
        "best_symbol": d.get("best_symbol"),
        "short_eligible": d.get("short_eligible"),
        "data_health": d.get("data_health"),
        "candidates": d.get("candidates") or [],
    }


def get_earnings_calendar(symbol: str, back_days: int = 30, ahead_days: int = 90) -> dict:
    """Confirmed earnings dates for one symbol from the central store
    (nightly Finnhub bulk harvest, chunked against response truncation).
    An empty events list from a FRESH store is a verified absence."""
    try:
        d = _get(f"/api/earnings-calendar/{symbol.upper()}",
                 {"back": back_days, "ahead": ahead_days})
    except ApiUnreachable as exc:
        return _unreachable_envelope("get_earnings_calendar", exc, symbol=symbol)
    from ..events import one_row_per_print
    raw = d.get("events") or []
    # one row per print (agent feedback 28 Nov: NVDA 17 AND 25 Nov, CRDO
    # 30 Nov, 1 AND 2 Dec — every bulk upload's estimate sat side by side)
    return {"ok": True, **d, "events": one_row_per_print(raw), "raw_rows": len(raw),
            "dedupe": "rows within 14 days are one print; the latest upload wins; after the event, rows uploaded after the report date win"}


def get_paper_ledger() -> dict:
    """The paper P&L LEDGER: realised money from BROKER-CONFIRMED fills only,
    per strategy / broker / currency, with the reconcile-written fills counted
    as `assumedFills` (never money) and fills no placement record claims under
    `unattributed`. Read `basis` before quoting a number. PAPER account only."""
    try:
        d = _get("/api/pnl/ledger")
    except ApiUnreachable as exc:
        return _unreachable_envelope("get_paper_ledger", exc)
    return {"_source": "tradepro://pnl/ledger", "ok": d.get("error") is None, **d}


def events_for_contract(symbol: str, expiry: str) -> dict:
    """Every known dated event inside an option's life — the symbol's
    earnings and catalysts plus FOMC / CPI / jobs from the market calendar —
    between today and `expiry` (YYYY-MM-DD or YYYYMMDD). Read `verified`
    before `events`: an empty list is only "clear" when it is True."""
    from ..events import window_for_contract
    try:
        w = window_for_contract(symbol, expiry, api_base=_api_base())
    except Exception as exc:  # noqa: BLE001
        return _err("events_for_contract", str(exc), symbol=symbol, expiry=expiry)
    return {"_source": "tradepro://events/contract", "fetched_at": _now_iso(), "ok": True,
            "symbol": symbol.upper(), "expiry": expiry, **w.to_dict()}


def earnings_moves(symbol: str, back_days: int = 760) -> dict:
    """The symbol's own moves on its past earnings prints (|close after /
    close before − 1|, per report date from the earnings store). Keyed to
    report dates, so non-earnings shocks never pollute the typical move.
    Use beside the implied move before selling or buying premium across a
    print."""
    from ..events import earnings_moves as _em
    try:
        out = _em(symbol, api_base=_api_base(), back_days=int(back_days))
    except Exception as exc:  # noqa: BLE001
        return _err("earnings_moves", str(exc), symbol=symbol)
    return {"_source": "tradepro://events/earnings_moves", "fetched_at": _now_iso(), "ok": True, **out}


def get_events(symbol: str, days: int = 60) -> dict:
    """Known dated events for `symbol` AND the market between today and
    today+days — the OWNER BASICS 3 check, as the lanes run it. Read
    `verified` before `events`: an empty list is only "clear" when it is
    True; otherwise `gaps` names what could not be checked."""
    from datetime import date, timedelta
    from ..events import events_between
    try:
        w = events_between(symbol, date.today(),
                           date.today() + timedelta(days=max(1, min(365, int(days)))),
                           api_base=_api_base())
    except Exception as exc:  # noqa: BLE001
        return {"_source": "error://get_events", "ok": False, "symbol": symbol,
                "error": str(exc)}
    return {"_source": "tradepro://events", "ok": True, "symbol": symbol.upper(),
            "rule": ("OWNER BASICS 3: name every known event between today and expiry; "
                     "default is an expiry that clears it; a trade proposed across "
                     "one must say why"),
            **w.to_dict()}


def get_straddle_scan() -> dict:
    """Latest earnings-straddle scan (OBSERVATIONAL — nothing here is
    tradeable until the spec's pre-registered gates clear on forward data).
    Per name with a confirmed near print: implied move vs the name's own
    historical print moves, edge_ratio, and each gate's verdict."""
    try:
        d = _get("/api/options/straddle-scan/latest")
    except ApiUnreachable as exc:
        return _unreachable_envelope("get_straddle_scan", exc)
    return {"ok": True, "rows": d.get("rows") or [],
            "note": "observational only — SPEC Part B gates have not cleared"}


def get_option_quotes(symbol: str, days: int = 5) -> dict:
    """Own-captured option quotes for one underlying (bid/ask/delta/IV/OI
    per contract per capture day) — the forward dataset that makes future
    options backtests honest, since IBKR serves no history for expired
    contracts. Capture started 13 Aug 2026."""
    try:
        d = _get(f"/api/options/quotes-daily/{symbol.upper()}", {"days": days})
    except ApiUnreachable as exc:
        return _unreachable_envelope("get_option_quotes", exc, symbol=symbol)
    return {"ok": True, **d}


def get_wheel_candidate(symbol: str) -> dict:
    """Full drill-down for ONE wheel candidate: every derived figure with the
    arithmetic that produced it, the gate-by-gate ledger (threshold vs actual
    vs verdict, where `unknown` is distinct from `fail`), this name's own
    history of breaching a strike that far out, and the short-dated tier
    evaluation if the standard band conflicted with an earnings date."""
    sym = symbol.strip().upper()
    try:
        d = _get("/api/options/candidates")
    except ApiUnreachable as exc:
        return _unreachable_envelope("get_wheel_candidate", exc, symbol=sym)
    row = next((c for c in (d.get("candidates") or []) if c.get("symbol") == sym), None)
    if row is None:
        return {"ok": False, "symbol": sym,
                "error": f"{sym} is not on the latest board",
                "universe_size": len(d.get("candidates") or []),
                "generated_at_utc": d.get("generated_at_utc")}
    return {
        "ok": True,
        "symbol": sym,
        "generated_at_utc": d.get("generated_at_utc"),
        "market_open": d.get("market_open"),
        "eligible": row.get("eligible"),
        "blocks": row.get("blocks"),
        "warnings": row.get("warnings"),
        "already_in_book": row.get("already_in_book"),
        "suggested": {k: row.get(k) for k in
                      ("suggested_strike", "suggested_delta", "suggested_premium",
                       "premium_source", "premium_as_of_utc", "premium_age_h",
                       "dte", "open_interest", "spread_usd", "annualized_yield_pct",
                       "regime", "ref_close", "chain_source")},
        "calculations": row.get("calcs"),
        "gate_ledger": row.get("decision_trace"),
        "history_check": row.get("history_check"),
        "hv_gap": row.get("hv_gap"),
        "short_tier": row.get("short_tier"),
        "book": d.get("book"),
    }


def get_backtest_results(limit: int = 5) -> dict:
    """Wheel-backtest gate runs from the central run_log — each carries the
    code SHA, WHICH pre-registered gates file graded it, the per-window
    headlines and every gate's verdict. Pre-registration is the point: the
    thresholds were committed before the numbers existed, so a pass cannot
    have been fitted after the fact."""
    try:
        d = _get("/api/run-log/recent", {"limit": limit, "process": "wheel-backtest"})
    except ApiUnreachable as exc:
        return _unreachable_envelope("get_backtest_results", exc)
    rows = d.get("rows") or d.get("entries") or []
    return {
        "ok": True,
        "runs": [{"at_utc": r.get("created_at_utc"), "status": r.get("status"),
                  "summary": r.get("summary"), "error": r.get("error")} for r in rows],
        "gates_files": {
            "v1": "strategies/WHEEL_BACKTEST_GATES.md (5817fe2) — 3 of 4 gates failed",
            "v2": ("strategies/WHEEL_BACKTEST_GATES_V2.md (cb51600) — models the live "
                   "gates; 8 of 9 pass, G4 fails on META single-name drawdown -50.9%, "
                   "so Phase 1 remains OPEN pending an owner decision"),
            "short_tier": ("strategies/WHEEL_BACKTEST_GATES_SHORT_TIER.md (b3dd173) — "
                           "pre-registered, NOT yet run"),
        },
        "caveats": [
            "Premiums are Black-Scholes on trailing realised vol, not real option "
            "quotes: this OVERSTATES income after a gap (verified on META) and "
            "UNDERSTATES it into an earnings ramp.",
            "Assignment is expiry-only; early assignment is not modelled.",
            "Adjusted-close space credits dividends implicitly.",
            "All three biases flatter the wheel, so a FAILING gate is a strong result.",
        ],
    }


def get_data_readiness() -> dict:
    """Is the data there or not, and since when — one row per DATASET rather
    than per job. Call this BEFORE presenting any screen output as tradeable:
    a dataset marked unusable means figures derived from it are stale or
    absent, and `brokenSince` says when that started. `deskChecks` says whether
    the desk's decisions could be made (names rated, live scan priced, levels
    checked); a red one is the `verdict`, and `datasetsVerdict` keeps the
    six-row answer."""
    try:
        d = _get("/api/data-readiness")
    except ApiUnreachable as exc:
        return _unreachable_envelope("get_data_readiness", exc)
    return {"ok": True, **d}


def data_reload(resolution: str, from_date: str, to_date: str, symbols: str = "") -> dict:
    """Reload or backfill the golden bar store for a date range — the desk's
    "Reload data for a range" button (4 Dec 2026). Starts a one-off harvester
    run on AWS Fargate, IBKR only; one reload at a time. resolution: 1d | 5m.
    symbols: comma-separated, blank = the harvest list. Nothing is traded."""
    body = {"resolution": resolution, "from": from_date, "to": to_date}
    if symbols.strip():
        body["symbols"] = symbols
    try:
        return _post("/api/data/reload", body, timeout=60)
    except ApiUnreachable as exc:
        return _unreachable_envelope("data_reload", exc)
    except requests.HTTPError as exc:   # 400 bad range / 409 one already running: the reason is in the body
        try:
            return {"ok": False, "status": exc.response.status_code, **exc.response.json()}
        except ValueError:
            return {"ok": False, "status": exc.response.status_code, "error": exc.response.text[:300]}


def data_reload_status() -> dict:
    """Recent desk reloads (running first): range, symbols, outcome
    (running / complete / partial — see the log) and the CloudWatch log stream.
    AWS keeps finished runs for about an hour."""
    try:
        return _get("/api/data/reload")
    except ApiUnreachable as exc:
        return _unreachable_envelope("data_reload_status", exc)


# ── Swing / Scanner (added 23 Aug 2026) ────────────────────────────────────
# Everything the desk's Scanner and Swing screens show, exposed so the owner
# can interrogate it from Claude rather than only through the UI. These read
# the SAME shared rule module the live strategy and the backtest import, so an
# answer here cannot disagree with what is trading.

def get_swing_candidates() -> dict:
    """Swing candidates. Swing was STOPPED by the owner on 14 Nov 2026 (#406),
    and nothing has published the list since. The API returns
    stale/retired with the reason and no artifact, so the last list can never
    be read as today's (4 Dec 2026: an agent did exactly that).
    """
    return _with_freshness(_get("/api/today-setups/swing/latest"))


def get_symbol_outlook(symbols: list[str]) -> dict:
    """What the SWING rule has historically done on THESE names — a
    distribution, never a forecast.

    Owner, 27 Sep 2026: *"what can we do to evaluate the simulation of p/l for
    the selected symbol if we decide to trade"*.

    READ `estimate_is_supported` FIRST. Most names have fewer than thirty
    instances of their own signal, and a mean of eleven trades is anecdote
    wearing a statistic's clothes. Below the threshold the MEAN IS WITHHELD and
    the distribution is still shown — a range of twenty observations says what
    can happen; an average of twenty does not.

    Measured on the live store: AAPL 36 instances (estimate given), AES 26
    (withheld), ABNB 7 with an 85.7% win rate (withheld — that is precisely the
    number someone would act on).

    A name with almost no history is NOT a name with a bad outlook. It is a
    name this rule has no record on, and the two must not be confused.

    The pooled edge across all names is the EVIDENCE (21,948 trades, 71% win).
    A single name's record is CONTEXT.
    """
    from ..daily_bars import load_daily
    from ..symbol_outlook import swing_outlook

    out: dict[str, dict] = {}
    missing: list[str] = []
    for raw in symbols[:40]:
        sym = str(raw).upper().strip()
        # Through the golden store: a remote MCP host holds no local copy.
        df = load_daily(sym, fetched_by="mcp_swing_outlook")
        if df is None:
            missing.append(sym)
            continue
        try:
            o = swing_outlook(
                sym,
                [float(x) for x in df["close"]], [float(x) for x in df["high"]],
                [float(x) for x in df["low"]], [float(x) for x in df["open"]],
                [str(x)[:10] for x in df.index])
            out[sym] = o.as_dict()
        except Exception as exc:  # noqa: BLE001 — a failure is NOT an empty record
            out[sym] = {"symbol": sym, "error": str(exc)[:140],
                        "note": "could not be computed — this is an ERROR, not "
                                "a finding of no history"}
    return {
        "outlooks": out,
        "no_bars_for": missing,
        "how_to_read": (
            "estimate_is_supported FIRST. When false the mean is withheld on "
            "purpose and the range is still meaningful. A thin sample is not a "
            "negative verdict."),
        "pooled_evidence": {
            "gates_file": "SWING_OUT_OF_SAMPLE_GATES_V1.md",
            "trades": 21948, "win_rate_pct": 71.0,
            "mean_per_trade_pct": 0.90, "worst_trade_pct": -32.6,
            "note": "the pooled result is the evidence; a single name is context"},
    }


def simulate_signals(strategy: str = "all", days: int | None = None) -> dict:
    """Replay the ARCHIVED signals through the strategy's own exit rules.

    The owner's question as a tool: "we should be able to validate if we
    would have made money or not." Reads the signal archive + the golden bar
    store; never the broker (the broker book has been corrupted twice).
    First-appearance-only, unmeasured signals named not dropped, open marks
    never blended into realised P&L.
    """
    from .. import signal_replay as R
    token = os.environ.get("TRADEPRO_API_TOKEN")
    names = [*sorted(R.STRATEGY_MODULES), "sector_washout"] if strategy in ("", "all") else [strategy]
    out = []
    for n in names:
        if n == "sector_washout":
            # Baskets, cool-down and excess are the feed's own grading, recomputed
            # nightly from the candidate log; the generic replay takes a name once
            # only and has no baskets (SECTOR_WASHOUT_FORWARD_V1 §8 note 9).
            w = get_sector_washout_candidates()
            out.append({"strategy": n, "error": w.get("error")} if not w.get("ok") else
                       {"strategy": n, "signal_bar": w.get("signal_bar"), "stale": w.get("stale"),
                        "record": w.get("record"), "open_baskets": w.get("open_baskets"),
                        "closed_baskets": w.get("closed_baskets"),
                        "graded_by": "the feed, from get_candidate_log('sector_washout') and current bars; "
                                     "entry = official close of the trigger date, 0.05% a side"})
            continue
        try:
            out.append(R.run(n, _api_base(), token, days=days))
        except Exception as exc:  # noqa: BLE001
            out.append({"strategy": n, "error": str(exc)})
    return {"results": out,
            "note": "entry = signal-bar close, no slippage/commission; "
                    "realised numbers are a ceiling. OPEN rows are marks."}


def get_strategy_rules(strategy: str | None = None) -> dict:
    """THE RULE ITSELF — entry, exit and every constant, READ FROM THE LIVE CODE.

    Owner, 27 Sep 2026: *"ensure our logic shd be exposed via mcp tool so any
    agent can cross check what we doing for any of our strategy"*.

    get_research_studies says a strategy passed its gates. It does not say what
    the strategy DOES, so a reviewer cannot check that the two describe the same
    rule — and on this desk they have diverged twice: momentum's gates were
    measured on 256 symbols while it screens 969, and its board said "pullback"
    for an entry that admits a close 0.5% ABOVE the average.

    Every value here is read from the module the live sleeve imports at
    runtime, never restated in this file. A tool that retypes the constants can
    drift from the code and would then be a confident, wrong answer — worse
    than no tool. If a number here is wrong, the STRATEGY is wrong.

    Each rule also carries `measured_on`, because a gate result describes the
    universe it ran over, and `caveats`, which name what the headline hides.
    """
    from ..signals import mean_reversion as mr
    from ..signals import momentum_pullback as mom
    from ..momentum_rotation import Params as _RotParams
    from .. import relative_drop as _rd
    from ..signals import sector_washout as _sw
    from ..signals import swing_playbook as _pb
    from ..paper.strategies import momentum_rotation as prot
    from ..paper.strategies.relative_drop import RelativeDropStrategy as _rdp
    rot = _RotParams()

    def _universe_now() -> int:
        try:
            from ..universe import universe_symbols
            return len(universe_symbols(strict=False))
        except Exception:  # noqa: BLE001
            return -1

    live_universe = _universe_now()

    rules: dict[str, dict] = {
        "mean_reversion_swing": {
            "also_known_as": "Swing",
            "direction": "long only — no short leg exists and none was tested",
            "entry": [
                f"close <= mean({mr.BB_WINDOW}) - {mr.SIGMA} * sigma   "
                f"(sigma = population stdev of the last {mr.BB_WINDOW} closes)",
                f"AND close > SMA({mr.TREND_WINDOW})   (trend floor)",
            ],
            "exit": [
                f"close >= mean({mr.BB_WINDOW})   (target: reversion to the mean)",
                f"OR close <= entry * {1 - mr.STOP_PCT:.2f}   "
                f"(stop, -{100*mr.STOP_PCT:.0f}%, CHECKED ON THE CLOSE)",
                f"OR {mr.MAX_HOLD} sessions elapsed",
            ],
            "constants": {
                "sigma": mr.SIGMA, "band_window": mr.BB_WINDOW,
                "trend_window": mr.TREND_WINDOW, "stop_pct": mr.STOP_PCT,
                "max_hold_sessions": mr.MAX_HOLD, "min_bars": mr.MIN_BARS,
            },
            "not_in_the_rule": [
                "no RSI, no Bollinger %b, no VWAP distance",
                "no reversal-candle confirmation — it enters on the close",
                "no volume condition", "no fundamental or valuation filter",
            ],
            "gates_file": "SWING_OUT_OF_SAMPLE_GATES_V1.md",
            "measured_on": {"symbols": 956, "trades": 21948,
                            "window": "2006-2026, out of sample"},
            "headline": {"win_rate_pct": 71.0, "mean_per_trade_pct": 0.90,
                         "worst_trade_pct": -32.6},
            "caveats": [
                "the stop is checked on the CLOSE and does not survive a gap — "
                "worst measured trade is -32.6% against an -8% stop",
                "regime conditioning (REGIME_CONDITIONING_GATES_V1) found the "
                "rule LOSES money in high-volatility RANGING markets "
                "(-0.15%/trade, 1,128 trades) and is best in medium-vol "
                "TRENDING markets (+1.56%). Published as context; nothing is "
                "gated on it",
            ],
        },
        "momentum_rotation": {
            "also_known_as": "Monthly momentum rotation — THE CORE ENGINE (owner, 12 Nov 2026)",
            "direction": "long only; cash when the market filter is off",
            "entry": [
                f"universe = harvested names with a sector label, ≥ {rot.min_history} sessions, price ≥ {rot.min_price}, "
                f"{rot.liquidity_window}-day traded value ≥ ${rot.min_traded_value/1e6:.0f}m",
                f"score = blend of {rot.lookbacks}-day returns (score_mode={rot.score_mode}, skip_recent={rot.skip_recent})",
                f"market filter {rot.market_filter}: no new names unless SPY is above its 200-day",
                f"stock trend filter: close above its own 200-day = {rot.stock_trend_filter}",
                f"rank, take the top {rot.top_n}, at most {rot.sector_cap} per sector",
                f"size: base allocation {rot.base_allocation:.0%} of capital, vol-targeted to {rot.vol_target:.0%} "
                f"annualised over {rot.vol_lookback} days",
                f"rebalance {rot.rebalance_every} on day {rot.rebalance_day} of the month (offset {rot.rebalance_offset}); "
                f"a kept holding is only traded beyond ±{rot.rebalance_band:.0%} of target",
                "ENTRIES GO AT MARKET at the open after the decision (as the backtest assumes)",
            ],
            "exit": [
                f"close ≤ highest close since entry × {1 - prot.MomentumRotationStrategy.TRAIL:.2f}   (trailing {100*prot.MomentumRotationStrategy.TRAIL:.0f}% stop, "
                "evaluated on the SETTLED close; sold at the next open, MARKET)",
                "OR dropped from the top list at a rebalance decision",
                f"OR the market filter turns off (market_exit={rot.market_exit}; the control book holds through it)",
                f"account drawdown {rot.alert_halve:.0%} halves the engine; {rot.alert_cash:.0%} goes to cash (alerts)",
            ],
            "constants": {
                "lookbacks": list(rot.lookbacks), "top_n": rot.top_n, "sector_cap": rot.sector_cap,
                "vol_target": rot.vol_target, "vol_lookback": rot.vol_lookback, "base_allocation": rot.base_allocation,
                "rebalance_day": rot.rebalance_day, "rebalance_every": rot.rebalance_every,
                "rebalance_band": rot.rebalance_band, "trailing_stop": prot.MomentumRotationStrategy.TRAIL, "market_filter": rot.market_filter,
                "stock_trend_filter": rot.stock_trend_filter, "cost": rot.cost,
            },
            "not_in_the_rule": [
                f"NO PROFIT TARGET (take_profit={rot.take_profit}); no relative-strength exit; no intraday stop — "
                "an intraday breach shows on the board, the sell waits for a CLOSE below the stop",
                "no sector-ETF filter (sector_etf_filter=None); no correlation cap",
            ],
            "gates_file": "MOMENTUM_ROTATION_SPEC.md / ROTATION_REBALANCE_EXITS.md",
            "paper": "momentum_rotation_ibkr on IBKR paper from 16 Nov 2026; every 15 minutes on Fargate "
                     "(ccit-dev-tradepro-jobs-rotation-tick) since 24 Nov 2026",
        },
        "relative_drop": {
            "also_known_as": "Relative drop — paper orders (execution practice)",
            "direction": "long only; silent while SPY is above its 200-day average",
            "entry": [
                "the nightly book's list for this open (get_shadow_books → relative_drop): "
                f"{100*_rd.BEHIND:.0f}+ points behind SPY over {_rd.LOOKBACK} sessions, first day, SPY below its 200-day",
                f"MARKET order from the open to 11:00 New York, furthest behind first, ${_rdp.TRADE_USD:,.0f} a name, "
                f"at most {_rdp.MAX_CONCURRENT} open; never a name the account already holds",
            ],
            "exit": [f"MARKET order from 15:30 New York in session {_rd.HOLD} (the entry session is the 1st)"],
            "constants": {"behind_spy": _rd.BEHIND, "lookback": _rd.LOOKBACK, "hold_sessions": _rd.HOLD,
                          "usd_per_trade": _rdp.TRADE_USD, "max_open": _rdp.MAX_CONCURRENT},
            "not_in_the_rule": ["NO STOP and NO TARGET, as studied"],
            "gates_file": "RELATIVE_DROP_BOOK_V1.md",
            "paper": "relative_drop_ibkr on IBKR paper, every 15 minutes in the US session; record: get_relative_drop_orders",
        },
        "swing_playbook": {
            "also_known_as": "Owner's sector-momentum swing playbook (SWING_PLAYBOOK_V1) — paper forward test",
            "direction": "long only; IBKR PAPER orders, two lanes",
            "switches": ["market: SPY above its 200-day average and the prior session's trend label not 'trend down'",
                         "sector: the name's sector fund above its 50-day average with a positive 20-session return",
                         "news: the owner's judgement, not evaluated"],
            "fast_lane": {
                "entry": ["a sector leader (above its 20- and 50-day averages, 20-session return ahead of its fund, traded value over the bar)",
                          "1 to 3 lower closes in a row ending today, within reach of its 10- or 20-day average (setup A at the close)",
                          "no earnings inside 5 sessions; both switches on"],
                "exit": [f"close <= entry x {_pb.STOP}", f"half at a close >= entry x {_pb.HALF}, the rest at the 10-day average or entry x {_pb.FULL}",
                         f"the close of session {_pb.DAYS}", "the next close after a switch turns off while below entry"],
            },
            "trend_lane": {
                "entry": [f"one of the {_pb.TL_TOP} most traded S&P names with 250-session beta <= {_pb.TL_BETA}, not a chip or memory name",
                          "RSI(14) under 50 and a close at or below its 50-day average (never more than 2% above it)"],
                "exit": [f"close >= entry x {_pb.TL_TARGET}", "a close back below the 50-day once it has closed above it", "NO stop, as written"],
            },
            "paper_orders": {"fast_lane": "swing_playbook_ibkr: $5,000 a trade, 3 open at most, 2 in one sector",
                             "trend_lane": "swing_playbook_trend_ibkr: $2,000 a trade, 5 open at most",
                             "how": "buys at the open after the log lists a name; sells at the open after the log closes the trade; "
                                    "the whole position (the log's half-sale is not copied)"},
            "backtest": "BOTH LANES FAILED on daily closes (SWING_PLAYBOOK_V1_RESULT.md): fast lane -0.02% a trade over 12,161 trades; trend lane no better than holding",
            "gates_file": "SWING_PLAYBOOK_V1.md", "record": "get_swing_playbook",
        },
        "sector_washout": {
            "also_known_as": "Sector washout — paper forward test (I2/sw/a1.b2.c3.d3 of SECTOR_WASHOUT_V1, frozen)",
            "direction": "long only; paper list, no orders",
            "entry": [
                f"sector fund close below its {_sw.FUND_MA}-day average and its {_sw.DROP_WINDOW}-session return <= {100*_sw.FUND_DROP:.0f}%",
                f">= {_sw.MIN_BREADTH} S&P members of the sector meet the live swing dip that day (and >= {_sw.MIN_PRICED} are priced)",
                f"SPY close above its {_sw.MARKET_MA}-day average; no open paper basket in the sector",
                f"buy the dipping members, up to {_sw.MAX_NAMES}, largest {_sw.DV_WINDOW}-session median dollar volume first, equal weight, at the close",
            ],
            "exit": [f"each name by the live swing exit: close >= 20-day mean, or close <= entry x {1-_sw.SW.STOP_PCT:.2f}, or {_sw.SW.MAX_HOLD} sessions"],
            "constants": {"funds": list(_sw.FUNDS), "fund_ma": _sw.FUND_MA, "drop_window": _sw.DROP_WINDOW, "fund_drop": _sw.FUND_DROP,
                          "min_breadth": _sw.MIN_BREADTH, "min_priced": _sw.MIN_PRICED, "max_names": _sw.MAX_NAMES,
                          "cost_per_side": _sw.COST, "smh_names": sorted(_sw.SMH_NAMES)},
            "not_in_the_rule": ["no options variant", "the three shadow variants are logged only"],
            "gates_file": "SECTOR_WASHOUT_FORWARD_V1.md",
            "paper": "nightly list after the close; record: get_sector_washout_candidates, get_candidate_log('sector_washout')",
        },
        "momentum_pullback": {
            "also_known_as": "Momentum",
            "direction": "long only",
            "entry": [
                "close > SMA(200)", "AND SMA(20) > SMA(50)", "AND close > SMA(20)",
                "AND close <= SMA(10) * 1.005   "
                "(NOTE: admits a close up to 0.5% ABOVE the 10-day average)",
                "AND previous close > previous SMA(10)",
            ],
            "exit": [
                f"close <= entry * {1 - mom.STOP_PCT:.2f}   "
                f"(hard stop -{100*mom.STOP_PCT:.0f}%)",
                f"OR close <= peak_since_entry * {1 - mom.TRAIL_FROM_PEAK:.2f}   "
                f"(trailing {100*mom.TRAIL_FROM_PEAK:.0f}% from the peak)",
                f"OR {mom.MAX_HOLD} sessions elapsed",
            ],
            "constants": {
                "stop_pct": mom.STOP_PCT, "trail_from_peak": mom.TRAIL_FROM_PEAK,
                "max_hold_sessions": mom.MAX_HOLD, "min_bars": mom.MIN_BARS,
            },
            "not_in_the_rule": [
                "NO PROFIT TARGET — it rides the trend until the trail is hit",
                "no ADX filter, no relative strength vs SPY, no volume condition",
            ],
            "gates_file": "MOMENTUM_GATES_V2.md",
            "measured_on": {"symbols": 256, "trades": 5815,
                            "window": "2006-2026"},
            "headline": {"win_rate_pct": 47.0, "mean_per_trade_pct": 1.53,
                         "worst_trade_pct": -14.7},
            "caveats": [
                f"THE GATES WERE MEASURED ON 256 SYMBOLS AND THE LIVE SCREEN "
                f"RUNS {live_universe}. Replayed over the universe it actually "
                f"trades: 41,023 trades, +1.42%/trade, worst -36.7% — it FAILS "
                f"G5 (worst >= -25%). The edge survived; the tail did not",
                "the -36.7% tail is OVERNIGHT GAP risk on liquid names (34 of "
                "41,023 trades breach -25%, across 28 symbols, 29 of them "
                "gapping worse than -8% on the exit bar) — no universe filter "
                "removes it",
                "sized at 2% x 20 positions, not 5% x 15: the sizing study "
                "found 5% fails a 25% drawdown bar at 37.6%",
            ],
        },
    }

    wheel = {
        "also_known_as": "Wheel / put screen",
        "direction": "short put (cash secured)",
        "status": "BACKTEST FAILED — NOT FUNDED. Used as a manual FILTER.",
        "gates_file": "WHEEL_BACKTEST_GATES_V3.md",
        "headline": {"net_cagr_pct": 7.61, "cagr_bar_pct": 8.0,
                     "worst_name_drawdown_pct": -71.4, "worst_name": "META"},
        "caveats": [
            "failing as a FUNDED STRATEGY and working as a FILTER are different "
            "claims. The screen's per-candidate checks are individually measured; "
            "the strategy that traded them mechanically was not fundable",
            "candidates are ranked by EXPECTANCY, not delta or yield: "
            "premium - P(breach) x depth when breached - the measured 8.9% "
            "spread. Ranking by delta put the only negative-expectancy name at "
            "the top of the board on 24 Sep",
        ],
    }
    try:
        from ..quant_engine.options.risk import OptionsRiskConfig
        c = OptionsRiskConfig()
        wheel["screen_gates"] = {
            "delta": [c.delta_min, c.delta_max], "dte": [c.dte_min, c.dte_max],
            "iv_rank_min_pct": c.iv_rank_min, "iv_hv_min": c.iv_hv_min,
            "open_interest_min": c.oi_min,
            "spread_max_pct_of_mid": c.spread_max_pct_of_mid,
            "min_annualised_yield_pct": c.min_ann_yield_pct,
        }
    except Exception as exc:  # noqa: BLE001 — absence is reported, never faked
        wheel["screen_gates"] = None
        wheel["screen_gates_error"] = str(exc)[:120]
    rules["wheel"] = wheel

    if strategy:
        key = strategy.strip().lower()
        # Exact name first ("momentum" must not resolve to "momentum_rotation"
        # just because it is a prefix — 24 Nov 2026), then the alias, then a
        # substring of either.
        hit = (key if key in rules else None) \
            or next((k for k in rules if rules[k].get("also_known_as", "").lower() == key), None) \
            or next((k for k in rules if key in k or key in rules[k].get("also_known_as", "").lower()), None)
        if hit is None:
            return {"error": f"unknown strategy {strategy!r}",
                    "known": sorted(rules),
                    "note": "a strategy absent here has no rule exposed — that "
                            "is a gap, not an endorsement"}
        return {"strategy": hit, "rule": rules[hit],
                "live_universe_symbols": live_universe,
                "source": "read from the live signal modules at call time"}

    return {"strategies": rules, "live_universe_symbols": live_universe,
            "source": "read from the live signal modules at call time",
            "note": "every constant here is imported from the module the live "
                    "sleeve runs. If a number is wrong, the STRATEGY is wrong, "
                    "not this description."}


def get_research_studies(verdict: str | None = None) -> dict:
    """THE EVIDENCE REGISTER — every pre-registered study, with its verdict.

    Read this BEFORE presenting any strategy as proven. Each entry carries the
    question, the prediction recorded BEFORE the run, the gates file and the
    commit sha the gates were committed at — so a claim can be CHECKED
    (`git show <sha>`) rather than trusted.

    FAILED studies are kept deliberately: they are usually the ones that saved
    money. A strategy absent from this list has NO graded evidence behind it.

    `verdict` optionally filters (e.g. "PASS", "FAIL", "PARTIAL").
    """
    import json as _json
    from pathlib import Path as _Path
    # Bundled with the desk rather than served by the API — the Research screen
    # imports this same file, so the MCP answer and the screen cannot disagree.
    # The ONE copy lives inside the package (tradepro_strategies/data), so the
    # MCP and Lambda images ship it; the frontend imports the same file.
    for f in (_Path(__file__).resolve().parents[1] / "data" / "studies.json",
              _Path(__file__).resolve().parents[3] / "frontend" / "src" / "data" / "studies.json",
              _Path.cwd() / "frontend" / "src" / "data" / "studies.json"):
        if f.exists():
            data = _json.loads(f.read_text())
            items = data.get("studies") or []
            if verdict:
                v = verdict.upper()
                items = [x for x in items if v in str(x.get("verdict", "")).upper()]
            return {"count": len(items), "studies": items,
                    "note": ("Gates were committed BEFORE each run; gatesCommit "
                             "makes every claim checkable with git show.")}
    return {"error": "studies.json not found", "count": 0, "studies": []}


def get_name_context(symbols: list[str]) -> dict:
    """What we KNOW about specific names — and what we do NOT.

    For a HUMAN deciding a trade on names they picked, which is what this desk
    is for. Per symbol: whether it can be judged at all (history depth,
    staleness), where the price-only rule stands and what close would make it
    fire, THAT NAME'S own record under the rule, market fit, earnings
    proximity, and current fundamentals.

    Deliberately produces NO score and NO verdict. Every line is a measurement
    or a named gap; the judgement stays with the caller. Fundamentals are a
    CURRENT snapshot and must never be used to reason about a PAST date — that
    is look-ahead and would invent an edge that was never there.
    """
    import io as _io
    from contextlib import redirect_stdout as _rs
    from ..cli import name_context as _nc
    out = {}
    for sym in symbols[:25]:          # bounded: reads the bar store per name
        key = sym.strip().upper()
        buf = _io.StringIO()
        try:
            sdf = _nc._load("SPY")
            spy = (sdf["close"].tolist(), None) if sdf is not None else None
            with _rs(buf):
                _nc.describe(key, spy)
            out[key] = buf.getvalue()
        except Exception as exc:  # noqa: BLE001 — one bad name must not lose the rest
            out[key] = f"unavailable: {str(exc)[:160]}"
    return {"count": len(out), "context": out}


def get_put_check(symbols: list[str], otm_pct: float = 0.10, dte: int = 30) -> dict:
    """Is THIS name a sensible put-sell right now? Numbers, never a verdict.

    Answers the question an owner actually asks — "should I sell a put on GOOGL"
    — rather than "which of 82 names clears my gates". Per symbol: trend and
    distance from the 52-week high (a short put is an obligation to BUY), IV vs
    realised vol, IV rank, earnings inside the hold, current fundamentals, and
    the OUTCOME HISTORY: how often that exact put expired worthless, was
    assigned, or touched the strike — plus the same split by tenor, weekly
    through 45 sessions.

    The history is computed from BARS, so a dark option chain cannot block it.
    NO PREMIUM IS ASSUMED: "assigned" counts even where the premium would have
    covered the loss, so it reads as risk BEFORE income, never as a P&L claim.
    """
    import io as _io
    from contextlib import redirect_stdout as _rs
    from ..cli import put_check as _pc
    out = {}
    for sym in symbols[:15]:
        key = sym.strip().upper()
        buf = _io.StringIO()
        try:
            with _rs(buf):
                _pc.describe(key, otm_pct, dte)
            out[key] = buf.getvalue()
        except Exception as exc:  # noqa: BLE001
            out[key] = f"unavailable: {str(exc)[:160]}"
    return {"count": len(out), "otm_pct": otm_pct, "dte": dte, "check": out}


def spread_check(symbol: str, expiry: str, short_strike: float, long_strike: float, right: str = "P") -> dict:
    """Run BEFORE proposing any credit spread (owner rule 2 Dec 2026: no
    coin-flip trades). Live mid/natural credit and credit as a share of width;
    the same %-distance and DTE replayed over every past session in the golden
    store — P(short finished ITM), P(touched), P(full loss), the AVERAGE LOSS
    as a share of width (= the credit needed just to break even) and the
    expectancy per spread at the live mid; known events inside the life.
    `quotes_delayed: true` beside the verdict means Yahoo's delayed quotes were
    used while the US session is open (IBKR is asked twice for the strikes
    first, the second time from its live price): treat that verdict as late.
    verdict: the owner's rule of 4 Dec 2026 (spread_check.RULE_DEFAULTS, kv
    `spread_rule`) — credit >= 1.5x break-even in full and each half, >= 10%
    of width and >= $1.00, max loss <= £3,000. Hold-to-expiry, bars only;
    places nothing.
    """
    from .. import spread_check as _sc
    try:
        return _sc.check(symbol, expiry, float(short_strike), float(long_strike), right=right,
                         base=_api_base(), token=_resolve_api_token())
    except Exception as e:  # noqa: BLE001
        return _err("spread_check", str(e)[:200], symbol=symbol)


def spread_backtest(symbols: str = "", mode: str = "latest") -> dict:
    """SPREAD_BACKTEST_V1 (pre-registered, strategies/SPREAD_BACKTEST_GATES_V1.md):
    a put credit spread sold below a trend name's support range on a red day
    that holds the top half of the range; exits at 50% of credit, a close below
    the range, 5 sessions before expiry, or expiry. Credits are MODELLED
    (Black-Scholes on realised vol x the name's IV/HV ratio from stored chains),
    compared with the same spread opened on random days. mode="latest" = the
    published full run (both models, per half, FOMC/CPI split, worst trades);
    mode="run" = run now for up to 6 `symbols` (comma list). Places nothing."""
    from .. import spread_backtest as _sb
    base, token = _api_base(), _resolve_api_token()
    try:
        if mode != "run":
            from ..income_spreads import _kv_get
            v = _kv_get(base, token, _sb.KV_KEY)
            return v or {"ok": False, "error": f"no published run in settings-kv {_sb.KV_KEY}; "
                                                "run `python -m tradepro_strategies.spread_backtest --publish`"}
        syms = [x.strip().upper() for x in symbols.split(",") if x.strip()]
        if not syms or len(syms) > _sb.MAX_ON_DEMAND:
            return {"ok": False, "error": f"mode=run needs 1-{_sb.MAX_ON_DEMAND} symbols"}
        return {"runs": {m: _sb.slim(_sb.run(syms, base=base, token=token, adjust=adj))
                         for m, adj in (("iv_hv_adjusted", True), ("hv_only", False))}}
    except Exception as e:  # noqa: BLE001
        return _err("spread_backtest", str(e)[:200], symbols=symbols)


def get_post_earnings_puts() -> dict:
    """TODAY's post-earnings PUT candidates — sell a put after an earnings drop.

    UNPROVEN. It passed 8/8 pre-registered gates but the study named its own weak
    pass: W6 ('2022 must not lose') passed on NINE events, because the market
    filter removed 41 of 2022's 50 drops. Earnings history starts Oct 2020, so
    both halves of the split sit in ONE regime. Recorded verdict: paper-forward
    at small size, NOT FUNDED.

    A short put is an OBLIGATION, not a position: assigned, it buys 100 shares at
    the strike whether or not you want them. `collateral` is what a cash-secured
    put ties up.

    PARKED since 29 Nov 2026 (settings-kv parked_feeds; Nov review "cut or
    park"): returns the PARKED marker with its reason, not candidates. The
    forward record continues — read it with get_candidate_log.

    ON PAPER FOR THE JANUARY 2027 SEASON when revived in settings. The live
    signals of Aug to Dec 2026 were graded: 55 trades, 85.5% won, +0.24% a
    trade (POST_EARNINGS_PUTS_FORWARD_V1_RESULT.md). A run now fails
    (`scan_failed`, reason in `market.reason`) when the latest daily bars are
    not in, so a strike is never set from an older close. Each candidate
    carries `paper` (taken or why not: first signal for the report, at most
    one new trade a sector a day) and, when the chain serves it, the bought
    put about 10% below the sold strike (`bought_strike`, `bought_ask`). The
    paper trades, both versions, no orders:
    get_candidate_log('post_earnings_puts_paper').

    `paper.results` grades every paper trade whose expiry has passed, by the
    forward record's method: return on cash for the put, return on the money
    at risk for the spread, wins, worst, SPY over the same dates, and how many
    used real quotes or an estimate. Each graded row also carries `result`
    in its candidate-log detail.
    """
    out = _get("/api/today-setups/post_earnings_puts/latest")
    a = (out or {}).get("artifact") if isinstance(out, dict) else None
    if isinstance(a, dict) and a.get("parked"):
        return {"parked": True, "since": a.get("parked_since"), "reason": a.get("parked_reason"),
                "revive": a.get("revive"), "forward_record": "get_candidate_log('post_earnings_puts')"}
    return out


def get_candidate_log(strategy: str, days: int = 90) -> dict:
    """What a screen PUBLISHED, day by day — the forward-test record.

    Distinct from the `get_*_candidates` tools, which show only TODAY: those read
    today_setups_results, which is overwritten on every run. This is the
    append-only history (migration 068), so it can answer "what did the screen
    say on each of the last 60 days" and later "did the fill land where it said".

    Records candidates, NOT orders. `coverage` reports the first and last dates
    held, so an empty result reads as 'nothing published yet' rather than 'this
    strategy finds nothing'.
    """
    return _get(f"/api/candidate-log/{strategy}", params={"days": days})


def get_momentum_candidates() -> dict:
    """Momentum pullback candidates. Stopped on 14 Nov 2026 (#410): no new
    entries, open positions are being run down, and nothing publishes the list.
    The API returns stale/retired with the reason and no artifact.
    """
    return _with_freshness(_get("/api/today-setups/momentum/latest"))


def get_tradeable_universe() -> dict:
    """The 244 symbols we trade, why each is in, and why the rest are out.

    Membership is earned on measured criteria — price >= $5, median turnover
    >= $10M/day, >= 500 sessions, no phantom bars, >= 90% recent coverage —
    not a hand-kept list. Every exclusion carries its reason, so "why isn't X
    on the screen" is always answerable.
    """
    return _get("/api/today-setups/universe/latest")


def evaluate_swing_symbol(symbol: str) -> dict:
    """Does the Swing rule fire on `symbol` today, and how has it done there?

    The scorecard behind the Scanner's drill-down:
      * whether it fires now, and if not HOW FAR from firing — a bare "no" is
        the answer on almost every symbol on almost every day and tells you
        nothing
      * the rule's full trade record on this symbol
      * a verdict against the universe base rate, DISCOUNTED for sample size

    On that last point: a symbol needs 10+ trades before it can be called
    better or worse. Bootstrapping a tiny same-signed sample gives a falsely
    narrow interval — three wins resample to three wins, so the symbol looks
    proven on no evidence. Measured: at a 3-trade floor the "best" names were
    all 3-trade flukes.

    Reads settled daily bars, not live prices.
    """
    import statistics as _st
    from ..signals.mean_reversion import (entry_signal, MAX_HOLD, BB_WINDOW,
                                          STOP_PCT, SIGMA, TREND_WINDOW)
    from ..universe import poison_check, exclusion_reason
    from ..cli.build_universe import _load

    sym = (symbol or "").strip().upper()
    df = _load(sym)
    if df is None or "open" not in getattr(df, "columns", []):
        return {"symbol": sym, "error": "no stored daily bars",
                "universe": exclusion_reason(sym) or "not in the universe"}
    c = df["close"].tolist(); o = df["open"].tolist()
    h = df["high"].tolist(); l = df["low"].tolist()
    d = [str(x)[:10] for x in df.index]
    v = df["volume"].tolist() if "volume" in df.columns else None
    clean, phantom = poison_check(c, v)
    if not clean:
        return {"symbol": sym, "error": f"quarantined — {phantom} phantom bars "
                                        f"(unchanged close on zero volume)"}

    def sma(x, i, n):
        return sum(x[i - n + 1:i + 1]) / n

    trades = []
    n = len(c); i = 210
    while i < n - 2:
        if not entry_signal(c, i):
            i += 1; continue
        e = o[i + 1]; stop = e * (1 - STOP_PCT); res = None
        for j in range(i + 1, min(n - 1, i + MAX_HOLD) + 1):
            if c[j - 1] <= 0 or abs(c[j] / c[j - 1] - 1) > 0.35:
                break
            tgt = sma(c, j, BB_WINDOW)
            if l[j] <= stop:
                res = ("stop", d[j], min(stop, o[j]), j - i); break
            if h[j] >= tgt:
                res = ("target", d[j], max(tgt, o[j]), j - i); break
        if res is None:
            j = min(n - 1, i + MAX_HOLD); res = ("timeout", d[j], c[j], j - i)
        trades.append({"signal": d[i], "entry": round(e, 2), "exit_date": res[1],
                       "exit_price": round(res[2], 2), "why": res[0], "bars": res[3],
                       "pct": round(100 * (res[2] / e - 1), 2)})
        i = j + 1

    last = n - 1
    w = c[last - BB_WINDOW + 1:last + 1]
    sd = _st.pstdev(w); m20 = sum(w) / BB_WINDOW
    s200 = sma(c, last, TREND_WINDOW)
    pcts = [t["pct"] for t in trades]
    fires = entry_signal(c, last)

    out = {
        "symbol": sym, "as_of_bar": d[last], "close": round(c[last], 2),
        "in_universe": exclusion_reason(sym) is None,
        "excluded_because": exclusion_reason(sym),
        "fires_today": fires,
        "sigmas_below_mean": round((m20 - c[last]) / sd, 2) if sd else None,
        "needs_sigmas": SIGMA,
        "pct_vs_200sma": round(100 * (c[last] / s200 - 1), 1),
        "blocked_by_trend_floor": c[last] <= s200,
        "plan": ({"entry": round(c[last], 2), "target": round(m20, 2),
                  "target_pct": round(100 * (m20 / c[last] - 1), 1),
                  "stop": round(c[last] * (1 - STOP_PCT), 2),
                  "max_hold_sessions": MAX_HOLD} if fires else None),
        "record": ({"trades": len(pcts),
                    "win_pct": round(100 * sum(1 for x in pcts if x > 0) / len(pcts), 1),
                    "mean_pct": round(sum(pcts) / len(pcts), 2),
                    "median_pct": round(sorted(pcts)[len(pcts) // 2], 2),
                    "best_pct": max(pcts), "worst_pct": min(pcts),
                    "judgeable": len(pcts) >= 10,
                    "caveat": (None if len(pcts) >= 10 else
                               f"only {len(pcts)} trades — too few to call better or worse "
                               f"than average; a bootstrap of a tiny same-signed sample gives "
                               f"a falsely narrow interval")}
                   if pcts else None),
        "recent_trades": trades[-8:][::-1],
        "note": ("Settled daily bars, not live prices. The rule firing is not an "
                 "instruction — Swing is in a 12-week paper forward test and nothing "
                 "has been validated against a broker yet."),
    }
    return out


def get_forward_test_status() -> dict:
    """The Swing paper forward test: what is being tested, and what a NORMAL
    result looks like — simulated and recorded BEFORE the window opened.

    The expectations matter as much as the result. There is a ONE IN FIVE
    chance the 12 weeks loses money while the strategy works exactly as
    measured, because losses cluster. So a losing quarter is not evidence of
    failure and a +10% quarter is not evidence of skill; only outside roughly
    -12% is there anything to explain. P&L is recorded but NOT graded.
    """
    return {
        "strategy": "mean_reversion_swing", "broker": "IBKR paper (DUP656969)",
        "start": "2026-08-24", "end": "2026-11-16", "weeks": 12,
        "capital_usd": 100000, "position_pct": 5, "max_open": 15,
        "universe_size": 244,
        "backtest": {"trades": 2310, "win_pct": 72.8, "mean_per_trade_pct": 1.06,
                     "worst_trade_pct": -23.9, "median_hold_sessions": 7,
                     "live_baseline_pct": 0.97,
                     "why_lower": "entry at the next open rather than the signal close "
                                  "costs about 0.09%/trade — that is the delay, not slippage"},
        "expected_12_weeks": {
            "median_pct": 4.2, "p5_pct": -5.0, "p95_pct": 12.6,
            "prob_loses_money_pct": 21, "typical_worst_drawdown_pct": -8.3,
            "method": "block bootstrap, 20k runs — losses resampled in contiguous runs "
                      "because bad conditions persist for months. Resampling trades "
                      "INDEPENDENTLY would say 5%, understating the risk fourfold."},
        "graded_on": ["signal fidelity vs the committed harness", "every fill traces to a signal",
                      "entry slippage", "stop gap-through behaviour", "no silent failures",
                      ">=15 completed trades"],
        "NOT_graded_on": ["P&L", "win rate", "expectancy"],
        "gates_file": "FORWARD_TEST_GATES_V1.md",
        "harness": "strategies/backtests/studies/mean_reversion_v2.py",
    }


# ---------------------------------------------------------------------------
# INDEX SHORT STRANGLE
#
# Owner, 30 Aug 2026: "all functionality we need to expose from tradepro as mcp
# so we can improve them if needed". The strangle suite was 0% exposed — a whole
# day's work (8 markets, the threshold rule, the Monte Carlo, the per-contract
# economics) was reachable only by running a CLI on this machine, which is
# exactly the thing that makes a strategy impossible to review from a chat.
#
# These call the CLI modules IN-PROCESS rather than through /api. The strangle
# jobs run in Lambda and write no API state, so there is no endpoint to proxy;
# going through one would mean inventing a server round-trip for a computation
# that is local. Reading the same modules the email uses also guarantees an MCP
# answer and an emailed answer cannot diverge.


def get_index_strangle_markets() -> dict:
    """The eight configured index-strangle markets: volatility gate, contract
    size, settlement style, and which markets are the SAME underlying bet at a
    different size (`family`)."""
    from ..cli.index_strangle_paper import MARKETS, STRIKE_MULT, DTE_SET, MARGIN_PCT
    return {
        "ok": True,
        "strike_rule": f"{STRIKE_MULT}x expected daily move, centred on the forward",
        "expiries": DTE_SET,
        "margin_pct_assumed": MARGIN_PCT,
        "markets": [
            {"market": m, "index": c["index"], "vol_index": c["vol"],
             "vol_gate": c["vol_max"], "vol_scale": c["vol_scale"],
             "lot": c["lot"], "strike_grid": c["grid"], "rate": c["rate"],
             "family": c["family"], "currency": c["ccy"],
             "product": c["product"], "note": c["note"]}
            for m, c in MARKETS.items()],
        "note": ("markets sharing a `family` are one bet at different contract "
                 "sizes, not independent opportunities"),
    }


def get_index_strangle_candidates(market: str = "") -> dict:
    """Today's strangle decision for each market: trade or stand aside, the
    strikes, and what one contract gains or loses in money.

    `market` optionally narrows to one (e.g. "NIFTY"); default is all eight.
    Stand-aside rows are returned too — they are the only way to tell whether
    the volatility gate is set correctly.
    """
    from ..cli.index_strangle_paper import (
        MARKETS, decide, economics, _evidence)
    names = ([m.strip().upper() for m in market.split(",") if m.strip()]
             or list(MARKETS))
    unknown = [m for m in names if m not in MARKETS]
    if unknown:
        return {"ok": False, "error": f"unknown market(s): {unknown}",
                "known": sorted(MARKETS)}
    ev = _evidence()
    rows = []
    for m in names:
        r = decide(m)
        econ = economics(r, ev.get(m))
        if econ:
            r["economics"] = econ
        rows.append(r)
    live = [r for r in rows if r.get("status") == "CANDIDATE"]
    return {
        "ok": True,
        "candidate_count": len(live),
        "evaluated": len(rows),
        "candidates": rows,
        "reminder": ("PAPER RECORD, nothing is placed. Credits are MODELLED "
                     "Black-Scholes with no bid-ask charged; loss figures are "
                     "the strategy's realised history scaled to one contract."),
    }


def get_index_strangle_evidence(market: str = "") -> dict:
    """The committed simulation evidence behind the strangle email: historical
    performance, the blocked-bootstrap Monte Carlo, the crash stress, and the
    threshold rule's full working.

    Reads the versioned artifact the email quotes, so an MCP answer and an
    emailed number cannot disagree. No network, no recompute.
    """
    from ..cli.index_strangle_paper import _evidence
    ev = _evidence()
    if not ev:
        return {"ok": False, "error": "evidence file missing or unreadable"}
    if market:
        names = [m.strip().upper() for m in market.split(",") if m.strip()]
        unknown = [m for m in names if m not in ev]
        if unknown:
            return {"ok": False, "error": f"no evidence for {unknown}",
                    "known": sorted(ev)}
        ev = {m: ev[m] for m in names}
    return {
        "ok": True,
        "markets": ev,
        "how_to_read": {
            "returns": "% of collateral (put strike x lot), comparable across markets",
            "mc_blocked": ("forward Monte Carlo, stationary block bootstrap — the "
                           "figure to use, because losses cluster"),
            "mc_iid": ("same simulation without clustering; shown only so the GAP "
                       "to mc_blocked is visible"),
            "stress": ("worst single day in history priced as if held through it. "
                       "An UPPER BOUND on one day — NOT a claim about how often "
                       "the gate lets one through"),
            "limit": ("the Monte Carlo resamples only trades the gate ALLOWED, so "
                      "no crash day is in it and its p5 is not a worst case"),
        },
    }


def get_index_strangle_threshold_rule(market: str = "") -> dict:
    """Why each volatility gate is the number it is.

    The gate is COMPUTED, not chosen: of a half-point grid, the largest
    threshold admitting zero trades inside any declared crisis window. Returns
    the chosen value plus every candidate and what it would have leaked, so the
    choice can be audited rather than trusted.
    """
    from ..cli.index_strangle_paper import MARKETS, _evidence
    ev = _evidence()
    if not ev:
        return {"ok": False, "error": "evidence file missing"}
    names = ([m.strip().upper() for m in market.split(",") if m.strip()]
             or list(ev))
    out = {}
    for m in names:
        if m not in ev:
            continue
        rule = ev[m].get("threshold_rule") or {}
        chosen = rule.get("chosen")
        looser = [g for g in (rule.get("grid") or []) if g["threshold"] > chosen]
        out[m] = {
            "configured": MARKETS[m]["vol_max"] if m in MARKETS else None,
            "chosen_by_rule": chosen,
            "agrees": rule.get("matches_config"),
            "crisis_windows": rule.get("windows"),
            "capped_by": (f"{looser[0]['threshold']} would have leaked "
                          f"{looser[0]['leaks']}" if looser else None),
            "grid": rule.get("grid"),
        }
    return {
        "ok": True,
        "rule": ("largest threshold on a half-point grid admitting ZERO trades "
                 "inside any declared crisis window"),
        "caveat": ("the windows are hindsight, so this is a ROBUSTNESS rule — "
                   "evidence the gate would have sat out the last four crises, "
                   "and none that it will sit out the next"),
        "markets": out,
    }


def get_index_strangle_alerts() -> dict:
    """Intraday alerts on today's recorded strangles: index moved past its
    threshold, price closed on a strike, or the volatility premise expired.
    Reports the MOMENT only — what to do about it is deliberately not automated.
    """
    from ..cli.index_strangle_alert import check, MOVE_PCT, STRIKE_NEAR_PCT, VOL_RISE
    try:
        hits = check()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:300]}
    return {"ok": True, "alert_count": len(hits), "alerts": hits,
            "thresholds": {"move_pct": MOVE_PCT,
                           "strike_near_pct": STRIKE_NEAR_PCT,
                           "vol_rise_points": VOL_RISE},
            "note": "each threshold fires once per session"}


def run_index_strangle_sim(market: str, dte: int = 7, paths: int = 5000,
                           trades: int = 50) -> dict:
    """Re-run the backtest and forward Monte Carlo for ONE market, live.

    Use this to test a change — a different expiry, more paths — WITHOUT
    touching the committed evidence the email quotes. `market` is required and
    single, because a full eight-market run takes ~20s and does not belong
    behind a chat prompt. Default paths are lowered from the committed 20,000
    for the same reason.
    """
    from ..cli.index_strangle_paper import MARKETS
    from ..cli.index_strangle_sim import simulate
    m = (market or "").strip().upper()
    if m not in MARKETS:
        return {"ok": False, "error": f"unknown market {market!r}",
                "known": sorted(MARKETS)}
    if paths > 50_000 or trades > 500:
        return {"ok": False, "error": "paths<=50000 and trades<=500"}
    try:
        res = simulate(m, dte=dte, paths=paths, trades=trades)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:300]}
    return {"ok": True, "result": res,
            "note": ("ad-hoc run — does NOT update the committed evidence file "
                     "the email quotes")}


# ---------------------------------------------------------------------------
# STRANGLE DECISION HISTORY
#
# Owner, 31 Aug 2026: "i need to be able to see these decisions for the daily
# ones so i can ask another agent to verify how we doing with this strategy".
#
# Exposed over MCP rather than as another desk screen, deliberately — he has
# asked repeatedly for FEWER surfaces ("tradepro shd be slimmer and accurate").
# A reviewing agent needs the data queryable, not rendered.
#
# THE REFUSALS ARE INCLUDED BY DEFAULT. This strategy's edge is what the
# volatility gate declines to trade, so a review that sees only the trades
# cannot judge whether the gate is set correctly — it would be grading the
# strategy on the half of its behaviour that isn't the point.


def get_strangle_decisions(market: str = "", days: int = 30,
                           decision: str = "") -> dict:
    """Daily index-strangle decisions: what was decided, and WHY.

    Every evaluation is recorded, INCLUDING stand-asides. Each row carries the
    inputs the decision turned on — the volatility reading, the threshold it
    was judged against, the spot and whether that spot came from the session
    open or a stale previous close — so a decision can be re-judged later
    without re-deriving anything or assuming the rule never changed.

    `decision` narrows to CANDIDATE or STAND_ASIDE; empty returns both.
    """
    params = {"days": days}
    if market:
        params["market"] = market.strip().upper()
    if decision:
        params["decision"] = decision.strip().upper()
    try:
        d = _get("/api/strangle-decisions", params=params)
    except ApiUnreachable as exc:
        return _unreachable_envelope("get_strangle_decisions", exc)
    rows = d.get("rows") or []
    return {
        "ok": True,
        "count": len(rows),
        "rows": rows,
        "how_to_read": {
            "decision": "CANDIDATE = the gate opened; STAND_ASIDE = it refused",
            "provisional": ("TRUE means the strikes were priced off the PREVIOUS "
                            "close because the session had not opened — a real "
                            "decision, but not a placeable trade. Exclude these "
                            "when judging fills."),
            "spot_basis": "session_open (final) vs prior_close (provisional)",
            "outcome_pct": ("% of collateral, same unit as the published "
                            "evidence. NULL until a grader fills it in — a "
                            "decision is recorded when MADE, and grading it "
                            "before the session closes would be lookahead."),
            "caveat": ("credit_modelled is Black-Scholes off a volatility index "
                       "with no skew and no bid-ask. It is NOT a traded price."),
        },
    }


def get_strangle_decision_summary(days: int = 30) -> dict:
    """Per-market tally: evaluated, traded, DECLINED, provisional, graded.

    Reports declined alongside traded on purpose. The volatility gate is the
    whole strategy; a summary showing only what was traded cannot answer
    whether the gate is set right, which is the actual question a reviewer is
    being asked to settle.
    """
    try:
        d = _get("/api/strangle-decisions/summary", params={"days": days})
    except ApiUnreachable as exc:
        return _unreachable_envelope("get_strangle_decision_summary", exc)
    return {"ok": True, "rows": d.get("rows") or [], "note": d.get("note"),
            "window_days": days}


def get_strangle_live_pnl(days: int = 1) -> dict:
    """The desk's P&L RIGHT NOW: closed trades plus the live mark on what is open.

    Owner, 8 Sep 2026: "we shd be able to see live pnl at any point of time."
    Both halves already existed and nothing added them up — realised sat in the
    decision log, the open position was marked continuously by the broker, and
    the screen said "P&L lands when the position closes".

    `total` is null unless BOTH halves are known. A realised figure added to an
    unknown open one is a number that looks complete and is not.

    Read `warnings` before quoting the total. In particular the decision log
    holds ONE row per market per session, so a day with two round-trips reports
    a realised result and an open position that may belong to different trades.
    """
    try:
        d = _get("/api/strangle-decisions/pnl", params={"days": days})
    except ApiUnreachable as exc:
        return _unreachable_envelope("get_strangle_live_pnl", exc)
    return {
        "ok": True,
        "as_of_utc": d.get("asOfUtc"),
        "broker": d.get("broker"),
        "realised": d.get("realised"),
        "open": d.get("open"),
        "total": d.get("total"),
        "warnings": d.get("warnings") or [],
        "how_to_read": {
            "total": ("closed + live mark on open. NULL means the open half "
                      "could not be read — that is UNKNOWN, never flat."),
            "open.unrealised": ("marked by the broker on every request. This desk "
                                "sells premium, so a FALLING option price is a GAIN."),
            "open.unmarkable": ("legs the broker returned no mark for. They are "
                                "EXCLUDED from the figure, so the total understates "
                                "the book by however many are listed."),
            "realised.shadow": ("trades the volatility gate REFUSED and we placed "
                                "anyway, kept apart on purpose — averaging them "
                                "with gated trades destroys the measurement."),
        },
    }


def get_strangle_stats(days: int = 90) -> dict:
    """Desk statistics over a window — and what the sample cannot yet support.

    Owner, 8 Sep 2026: "we need proper stats."

    Read `caveats` FIRST. As of writing, every closed automated trade is a
    SHADOW fill (the gate refused and we placed anyway), so nothing here
    measures the strategy as designed; and three of five exits fired on the
    stale_overnight defect fixed that day, which are not strategy decisions.

    Ratios are withheld below a stated minimum rather than quoted thin —
    `winRateWithheld` says how many trades there are and how many are needed.
    Counts, totals and extremes are always safe to read.

    There is deliberately NO single all-in number: the automated desk is paper
    USD and the manual India book is real money in INR.
    """
    try:
        d = _get("/api/strangle-decisions/stats", params={"days": days})
    except ApiUnreachable as exc:
        return _unreachable_envelope("get_strangle_stats", exc)
    return {
        "ok": True,
        "as_of_utc": d.get("asOfUtc"),
        "window_days": d.get("windowDays"),
        "automated": d.get("automated"),
        "manual": d.get("manual"),
        "caveats": d.get("caveats") or [],
        "how_to_read": d.get("howToRead"),
    }


# ---------------------------------------------------------------------------
# Closing option positions.
#
# Owner, 31 Aug 2026: "u shd be able to close them" — and TradePro could not.
# Three short puts sat open with every option path assuming a matched PAIR, so
# a lone put had no exit at all and the broker session had to be handed back
# for a manual close. A strategy that can open a position it cannot close is
# not finished.
# ---------------------------------------------------------------------------

def get_open_option_positions() -> dict:
    """Open OPTION positions on the PAPER account, with P&L — the closeable set.

    11 Dec 2026: a reviewing agent read "0 positions" as a broken tool while
    the owner's LIVE account held 30+. This has always read the paper account,
    which TradePro can trade; the reply now says so and names the live tools.

    Reads the broker, not the OMS: the broker is golden source for what is
    actually held. Short premium is the norm here, so a NEGATIVE quantity is
    expected and a FALLING price is a GAIN.

    Forces a FRESH read. IBKR serves positions from a cache that does not clear
    on its own — on 31 Aug 2026 three closed puts kept reporting as open, with
    identical P&L, for minutes after their orders filled. An agent asked to
    verify what is held must not be handed that snapshot.
    """
    try:
        d = _get("/api/integrations/ibkr/positions", params={"fresh": "true"})
    except ApiUnreachable as exc:
        return _unreachable_envelope("get_open_option_positions", exc)
    if d.get("error"):
        return {"ok": False, "error": d["error"], "positions": []}
    opts = [p for p in (d.get("positions") or []) if p.get("isOption")]
    return {
        "ok": True,
        "account": "PAPER",
        "broker": d.get("broker") or d.get("mode"),
        "live_book": ("This is the PAPER account, not the owner's live book. For live option positions use "
                      "put_book (short puts) and live_book_exposure (every position, calls included); both are "
                      "the nightly statement, as of the last close."),
        "count": len(opts),
        "positions": opts,
        "unrealised_total": round(sum(p.get("unrealisedAbs") or 0 for p in opts), 2),
        "how_to_read": {
            "quantity": "negative = SHORT, which is what this desk sells",
            "averagePricePaid": ("per SHARE. IBKR reports an option's cost basis "
                                 "multiplied by 100; that mismatch once made a "
                                 "winning position read as -99%."),
            "pnl": "a short gains when the price FALLS — you buy it back cheaper",
        },
    }


def close_option_leg(symbol: str, expiry: str, strike: float, right: str,
                     contracts: int = 1) -> dict:
    """Buy back ONE short option contract. Paper only.

    REFUSES if the account is not actually short that contract, because the
    same BUY would then OPEN A LONG rather than close anything — a different
    trade, paid for instead of collected. That guard is the whole reason this
    exists as its own tool: the paired close endpoint would have bought a call
    the account did not own when asked to close a put-only book.

    `expiry` is YYYY-MM-DD, `right` is P or C.
    """
    right = (right or "").strip().upper()
    if right not in ("P", "C"):
        return {"ok": False, "error": "right must be P or C"}
    try:
        d = _post("/api/integrations/ibkr/option-leg", json_body={
            "symbol": symbol.strip().upper(), "expiry": expiry.strip(),
            "strike": strike, "right": right, "side": "BUY",
            "contracts": contracts, "closingOnly": True,
        })
    except ApiUnreachable as exc:
        return _unreachable_envelope("close_option_leg", exc)
    return d


def get_strangle_manual_trades(market: str = "", days: int = 90) -> dict:
    """REAL fills from manually-placed strangles — the honest prices.

    Owner, 31 Aug 2026: "it got closed but lets record these so we can learn
    from it", and "we need to start storing these execution data as no platform
    will provide these for free".

    WHY THESE ROWS MATTER MORE THAN ANY BACKTEST HERE. Every published figure
    for this strategy is Black-Scholes off a volatility index — no skew, no
    bid-ask, no evidence anyone would be filled there. On 31 Aug the model said
    roughly -12,000 on 150 lots while the real position made +396 on 30. These
    are the only honest prices this project has, and they CANNOT be backfilled.

    `followed_signal` is the column to read first: it separates "the strategy
    did this" from "the owner did this", and on 31 Aug they differed on every
    leg.
    """
    params = {"days": days}
    if market:
        params["market"] = market.strip().upper()
    try:
        d = _get("/api/strangle-manual-trades", params=params)
    except ApiUnreachable as exc:
        return _unreachable_envelope("get_strangle_manual_trades", exc)
    rows = d.get("rows") or []
    return {"ok": True, "count": len(rows), "rows": rows,
            "caveat": ("these are ACTUAL fills — compare them against "
                       "credit_modelled in the decision log, never the reverse")}


def get_strangle_manual_trade_summary(days: int = 90) -> dict:
    """Per-market tally of REAL manual strangle fills.

    `with_pnl` is reported separately from `trades` deliberately: a mean over
    rows that mostly lack a P&L is a number that looks like evidence and is
    not. Check it before quoting mean_pnl.
    """
    try:
        d = _get("/api/strangle-manual-trades/summary", params={"days": days})
    except ApiUnreachable as exc:
        return _unreachable_envelope("get_strangle_manual_trade_summary", exc)
    return {"ok": True, "rows": d.get("rows") or [], "note": d.get("note")}


def record_strangle_manual_trade(market: str, entry_date: str,
                                 put_strike: float | None = None,
                                 call_strike: float | None = None,
                                 realised_pnl: float | None = None,
                                 lots: int = 1, exit_date: str = "",
                                 account: str = "", product: str = "",
                                 followed_signal: bool | None = None,
                                 notes: str = "") -> dict:
    """Book one REAL manually-placed strangle.

    Deliberately permissive about what is known: a trade recorded with only
    strikes and a P&L is far better than one not recorded because the leg
    prices were not to hand. Precision can be added later — a fill nobody
    wrote down is gone for good.
    """
    body = {"market": market.strip().upper(), "entryDate": entry_date,
            "lots": lots, "putStrike": put_strike, "callStrike": call_strike,
            "realisedPnl": realised_pnl, "followedSignal": followed_signal,
            "notes": notes or None}
    if exit_date:
        body["exitDate"] = exit_date
    if account:
        body["account"] = account
    if product:
        body["product"] = product
    try:
        return _post("/api/strangle-manual-trades", json_body=body)
    except ApiUnreachable as exc:
        return _unreachable_envelope("record_strangle_manual_trade", exc)


def flatten_short_options() -> dict:
    """Buy back EVERY short option at the broker — the end-of-day sweep.

    Owner, 31 Aug 2026: "a auto close one on either profit or end of day",
    "lets get in and out at end".

    Works off the BROKER's positions rather than a local ledger, so a stale
    ledger cannot leave open the very position it believed it had closed.
    Every leg is reported individually: a sweep that closes three of four legs
    has left a naked short, and calling that "flat" is a failure this desk has
    already been bitten by. Check `failed` before believing `ok`.
    """
    try:
        d = _post("/api/integrations/ibkr/options/flatten")
    except ApiUnreachable as exc:
        return _unreachable_envelope("flatten_short_options", exc)
    return d


# ── pre-earnings watch (per-symbol spec engine) ──────────────────────────

def preearnings_status(symbol: str = "MU") -> dict:
    """The engine's current state for one symbol: config, last evaluation,
    fired alerts, gate trace, and the live options context. Built for the
    owner's verification loop — 'have the logic exposed as mcp so claude can
    connect and verify' — so an external Claude can audit what the engine
    decided and WHY without reading Lambda logs."""
    import requests
    sym = symbol.upper()
    base, headers = _api_base(), _auth_headers()

    def kv(key):
        try:
            r = requests.get(f"{base}/api/settings-kv/{key}", headers=headers,
                             timeout=_default_timeout())
            return r.json().get("value") if r.status_code == 200 else None
        except Exception:  # noqa: BLE001
            return None

    cfg = kv(f"preearnings_cfg_{sym}")
    state = kv(f"preearnings_state_{sym}")
    board = None
    try:
        r = requests.get(f"{base}/api/today-setups/preearnings/latest",
                         headers=headers, timeout=_default_timeout())
        if r.status_code == 200:
            art = (r.json() or {}).get("artifact") or {}
            board = next((c for c in art.get("candidates_v2", [])
                          if c.get("symbol") == sym), None)
    except Exception:  # noqa: BLE001
        pass
    opts = None
    try:
        from ..cli.preearnings_watch import _confirmed_print, _options_context
        token = _resolve_api_token()
        prints = _confirmed_print(base, token, sym)
        if len(prints) == 1:
            opts = _options_context(base, token, sym, prints[0][0])
    except Exception as exc:  # noqa: BLE001
        opts = {"status": "INSUFFICIENT", "reason": str(exc)[:80]}
    return {"symbol": sym, "config": cfg,
            "last_evaluation": (state or {}).get("last_eval"),
            "fired_alerts": sorted((state or {}).get("fired", {}).items())[-15:],
            "board_row": board, "options_context": opts,
            "note": "alerts fire once per state transition; levels recompute "
                    "from live EMA20/ATR14 each run; nothing here is an "
                    "execution instruction"}


def preearnings_evaluate(symbol: str = "MU") -> dict:
    """Run one evaluation cycle NOW (same code path as the schedule) and
    return the primary action, detail and gate trace — without sending
    alerts, without saving state, without touching the board. A pure
    verification read for an external Claude."""
    from ..cli.preearnings_watch import MU_DEFAULT_CFG, evaluate
    sym = symbol.upper()
    base = _api_base()
    token = _resolve_api_token()
    import requests
    r = requests.get(f"{base}/api/settings-kv/preearnings_cfg_{sym}",
                     headers=_auth_headers(), timeout=_default_timeout())
    cfg = (r.json().get("value") if r.status_code == 200 else None) \
        or (MU_DEFAULT_CFG if sym == "MU" else None)
    if not cfg:
        return {"symbol": sym, "error": f"no preearnings_cfg_{sym} — onboard "
                                        f"the symbol first (addendum §2.2)"}
    (action, detail, alerts, row), gates = evaluate(sym, cfg, base, token,
                                                    {"fired": {}})
    return {"symbol": sym, "action": action, "detail": detail,
            "would_alert": [a[0] for a in alerts], "gates": gates,
            "board_row_preview": row}


def get_option_chain_context(symbol: str, anchor_date: str | None = None) -> dict:
    """The captured option chain for any symbol, aggregated the way a human
    reads it: per-expiry ATM IV and implied move (term structure), event
    premium vs `anchor_date` (defaults to the next confirmed print if one
    exists), put/call OI ratio, and the top OI strikes near spot. Raw enough
    for an external Claude to INVESTIGATE, shaped enough to read. The §13
    forbidden-conclusions rules apply: context, never a directional signal."""
    from ..cli.preearnings_watch import _confirmed_print, _options_context
    sym = symbol.upper()
    base = _api_base()
    token = _resolve_api_token()
    import datetime as _d
    anchor = anchor_date
    as_of = None
    if anchor:
        try:
            ad = _d.date.fromisoformat(str(anchor)[:10])
        except ValueError:
            return {"symbol": sym, "error": f"anchor_date must be YYYY-MM-DD, got {anchor!r}"}
        if ad <= _d.date.today():
            # A date in the past (or today) means "the chain AS CAPTURED on that
            # day". It used to be read as a print date for the event premium,
            # while the chain itself was always the latest capture, so the
            # answer silently ignored the date that was asked for.
            as_of = ad.isoformat()
            anchor = "9999-12-31"
    if not anchor:
        prints = _confirmed_print(base, token, sym)
        anchor = prints[0][0] if len(prints) == 1 else "9999-12-31"
    out = _options_context(base, token, sym, anchor, as_of=as_of)
    out["symbol"] = sym
    out["anchor_date"] = anchor_date or anchor
    out["anchor_meaning"] = ("chain as captured on or before this date" if as_of
                             else "print date for the event premium")
    from ..cli.preearnings_watch import source_mix_note
    # MEASURED, NOT ASSUMED (5 Dec 2026): this said "mostly ibkr-sourced" for
    # every symbol; most rows were in fact Yahoo, at ~2x IBKR's bid/ask width.
    out["note"] = (f"captured daily by the chain lane — {source_mix_note(out.get('source_mix'))}; "
                   "Yahoo bid/ask runs about twice IBKR's width. Large OI is "
                   "positioning context, not support/resistance")
    return out


def symbol_workup(symbol: str) -> dict:
    """The DECISION BRIEF for one symbol — the in-house version of the
    advisor's CRDO memo, composed from everything the desk already measures.
    Owner, 8 Sep: 'I had to take the CRDO decision myself... we cannot have
    a uniform parameter for all symbols.' This is the per-symbol analyst
    surface: state+triggers, ITS OWN calibration (n disclosed), options
    context (IV/HV, RR, event premium, term structure), vitals, sector
    position among today's movers, journal history, and the honest limits
    (what the desk cannot know: earnings-call quality, news narrative)."""
    import requests
    sym = symbol.upper()
    base = _api_base()
    token = _resolve_api_token()
    H = _auth_headers()
    out = {"symbol": sym}
    st = preearnings_status(sym)
    out["decision"] = st.get("last_evaluation")
    out["board_row"] = st.get("board_row")
    out["options"] = st.get("options_context")
    cfg = st.get("config") or {}
    out["calibration"] = cfg.get("calibration") or {
        "note": "NOT on the watch — no per-symbol calibration exists; "
                "any parameter you see is a population default"}
    out["proposals_disabled"] = cfg.get("proposals_disabled")
    out["owner_levels"] = cfg.get("owner_alert_levels")
    try:
        from ..cli.preearnings_watch import key_stats_for
        out["vitals"] = key_stats_for(sym)
    except Exception:  # noqa: BLE001
        pass
    try:
        r = requests.get(f"{base}/api/today-setups/preearnings/latest",
                         headers=H, timeout=_default_timeout())
        m = ((r.json() or {}).get("artifact") or {}).get("movers") or {}
        rank = next((f"gainer #{i+1} ({x['chg_pct']:+.1f}%)"
                     for i, x in enumerate(m.get("gainers", []))
                     if x["symbol"] == sym), None) or \
               next((f"loser #{i+1} ({x['chg_pct']:+.1f}%)"
                     for i, x in enumerate(m.get("losers", []))
                     if x["symbol"] == sym), None)
        out["today_vs_market"] = rank or "not among today's top movers"
    except Exception:  # noqa: BLE001
        pass
    out["journal"] = ((st.get("config") or {}), )
    try:
        stt = requests.get(f"{base}/api/settings-kv/preearnings_state_{sym}",
                           headers=H, timeout=_default_timeout())
        j = (stt.json().get("value") or {}).get("journal") if stt.status_code == 200 else None
        out["journal"] = j or []
    except Exception:  # noqa: BLE001
        out["journal"] = []
    # ALT DATA, so the owner's external review loop sees exactly what the
    # board sees. Context only — nothing here gates, and a reviewer told
    # "insiders are buying" without being told insiders sell 33x more often
    # would draw the wrong conclusion, so the lines carry their own base rate.
    try:
        from ..quiver import insider_buys, insider_sells, gov_contract_surge
        _one = {sym.upper()}
        _alt = {
            "insider_buys": insider_buys(_one, within_days=180).get(sym.upper()),
            "insider_sells": insider_sells(_one, within_days=90).get(sym.upper()),
            "gov_contracts": gov_contract_surge(_one).get(sym.upper()),
        }
        out["alt_data"] = ({k: v for k, v in _alt.items() if v}
                           or "no insider or federal-contract activity on record")
    except Exception as exc:  # noqa: BLE001 — a third party may not break a workup
        out["alt_data"] = f"unavailable: {str(exc)[:70]}"

    out["not_covered_here"] = (
        "earnings-call quality, guidance narrative, customer concentration, "
        "news — the desk measures price/vol/options structure; the "
        "fundamental story is your advisor loop's half. Both halves were "
        "needed for CRDO and both will be needed again.")
    return out


# ── Momentum rotation (core engine) — backtest, READ-ONLY ────────────────
# Owner, 12 Nov 2026: "we need to expose our functionality by mcp so claude
# can optimize it". Both tools only COMPUTE: no orders, no writes. The rules
# are pre-registered in MOMENTUM_ROTATION_GATES_V1.md; an override is a
# variant to REPORT, not a new rule.

def backtest_momentum_rotation(overrides: dict | None = None) -> dict:
    """Backtest the monthly momentum rotation on the golden store."""
    from dataclasses import fields

    from ..momentum_rotation import Params, ensure_panels, run, with_overrides
    allowed = sorted(f.name for f in fields(Params))
    try:
        p = with_overrides(**(overrides or {}))
        warming = ensure_panels(p.symbols)
        if warming:
            return {**warming, "allowed": allowed}
        return run(overrides)
    except (TypeError, ValueError) as exc:
        return {"error": f"bad override: {exc}", "allowed": allowed}


def compare_momentum_rotation_variants(variants: list[dict]) -> dict:
    """Run several variants on the same data; every row is reported."""
    from dataclasses import fields

    from ..momentum_rotation import Params, compare, ensure_panels, with_overrides
    allowed = sorted(f.name for f in fields(Params))
    variants = variants[:40]
    try:
        keys = {with_overrides(**(v or {})).symbols for v in variants} or {None}
    except (TypeError, ValueError) as exc:
        return {"error": f"bad override: {exc}", "allowed": allowed}
    for k in keys:                       # usually one: every variant on the default universe
        warming = ensure_panels(k)
        if warming:
            return {**warming, "variants_run": 0, "allowed": allowed}
    return compare(variants)


def sweep_momentum_rotation(grid: dict, base: dict | None = None, periods: list | None = None,
                            skip: int = 0) -> dict:
    """Every combination of a grid of settings, per period, beside the control."""
    from dataclasses import fields

    from ..momentum_rotation import Params, ensure_panels, sweep, with_overrides
    allowed = sorted(f.name for f in fields(Params))
    try:
        warming = ensure_panels(with_overrides(**(base or {})).symbols)
        if warming:
            return {**warming, "returned": 0, "allowed": allowed}
        return {**sweep(grid, base, periods, skip), "allowed": allowed}
    except (TypeError, ValueError) as exc:
        return {"error": f"bad sweep: {exc}", "allowed": allowed}


def get_backtest_universe(symbols: list[str] | None = None) -> dict:
    """What a backtest can be run on: every name in the price snapshot with
    its first and last bar, whether it has a sector label, and — for
    `symbols` — which of them are not held. Read-only."""
    from .. import panel_snapshot as PS
    from ..momentum_rotation import _snapshot, load_universe
    snap = _snapshot()
    if snap is None:
        return {"_source": "bar store /_snapshots/daily_panel", "fetched_at": _now_iso(), "usable": False,
                **PS.status()}
    df, meta = snap
    default, sectors = load_universe()
    span = df.groupby("symbol")["date"].agg(["min", "max", "count"])
    want = [str(x).upper() for x in symbols] if symbols else list(span.index)
    rows = [{"symbol": s, "first_bar": str(span.at[s, "min"])[:10], "last_bar": str(span.at[s, "max"])[:10],
             "sessions": int(span.at[s, "count"]), "sector": sectors.get(s),
             "in_default_universe": s in set(default)} for s in want if s in span.index]
    return {"_source": "bar store /_snapshots/daily_panel", "fetched_at": _now_iso(),
            "built_at_utc": meta.get("built_at_utc"), "held": len(span), "default_universe": len(default),
            "not_held": [s for s in want if s not in span.index],
            "not_held_note": ("a name not held is read from the bar store if it is harvested, else reported as "
                              "`missing` by the backtest; ask the TradePro agent to add it to the harvest"),
            "no_sector_label": [r["symbol"] for r in rows if not r["sector"]],
            "symbols": rows}


#: Most price values in one answer. A tool answer lands in the asking agent's
#: context, not in a file: ~12,000 numbers is about as much CSV as it can
#: carry and copy into its own sandbox. Longer ranges come back in pages.
PRICE_PANEL_MAX_VALUES = 12_000


def price_panel(df, symbols: list[str], start: str | None, end: str | None, freq: str, field: str,
                max_values: int = PRICE_PANEL_MAX_VALUES) -> dict:
    """Pure: the snapshot's long frame -> one CSV page (date, one column a symbol)."""
    import pandas as pd

    from .. import panel_snapshot as PS
    col = {"total_return": "adj_close", "raw": "raw_close"}.get(field)
    if col is None:
        raise ValueError("field must be 'total_return' (dividends reinvested — use for returns) or 'raw' (the traded price)")
    rule = {"D": None, "W": "W-FRI", "M": "ME"}.get(str(freq).upper())
    if str(freq).upper() not in ("D", "W", "M"):
        raise ValueError("freq must be 'D' (daily), 'W' (last session of each week) or 'M' (last session of each month)")
    want = list(dict.fromkeys(str(s).upper() for s in symbols))
    if not want:
        raise ValueError("name at least one symbol")
    w = PS.wide(df, want)[col].sort_index()
    held = list(w.columns)
    if start:
        w = w[w.index >= pd.Timestamp(start)]
    if end:
        w = w[w.index <= pd.Timestamp(end)]
    w = w.dropna(how="all")
    if rule:
        # the last SESSION in each period, labelled with that session's own date
        last = w.groupby(w.index.to_period("W-FRI" if rule == "W-FRI" else "M")).tail(1)
        w = last
    rows_total = len(w)
    per_page = max(1, max_values // max(1, len(held)))
    page = w.iloc[:per_page]
    more = rows_total > per_page
    csv = page.round(2).to_csv(index_label="date", date_format="%Y-%m-%d", lineterminator="\n") if held else ""
    return {"symbols": held, "not_held": [s for s in want if s not in held], "field": field, "freq": str(freq).upper(),
            "rows": int(len(page)), "rows_in_range": int(rows_total),
            "first": str(page.index[0].date()) if len(page) else None,
            "last": str(page.index[-1].date()) if len(page) else None,
            "complete": not more,
            "next_start": str(w.index[per_page].date()) if more else None,
            "first_bar": {s: str(w[s].first_valid_index().date()) for s in held if w[s].first_valid_index() is not None},
            "csv": csv}


def get_price_panel(symbols: list[str], start: str | None = None, end: str | None = None,
                    freq: str = "W", field: str = "total_return") -> dict:
    """Closing prices for a list of tickers as CSV text, from the nightly snapshot."""
    from ..momentum_rotation import _snapshot
    snap = _snapshot()
    if snap is None:
        from .. import panel_snapshot as PS
        return {"_source": "bar store /_snapshots/daily_panel", "fetched_at": _now_iso(), "usable": False, **PS.status()}
    df, meta = snap
    try:
        out = price_panel(df, symbols, start, end, freq, field)
    except (TypeError, ValueError) as exc:
        return _err("get_price_panel", str(exc))
    pending = None
    try:
        from ..cli.bar_cache_reconvention import read_ledger
        from ..ibkr_bars import bar_store
        done = set(read_ledger(bar_store()))
        # an empty ledger means the nightly step has not run yet, not that every name is unconverted
        pending = [s for s in out["symbols"] if s not in done] if done else None
    except Exception:  # noqa: BLE001 — the caveat is extra; the prices are not
        pass
    note = ("total_return = close x dividend factor: use it for returns and signals. A blank cell = no bar that "
            "session (before the fund's first bar). ")
    if not out["complete"]:
        note += f"More rows: call again with start={out['next_start']} and append. "
    if pending:
        note += ("Not yet rewritten into the one price convention (small seams of up to a few percent possible in "
                 f"2025-26; fixed over the next nights): {', '.join(pending)}.")
    return {"_source": f"nightly snapshot built {meta.get('built_at_utc')}", "fetched_at": _now_iso(),
            **{k: v for k, v in out.items() if k != "csv"}, "price_convention_pending": pending, "note": note,
            "csv": out["csv"]}


def get_panel_snapshot_status() -> dict:
    """Is the nightly one-file price snapshot there, and how old is it? Long
    backtests (backtest_momentum_rotation) load it in seconds; without a
    usable one they read the whole bar store and answer "warming" for a long
    time. Read-only."""
    from .. import panel_snapshot as PS
    return {"_source": "bar store /_snapshots/daily_panel", "fetched_at": _now_iso(), **PS.status()}


def get_momentum_signal() -> dict:
    """The core engine's BUY / SELL / HOLD board and what paper execution did."""
    return _get("/api/today-setups/momentum_rotation/latest")


def get_relative_drop_orders() -> dict:
    """What the relative-drop lane did on the IBKR PAPER account: today's buys
    and each order's state, what it holds and when it sells, closed trades."""
    try:
        d = _get("/api/today-setups/relative-drop-orders/latest")
    except Exception as e:  # noqa: BLE001
        return _err("get_relative_drop_orders", str(e))
    art = d.get("artifact") or {}
    if not art:
        return _err("get_relative_drop_orders", "never published — this is NOT an empty book")
    return {"_source": "live://today-setups/relative-drop-orders", "fetched_at": _now_iso(), "ok": True, **art}


def get_sector_washout_candidates() -> dict:
    """The sector-washout PAPER forward test (SECTOR_WASHOUT_FORWARD_V1): the
    market gate, every sector fund's trigger conditions on the last settled
    session, today's triggers and the names to buy on paper, open and closed
    paper baskets, and the record against the spec's fixed bars. When SPY is
    not above its 200-day average the headline says "market gate off" and
    there are no candidates. A list; no orders."""
    try:
        d = _get("/api/today-setups/sector_washout/latest")
    except Exception as e:  # noqa: BLE001
        return _err("get_sector_washout_candidates", str(e))
    art = d.get("artifact") or {}
    if not art:
        return _err("get_sector_washout_candidates", "never published — this is NOT 'no triggers'")
    return {"_source": "api://today-setups/sector_washout/latest", "fetched_at": _now_iso(), "ok": True,
            **_freshness(d), **art}


def get_swing_playbook() -> dict:
    """The owner's swing playbook on PAPER (SWING_PLAYBOOK_V1): the nightly log
    (the three switches, fast-lane setup-A names and trend-lane names on the
    last settled close, open and closed log trades, the record against the
    review bars) and, under `paper_orders`, what the two IBKR PAPER order lanes
    did with it: buys at the next open, holdings, round trips, and each round
    trip beside the same trade as the log booked it (`book_vs_orders`). Both
    lanes FAILED their daily-close backtest; this is a forward test."""
    try:
        d = _get("/api/today-setups/swing_playbook/latest")
    except Exception as e:  # noqa: BLE001
        return _err("get_swing_playbook", str(e))
    art = d.get("artifact") or {}
    if not art:
        return _err("get_swing_playbook", "never published — this is NOT 'no candidates'")
    orders = {}
    for lane, board in (("fast_lane", "swing-playbook-orders"), ("trend_lane", "swing-playbook-trend-orders")):
        try:
            b = _get(f"/api/today-setups/{board}/latest")
            orders[lane] = ({**_freshness(b), **b["artifact"]} if b.get("artifact")
                            else {"error": "never published — this is NOT an empty book"})
        except Exception as e:  # noqa: BLE001 — named, never an empty book
            orders[lane] = {"error": f"not readable: {str(e)[:120]}"}
    return {"_source": "api://today-setups/swing_playbook/latest", "fetched_at": _now_iso(), "ok": True,
            **_freshness(d), **art, "paper_orders": orders}


def get_four_asset_core() -> dict:
    """The four-asset core held on IBKR PAPER under strategy id
    `four_asset_core_gbp`: S&P 500 (CSP1), Nasdaq 100 (EQQQ), long Treasuries
    (IBTL) and gold (SGLN) at 25% each, in pounds. FOUR_ASSET_GBP_V1 passed 4 of
    5 gates; without gold the worst fall is half as deep again, so gold stays at
    25%. Returns value and gain against the core size, weights, the 20-30% band
    reading (report only), orders working, the monthly ledger, distributions and
    `issues`. A value of null means a price or a fill price is missing: it is
    not zero. The quarterly reset is shown, not sent."""
    try:
        d = _get("/api/today-setups/four-asset-core/latest")
    except Exception as e:  # noqa: BLE001
        return _err("get_four_asset_core", str(e))
    art = d.get("artifact") or {}
    if not art:
        return _err("get_four_asset_core", "never published — this is NOT an empty book")
    return {"_source": "api://today-setups/four-asset-core/latest", "fetched_at": _now_iso(), "ok": True, **_freshness(d), **art}


def get_market_movers(limit: int = 25) -> dict:
    """Today's biggest gainers and losers across every harvested stock: the
    latest 5-minute close against the previous session's settled close. The
    market's list, not a signal. Names left OUT of the ranking are named with
    the reason: `no_bars` (no 5-minute bar this session), `behind` (bars from
    an earlier session) and `stale_prev_close` (the stored daily close is
    older than the previous session, so a move against it is not today's)."""
    try:
        d = _get("/api/today-setups/market-movers/latest")
    except Exception as e:  # noqa: BLE001
        return _err("get_market_movers", str(e))
    a = d.get("artifact") or {}
    n = max(1, min(int(limit or 25), 25))
    return {"_source": "api://today-setups/market-movers/latest", "fetched_at": _now_iso(), **_freshness(d),
            "as_of_utc": a.get("as_of_utc"), "session": a.get("session"), "bar_time_ny": a.get("bar_time_ny"),
            "prev_close_date": a.get("prev_close_date"),
            "scanned": a.get("scanned"), "ranked": a.get("ranked"),
            "not_ranked": {"no_bars": a.get("no_bars") or [], "behind": a.get("behind") or [],
                           "stale_prev_close": a.get("stale_prev_close") or []},
            "gainers": (a.get("gainers") or [])[:n], "losers": (a.get("losers") or [])[:n],
            "source": a.get("source"), "note": a.get("note"), "placed_orders": 0}
