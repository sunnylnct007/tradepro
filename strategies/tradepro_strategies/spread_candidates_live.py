"""The spread list at live prices, twice a session — NO orders.

Fix C of SPREAD_CANDIDATES_COVERAGE_AND_LIVE_RUN.md (owner's spec, 22 Dec 2026).
The nightly list is built once from closing quotes; on 22 Dec chips fell 5% to
9% after it was built and nothing re-ran. This reads a chosen set of names from
IBKR while the session is open and judges them with the SAME code and the SAME
price rule as the nightly list (`spread_candidates.scan` / `judge_symbol`), with
the live price as the last close.

What it never does:
- place, prepare or route an order (this module imports no broker code);
- use Yahoo, a prior close as the price, or a quote held from an earlier session;
- write its quotes to option_quote_daily (that table is closing quotes);
- overwrite the nightly list, or publish last night's numbers as live.
"""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

import pandas as pd

ARTIFACT_UNIVERSE = "spread_candidates_live"
MAX_NAMES = 45
MOVE_PCT = 3.0                 # a watchlist name this far from its last close is read early
NEAR_MISS = 0.70               # last night's credit was at least this share of what the rule needed
TARGET_DTES = (35, 21)         # two expiries a name, the nightly capture's own targets
WINDOW = {"P": (-0.27, 0.05), "C": (-0.05, 0.27)}      # the nightly capture's strike window
MAX_STRIKES = 40
DARK_WAIT_S, DARK_TRIES = 120, 16                       # at once, then every 2 minutes for 30 minutes
RESET_AFTER_TRY = 2            # still dark on the second try: sign the API's IBKR session out and in again, once
RESET_PAUSE_S = 25             # 23 Dec 2026: a pause and a resume 25 seconds apart brought the feed back in 2 minutes
PROBE = "SPY"
FRESH_HOURS = 3
WORKERS = 1                    # 23 Dec 2026: three at once earned "Too Many Requests" after six names
RATE_WAIT_S = 600              # IBKR holds a rate-limited client off for about ten minutes
RATE_LIMITED = ("too many", "http 429")
LAST_SLOT_NY = (14, 30)        # ONE_SIGNAL_V1 section 3: runs at 09:50, 11:30 and 14:30 New York
HALF_DAY_LAST_NY = (9, 50)     # a half day: the first run only
SLOT_GRACE_MIN = 45
RETRY_AFTER_MIN = (5, 15, 30)  # ONE_SIGNAL_V1 section 2: a failed scan is tried again 5, 15 and 30 minutes after it failed
RETRY_DARK_TRIES = 2           # inside a retried run the start probe waits once: the retries are the waiting
NEED_SHARE = 0.90              # ONE_SIGNAL_V1 section 6: at least 90% of names priced, or the scan is tried again
WARN_SHARE = 0.75              # under this the list carries a warning and the run is logged as failed
BUDGET_S = 25 * 60             # the 10:00 run must be published by 10:30 New York
FAST_MAX_NAMES = 80            # the fast read prices every owner name, then the other READY and CLOSE names
GROUP_NAMES = 20               # the fast read publishes after each group of names, so a late failure loses nothing read
READ_FIRST_KEY = "spread_live_read_first"   # settings: names read before all others, in the owner's order
COLD_RETRY_S = 3.0             # a first read of a cold name can come back with no two-sided leg


class NoRow(Exception):
    """A name with no live row, and why. `kind` becomes the row's reason key."""

    def __init__(self, kind: str, why: str):
        super().__init__(why)
        self.kind = kind


# ── which names (pure) ────────────────────────────────────────────────────


def reset_ibkr_session(base: str, token: str, sleep: Callable = time.sleep) -> str:
    """Sign the API's IBKR session out and in again: a one-minute pause, then a resume. Not done
    while something else (the news read on the Gateway) already holds a pause."""
    import requests

    root = f"{base.rstrip('/')}/api/integrations/ibkr"
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    held = requests.get(f"{root}/pause", headers=headers, timeout=30)
    if held.status_code == 200 and (held.json() or {}).get("paused"):
        return "not done: the IBKR session was already paused by another job"
    r = requests.post(f"{root}/pause", headers=headers, timeout=60,
                      params={"minutes": 1, "reason": "live spread run: the feed is dark, one sign-out and sign-in"})
    if r.status_code != 200:
        return f"not done: the pause was refused (HTTP {r.status_code})"
    sleep(RESET_PAUSE_S)
    rr = requests.post(f"{root}/resume", headers=headers, timeout=30)
    return "done" if rr.status_code == 200 else f"paused, and the resume answered HTTP {rr.status_code}: the pause ends by itself after a minute"


def pick_names(owner: list[str], nightly: dict | None, moves: dict[str, float | None], cap: int = MAX_NAMES,
               first: list[str] | None = None, asked: list[str] | None = None) -> tuple[list[dict], list[dict]]:
    """Up to `cap` names in the spec's order → (picked, left out by the cap), each {symbol, why}.

    1. owner names that got no real answer overnight; 2. the other owner names that moved 3% or
    more since the last close; 3. last night's candidates; 4. near misses (credit at least 70% of
    what the rule needed); 5. the remaining owner names. `first`: the trade list's READY and CLOSE
    names, read before all of these (owner, 23 Dec 2026). `asked`: names the owner asked to be
    read before anything else (settings `spread_live_read_first`), in his order."""
    nightly = nightly or {}
    cov = ((nightly.get("coverage") or {}).get("owner_names") or {})
    unanswered = [r["symbol"] for r in cov.get("not_priced") or []]
    moved = sorted((s for s in owner if s not in unanswered and moves.get(s) is not None and abs(moves[s]) >= MOVE_PCT),
                   key=lambda s: -abs(moves[s]))
    cands = [c["symbol"] for c in nightly.get("candidates") or []]
    near = []
    for r in (nightly.get("not_shown") or []) + (nightly.get("not_shown_calls") or []):
        n = r.get("nearest") or {}
        need, got = n.get("required_share_of_width"), n.get("credit_share_of_width")
        if need and got is not None and float(got) >= NEAR_MISS * float(need):
            near.append(r["symbol"])
    order: list[dict] = []
    seen: set[str] = set()
    for group, why in ((asked or [], "asked for first"),
                       (first or [], "READY or CLOSE on the trade list"),
                       (unanswered, "no answer overnight"),
                       (moved, None),
                       (cands, "on last night's list"),
                       (near, "near miss last night"),
                       (owner, "on your lists")):
        for s in group:
            if s in seen:
                continue
            seen.add(s)
            order.append({"symbol": s, "why": why or f"moved {moves[s]:+.1f}% since the last close"})
    return order[:cap], order[cap:]


# ── one name's live quotes (pure shaping; the read is passed in) ──────────


def _iso(yyyymmdd) -> str | None:
    s = str(yyyymmdd or "").replace("-", "")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 and s.isdigit() else None


def rows_from_chain(sym: str, right: str, j: dict, session: str) -> list[dict]:
    """One chain reply as store-shaped rows dated to the session. No `captured_at_utc`: these
    are not stored and not closing quotes. A reply whose price is a prior close gives nothing."""
    spot = j.get("spot")
    if not spot or (j.get("spotSource") or "") == "prior_close":
        return []
    out = []
    for l in j.get("legs") or []:
        e = _iso(l.get("maturityDate"))
        if e is None or l.get("strike") is None or not str(l.get("right", right)).upper().startswith(right):
            continue
        iv = l.get("impliedVolPct")
        out.append({"symbol": sym, "capture_date": session, "expiry": e, "strike": float(l["strike"]), "right": right,
                    "bid": l.get("bid"), "ask": l.get("ask"), "delta": l.get("delta"),
                    "iv": (float(iv) / 100 if iv is not None and float(iv) > 3 else iv),
                    "open_interest": l.get("openInterest"), "spot": float(spot), "source": "g3_live"})
    return out


def _rate_limited(text) -> bool:
    return any(k in str(text or "").lower() for k in RATE_LIMITED)


def _any_two_sided(j: dict) -> bool:
    return any(l.get("bid") is not None and l.get("ask") is not None and float(l["bid"]) > 0 and float(l["ask"]) >= float(l["bid"])
               for l in j.get("legs") or [])


def live_quotes(sym: str, session: str, read: Callable[[str, str, int], dict],
                sleep: Callable | None = None) -> tuple[list[dict], float]:
    """Both rights at each target → (rows, live price). Raises NoRow when IBKR gives no in-session
    price or no leg at all. `read(sym, right, target_dte)` is the chain route's reply. With
    `sleep`, a reply with no two-sided leg is asked for once more (a cold name's first read)."""
    rows, spots, errors, prior = [], [], [], False
    for dte in TARGET_DTES:
        for right in "PC":
            try:
                j = read(sym, right, dte) or {}
                if sleep is not None and _rate_limited(j.get("error")):
                    # 23 Dec 2026: 36 of 45 names went unread because the run kept asking
                    # while IBKR was saying "later". Wait once, then ask again.
                    sleep(RATE_WAIT_S)
                    j = read(sym, right, dte) or {}
                # A reply nearly always carries error text for strikes that are not listed,
                # so an error is no reason to skip the second ask (23 Dec 2026: every call
                # row read "no call quoted on both sides" on a cold first read).
                elif sleep is not None and not _any_two_sided(j):
                    sleep(COLD_RETRY_S)
                    j = read(sym, right, dte) or {}
            except Exception as exc:  # noqa: BLE001 — a failed read is a reason, not a crash
                errors.append(str(exc)[:80])
                continue
            if _rate_limited(j.get("error")):
                raise NoRow("rate_limited", f"not read: IBKR answered 'too many requests' twice, {RATE_WAIT_S // 60} minutes apart")
            if j.get("error"):
                errors.append(str(j["error"])[:80])
            if (j.get("spotSource") or "") == "prior_close":
                prior = True
            got = rows_from_chain(sym, right, j, session)
            have = {(r["right"], r["expiry"], r["strike"]) for r in rows}
            rows += [r for r in got if (r["right"], r["expiry"], r["strike"]) not in have]
            if got:
                spots.append(got[0]["spot"])
    if not rows:
        if prior:
            raise NoRow("no_live_price", "IBKR served only the prior close as the price: not an in-session read")
        raise NoRow("no_live_chain", "IBKR served no live chain" + (f": {errors[0]}" if errors else ""))
    return rows, spots[-1]


def with_live_bar(bars: pd.DataFrame | None, spot: float, session: str) -> pd.DataFrame | None:
    """Daily bars with the live price as the session's bar, as `recheck_pair` does: every
    distance and historical loss is then measured from where the stock is now."""
    if bars is None or not len(bars):
        return bars
    b = bars[[str(i)[:10] < session for i in bars.index]]
    if not len(b):
        return None
    stamp = pd.Timestamp(session, tz=b.index.tz) if getattr(b.index, "tz", None) is not None else pd.Timestamp(session)
    last = b.iloc[[-1]].copy()
    last.index = [stamp]
    for k in ("open", "high", "low", "close"):
        if k in last.columns:
            last[k] = float(spot)
    return pd.concat([b, last])


def earlier_quotes(stored: list[dict], session: str | None) -> dict:
    """{(right, expiry, strike): (bid, ask)}: with a session, from the last capture of an
    EARLIER session; with None, from the rows as they are (this run's own live quotes)."""
    rows = [r for r in stored if session is None or str(r.get("capture_date"))[:10] < session]
    out: dict = {}
    for r in sorted(rows, key=lambda r: str(r.get("capture_date"))[:10]):
        out[(str(r.get("right", "")).upper()[:1], str(r.get("expiry"))[:10], round(float(r["strike"]), 4))] = (r.get("bid"), r.get("ask"))
    return out


def held_pair(row: dict, live: dict, earlier: dict) -> str | None:
    """PAPER_SPREAD_BOOK_V1 §4.3: both legs' four quotes identical, to the cent, to an earlier
    session's capture is a held quote, not a market. → the reason, or None."""
    from .paper_spread_book import held_quotes
    key = lambda k: (row["side"], row["expiry"], round(float(k), 4))  # noqa: E731
    a, b = earlier.get(key(row["short_strike"])), earlier.get(key(row["long_strike"]))
    x, y = live.get(key(row["short_strike"])), live.get(key(row["long_strike"]))
    if not a or not b or not x or not y:
        return None
    if held_quotes((*x, *y), (*a, *b)):
        return "held_quotes: both legs identical to the last capture of an earlier session"
    return None


# ── when (pure) ───────────────────────────────────────────────────────────


def slot(now: datetime, sess: dict) -> tuple[bool, str]:
    """Run now? The session must be open by the exchange calendar; on a half-day only the
    09:50 New York run happens."""
    from zoneinfo import ZoneInfo
    if not sess.get("open"):
        return False, f"no run: {sess.get('reason')}"
    ny = now.astimezone(ZoneInfo("America/New_York"))
    last = HALF_DAY_LAST_NY if sess.get("half_day") else LAST_SLOT_NY
    limit = ny.replace(hour=last[0], minute=last[1], second=0, microsecond=0) + timedelta(minutes=SLOT_GRACE_MIN)
    if ny > limit:
        return False, ("no run: half-day, only the 09:50 New York run happens" if sess.get("half_day")
                       else "no run: past the last slot (14:30 New York)")
    return True, "ok"


def is_fresh(art: dict | None, now: datetime, session_open: bool) -> tuple[bool, str]:
    """May the live list be served as THE list? Only a real live list, under three hours old,
    while the session is open."""
    if not isinstance(art, dict) or not art.get("as_of_utc"):
        return False, "no live list has been published"
    if art.get("status") != "live":
        return False, f"the last live run published: {art.get('headline') or art.get('status')}"
    if not session_open:
        return False, "the US session is not open"
    age = now - datetime.fromisoformat(str(art["as_of_utc"]).replace("Z", "+00:00"))
    if age > timedelta(hours=FRESH_HOURS):
        return False, f"the live list is {age.total_seconds() / 3600:.1f} hours old (limit {FRESH_HOURS})"
    return True, f"live list from {str(art['as_of_utc'])[:16]} UTC"


def no_live_prices(now: datetime, session: str, why: str, tries: int) -> dict:
    """What is published when IBKR stays dark. It holds no row and none of last night's numbers."""
    at = now.isoformat(timespec="seconds")
    return {"strategy": ARTIFACT_UNIVERSE, "status": "no live prices", "as_of_utc": at, "session": session,
            "headline": f"no live prices at {at[11:16]} UTC: {why}",
            "tried": tries, "candidates": [], "not_shown": [], "not_shown_calls": [], "placed_orders": 0,
            "note": ("IBKR gave TradePro no in-session prices. This happens while the live account is logged in to IBKR. "
                     "Nothing from last night's list is shown here as live.")}


# ── did the run get what it asked for (pure) ──────────────────────────────


def grade(art: dict) -> dict:
    """One rule for the run: it is clean only when it priced at least NEED_SHARE of the names it
    asked for. → {grade: ok | short | failed, priced, asked, share, why}. `short` and `failed`
    are tried again; under WARN_SHARE the published list carries a warning."""
    if art.get("status") != "live":
        return {"grade": "failed", "priced": 0, "asked": None, "share": 0.0, "why": str(art.get("headline") or art.get("status"))}
    rd = art.get("read")
    if not rd or not rd.get("names_asked"):
        # Whole chains read (the fast read switched off): nothing to count, graded on the dark flag alone.
        return {"grade": "short" if art.get("feed_went_dark") else "ok", "priced": None, "asked": None, "share": None, "why": None}
    priced, asked = int(rd.get("names_priced") or 0), int(rd["names_asked"])
    share = priced / asked
    g = "failed" if priced == 0 else "ok" if share >= NEED_SHARE and not art.get("feed_went_dark") else "short"
    return {"grade": g, "priced": priced, "asked": asked, "share": round(share, 3),
            "why": None if g == "ok" else f"{priced} of {asked} names priced; at least {NEED_SHARE:.0%} are needed"}


def mark(art: dict, g: dict, tries: int, next_try_min: int | None) -> dict:
    """Write the grade onto the artifact: what a reader must know before trusting an empty list."""
    art["read_grade"] = {**g, "tries": tries, "needed_share": NEED_SHARE, "warning_under_share": WARN_SHARE,
                         "next_try_in_minutes": next_try_min}
    if g["grade"] == "ok":
        return art
    later = (f"trying again in {next_try_min} minutes" if next_try_min is not None
             else f"not tried again: {tries} tries made" if tries > 1 else "not tried again")
    if g["grade"] == "failed":
        art["scan_failed"] = True
        art["headline"] = f"scan failed at {str(art.get('as_of_utc'))[11:16]} UTC: {g['why']}; {later}"
        return art
    art["headline"] = f"{art.get('headline')}; {g['why']}; {later}"
    if g["share"] is not None and g["share"] < WARN_SHARE:
        art["warning"] = (f"WARNING: only {g['priced']} of {g['asked']} names have a live price. This list cannot say "
                          f"\"nothing available today\": the other {g['asked'] - g['priced']} names were not checked.")
    return art


def log_status(g: dict) -> str:
    """The run log's word for a grade: ok only for a clean run."""
    if g["grade"] == "ok":
        return "ok"
    if g["grade"] == "failed" or (g.get("share") is not None and g["share"] < WARN_SHARE):
        return "fail"
    return "warn"


# ── the run ───────────────────────────────────────────────────────────────


def run(base: str, token: str, now: datetime | None = None, *, force: bool = False,
        read: Callable | None = None, sleep: Callable = time.sleep, scan: Callable | None = None,
        session_of: Callable | None = None, nightly: dict | None = None, owner: list[str] | None = None,
        moves: dict | None = None, stored_of: Callable | None = None, bars_loader: Callable | None = None,
        clock: Callable | None = None, first: list[str] | None = None, asked: list[str] | None = None, trade_list: Callable | None = None,
        full_chains: bool = False, post: Callable | None = None, on_group: Callable | None = None,
        rule_fx: tuple[dict, float] | None = None, keep_pairs: dict | None = None,
        reset_session: Callable | None = None, dark_tries: int | None = None) -> dict[str, Any] | None:
    """One live run → the artifact to publish; status "skipped" (publish nothing) when there is
    no run to make now (closed session, holiday, past the last slot). `force` runs past the last
    slot, never outside the session. Everything that reads is injectable.

    The fast read (LIVE_QUOTES_FAST_READ_V1 Part B) is the default: share prices in batched
    snapshots, then only the chosen legs by stored contract ID, with no contract lookup. Passing
    `read` or `full_chains=True` reads whole chains as before 24 Dec 2026. `on_group(art)` is
    called with a publishable artifact after each group of names but the last."""
    import requests

    from . import income_spreads as I
    from . import spread_candidates as C

    clock = clock or (lambda: datetime.now(timezone.utc))
    now = now or clock()
    h = {"Authorization": f"Bearer {token}"} if token else {}
    if session_of is None:
        from .cli.paper_spread_book import session_now as session_of
    sess = session_of(now)
    ok, why = slot(now, sess)
    if not ok and not (force and sess.get("open")):
        return {"status": "skipped", "headline": why}
    session = sess["session"]

    def get(path: str, **params):
        r = requests.get(f"{base.rstrip('/')}{path}", headers=h, params=params, timeout=150)
        return r.json() if r.status_code == 200 else {"error": f"HTTP {r.status_code}"}

    fast = read is None and not full_chains
    reader = None
    if fast:
        from . import spread_live_fast as F
        if post is None:
            def post(path: str, body: dict) -> dict:
                r = requests.post(f"{base.rstrip('/')}{path}", headers=h, json=body, timeout=150)
                return r.json() if r.status_code == 200 else {"error": f"HTTP {r.status_code}"}
        reader = F.Reader(get, post, session, sleep=sleep, clock=clock, rate_wait_s=RATE_WAIT_S,
                          cold_retry_s=COLD_RETRY_S, budget_s=BUDGET_S)
    counts_before = (get("/api/ibkr/request-counts") or {}) if fast else {}

    if read is None:
        def read(sym: str, right: str, dte: int) -> dict:
            lo, hi = WINDOW[right]
            return get(f"/api/ibkr/chain/{sym}", right=right, targetDte=dte, maxStrikes=MAX_STRIKES, minPct=lo, maxPct=hi)

    # 1. Is IBKR serving in-session prices at all? Probe before reading 45 names.
    tries, dark_why, reset_note = 0, "", None
    resets: list[str] = []

    def reset_once() -> None:
        """The one sign-out and sign-in a run may make, whether the feed is dark at the start or goes dark later."""
        if resets:
            return
        try:
            resets.append((reset_session or (lambda: reset_ibkr_session(base, token, sleep)))())
        except Exception as exc:  # noqa: BLE001 — a failed reset never stops the run
            resets.append(f"not done: {type(exc).__name__}: {str(exc)[:80]}")

    if fast:
        reader.dark_wait_s, reader.reset = DARK_WAIT_S, reset_once
    while True:
        tries += 1
        try:
            if fast:
                reader.load_contracts([PROBE])
                reader.spots.pop(PROBE, None)
                reader.fail.pop(PROBE, None)
                reader.stopped, reader._waited = None, False
                reader.read_spots([PROBE], repeats=0)
                if PROBE not in reader.spots:
                    raise NoRow(*reader.fail.get(PROBE, ("no_live_price", "IBKR served no in-session price")))
            else:
                live_quotes(PROBE, session, read)
            break
        except NoRow as exc:
            dark_why = str(exc)
        if tries >= (dark_tries or DARK_TRIES) or not session_of(clock()).get("open"):
            art = no_live_prices(clock(), session, dark_why, tries)
            art["session_reset"] = reset_note
            return art
        if tries == RESET_AFTER_TRY and reset_note is None:
            reset_once()
            reset_note = resets[0]
        sleep(DARK_WAIT_S)

    # 2. Which names.
    if nightly is None:
        nightly = (get(f"/api/today-setups/{C.ARTIFACT_UNIVERSE}/latest") or {}).get("artifact") or {}
    if owner is None:
        try:
            owner = C.parse_owner_names(I._kv_get(base, token, C.OWNER_NAMES_KEY))
        except Exception:  # noqa: BLE001 — without the list the run still covers last night's names
            owner = []
    if bars_loader is None:
        from .daily_bars import load_bars
        bars_loader = lambda s: load_bars(s, "1d", lookback_days=365 * 12, fetched_by=ARTIFACT_UNIVERSE)  # noqa: E731
    tl_art = None
    if first is None:
        try:
            from . import trade_list as T
            tl_art = (get(f"/api/today-setups/{T.ARTIFACT_UNIVERSE}/latest") or {}).get("artifact")
            first = T.priority_names(tl_art)
        except Exception:  # noqa: BLE001 — without it the order is the spread spec's own
            first = []
    if fast and keep_pairs is None:
        # The pair each READY or CLOSE row shows is read again, whatever the estimate picks.
        keep_pairs = {}
        for r in (tl_art or {}).get("rows") or []:
            if r.get("result") in ("READY", "CLOSE") and r.get("short_strike") and r.get("long_strike") and r.get("expiry"):
                keep_pairs[(r["symbol"], r["side"])] = (str(r["expiry"])[:10], float(r["short_strike"]), float(r["long_strike"]))
    t_spots = clock() if fast else None
    if fast:
        # Step 1: every owner name's share price, then the READY and CLOSE names', in batched snapshots.
        early = list(dict.fromkeys([*owner, *first]))
        reader.load_contracts(early)
        reader.read_spots(early)
    if moves is None:
        moves = fast_moves(owner, reader.spots, bars_loader) if fast else live_moves(owner, get, bars_loader)
    if asked is None:
        try:
            asked = C.parse_owner_names(I._kv_get(base, token, READ_FIRST_KEY))
        except Exception:  # noqa: BLE001 — no such setting is the usual case
            asked = []
    cap = FAST_MAX_NAMES if fast else MAX_NAMES
    picked, left = pick_names(owner, nightly, moves, cap=cap, first=first, asked=asked)
    if fast:
        # The limit never cuts an owner name: the fast read prices all of them (24 Dec 2026: last
        # night's other candidates came first in the order and pushed 14 owner names past the limit).
        own = set(owner)
        picked, left = picked + [r for r in left if r["symbol"] in own], [r for r in left if r["symbol"] not in own]

    # 3. Read and judge, with the nightly list's own code.
    spots: dict[str, float] = {}
    live_q: dict[str, dict] = {}
    live_rows: dict[str, list] = {}
    times: dict[str, str] = {}
    earlier: dict[str, dict] = {}
    if stored_of is None:
        stored_of = lambda s: (get(f"/api/options/quotes-daily/{s}", days=6) or {}).get("quotes") or []  # noqa: E731

    started = clock()

    def quotes_of(sym: str) -> list[dict]:
        if fast:
            if sym not in reader.rows:
                raise NoRow(*reader.fail.get(sym, ("not_read", "not read yet: in a later group of this run")))
            rows = reader.rows[sym]
            spots[sym], times[sym] = reader.spots[sym], reader.times[sym]
            live_q[sym] = earlier_quotes(rows, None)
            live_rows[sym] = rows
            return rows
        if (clock() - started).total_seconds() > BUDGET_S:
            raise NoRow("not_read", f"not read: the run's {BUDGET_S // 60}-minute limit was reached first")
        rows, spot = live_quotes(sym, session, read, sleep)
        spots[sym], times[sym] = spot, clock().isoformat(timespec="seconds")
        live_q[sym] = earlier_quotes(rows, None)
        live_rows[sym] = rows
        return rows

    def bars_of(sym: str):
        return with_live_bar(bars_loader(sym), spots[sym], session)

    def row_guard(sym: str, side: str, row: dict) -> str | None:
        if sym not in earlier:
            try:
                earlier[sym] = earlier_quotes(stored_of(sym), session)
            except Exception:  # noqa: BLE001 — no earlier capture to compare with
                earlier[sym] = {}
        return held_pair(row, live_q.get(sym) or {}, earlier[sym])

    names = [p["symbol"] for p in picked]
    phase: dict[str, float] = {}

    def read_stats() -> dict:
        after = get("/api/ibkr/request-counts") or {}
        d = lambda k: (int(after[k]) - int(counts_before[k])) if k in after and k in counts_before else None  # noqa: E731
        return {**reader.stats, "names_priced": len(reader.rows), "names_asked": len(names),
                "ibkr_requests_by_the_api_in_this_run": d("sent"), "ibkr_too_many_replies_in_this_run": d("tooMany"),
                "seconds": {k: round(v) for k, v in phase.items()},
                "note": ("contract_lookups is 0 by construction: the fast read asks for prices by stored ID only. "
                         "The API's request count covers every job on the IBKR login during the run, not this run alone.")}

    def assemble(partial: str | None = None) -> dict:
        art = (scan or C.scan)(base, token, names=names, quotes_of=quotes_of, bars_of=bars_of,
                               settled_as=date.fromisoformat(session), row_guard=row_guard, workers=WORKERS)
        why_of = {p["symbol"]: p["why"] for p in picked}
        for c in art.get("candidates") or []:
            c.update(quote_time_utc=times.get(c["symbol"]), quotes="IBKR, read in this session", picked_because=why_of.get(c["symbol"]))
        results = ([{"symbol": c["symbol"], "side": c["side"], "candidate": c} for c in art.get("candidates") or []]
                   + [{**r, "side": "P"} for r in art.get("not_shown") or []])
        cov = C.owner_coverage(owner, names, results) if owner else {"names": 0}
        for r in cov.get("not_priced") or []:
            if r["kind"] == "not_scanned":
                r["reason"] = f"not read in this run: left out by the {cap}-name limit"
        art.setdefault("coverage", {})["owner_names"] = cov
        n = len(art.get("candidates") or [])
        stamp = clock().isoformat(timespec="seconds")
        art.update(strategy=ARTIFACT_UNIVERSE, status="live", session=session, as_of_utc=stamp,
                   headline=(f"live at {stamp[11:16]} UTC: {n} spread{'s' if n != 1 else ''} pass on {len(picked)} names read"
                             + (f"; {len(left)} left out by the {cap}-name limit" if left else "")
                             + (f"; {partial}" if partial else "")),
                   names_read=picked, left_out_by_the_limit=left, quote_times_utc=times,
                   run_seconds=round((clock() - now).total_seconds()),
                   moves_since_last_close_pct={s: v for s, v in moves.items() if v is not None},
                   nightly_list_as_of=nightly.get("as_of_utc"))
        if fast:
            art["read"] = read_stats()
            art["contract_ids_to_resolve"] = sorted(s for s, (kind, _) in reader.fail.items() if kind == "contract_id_missing")
            art["how_to_read"] = ["Fast read: only the legs chosen from last night's volatility and the live share price were "
                                  "priced, by stored contract ID; no contract was looked up during the session. "
                                  "`read` counts the requests; `contract_ids_to_resolve` names what tonight's capture must fill.",
                                  *(art.get("how_to_read") or [])]
        art["how_to_read"] = ["Live list: every price, distance, credit and verdict is from IBKR quotes read in this session "
                              "(quote_time_utc on each row), with the live price as the last close. Same price rule as the nightly list.",
                              "Only the names in names_read were read; left_out_by_the_limit names the rest.",
                              "A quote identical to an earlier session's capture, a one-sided leg or a prior-close price gives no row.",
                              *[x for x in art.get("how_to_read") or [] if not x.startswith("Quotes are the nightly capture")]]
        # The one trade list, rebuilt with this run's quotes. Names dropped by a quote guard are not live.
        try:
            build_list = trade_list
            if build_list is None:
                from . import trade_list as T
                build_list = lambda live: T.build(base, token, live=live)  # noqa: E731
            held = {r["symbol"] for r in (art.get("not_shown") or []) + (art.get("not_shown_calls") or []) if r.get("kind") == "held_quotes"}
            art["trade_list"] = build_list({"session": session, "rows": {s: v for s, v in live_rows.items() if s not in held},
                                            "spots": spots, "times": times})
        except Exception as exc:  # noqa: BLE001 — the live spread list still publishes
            art["trade_list_note"] = f"trade list not rebuilt: {type(exc).__name__}: {str(exc)[:120]}"
        return art

    if not fast:
        return assemble()

    # Steps 1 to 3 of the fast read, then the list's own judging on what was read.
    reader.load_contracts(names)
    reader.read_spots(names)
    phase["share_prices"] = (clock() - t_spots).total_seconds()
    t0 = clock()
    if rule_fx is None:
        from . import spread_check as SC
        try:
            import json as _json
            raw = I._kv_get(base, token, "spread_rule") or {}
            raw = raw.get("value", raw) if isinstance(raw, dict) else raw
            rule = SC.rule_from_kv(_json.loads(raw) if isinstance(raw, str) else (raw or {}))[0]
        except Exception:  # noqa: BLE001 — the estimate only chooses what to read: the defaults will do
            rule = SC.rule_from_kv({})[0]
        try:
            fx = I._fx_gbp_per_usd(base, token, I.settings(base, token))[0]
        except Exception:  # noqa: BLE001
            fx = float(I.DEFAULTS["fx_gbp_per_usd_fallback"])
        rule_fx = (rule, fx)
    reader.choose(names, stored_of=stored_of, bars_of=lambda s: with_live_bar(bars_loader(s), reader.spots[s], session),
                  rule=rule_fx[0], fx=rule_fx[1], keep=keep_pairs)
    phase["choosing_legs"] = (clock() - t0).total_seconds()
    groups = [names[i:i + GROUP_NAMES] for i in range(0, len(names), GROUP_NAMES)]
    for i, group in enumerate(groups):
        t0 = clock()
        reader.read_options(group, started)
        phase["option_prices"] = phase.get("option_prices", 0.0) + (clock() - t0).total_seconds()
        # Nothing priced yet (the feed went dark): an early list of unread names is not published.
        if on_group is not None and i < len(groups) - 1 and reader.rows and not reader.dark:
            t0 = clock()
            try:
                on_group(assemble(f"group {i + 1} of {len(groups)}: the rest is still being read"))
            except Exception:  # noqa: BLE001 — a failed early publish must not stop the reading
                pass
            phase["judging_and_publishing_early"] = phase.get("judging_and_publishing_early", 0.0) + (clock() - t0).total_seconds()
    if reader.dark and not reader.rows:
        # Dark before a single option was priced: the same answer as a feed dark at the start.
        art = no_live_prices(clock(), session, reader.dark, tries + reader.stats["dark_waits"])
        art["session_reset"] = resets[0] if resets else None
        art["read"] = read_stats()
        return art
    t0 = clock()
    art = assemble()
    phase["judging"] = (clock() - t0).total_seconds()
    art["read"] = read_stats()
    if reader.dark:
        unread = sorted(s for s, (kind, _) in reader.fail.items() if kind == "no_live_prices")
        art["feed_went_dark"] = {"why": reader.dark, "names_not_read": unread, "session_reset": resets[0] if resets else None}
        art["headline"] += f"; {len(unread)} names not read: IBKR stopped serving prices during the run"
    return art


RETRY_WINDOW_MIN = 75          # no new try starts later than this after the first one began: the next scheduled run is near


def run_with_retries(run_once: Callable, publish: Callable, *, sleep: Callable = time.sleep,
                     clock: Callable | None = None) -> tuple[dict, dict | None, int]:
    """The scheduled run with ONE_SIGNAL_V1's retries → (artifact published last, its grade, tries).

    `run_once(n)` makes try n and returns its artifact; `publish(art)` publishes one. A run that
    priced under NEED_SHARE of its names (or nothing) is published as it is, with what happens
    next in its headline, and tried again 5, then 15, then 30 minutes later. The best try is
    what stays published: a worse retry never replaces a fuller list."""
    clock = clock or (lambda: datetime.now(timezone.utc))
    began = clock()
    best: dict | None = None
    best_g: dict | None = None
    tries = 0

    def rank(g: dict) -> tuple:
        return (g["grade"] == "ok", g.get("priced") or 0)

    def put(next_try_min: int | None) -> dict:
        out = mark({**best}, best_g, tries, next_try_min)
        publish(out)
        best.pop("trade_list", None)        # the trade list is rebuilt and published once per try, with its own list
        return out

    while True:
        tries += 1
        art = run_once(tries)
        if art.get("status") == "skipped":
            if best is None:
                return art, None, tries
            tries -= 1
            break
        g = grade(art)
        if best is None or rank(g) > rank(best_g):
            best, best_g = art, g
        if g["grade"] == "ok" or tries > len(RETRY_AFTER_MIN):
            break
        wait = RETRY_AFTER_MIN[tries - 1]
        if (clock() - began).total_seconds() / 60 + wait > RETRY_WINDOW_MIN:
            break
        put(wait)
        sleep(wait * 60)
    return put(None), best_g, tries


def fast_moves(owner: list[str], spots: dict[str, float], bars_loader: Callable) -> dict[str, float | None]:
    """Each owner name's move since its last settled close, from the batched share prices."""
    out: dict[str, float | None] = {}
    for sym in owner:
        try:
            bars = bars_loader(sym)
            close = float(bars["close"].iloc[-1]) if bars is not None and len(bars) else None
            out[sym] = round(100 * (spots[sym] / close - 1), 2) if sym in spots and close else None
        except Exception:  # noqa: BLE001 — an unread move only changes the order names are read in
            out[sym] = None
    return out


def live_moves(owner: list[str], get: Callable, bars_loader: Callable) -> dict[str, float | None]:
    """Each owner name's move since its last settled close, from IBKR's last price. None when unread."""
    from concurrent.futures import ThreadPoolExecutor

    def one(sym: str) -> float | None:
        try:
            last = ((get("/api/integrations/ibkr/quote", symbol=sym, fields="31") or {}).get("quote") or {}).get("last")
            bars = bars_loader(sym)
            close = float(bars["close"].iloc[-1]) if bars is not None and len(bars) else None
            return round(100 * (float(last) / close - 1), 2) if last and close else None
        except Exception:  # noqa: BLE001 — an unread move only changes the order names are read in
            return None

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        return dict(zip(owner, ex.map(one, owner)))
