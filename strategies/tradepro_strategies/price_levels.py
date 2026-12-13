"""Owner price levels: stored, watched, alerted once — and the levels board.

Owner, 12 Dec 2026. Three actions were missed in a row because nothing
watched the level: a short put that could have been closed in the green, a
second that came close, and a call spread that should have gone on. The owner
(or the reviewing agent, over MCP) stores a level with a note saying what it
is for; the 15-minute watcher emails ONCE when the price reaches it.

**An alert, not a signal.** No technical entry rule has passed a pre-registered
test here (see the evidence register). The board below shows where a name sits
against its averages as FACTS. The level is the owner's own; this module never
proposes one and places nothing.

Storage: settings-kv ``price_levels`` = {"levels": {id: {...}}, "as_of": ...},
written only through ``owner_inputs.apply(field="price_level")`` (audit-logged)
and by ``mark_fired`` below.
"""
from __future__ import annotations

import datetime as _dt
from typing import Any, Callable

KEY = "price_levels"
BOARD_UNIVERSE = "levels-board"
MAX_BOARD_NAMES = 40
FIRED_KEEP = 60
NOT_A_SIGNAL = ("Facts, not buy signals: no technical entry rule has passed a pre-registered test here "
                "(get_research_studies). Levels are the owner's own.")


# ── the stored levels ───────────────────────────────────────────────────

def levels_of(doc: Any) -> dict[str, dict]:
    lv = (doc or {}).get("levels") if isinstance(doc, dict) else None
    return {k: v for k, v in (lv or {}).items() if isinstance(v, dict) and v.get("symbol")}


def active(doc: Any) -> dict[str, dict]:
    return {k: v for k, v in levels_of(doc).items() if v.get("status") == "active"}


def reached(level: dict, price: float) -> bool:
    return price >= float(level["level"]) if level.get("op") == ">=" else price <= float(level["level"])


def regular_session(now: _dt.datetime | None = None) -> bool:
    """True in the US regular session (09:30–16:00 New York, Mon–Fri).

    Levels are judged on regular-session prices only: an after-hours print on
    a few hundred shares must not fire a level the session never touched.
    Exchange holidays are not known here; on one, quotes do not move, so a
    level cannot newly be reached.
    """
    from zoneinfo import ZoneInfo
    t = (now or _dt.datetime.now(_dt.timezone.utc)).astimezone(ZoneInfo("America/New_York"))
    return t.weekday() < 5 and (9, 30) <= (t.hour, t.minute) < (16, 0)


def evaluate(doc: Any, quotes: dict[str, dict], *, now: _dt.datetime | None = None) -> list[dict]:
    """Every active level its quote has reached. Does not change `doc`."""
    out = []
    for ident, lv in sorted(active(doc).items()):
        q = quotes.get(lv["symbol"]) or {}
        px = q.get("price")
        if px is None or not reached(lv, float(px)):
            continue
        out.append({"id": ident, "symbol": lv["symbol"], "op": lv["op"], "level": float(lv["level"]),
                    "price": float(px), "source": q.get("source"), "note": lv.get("note") or "",
                    "set_on": lv.get("set_on"),
                    "text": f"{lv['symbol']} is at {float(px):,.2f} — your level {lv['op']} {float(lv['level']):,.2f} "
                            f"is reached ({q.get('source')}). Set {lv.get('set_on')}: {lv.get('note') or 'no note'}"})
    return out


def mark_fired(doc: dict, events: list[dict], *, now: _dt.datetime | None = None) -> dict:
    """A copy of `doc` with the fired levels marked, and old fired/cancelled
    entries trimmed to the most recent FIRED_KEEP."""
    stamp = (now or _dt.datetime.now(_dt.timezone.utc)).isoformat(timespec="seconds")
    levels = dict(levels_of(doc))
    for e in events:
        if e["id"] in levels:
            levels[e["id"]] = {**levels[e["id"]], "status": "fired", "fired_at_utc": stamp,
                               "fired_price": e["price"], "fired_source": e.get("source")}
    done = sorted(((v.get("fired_at_utc") or v.get("cancelled_on") or ""), k)
                  for k, v in levels.items() if v.get("status") != "active")
    for _, k in done[:-FIRED_KEEP] if len(done) > FIRED_KEEP else []:
        levels.pop(k, None)
    return {**(doc or {}), "levels": levels}


# ── prices ──────────────────────────────────────────────────────────────

def quotes_for(symbols: list[str], *, base: str, token: str | None,
               ibkr: Callable[[str], dict | None] | None = None,
               yahoo: Callable[[list[str]], dict[str, float]] | None = None) -> dict[str, dict]:
    """{symbol: {price, source}} — IBKR first, Yahoo as the labelled fallback.
    A name with neither is absent, never zero."""
    out: dict[str, dict] = {}
    get = ibkr or (lambda s: _ibkr_last(base, token, s))
    for s in dict.fromkeys(symbols):
        try:
            q = get(s)
        except Exception:  # noqa: BLE001 — fall through to the fallback, labelled
            q = None
        if q and q.get("price"):
            out[s] = q
    missing = [s for s in dict.fromkeys(symbols) if s not in out]
    if missing:
        try:
            if yahoo is None:
                from .live_quote import live_prices as yahoo
            for s, p in (yahoo(missing) or {}).items():
                if p and p > 0:
                    out[s] = {"price": float(p), "source": "YAHOO fallback (IBKR gave no price)"}
        except Exception:  # noqa: BLE001
            pass
    return out


def _ibkr_last(base: str, token: str | None, symbol: str) -> dict | None:
    import requests
    r = requests.get(f"{base.rstrip('/')}/api/integrations/ibkr/quote", params={"symbol": symbol},
                     headers={"Authorization": f"Bearer {token}"} if token else {}, timeout=30)
    if r.status_code != 200:
        return None
    j = r.json() or {}
    last = (j.get("quote") or {}).get("last")
    if not last or (j.get("marketData") or {}).get("state") not in ("live", "delayed"):
        return None
    return {"price": float(last), "source": "IBKR " + str((j.get("marketData") or {}).get("state"))}


# ── the levels board ────────────────────────────────────────────────────

def _facts(symbol: str, load: Callable[[str], Any]) -> dict:
    import numpy as np
    import pandas as pd

    from .indicators import rsi
    from .sector_rs import sector_etf_for
    from .spread_candidates import trend_of

    row: dict[str, Any] = {"symbol": symbol}
    df = load(symbol)
    if df is None or len(df) < 30:
        row["gap"] = "no daily bars in the store"
        return row
    f = df["adj_factor"].fillna(1.0).astype(float) if "adj_factor" in df.columns else 1.0
    c = (df["close"].astype(float) * f).to_numpy()
    row.update({"settled_close": round(float(df["close"].iloc[-1]), 2), "settled_date": str(df.index[-1])[:10],
                "day_change_pct": round(100 * float(c[-1] / c[-2] - 1), 2)})
    t = trend_of(c)
    if t is None:
        row["gap"] = f"{len(c)} daily bars — the trend description needs 220"
    else:
        row.update({"trend": t["name"], "trend_reason": t["reason"], "vs_20d_pct": t["vs_20d_pct"],
                    "vs_50d_pct": t["vs_50d_pct"], "vs_200d_pct": t["vs_200d_pct"], "ret_20d_pct": t["ret_20d_pct"]})
    r = rsi(pd.Series(c)).iloc[-1]
    row["rsi14"] = round(float(r), 1) if np.isfinite(r) else None
    etf, src = sector_etf_for(symbol)
    row["sector_etf"], row["sector_etf_source"] = etf, src
    if etf != symbol:
        e = load(etf)
        if e is not None and len(e) > 2 and str(e.index[-1])[:10] == row["settled_date"]:
            ef = e["adj_factor"].fillna(1.0).astype(float) if "adj_factor" in e.columns else 1.0
            ec = (e["close"].astype(float) * ef).to_numpy()
            row["sector_day_change_pct"] = round(100 * float(ec[-1] / ec[-2] - 1), 2)
            row["day_vs_sector_pct"] = round(row["day_change_pct"] - row["sector_day_change_pct"], 2)
    return row


def board(doc: Any, *, want_to_own: list[str] | None = None, extra: list[str] | None = None,
          load: Callable[[str], Any] | None = None, quotes: dict[str, dict] | None = None,
          now: _dt.datetime | None = None) -> dict:
    """Where each name sits against its averages, with the owner's levels and
    how far away they are. Names: the levels' own, the want-to-own list, and
    any asked for."""
    if load is None:
        from .daily_bars import load_bars
        load = lambda s: load_bars(s, "1d", lookback_days=460)  # noqa: E731
    lv = levels_of(doc)
    live = {k: v for k, v in lv.items() if v.get("status") == "active"}
    names = list(dict.fromkeys([v["symbol"] for v in live.values()] + list(extra or []) + sorted(want_to_own or [])))
    cut = names[MAX_BOARD_NAMES:]
    rows = []
    for s in names[:MAX_BOARD_NAMES]:
        try:
            row = _facts(s, load)
        except Exception as exc:  # noqa: BLE001 — one bad name must not blank the board
            row = {"symbol": s, "gap": f"facts failed: {str(exc)[:80]}"}
        q = (quotes or {}).get(s)
        ref = (q or {}).get("price") or row.get("settled_close")
        if q:
            row["price_now"], row["price_source"] = round(float(q["price"]), 2), q.get("source")
        row["levels"] = [{"id": k, "op": v["op"], "level": v["level"], "note": v.get("note"), "set_on": v.get("set_on"),
                          "away_pct": round(100 * (float(v["level"]) / ref - 1), 2) if ref else None}
                         for k, v in sorted(live.items()) if v["symbol"] == s]
        row["want_to_own"] = s in (want_to_own or [])
        rows.append(row)
    fired = sorted((v for v in lv.values() if v.get("status") == "fired"),
                   key=lambda v: v.get("fired_at_utc") or "", reverse=True)[:20]
    return {"version": "LEVELS_BOARD_V1", "as_of_utc": (now or _dt.datetime.now(_dt.timezone.utc)).isoformat(timespec="seconds"),
            "note": NOT_A_SIGNAL, "rows": rows, "active_levels": len(live), "recently_fired": fired,
            "names_cut": cut,
            "how_to_set": "set_owner_input(field='price_level', value='SKHY >= 137', reason='what the level is for'); "
                          "cancel with value='CANCEL <id>'",
            "watcher": "checked every 15 minutes in the US regular session; one email when a level is reached",
            "placed_orders": 0}
