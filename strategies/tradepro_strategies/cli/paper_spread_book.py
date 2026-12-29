"""One run of the paper spread book (PAPER_SPREAD_BOOK_V1).

    python -m tradepro_strategies.cli.paper_spread_book --push        # the scheduled run
    python -m tradepro_strategies.cli.paper_spread_book --coverage    # IV readings held per name; writes nothing
    python -m tradepro_strategies.cli.paper_spread_book --publish     # rebuild the board from the stored rows only

A run acts only inside its slot: from 75 minutes before the US close (14:45 New
York; 11:45 on a half-day) until 30 minutes before it. In order: mark every
open spread and apply exits; settle what expired on an earlier session; record
new entries; publish `today-setups/paper_spread_book`.

Every price is an in-session IBKR quote read here and now (§4). A row that
cannot be read is logged with its reason and never filled in later.
This module imports no order route and sends no order: `placed_orders` is 0.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import requests

from .. import paper_spread_book as B

log = logging.getLogger("paper_spread_book")
SETTINGS_KEY = "paper_spread_book"            # {"max_loss_gbp": ...}: the owner's figure, never in the repo
DAYS_KEY = "paper_spread_book_days"           # one summary per session run: counts and every skip with its reason
WORKERS = 3
RETRY_PAUSE_S = 300


# ── the API ───────────────────────────────────────────────────────────────

class Api:
    def __init__(self, base: str, token: str | None):
        self.base, self.h = base.rstrip("/"), ({"Authorization": f"Bearer {token}"} if token else {})
        self.token = token or ""

    def get(self, path: str, timeout: float = 60, **params):
        r = requests.get(self.base + path, params=params, headers=self.h, timeout=timeout)
        r.raise_for_status()
        return r.json()

    def kv(self, key: str):
        r = requests.get(f"{self.base}/api/settings-kv/{key}", headers=self.h, timeout=15)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        v = r.json().get("value")
        return json.loads(v) if isinstance(v, str) else v

    def kv_put(self, key: str, value, label: str, description: str) -> None:
        r = requests.put(f"{self.base}/api/settings-kv/{key}", json=value, headers=self.h, timeout=15)
        if r.status_code == 404:
            r = requests.post(f"{self.base}/api/settings-kv", headers=self.h, timeout=15, json={
                "Key": key, "Value": value, "ValueType": "json", "Category": "Paper spread book",
                "Label": label, "Description": description})
        r.raise_for_status()

    def book(self) -> dict:
        return self.get("/api/paper-spread-book", version=B.VERSION)

    def store(self, **rows) -> dict:
        body = {k: v for k, v in rows.items() if v}
        if not body:
            return {"entered": [], "marks": 0, "exits": 0}
        r = requests.post(f"{self.base}/api/ingest/paper-spread-book", json=body, headers=self.h, timeout=60)
        r.raise_for_status()
        return r.json()


def _calendar():
    from ..bar_cache.asset_classes.us_etf import UsEtfPlugin
    return UsEtfPlugin()


def session_now(now: datetime) -> dict:
    p = _calendar()
    days = p.expected_session_dates(now - timedelta(days=4), now + timedelta(days=4))
    return B.session(now, days, p.session_close_utc)


def sessions_between(a: str, b: str) -> list[str]:
    """Trading sessions after `a`, up to and including `b`."""
    p = _calendar()
    lo, hi = date.fromisoformat(a), date.fromisoformat(b)
    days = p.expected_session_dates(datetime(lo.year, lo.month, lo.day, tzinfo=timezone.utc),
                                    datetime(hi.year, hi.month, hi.day, 23, 59, tzinfo=timezone.utc))
    return [d.isoformat() for d in days if lo < d <= hi]


# ── live reads ────────────────────────────────────────────────────────────

def chain(api: Api, sym: str, expiry: str) -> dict:
    """Put legs for one expiry from the API's IBKR chain route (the route
    `income_spreads._live_chain` reads, warmed the same way), with the spot and
    the month's listed expiries the book also needs. Strikes from 22% below
    spot up to spot, so the 0.25-delta short and a long 8% under it are inside."""
    d = date.fromisoformat(expiry)
    out = {"legs": [], "spot": None, "spot_source": None, "listed": [], "error": ""}
    for _attempt in range(3):
        try:
            r = requests.get(f"{api.base}/api/ibkr/chain/{sym}", headers=api.h, timeout=150, params={
                "month": d.strftime("%b%y").upper(), "right": "P", "maxStrikes": 40, "expiry": d.strftime("%Y%m%d"),
                "minPct": -0.22, "maxPct": 0.0})
            j = r.json() if r.status_code == 200 else {}
            out["error"] = str(j.get("error") or ("" if r.status_code == 200 else f"HTTP {r.status_code}"))
        except Exception as exc:  # noqa: BLE001
            j, out["error"] = {}, str(exc)[:120]
        legs = [{"strike": l.get("strike"), "bid": l.get("bid"), "ask": l.get("ask"), "delta": l.get("delta"),
                 "iv": l.get("impliedVolPct"), "expiry": _iso(l.get("maturityDate"))}
                for l in (j.get("legs") or []) if str(l.get("right", "P")).upper().startswith("P")]
        out.update(legs=[l for l in legs if l["expiry"] in (None, expiry)], spot=j.get("spot"),
                   spot_source=j.get("spotSource"), listed=[_iso(x) for x in (j.get("availableExpiries") or [])])
        if any(B.two_sided(l) for l in out["legs"]):
            break
        time.sleep(5)
    for l in out["legs"]:
        iv = l["iv"]
        l["iv"] = (float(iv) / 100 if iv is not None and float(iv) > 3 else iv)
    return out


def _iso(yyyymmdd) -> str | None:
    s = str(yyyymmdd or "").replace("-", "")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 and s.isdigit() else None


IV_TRIES, IV_WAIT_S = 3, 1.5
IV_STORED_MAX_AGE_DAYS = 4                 # a stored reading older than this is not "now"
IV_LIVE = "IBKR snapshot (field 7283), read at entry"


def _iv_snapshot(api: Api, sym: str, *, sleep=time.sleep) -> float | None:
    """IBKR's 30-day implied volatility for the name (snapshot field 7283). The first
    snapshot of a cold name comes back empty or "N/A": asked up to three times, as
    quant_engine/options/iv_rank.py does. On 22 Dec 2026 one unretried read returned
    nothing for all 52 rows and the whole day was filed UNRANKED."""
    for attempt in range(IV_TRIES):
        try:
            snap = (api.get("/api/integrations/ibkr/quote", symbol=sym, fields="31,7283", timeout=45).get("snapshot") or {})
            v = float(str(snap.get("7283") or "").replace("%", "").strip())
            if v > 0:
                return v / 100
        except Exception:  # noqa: BLE001 — "N/A", empty or a failed read: ask again
            pass
        if attempt + 1 < IV_TRIES:
            sleep(IV_WAIT_S)
    return None


def stored_iv(rows: list[dict], on_or_before: str, *, exactly: bool = False) -> tuple[float, str] | None:
    """The latest stored daily reading up to `on_or_before` (or exactly that day) → (iv, label)."""
    ok = [r for r in rows if r.get("iv") is not None and float(r["iv"]) > 0 and
          (str(r.get("trade_date"))[:10] == on_or_before if exactly else str(r.get("trade_date"))[:10] <= on_or_before)]
    if not ok:
        return None
    r = max(ok, key=lambda x: str(x["trade_date"])[:10])
    return float(r["iv"]), f"stored daily reading {str(r['trade_date'])[:10]} ({r.get('source') or 'source not recorded'})"


def iv_series(api: Api, sym: str) -> list[dict]:
    try:
        return api.get(f"/api/options/iv-daily/{sym}", days=400).get("series") or []
    except Exception:  # noqa: BLE001
        return []


def iv_now(api: Api, sym: str, today: date | None = None, *, series: list[dict] | None = None,
           sleep=time.sleep) -> tuple[float | None, str | None]:
    """(reading, where it came from). The live snapshot first; when IBKR still serves
    nothing, the latest stored daily reading no more than four days old, labelled as such.
    (None, None) only when neither exists: that row is UNRANKED."""
    v = _iv_snapshot(api, sym, sleep=sleep)
    if v is not None:
        return v, IV_LIVE
    today = today or date.today()
    got = stored_iv(series if series is not None else iv_series(api, sym), today.isoformat())
    if got and (today - date.fromisoformat(got[1].split()[3])).days <= IV_STORED_MAX_AGE_DAYS:
        return got[0], got[1] + ": IBKR served no live reading"
    return None, None


def iv_readings(api: Api, sym: str) -> list[tuple[str, float]]:
    try:
        s = api.get(f"/api/options/iv-daily/{sym}", days=400).get("series") or []
        return [(str(r.get("trade_date"))[:10], r.get("iv")) for r in s if r.get("iv") is not None]
    except Exception:  # noqa: BLE001
        return []


def last_capture(api: Api, sym: str, expiry: str, strikes: tuple[float, float], session: str) -> tuple | None:
    """(short bid, short ask, long bid, long ask) from the last evening capture
    of an EARLIER session, or None when it does not hold both legs."""
    try:
        q = api.get(f"/api/options/quotes-daily/{sym}", days=6).get("quotes") or []
    except Exception:  # noqa: BLE001
        return None
    rows = [r for r in q if str(r.get("right", "")).upper().startswith("P") and str(r.get("expiry"))[:10] == expiry
            and str(r.get("capture_date"))[:10] < session]
    if not rows:
        return None
    last = max(str(r["capture_date"])[:10] for r in rows)
    by = {round(float(r["strike"]), 4): r for r in rows if str(r["capture_date"])[:10] == last}
    a, b = by.get(round(float(strikes[0]), 4)), by.get(round(float(strikes[1]), 4))
    return (a.get("bid"), a.get("ask"), b.get("bid"), b.get("ask")) if a and b else None


def _bars(sym: str):
    from ..daily_bars import load_bars
    try:
        return load_bars(sym, "1d", lookback_days=500, fetched_by="paper_spread_book")
    except Exception:  # noqa: BLE001
        return None


def name_context(sym: str) -> dict:
    """Recorded, never a filter: 30-day realised volatility and the trend label, on settled daily bars."""
    import numpy as np

    from ..spread_candidates import trend_of
    df = _bars(sym)
    if df is None or len(df) < 40:
        return {"hv30": None, "trend_label": None}
    c = df["close"].astype(float).to_numpy()
    r = np.diff(np.log(c[-31:]))
    t = trend_of(c) or {}
    return {"hv30": round(float(np.std(r, ddof=1) * np.sqrt(252)), 4), "trend_label": t.get("label")}


def spy_above_200d() -> bool | None:
    df = _bars("SPY")
    if df is None or len(df) < 200:
        return None
    c = df["close"].astype(float)
    return bool(c.iloc[-1] > c.iloc[-200:].mean())


def official_close(sym: str, expiry: str) -> tuple[float, str] | None:
    """The close of the expiry's session (or the last session before it) from the golden bar store."""
    df = _bars(sym)
    if df is None or df.empty:
        return None
    days = [str(i)[:10] for i in df.index]
    ok = [k for k, d in enumerate(days) if d <= expiry]
    if not ok or days[-1] < expiry and (date.fromisoformat(expiry) - date.fromisoformat(days[-1])).days > 4:
        return None
    k = ok[-1]
    if (date.fromisoformat(expiry) - date.fromisoformat(days[k])).days > 4:
        return None
    return float(df["close"].iloc[k]), days[k]


# ── the three steps ───────────────────────────────────────────────────────

def _quote_pair(api: Api, sym: str, expiry: str, short_k: float, long_k: float, session: str) -> tuple[dict | None, dict | None, float | None, str]:
    ch = chain(api, sym, expiry)
    by = {round(float(l["strike"]), 4): l for l in ch["legs"] if l.get("strike") is not None}
    sh, lg = by.get(round(float(short_k), 4)), by.get(round(float(long_k), 4))
    if not ch["legs"]:
        return None, None, ch["spot"], f"chain_dark: {ch['error'] or 'no quoted legs'}"
    if not (B.two_sided(sh) and B.two_sided(lg)):
        return None, None, ch["spot"], "one_sided: a leg has no two-sided quote"
    if B.held_quotes((sh["bid"], sh["ask"], lg["bid"], lg["ask"]), last_capture(api, sym, expiry, (short_k, long_k), session)):
        return None, None, ch["spot"], "held_quotes: both legs identical to the last capture of an earlier session"
    return sh, lg, ch["spot"], "ok"


def mark_open(api: Api, book: dict, session: str) -> tuple[list[dict], list[dict]]:
    """Step 1: one mark for every spread not yet expired, then X1 and X2 at that mark."""
    marked = {(m["spread_id"], str(m["session"])[:10]) for m in book["marks"]}
    closed: dict = {}
    for x in book["exits"]:
        closed.setdefault(x["spread_id"], set()).add((x["exit"], x["fill"]))
    todo = [s for s in book["spreads"] if str(s["expiry"])[:10] >= session and (s["id"], session) not in marked
            and str(s["entry_at_utc"])[:10] < session]

    def one(s):
        sh, lg, spot, why = _quote_pair(api, s["symbol"], str(s["expiry"])[:10], s["short_strike"], s["long_strike"], session)
        if sh is None:
            return {"spread_id": s["id"], "session": session, "status": "mark_missing", "reason": why, "spot": spot}, []
        m = {"spread_id": s["id"], "session": session, "status": "ok", "reason": None, "spot": spot,
             "short_bid": sh["bid"], "short_ask": sh["ask"], "long_bid": lg["bid"], "long_ask": lg["ask"], **B.costs(sh, lg)}
        return m, B.exits_at_mark(s, m, closed.get(s["id"], set()))

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        done = list(ex.map(one, todo))
    return [m for m, _ in done], [x for _, xs in done for x in xs]


def settle_expired(book: dict, session: str) -> tuple[list[dict], list[str]]:
    """Step 2: anything that expired on an earlier session, on the official close."""
    closed: dict = {}
    for x in book["exits"]:
        closed.setdefault(x["spread_id"], set()).add((x["exit"], x["fill"]))
    out, waiting = [], []
    for s in book["spreads"]:
        e = str(s["expiry"])[:10]
        if e >= session or len(closed.get(s["id"], set())) == len(B.EXITS) * len(B.FILLS):
            continue
        px = official_close(s["symbol"], e)
        if px is None:
            waiting.append(f"{s['symbol']} {e}: no close for the expiry in the bar store yet")
            continue
        out += B.settle(s, px[0], px[1], closed.get(s["id"], set()))
    return out, waiting


def added_later(cfg, today: date) -> tuple[set[str], str | None]:
    """Names added to the shared scan list after this book's spec was frozen, kept out of the book
    until its review (settings `paper_spread_book`: added_later, added_later_until). The spread
    list's coverage fix (22 Dec 2026) widens `universe()`; this book must not widen with it unasked."""
    if not isinstance(cfg, dict):
        return set(), None
    until = str(cfg.get("added_later_until") or "")[:10]
    names = {str(x).strip().upper() for x in (cfg.get("added_later") or []) if str(x).strip()}
    if until and today.isoformat() >= until:
        return set(), until
    return names, until or None


def new_entries(api: Api, book: dict, now: datetime, session: str) -> tuple[list[dict], list[dict]]:
    """Step 3: every name that qualifies today and is not yet held for its expiry and arm."""
    from ..cli.swing_candidates import ETFS
    from ..income_spreads import DEFAULTS, _earnings
    from ..observability import git_sha
    from ..spread_candidates import universe
    from ..universe import load_universe

    today = date.fromisoformat(session)
    names, _note = universe()
    funds = set(ETFS) | set(DEFAULTS.get("index_symbols") or [])
    sector = {r["symbol"]: r.get("sector") for r in load_universe(strict=False)["symbols"]}
    held: dict = {}
    for s in book["spreads"]:
        held.setdefault((s["symbol"], str(s["expiry"])[:10]), set()).add(s["arm"])
    spy_up, sha = spy_above_200d(), (git_sha() or os.environ.get("TRADEPRO_GIT_SHA"))
    fridays = B.candidate_fridays(today)
    later, until = added_later(api.kv(SETTINGS_KEY), today)

    def one(sym):
        kind = "etf" if sym in funds else "single"
        skip = lambda why: (None, {"symbol": sym, "reason": why})  # noqa: E731
        if sym in later:
            return skip("added_later: joined the scan list after this book was frozen; kept out until the review"
                        + (f" on {until}" if until else ""))
        if not fridays:
            return skip("no_expiry: no Friday 30 to 45 days out")
        if kind == "single":                       # cheap first: a report before the earliest expiry rules every expiry out
            nxt, basis = _earnings(api.base, api.token, sym, fridays[0])
            if nxt and session < nxt <= min(fridays):
                return skip(f"earnings_inside: reports {nxt}, before any expiry in range ({basis})")
        ch, expiry = None, None
        for cand in fridays:                       # nearest to 37 days first
            c = chain(api, sym, cand)
            listed = B.pick_expiry(c["listed"] + ([cand] if c["legs"] else []), today)
            if c["legs"] and listed == cand:
                ch, expiry = c, cand
                break
            if not c["legs"] and not c["listed"]:
                return skip(f"chain_dark: {c['error'] or 'no quoted legs'}")
            if listed and listed != cand and listed in fridays:
                continue                           # the month lists a nearer one: it is tried in its turn
        if ch is None:
            return skip("no_expiry: no listed expiry 30 to 45 days out with quotes")
        arms = held.get((sym, expiry), set())
        if kind == "single":
            nxt, basis = _earnings(api.base, api.token, sym, expiry)
        else:
            nxt, basis = None, "etf: exempt"
        ok, why = B.earnings_gate(kind, nxt, basis, today, expiry)
        if not ok:
            return skip(why)
        if not ch["spot"] or ch["spot_source"] == "prior_close":
            return skip(f"no_spot: spot is {ch['spot_source'] or 'unread'}, not a price from this session")
        spot = float(ch["spot"])
        sh, lg, why = B.choose(ch["legs"], spot)
        if lg is None:
            return skip(why)
        if not (B.two_sided(sh) and B.two_sided(lg)):
            return skip("one_sided: a leg has no two-sided quote")
        if B.held_quotes((sh["bid"], sh["ask"], lg["bid"], lg["ask"]),
                         last_capture(api, sym, expiry, (sh["strike"], lg["strike"]), session)):
            return skip("held_quotes: both legs identical to the last capture of an earlier session")
        cr = B.credits(sh, lg)
        if cr is None:
            return skip("no_credit: mid or q25 credit not above zero, or not under the width")
        series = iv_series(api, sym)
        iv, iv_src = iv_now(api, sym, today, series=series)
        rk = B.iv_rank(iv, [(str(r.get("trade_date"))[:10], r.get("iv")) for r in series if r.get("iv") is not None], today)
        rk.update(iv_now=iv, iv_source=iv_src)
        arm = B.arm_of(rk["iv_rank"])
        enter, also = B.may_enter(arm, arms)
        if not enter:
            return skip(f"already_held: {sym} {expiry} is in the book as {', '.join(sorted(arms))}")
        return {"book_version": B.VERSION, "arm": arm, "also_control": also, "signal": False, "symbol": sym, "kind": kind,
                "entry_at_utc": now.isoformat(), "expiry": expiry, "dte": (date.fromisoformat(expiry) - today).days,
                "short_strike": sh["strike"], "long_strike": lg["strike"], "spot": spot,
                "short_delta": sh.get("delta"), "short_iv": sh.get("iv"),
                "short_bid": sh["bid"], "short_ask": sh["ask"], "long_bid": lg["bid"], "long_ask": lg["ask"], **cr, **rk,
                "next_earnings": nxt, "earnings_basis": basis, **name_context(sym),
                "spy_above_200d": spy_up, "sector": sector.get(sym), "git_sha": sha}, None

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        done = list(ex.map(one, names))
    return B.mark_signals([r for r, _ in done if r]), [s for _, s in done if s]


# ── the board ─────────────────────────────────────────────────────────────

def board(api: Api, days: dict, now: datetime) -> dict:
    from ..income_spreads import DEFAULTS
    book = api.book()
    today = now.date().isoformat()
    closed: dict = {}
    for x in book["exits"]:
        closed.setdefault(x["spread_id"], {})[(x["exit"], x["fill"])] = x
    last_mark: dict = {}
    for m in book["marks"]:
        if m["status"] == "ok":
            last_mark[m["spread_id"]] = m
    cfg = api.kv(SETTINGS_KEY) or {}
    max_loss_gbp = cfg.get("max_loss_gbp") if isinstance(cfg, dict) else None
    fx = float(DEFAULTS["fx_gbp_per_usd_fallback"])
    max_loss_usd = (float(max_loss_gbp) / fx) if max_loss_gbp else None

    def row(s):
        n = B.contracts_for(max_loss_usd, float(s["width"]), float(s["credit_q25"]))
        m = last_mark.get(s["id"])
        return {k: s[k] for k in ("id", "arm", "also_control", "signal", "symbol", "kind", "expiry", "dte", "short_strike",
                                  "long_strike", "width", "spot", "short_delta", "credit_mid", "credit_q25", "credit_natural",
                                  "iv_rank", "iv_rank_readings", "next_earnings", "earnings_basis", "trend_label")} | {
            "iv_source": s.get("iv_source"), "ranked_late_utc": s.get("ranked_late_utc")} | {
            "entered": str(s["entry_at_utc"])[:10],
            "credit_q25_pct_of_width": round(100 * float(s["credit_q25"]) / float(s["width"]), 1),
            "contracts_at_max_loss": n,
            "last_mark": ({"session": str(m["session"])[:10], "cost_mid": m["cost_mid"], "cost_q25": m["cost_q25"],
                           "cost_natural": m["cost_natural"]} if m else None),
            "closed_exits": sorted(f"{e}/{f}" for e, f in closed.get(s["id"], {}))}

    open_rows = [row(s) for s in book["spreads"] if str(s["expiry"])[:10] >= today]
    todays = [r for r in open_rows if r["entered"] == today]
    signals = [r for r in todays if r["signal"]]
    ro = B.readout(book["spreads"], book["marks"], book["exits"], sessions_between=sessions_between, today=today)
    missed = [{"session": d, **v} for d, v in sorted(days.items()) if v.get("status") != "ran"]
    art = {"strategy": B.BOARD, "version": B.VERSION, "spec": B.SPEC, "label": B.LABEL, "as_of_utc": now.isoformat(),
           "placed_orders": 0,
           "headline": (f"{len(signals)} signal(s) today: " + ", ".join(
               f"{r['symbol']} {r['short_strike']:g}/{r['long_strike']:g} {r['expiry']} (IV rank {r['iv_rank']:.0f})"
               for r in signals) if signals else "no new RULE spread today")
           + f". Open {len(open_rows)}; closed RULE spreads under X1: {ro['first_read']['closed']} of {B.FIRST_READ_N} for the first read.",
           "signals_today": signals, "entered_today": todays, "open_spreads": open_rows,
           "record": ro["record"], "first_read": ro["first_read"], "verdict": ro["verdict"],
           "x1_minus_x3": ro["x1_minus_x3"], "coverage": ro["coverage"],
           "today": days.get(today), "missed_days": missed,
           "iv_history": _safe_iv_coverage(api, now.date()),
           "money": {"max_loss_set": bool(max_loss_gbp), "fx_gbp_per_usd": fx,
                     "fx_note": "fallback rate, not a live read" if max_loss_gbp else None},
           "rule": {"expiry_days": [B.DTE_LO, B.DTE_HI, B.DTE_AIM], "short_delta": [B.DELTA_LO, B.DELTA_HI, B.DELTA_AIM],
                    "long_below_short_share_of_spot": [B.LONG_LO, B.LONG_HI, B.LONG_SHARE], "iv_rank_line": B.RANK_LINE,
                    "min_iv_readings": B.MIN_READINGS, "fee_share_of_width": B.FEE, "judged": "q25 fill, exits X1 and X3"}}
    return art


def iv_coverage(api: Api, today: date) -> dict:
    """IV readings held per name over the last 365 days, and which names cannot be ranked yet."""
    from ..spread_candidates import universe
    names, _ = universe()
    held = {s: B.iv_rank(None, iv_readings(api, s), today)["iv_rank_readings"] for s in names}
    short = sorted(s for s, n in held.items() if n < B.MIN_READINGS)
    return {"names": len(held), "needed": B.MIN_READINGS, "rankable": len(held) - len(short),
            "unranked_for_lack_of_history": short, "readings_by_name": dict(sorted(held.items()))}


def _safe_iv_coverage(api: Api, today: date) -> dict:
    try:
        return iv_coverage(api, today)
    except Exception as e:  # noqa: BLE001 — named, never an empty count
        return {"error": f"not read: {type(e).__name__}: {str(e)[:120]}"}


def coverage(api: Api) -> int:
    today = date.today()
    rows = sorted((n, s) for s, n in iv_coverage(api, today)["readings_by_name"].items())
    short = [(n, s) for n, s in rows if n < B.MIN_READINGS]
    print(f"IV readings in the last 365 days, {len(rows)} names; {len(short)} under the {B.MIN_READINGS} the rank needs")
    for n, s in rows:
        print(f"  {s:6s} {n:4d}{'   UNRANKED until backfilled' if n < B.MIN_READINGS else ''}")
    return 0


def run(api: Api, now: datetime, *, force_slot: bool = False) -> tuple[int, str]:
    sess = session_now(now)
    days = api.kv(DAYS_KEY) or {}
    if not sess["open"]:
        return 0, f"no rows: {sess['reason']}"
    close = datetime.fromisoformat(sess["close_utc"])
    if not force_slot and not B.in_run_slot(now, close):
        return 0, "not this session's run slot (75 to 30 minutes before the close)"
    session = sess["session"]
    if days.get(session, {}).get("status") == "ran":
        return 0, f"already ran for {session}: nothing added"

    summary, status = {}, "ran"
    while True:
        book = api.book()
        marks, exits = mark_open(api, book, session)
        settled, waiting = settle_expired(book, session)
        entries, skips = new_entries(api, book, datetime.now(timezone.utc), session)
        dark = [s for s in skips if s["reason"].startswith("chain_dark")] + [m for m in marks if str(m.get("reason", "")).startswith("chain_dark")]
        tried = len(skips) + len(entries) + len(marks)
        all_dark = tried > 0 and len(dark) >= max(1, int(0.8 * tried)) and not entries
        if all_dark and datetime.now(timezone.utc) + timedelta(seconds=RETRY_PAUSE_S) <= close - timedelta(minutes=B.RETRY_UNTIL_BEFORE_CLOSE_MIN):
            log.warning("chain dark on %d of %d reads; retrying in %d s", len(dark), tried, RETRY_PAUSE_S)
            time.sleep(RETRY_PAUSE_S)
            continue
        if all_dark:
            status = "missed"
            entries, marks, exits = [], [], []          # a dark day is recorded as missed, not as a day of missing marks
        elif entries and all(e.get("iv_now") is None for e in entries):
            # No volatility reading for ANY new row is a failed read, not a market fact (22 Dec 2026:
            # 52 rows, all UNRANKED). Storing them would also block these names for the expiry.
            status = "failed"
            failed_names = sorted(e["symbol"] for e in entries)
            entries = []
        break

    stored = api.store(marks=marks, exits=exits + settled)
    got = api.store(entries=entries)
    reasons: dict = {}
    for s in skips:
        reasons[s["reason"].split(":")[0]] = reasons.get(s["reason"].split(":")[0], 0) + 1
    summary = {"status": status, "ran_at_utc": datetime.now(timezone.utc).isoformat(), "half_day": sess.get("half_day"),
               "entered": len(got.get("entered") or []), "marks_ok": sum(m["status"] == "ok" for m in marks),
               "marks_missing": sum(m["status"] != "ok" for m in marks), "exits": stored.get("exits", 0),
               "waiting_to_settle": waiting, "skipped_by_reason": reasons, "skipped": skips,
               "missing_marks": [{"spread_id": m["spread_id"], "reason": m["reason"]} for m in marks if m["status"] != "ok"]}
    if status == "missed":
        summary["note"] = "the IBKR chain was dark until 30 minutes before the close: the day is missed, nothing estimated"
    if status == "failed":
        summary["note"] = (f"FAILED: no implied-volatility reading, live or stored, for any of the {len(failed_names)} new rows, "
                           "so none could be ranked. No new row was stored; marks and exits were.")
        summary["not_entered"] = failed_names
    days[session] = summary
    api.kv_put(DAYS_KEY, days, "Paper spread book: one summary per session",
               "What each run of PAPER_SPREAD_BOOK_V1 recorded, and every name it left out with the reason.")
    line = (f"{session}: entered {summary['entered']}, marks {summary['marks_ok']} ok / {summary['marks_missing']} missing, "
            f"exits {summary['exits']}, skipped {len(skips)}" if status == "ran"
            else f"{session}: FAILED — no volatility reading for any of {len(failed_names)} new rows; none stored"
            if status == "failed"
            else f"{session}: MISSED — IBKR chain dark until the retry limit")
    return (0 if status == "ran" else 1), line


def rank_late(api: Api, session: str) -> tuple[int, str]:
    """Give the rows a session filed UNRANKED their rank from THAT session's stored daily
    reading, marked as ranked late. Only rows with no result yet; the store refuses the rest
    and refuses a second pass. The day's two highest RULE rows take the signal flag."""
    book = api.book()
    done = {x["spread_id"] for x in book["exits"]}
    day = date.fromisoformat(session)
    late, no_reading = [], []
    for s in book["spreads"]:
        if s["arm"] != B.UNRANKED or str(s["entry_at_utc"])[:10] != session or s["id"] in done or s.get("ranked_late_utc"):
            continue
        series = iv_series(api, s["symbol"])
        got = stored_iv(series, session, exactly=True)
        if not got:
            no_reading.append(s["symbol"])
            continue
        rk = B.iv_rank(got[0], [(str(r.get("trade_date"))[:10], r.get("iv")) for r in series if r.get("iv") is not None], day)
        if rk["iv_rank"] is None:
            no_reading.append(f"{s['symbol']} (under {B.MIN_READINGS} readings)")
            continue
        late.append({"id": s["id"], "symbol": s["symbol"], "expiry": str(s["expiry"])[:10], "arm": B.arm_of(rk["iv_rank"]),
                     **rk, "iv_now": got[0], "iv_source": got[1] + ": ranked late", "signal": False})
    late = B.mark_signals(late)
    n = api.store(late_ranks=late).get("ranked_late", 0) if late else 0
    arms = {a: sum(r["arm"] == a for r in late) for a in (B.RULE, B.CONTROL)}
    return 0, (f"{session}: ranked late {n} of {len(late)} sent (RULE {arms[B.RULE]}, CONTROL {arms[B.CONTROL]}); "
               f"left UNRANKED {len(no_reading)}: {', '.join(no_reading) or 'none'}")


TURN_WAIT_S = 20 * 60          # the slot is 45 minutes long: a 20-minute wait still leaves the run inside it
CLAIM_MINUTES = 35


def run_in_turn(api, base: str, token: str, now: datetime, *, force_slot: bool, push: bool, wait=None, clock=None) -> tuple[int, str]:
    """The session's run, after any live spread run that has the IBKR session (29 Dec 2026: this
    run started 15 minutes into the 14:30 New York spread run and both read one login at once).
    Outside the slot nothing waits and nothing is claimed. The claim makes the bar harvest and the
    spread run's retries wait for this run in turn."""
    from .. import ibkr_priority as P
    sess = session_now(now)
    in_slot = bool(sess.get("open")) and (force_slot or B.in_run_slot(now, datetime.fromisoformat(sess["close_utc"])))
    if not push or not in_slot:
        return run(api, now, force_slot=force_slot)
    busy = (wait or P.wait_until_free)(base, token, "paper-spread-book", max_wait_s=TURN_WAIT_S)
    if busy:
        print(f"paper spread book: {busy['holder']} still has the IBKR session until {busy['until_utc'][11:16]} UTC: going ahead beside it")
    P.claim(base, token, "paper-spread-book", CLAIM_MINUTES)
    try:
        return run(api, (clock or (lambda: datetime.now(timezone.utc)))(), force_slot=force_slot)
    finally:
        P.release(base, token, "paper-spread-book")


def marks_grade(line: str, graded) -> tuple[str, str | None]:
    """The run's status from its own summary line: ok only when at least 90% of the open spreads
    were marked (28 Dec 2026: logged ok with 6 of 64 marks missing, which is still clean; a day
    with half the marks missing was logged the same way)."""
    import re
    m = re.search(r"marks (\d+) ok / (\d+) missing", line)
    if not m:
        return "ok", None
    ok, missing = int(m.group(1)), int(m.group(2))
    return graded(ok, ok + missing, "open spreads marked")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--push", action="store_true", help="run this session's slot and publish the board")
    ap.add_argument("--publish", action="store_true", help="rebuild the board from stored rows; reads no quote")
    ap.add_argument("--coverage", action="store_true", help="IV readings held per name; writes nothing")
    ap.add_argument("--force-slot", action="store_true", help="run now although outside the slot (the session must be open)")
    ap.add_argument("--rank-late", metavar="SESSION", help="rank that session's UNRANKED rows from its stored daily reading")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    from .push_to_api import load_credentials
    base, token = load_credentials()
    api = Api(base, token)
    if a.coverage:
        return coverage(api)
    now = datetime.now(timezone.utc)
    if a.rank_late:
        rc, line = rank_late(api, a.rank_late)
        a.publish = True
    elif a.publish:
        rc, line = 0, "board only"
    else:
        rc, line = run_in_turn(api, base, token, now, force_slot=a.force_slot, push=a.push)
    print("paper spread book: " + line)
    acted = a.publish or line[:4].isdigit()
    if acted:
        from .income_spreads import _publish
        art = board(api, api.kv(DAYS_KEY) or {}, datetime.now(timezone.utc))
        print(art["headline"])
        if a.push or a.publish:
            rc = _publish(base, token, B.BOARD, art, os.uname().nodename) or rc
        try:
            from ..run_log import graded, log_run
            status, why = ("fail", line[:300]) if rc else marks_grade(line, graded)
            log_run("paper-spread-book", "record", status, summary=line[:300], error=why)
        except Exception:  # noqa: BLE001 — the log is extra
            pass
    return rc


if __name__ == "__main__":
    sys.exit(main())
