"""The fast live read (LIVE_QUOTES_FAST_READ_V1 Part B, 24 Dec 2026) — NO orders.

The live spread run used to read whole chains: four reads a name, 40 strikes
each. On 23 Dec that was 25 minutes for 39 names. This reads only the legs
that could matter, by contract ID, and looks nothing up during the session:

1. share prices for every name, in batched snapshots;
2. an ESTIMATE of each stored strike's price from the live share price and
   last night's stored implied volatility, put through the price rule's own
   pair search to pick at most two pairs a name and side. The estimate only
   decides what to read. It is never shown as a price and never sets a result;
3. the chosen legs' quotes, by stored contract ID, 50 to a request.

The rows it returns have the shape of the stored closing quotes, so the list
and the trade list judge them with the code they already have.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Any, Callable

PAIRS_PER_SIDE = 4             # 29 Dec 2026: with 2, a pair that passed on live quotes was never priced (the estimate ranked it third)
BATCH = 50
SPOT_BATCH = 25                # share prices: half a request, so a batch never needs most of the login's 80 price lines
CHOOSE_WORKERS = 4             # stored quotes and bars only: no IBKR request is made while choosing
TARGET_DTES = (35, 21)
WINDOW = {"P": (-0.27, 0.05), "C": (-0.05, 0.27)}      # the nightly capture's strike window
LIVE_SOURCES = ("last", "mark")                         # a prior close is not an in-session price
ID_MISSING = "contract ID missing"


def bs_price(spot: float, strike: float, years: float, iv: float, right: str) -> float:
    """Black-Scholes with no rate and no dividend: good enough to rank strikes, used for nothing else."""
    if years <= 0 or iv <= 0 or spot <= 0 or strike <= 0:
        return max(0.0, (strike - spot) if right == "P" else (spot - strike))
    sd = iv * math.sqrt(years)
    d1 = (math.log(spot / strike) + 0.5 * sd * sd) / sd
    d2 = d1 - sd
    n = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))  # noqa: E731
    call = spot * n(d1) - strike * n(d2)
    return max(0.0, call if right == "C" else call - spot + strike)


def _iv(v) -> float | None:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v) or v <= 0:
        return None
    return v / 100 if v > 3 else v


def pick_expiries(contracts: list[dict], session: str, right: str, min_dte: int, max_dte: int) -> list[str]:
    """The stored expiry nearest each target (35 and 21 days), inside the list's own DTE band."""
    today = date.fromisoformat(session)
    held = sorted({str(c["expiry"])[:10] for c in contracts if str(c.get("right")) == right})
    held = [e for e in held if min_dte <= (date.fromisoformat(e) - today).days <= max_dte]
    out: list[str] = []
    for t in TARGET_DTES:
        if held:
            e = min(held, key=lambda e: abs((date.fromisoformat(e) - today).days - t))
            if e not in out:
                out.append(e)
    return out


def stored_ivs(stored: list[dict], right: str) -> dict[str, list[tuple[float, float]]]:
    """Last night's implied volatility by expiry: [(strike, iv)], from the newest capture only."""
    rows = [r for r in stored if str(r.get("right", "")).upper()[:1] == right and _iv(r.get("iv")) is not None]
    if not rows:
        return {}
    newest = max(str(r.get("capture_date"))[:10] for r in rows)
    out: dict[str, list[tuple[float, float]]] = {}
    for r in rows:
        if str(r.get("capture_date"))[:10] == newest:
            out.setdefault(str(r.get("expiry"))[:10], []).append((float(r["strike"]), _iv(r["iv"])))
    return {e: sorted(v) for e, v in out.items()}


def _iv_for(ivs: dict[str, list[tuple[float, float]]], expiry: str, strike: float) -> float | None:
    """The stored volatility at this strike, else at the nearest strike of the same expiry,
    else at the nearest strike of the nearest stored expiry."""
    if not ivs:
        return None
    pts = ivs.get(expiry) or ivs[min(ivs, key=lambda e: abs((date.fromisoformat(e) - date.fromisoformat(expiry)).days))]
    return min(pts, key=lambda p: abs(p[0] - strike))[1]


def estimated_chains(contracts: list[dict], stored: list[dict], spot: float, session: str, right: str,
                     expiries: list[str]) -> dict[str, dict[float, dict]]:
    """{expiry: {strike: {bid, ask, open_interest}}} with bid = ask = the estimate, for the
    stored strikes inside the capture's window of the live price. For choosing only."""
    ivs = stored_ivs(stored, right)
    oi = {(str(r.get("expiry"))[:10], float(r["strike"])): r.get("open_interest")
          for r in stored if str(r.get("right", "")).upper()[:1] == right}
    lo, hi = WINDOW[right]
    today = date.fromisoformat(session)
    out: dict[str, dict[float, dict]] = {}
    for c in contracts:
        e, k = str(c["expiry"])[:10], float(c["strike"])
        if str(c.get("right")) != right or e not in expiries or not lo <= k / spot - 1 <= hi:
            continue
        iv = _iv_for(ivs, e, k)
        if iv is None:
            continue
        px = round(bs_price(spot, k, (date.fromisoformat(e) - today).days / 365, iv, right), 4)
        if px > 0:
            out.setdefault(e, {})[k] = {"bid": px, "ask": px, "open_interest": oi.get((e, k))}
    return out


def choose_pairs(sym: str, side: str, *, contracts: list[dict], stored: list[dict], bars, spot: float, session: str,
                 rule: dict, fx: float, keep: tuple[str, float, float] | None = None) -> tuple[list[tuple[str, float, float]], str | None]:
    """At most PAIRS_PER_SIDE pairs to read, as (expiry, short strike, long strike), plus the
    pair the trade list already shows (`keep`) when its IDs are stored → (pairs, why none)."""
    from . import spread_candidates as C
    mine = [c for c in contracts if str(c.get("right")) == side]
    if not mine:
        return [], ID_MISSING
    ids = {(str(c["expiry"])[:10], float(c["strike"])) for c in mine}
    expiries = pick_expiries(mine, session, side, C.MIN_DTE, C.MAX_DTE)
    pairs: list[tuple[str, float, float]] = []
    why = None
    if not expiries:
        why = f"{ID_MISSING}: no stored expiry {C.MIN_DTE} to {C.MAX_DTE} days out"
    else:
        chains = estimated_chains(mine, stored, spot, session, side, expiries)
        if not chains:
            why = "no stored volatility to choose strikes with"
        elif bars is None or not len(bars):
            why = "no daily bars to choose strikes with"
        else:
            c, h, l = (bars[k].to_numpy(float) for k in ("close", "high", "low"))
            passing, near, _ = C.best_spreads(c, h, l, bars.index, chains, date.fromisoformat(session), rule, fx, side)
            for p in [*passing[:PAIRS_PER_SIDE], *([near] if near else [])][:PAIRS_PER_SIDE]:
                pairs.append((str(p["expiry"])[:10], float(p["short_strike"]), float(p["long_strike"])))
            if not pairs:
                why = "no pair close to the price rule on the estimate"
    if keep and (keep[0], keep[1]) in ids and (keep[0], keep[2]) in ids and keep not in pairs:
        pairs.append(keep)
    return pairs, (None if pairs else why)


def legs_of(pairs: list[tuple[str, float, float]], contracts: list[dict], side: str) -> list[dict]:
    """The stored contracts for the pairs' legs, each once."""
    by = {(str(c["expiry"])[:10], float(c["strike"])): c for c in contracts if str(c.get("right")) == side}
    out, seen = [], set()
    for e, ks, kl in pairs:
        for k in (ks, kl):
            c = by.get((e, k))
            if c is not None and c["conid"] not in seen:
                seen.add(c["conid"])
                out.append(c)
    return out


def batches(names: list[str], legs: dict[str, list[dict]], size: int = BATCH) -> list[list[str]]:
    """Names grouped so one request carries at most `size` contracts; a name's legs stay together."""
    out, cur, n = [], [], 0
    for s in names:
        k = len(legs.get(s) or [])
        if not k:
            continue
        if cur and n + k > size:
            out.append(cur)
            cur, n = [], 0
        cur.append(s)
        n += k
    if cur:
        out.append(cur)
    return out


def rows_from_quotes(sym: str, legs: list[dict], quotes: dict[int, dict], spot: float, session: str) -> list[dict]:
    """The legs read, as store-shaped rows dated to the session (as `rows_from_chain` gives)."""
    out = []
    for c in legs:
        q = quotes.get(int(c["conid"]))
        if not q:
            continue
        out.append({"symbol": sym, "capture_date": session, "expiry": str(c["expiry"])[:10], "strike": float(c["strike"]),
                    "right": str(c["right"]), "bid": q.get("bid"), "ask": q.get("ask"), "delta": q.get("delta"),
                    "iv": _iv(q.get("impliedVolPct")), "open_interest": q.get("openInterest"), "spot": float(spot),
                    "source": "g3_live"})
    return out


def two_sided(q: dict | None) -> bool:
    try:
        return bool(q) and q.get("bid") is not None and q.get("ask") is not None and float(q["bid"]) > 0 and float(q["ask"]) >= float(q["bid"])
    except (TypeError, ValueError):
        return False


def has_price(q: dict | None) -> bool:
    """Any price at all on the quote: a bid, an ask or a last. A reply with none of the three
    on any contract is not a quiet market: it is IBKR serving nothing."""
    return bool(q) and any(q.get(k) is not None for k in ("bid", "ask", "last"))


def cold_names(names: list[str], legs: dict[str, list[dict]], quotes: dict[int, dict]) -> list[str]:
    """Names with a side on which no leg came back two-sided: a cold first answer, asked once more."""
    out = []
    for s in names:
        for side in "PC":
            mine = [c for c in legs.get(s) or [] if str(c["right"]) == side]
            if mine and not any(two_sided(quotes.get(int(c["conid"]))) for c in mine):
                out.append(s)
                break
    return out


class Reader:
    """The reads, in order. `get(path, **params)` and `post(path, body)` talk to the API;
    everything else is pure and above."""

    def __init__(self, get: Callable, post: Callable, session: str, *, sleep: Callable, clock: Callable,
                 rate_wait_s: float, cold_retry_s: float, budget_s: float,
                 dark_wait_s: float = 120, dark_tries: int = 3, reset: Callable | None = None,
                 spot_repeats: int = 3):
        self.get, self.post, self.session = get, post, session
        self.sleep, self.clock = sleep, clock
        self.rate_wait_s, self.cold_retry_s, self.budget_s = rate_wait_s, cold_retry_s, budget_s
        self.dark_wait_s, self.dark_tries, self.reset = dark_wait_s, dark_tries, reset
        self.spot_repeats = spot_repeats
        self.dark: str | None = None                    # set when IBKR stops serving prices mid-run and stays so
        self.contracts: dict[str, list[dict]] = {}
        self.spots: dict[str, float] = {}
        self.spot_source: dict[str, str | None] = {}
        self.fail: dict[str, tuple[str, str]] = {}      # sym → (kind, why)
        self.legs: dict[str, list[dict]] = {}
        self.rows: dict[str, list[dict]] = {}
        self.times: dict[str, str] = {}
        self.stats: dict[str, Any] = {"snapshot_requests": 0, "contracts_asked": 0, "too_many_requests": 0,
                                      "contract_lookups": 0, "cold_repeats": 0, "rate_waits": 0, "dark_waits": 0,
                                      "share_price_repeats": 0}
        self._waited = False
        self.stopped: str | None = None

    # ── stored contract IDs (database only) ──
    def load_contracts(self, names: list[str]) -> None:
        for s in names:
            if s in self.contracts:
                continue
            try:
                out = self.get(f"/api/options/contracts/{s}", minDte=14, maxDte=60) or {}
                self.contracts[s] = out.get("contracts") or []
            except Exception:  # noqa: BLE001 — no stored IDs is a reason on the row
                self.contracts[s] = []

    def underlying(self, sym: str) -> int | None:
        for c in self.contracts.get(sym) or []:
            if c.get("underlying_conid"):
                return int(c["underlying_conid"])
        return None

    # ── IBKR snapshots ──
    def _ask(self, body: dict) -> dict:
        """One snapshot request. After a "Too Many Requests" reply: wait once and ask again; a
        second one stops the reading (the names left say so). Never starts the run again."""
        for _ in range(2):
            self.stats["snapshot_requests"] += 1
            try:
                j = self.post("/api/ibkr/live-quotes", body) or {}
            except Exception as exc:  # noqa: BLE001
                j = {"error": f"{type(exc).__name__}: {str(exc)[:80]}"}
            limited = bool(j.get("tooManyRequests")) or "429" in str(j.get("error") or "") or "too many" in str(j.get("error") or "").lower()
            if not limited:
                return j
            self.stats["too_many_requests"] += 1
            if self._waited:
                break
            self._waited = True
            self.stats["rate_waits"] += 1
            self.sleep(self.rate_wait_s)
        self.stopped = f"not read: IBKR answered 'too many requests' twice, {int(self.rate_wait_s) // 60} minutes apart"
        return {"error": "too many requests"}

    def read_spots(self, names: list[str], repeats: int | None = None) -> None:
        """Step 1: share prices in batched snapshots. A name with no stored ID cannot be asked.
        `repeats` overrides how often an empty answer is asked again (the start probe waits its own way)."""
        ask = []
        for s in names:
            if s in self.spots or s in self.fail:
                continue
            if self.underlying(s) is None:
                self.fail[s] = ("contract_id_missing", f"{ID_MISSING}: no option contract is stored for this name; on tonight's list to resolve")
            else:
                ask.append(s)
        def ask_once(wanted: list[str]) -> None:
            for i in range(0, len(wanted), SPOT_BATCH):
                if self.stopped:
                    break
                group = wanted[i:i + SPOT_BATCH]
                by = {self.underlying(s): s for s in group}
                j = self._ask({"stocks": list(by), "options": []})
                self.stats["contracts_asked"] += len(by)
                for r in j.get("stocks") or []:
                    s = by.get(int(r.get("conId") or 0))
                    if s is None:
                        continue
                    self.spot_source[s] = r.get("spotSource") or self.spot_source.get(s)
                    if r.get("spot") and r.get("spotSource") in LIVE_SOURCES:
                        self.spots[s] = float(r["spot"])

        ask_once(ask)
        # IBKR often answers the first request for a share with no price (29 Dec: 50 of 90 names).
        # Ask again for those names only, while a repeat still brings new prices.
        for _ in range(self.spot_repeats if repeats is None else repeats):
            missing = [s for s in ask if s not in self.spots]
            if not missing or self.stopped:
                break
            before = len(self.spots)
            self.sleep(self.cold_retry_s)
            self.stats["share_price_repeats"] += 1
            ask_once(missing)
            if len(self.spots) == before:
                break
        for s in ask:
            if s not in self.spots and s not in self.fail:
                self.fail[s] = (("rate_limited", self.stopped) if self.stopped else
                                ("no_live_price", "IBKR served only the prior close as the price: not an in-session read")
                                if self.spot_source.get(s) == "prior_close" else
                                ("no_live_price", "IBKR served no in-session price for the share"))

    def choose(self, names: list[str], *, stored_of: Callable, bars_of: Callable, rule: dict, fx: float,
               keep: dict[tuple[str, str], tuple[str, float, float]] | None = None) -> None:
        """Step 2: which legs to read. No IBKR request is made here: stored quotes and bars
        only, so the names are worked through several at a time."""
        from concurrent.futures import ThreadPoolExecutor

        def one(s: str):
            try:
                stored = stored_of(s) or []
            except Exception:  # noqa: BLE001
                stored = []
            try:
                bars = bars_of(s)
            except Exception:  # noqa: BLE001
                bars = None
            legs, whys = [], []
            for side in "PC":
                try:
                    pairs, why = choose_pairs(s, side, contracts=self.contracts.get(s) or [], stored=stored, bars=bars,
                                              spot=self.spots[s], session=self.session, rule=rule, fx=fx,
                                              keep=(keep or {}).get((s, side)))
                except Exception as exc:  # noqa: BLE001 — one name's fault is that name's reason
                    pairs, why = [], f"legs not chosen: {type(exc).__name__}: {str(exc)[:60]}"
                legs += legs_of(pairs, self.contracts.get(s) or [], side)
                if why:
                    whys.append(f"{'puts' if side == 'P' else 'calls'}: {why}")
            return s, legs, whys

        todo = [s for s in names if s not in self.fail and s in self.spots and s not in self.legs]
        with ThreadPoolExecutor(max_workers=CHOOSE_WORKERS) as ex:
            for s, legs, whys in ex.map(one, todo):
                if legs:
                    self.legs[s] = legs
                else:
                    kind = "contract_id_missing" if whys and all(ID_MISSING in w for w in whys) else "no_legs_chosen"
                    self.fail[s] = (kind, "; ".join(whys) or "no legs chosen")

    def _share_price_served(self, sym: str) -> bool:
        """One share price, asked now: is IBKR serving in-session prices at all?"""
        u = self.underlying(sym)
        if u is None:
            return True                                  # nothing to ask with: not evidence of a dark feed
        j = self._ask({"stocks": [u], "options": []})
        return any(r.get("spot") and r.get("spotSource") in LIVE_SOURCES for r in j.get("stocks") or [])

    def _wait_out_dark(self, group: list[str], conids: list[int], started) -> dict[int, dict]:
        """A whole request came back with no bid, ask or last on any contract AND the share
        price is gone too: the feed is dark (28 Dec 2026: it went dark four minutes into the
        13:00 New York run and 80 names were published as read, each "no put quoted on both
        sides"). Wait and ask again, with one sign-out and sign-in, inside the run's time
        limit. Returns the quotes once prices are back, else {} with `self.dark` set."""
        at = self.clock().isoformat(timespec="minutes")[11:16]
        for n in range(self.dark_tries):
            if (self.clock() - started).total_seconds() > self.budget_s or self.stopped:
                break
            if n == 1 and self.reset is not None:
                try:
                    self.reset()
                except Exception:  # noqa: BLE001 — a failed reset never stops the waiting
                    pass
            self.stats["dark_waits"] += 1
            self.sleep(self.dark_wait_s)
            if self.stopped or not self._share_price_served(group[0]):
                continue
            j = self._ask({"stocks": [], "options": conids})
            self.stats["contracts_asked"] += len(conids)
            quotes = {int(q["conId"]): q for q in j.get("options") or [] if q.get("conId") is not None}
            if any(has_price(q) for q in quotes.values()):
                return quotes
        self.dark = (f"IBKR stopped serving prices during the run, at {at} UTC: no share price and no bid, ask or last "
                     f"on any option; asked again {self.stats['dark_waits']} times, {int(self.dark_wait_s) // 60} minutes apart")
        return {}

    def read_options(self, names: list[str], started) -> None:
        """Step 3: the chosen legs, at most 50 contracts a request, with one repeat for a cold answer."""
        for group in batches(names, self.legs):
            if self.dark:
                for s in group:
                    self.fail.setdefault(s, ("no_live_prices", "not read: " + self.dark))
                continue
            late = (self.clock() - started).total_seconds() > self.budget_s
            if self.stopped or late:
                for s in group:
                    self.fail.setdefault(s, ("rate_limited", self.stopped) if self.stopped else
                                         ("not_read", f"not read: the run's {int(self.budget_s) // 60}-minute limit was reached first"))
                continue
            conids = [int(c["conid"]) for s in group for c in self.legs[s]]
            j = self._ask({"stocks": [], "options": conids})
            self.stats["contracts_asked"] += len(conids)
            quotes = {int(q["conId"]): q for q in j.get("options") or [] if q.get("conId") is not None}
            cold = [] if self.stopped else cold_names(group, self.legs, quotes)
            if cold:
                self.sleep(self.cold_retry_s)
                again = [int(c["conid"]) for s in cold for c in self.legs[s]]
                self.stats["cold_repeats"] += 1
                self.stats["contracts_asked"] += len(again)
                j2 = self._ask({"stocks": [], "options": again})
                for q in j2.get("options") or []:
                    if q.get("conId") is not None and (two_sided(q) or int(q["conId"]) not in quotes):
                        quotes[int(q["conId"])] = q
            if not self.stopped and conids and not any(has_price(q) for q in quotes.values()) \
                    and not self._share_price_served(group[0]):
                quotes = self._wait_out_dark(group, conids, started)
                if self.dark:
                    for s in group:
                        self.fail[s] = ("no_live_prices", "not read: " + self.dark)
                    continue
            at = self.clock().isoformat(timespec="seconds")
            for s in group:
                rows = rows_from_quotes(s, self.legs[s], quotes, self.spots[s], self.session)
                # A name is read only when IBKR put a price on at least one of its legs. Rows of
                # empty quotes are not a read: they made 80 unread names count as priced.
                if rows and any(has_price(quotes.get(int(c["conid"]))) for c in self.legs[s]):
                    self.rows[s], self.times[s] = rows, at
                elif rows:
                    self.fail[s] = ("no_live_chain", "IBKR served no bid, ask or last for any of the chosen legs")
                else:
                    self.fail[s] = (("rate_limited", self.stopped) if self.stopped else
                                    ("no_live_chain", "IBKR served no quote for the chosen legs"
                                     + (f": {str(j.get('error'))[:80]}" if j.get("error") else "")))
