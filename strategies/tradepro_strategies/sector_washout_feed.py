"""The sector-washout PAPER feed (SECTOR_WASHOUT_FORWARD_V1.md).

Each night, after the bars land: evaluate the frozen rule
(`signals.sector_washout`) on the session just settled, re-price every basket
already on the published record, and say what is open, what closed and how the
record stands against the spec's fixed bars. It publishes a list. It places
no order and nothing here can reach a broker.

The record is the candidate log; this module never rewrites it. Every price
is read from the golden bar store. Only about a quarter of the S&P 500 is in
the main nightly harvest, so the rest are brought to the session by the
store's own harvester into a members' tree (`us_equity`) before the rule is
evaluated — see §8 of the spec. Nothing here fetches a price itself.
"""
from __future__ import annotations

import json
import logging
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import pandas as pd

from .signals import sector_washout as W

log = logging.getLogger("tradepro.sector_washout_feed")

STRATEGY = "sector_washout"
SPEC = "SECTOR_WASHOUT_FORWARD_V1.md"
FORWARD_START = "2026-12-21"
HISTORY_YEARS = 3
CAL_SESSIONS = 760
MEMBER_SOURCE = "golden bar store (members' tree; each row carries its provider)"
F5_INTERVAL = (-1.45, 4.08)     # hold-out 90% interval, spec §8 note 3
REVIEWS = (15, 30)
REVIEW_DEADLINE = "2027-12-31"


def log_key(v: W.Variant) -> str:
    return STRATEGY if v.key == "tested" else f"{STRATEGY}_{v.key}"


# ── members and their bars ───────────────────────────────────────────────────
def funds_for(sym: str, sector: str | None) -> tuple[str, ...]:
    from .sector_rs import GICS_SECTOR_ETF
    fund = GICS_SECTOR_ETF.get(str(sector or "").strip().lower())
    return tuple(([fund] if fund in W.FUNDS else []) + (["SMH"] if sym in W.SMH_NAMES else []))


MEMBER_ASSET = "us_equity"
SEED_DAYS = 365 * HISTORY_YEARS + 30
SEED_MIN_BARS = 500
REFRESH_DAYS = 10
HARVEST_MAX_SECONDS = 600


def tracked(members: dict[str, str | None], scope: set[str] | None = None) -> dict[str, str | None]:
    """The members the desk already harvests every night (owner, 22 Dec 2026:
    "we shd reduce number of symbols as its wastye of time"). The first nightly
    run loaded all ~500 members into their own tree and took 5 h 08 min, plus
    66 minutes in the swing playbook, with 282 names still not reached. The
    feeds now read only members in the main nightly harvest, which are already
    current, so the member harvest has nothing to fetch on a normal night."""
    if scope is None:
        from .universe import harvest_symbols
        scope = set(harvest_symbols())
    return {s: g for s, g in members.items() if s in scope}


def _load_member(sym: str, session: str, loader: Callable) -> Optional[pd.DataFrame]:
    """The name's daily bars from the golden store: the main harvested tree if
    it reaches the session, else the members' own tree."""
    best = None
    for asset in ("us_etf", MEMBER_ASSET):
        try:
            df = loader(sym, asset_class=asset, fetched_by="sector_washout")
        except Exception:  # noqa: BLE001 — an unreadable series is no series
            df = None
        if df is None or df.empty:
            continue
        if str(df.index[-1])[:10] >= session:
            return df
        if best is None or df.index[-1] > best.index[-1]:
            best = df
    return best


def ensure_member_bars(symbols: list[str], session: str, *, loader: Callable, harvest: Callable | None) -> dict:
    """Bring every member to the session THROUGH THE STORE'S OWN HARVESTER
    (IBKR first, a labelled fallback after it), in the members' tree so the
    main nightly scope is not widened. Returns {symbol: frame} and a note of
    what the harvest did. Nothing here fetches a price itself."""
    from datetime import date, timedelta
    have = {s: _load_member(s, session, loader) for s in symbols}
    seed = [s for s, d in have.items() if d is None or len(d) < SEED_MIN_BARS]
    stale = [s for s, d in have.items() if s not in seed and str(d.index[-1])[:10] < session]
    note = {"seeded": len(seed), "refreshed": len(stale), "harvest_exit": {}}
    if harvest is not None:
        today = date.today()
        for label, names, days in (("seed", seed, SEED_DAYS), ("refresh", stale, REFRESH_DAYS)):
            if not names:
                continue
            note["harvest_exit"][label] = harvest(
                ["--resolution", "1d", "--asset", MEMBER_ASSET, "--allow-partial",
                 "--max-seconds", str(HARVEST_MAX_SECONDS),
                 "--from", (today - timedelta(days=days)).isoformat(), "--to", today.isoformat(),
                 "--symbols", ",".join(names)])
        for s in seed + stale:
            have[s] = _load_member(s, session, loader)
    return {"frames": have, "note": note}


def member_frame(frames: dict[str, Optional[pd.DataFrame]]) -> tuple[pd.DataFrame, dict]:
    rows, sources = [], {}
    for s, df in frames.items():
        if df is None or df.empty:
            continue
        d = _dated(df)
        rows.append(pd.DataFrame({"date": d.index, "symbol": s, "close": d["close"].astype(float).to_numpy(),
                                  "volume": d["volume"].astype(float).to_numpy() if "volume" in d.columns else np.nan}))
        if "source" in d.columns:
            src = str(d["source"].iloc[-1])
            sources[src] = sources.get(src, 0) + 1
    mb = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=["date", "symbol", "close", "volume"])
    return mb, sources


# ── the engine from frames ───────────────────────────────────────────────────
def _dated(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.index = pd.to_datetime([str(t)[:10] for t in df.index])
    return df[~df.index.duplicated(keep="last")].sort_index()


def make_engine(spy: pd.DataFrame, funds: dict[str, pd.DataFrame], member_bars: pd.DataFrame,
                members: dict[str, str | None], extra_symbols: tuple[str, ...] = ()) -> tuple[W.Engine, dict]:
    """`spy` and `funds` are golden-store frames (close, source); `member_bars`
    is the long member file; `members` maps today's S&P members to a GICS
    sector. `extra_symbols` are names on the record that have since left."""
    from .cli.bar_cache_seam_check import recent_join_flag
    spy = _dated(spy)
    sc = spy["close"].astype(float)
    ma = sc.rolling(W.MARKET_MA).mean()
    cal = sc.index[-CAL_SESSIONS:]
    fc, flagged, missing_funds = {}, {}, []
    for f in W.FUNDS:
        df = funds.get(f)
        if df is None or df.empty:
            missing_funds.append(f)
            continue
        df = _dated(df)
        fc[f] = df["close"].astype(float).reindex(cal).to_numpy()
        flag = recent_join_flag(df, W.DROP_WINDOW)
        if flag:
            flagged[f] = flag
    names, no_bars = [], []
    by = {s: g for s, g in member_bars.groupby("symbol")} if len(member_bars) else {}
    for sym in list(members) + [s for s in extra_symbols if s not in members]:
        g = by.get(sym)
        if g is None or g.empty:
            if sym in members and funds_for(sym, members[sym]):
                no_bars.append(sym)
            continue
        g = g.sort_values("date")
        names.append(W.Name(sym, g["date"].to_numpy("datetime64[D]"), g["close"].to_numpy(float),
                            g["volume"].to_numpy(float), None,
                            funds_for(sym, members.get(sym)) if sym in members else ()))
    eng = W.Engine(cal.to_numpy("datetime64[D]"), fc, sc.reindex(cal).to_numpy(), ma.reindex(cal).to_numpy(), names)
    t = len(cal) - 1
    eng.withheld = {f: {t} for f in flagged}
    last_member = str(member_bars["date"].max())[:10] if len(member_bars) else None
    if len(member_bars):
        last_by = member_bars.groupby("symbol")["date"].max()
        no_bars += [s for s in members if s in last_by.index and str(last_by[s])[:10] < str(cal[-1])[:10]
                    and funds_for(s, members[s])]
    info = {"session": str(cal[-1])[:10], "member_bars_last_date": last_member,
            "members": len(members), "members_mapped_to_a_fund": sum(bool(funds_for(s, x)) for s, x in members.items()),
            "members_without_a_bar_for_the_session": sorted(set(no_bars)), "funds_without_bars": missing_funds,
            "flagged_price_joins": flagged,
            "sources": {"funds_and_spy": "golden bar store", "members": MEMBER_SOURCE}}
    return eng, info


# ── the record ───────────────────────────────────────────────────────────────
def baskets_from_log(rows: list[dict]) -> list[dict]:
    """Candidate-log rows → [{trigger_date, sector, symbols (in logged order)}]."""
    out: dict[tuple[str, str], list[tuple[int, str]]] = {}
    for r in rows or []:
        d = r.get("detail")
        try:
            d = json.loads(d) if isinstance(d, str) else (d or {})
        except ValueError:
            d = {}
        day = str(r.get("signal_date") or r.get("signalDate") or "")[:10]
        for sec in d.get("sectors") or []:
            out.setdefault((day, sec), []).append((int(d.get("rank", {}).get(sec, 99)), str(r.get("symbol"))))
    return [{"trigger_date": day, "sector": sec, "symbols": [s for _, s in sorted(v)]}
            for (day, sec), v in sorted(out.items())]


def log_rows(baskets: list[dict], v: W.Variant, book: dict) -> list[dict]:
    """One candidate-log row per name per trigger date; a name in two sectors
    that day is one row naming both."""
    rows: dict[tuple[str, str], dict] = {}
    for b in baskets:
        for rank, leg in enumerate(b["names"]):
            key = (leg["symbol"], b["trigger_date"])
            r = rows.setdefault(key, {"strategy": log_key(v), "symbol": leg["symbol"], "signalDate": b["trigger_date"],
                                      "spot": leg.get("entry_price"),
                                      "targetPrice": None, "stopPrice": round(leg["entry_price"] * (1 - W.SW.STOP_PCT), 4),
                                      "_d": {"sectors": [], "rank": {}, "facts": {}, "variant": v.key, "spec": SPEC,
                                             "paper_entry": "official close of the trigger date",
                                             "book_overlap": overlap(b, book)}})
            r["_d"]["sectors"].append(b["sector"])
            r["_d"]["rank"][b["sector"]] = rank
            r["_d"]["facts"][b["sector"]] = b.get("facts")
    return [{**{k: x for k, x in r.items() if k != "_d"}, "detail": json.dumps(r["_d"])} for r in rows.values()]


def overlap(b: dict, book: dict) -> dict:
    if not book.get("read"):
        return {"read": False, "note": book.get("note") or "live book not read"}
    hit = {leg["symbol"]: book["over_cap"][leg["symbol"]] for leg in b["names"] if leg["symbol"] in book["over_cap"]}
    return {"read": True, "over_cap": bool(hit), "names_in_segments_over_cap": hit,
            "book_as_of": book.get("as_of")}


# ── grading ──────────────────────────────────────────────────────────────────
def with_excess(eng: W.Engine, b: dict) -> dict:
    if b["open"]:
        return b
    ex = []
    for leg in b["names"]:
        ctrl = eng.control_pct(leg["symbol"], int(leg["sessions_held"])) if b["variant"] != "shadow_fund" else None
        leg["control_pct"] = None if ctrl is None else round(ctrl, 3)
        leg["excess_pts"] = None if ctrl is None else round(leg["ret_pct"] - ctrl, 3)
        ex.append(leg["excess_pts"])
    b["excess_pts"] = None if any(e is None for e in ex) or not ex else float(np.mean(ex))
    return b


def clustered_t(values_by_date: dict[str, list[float]]) -> float | None:
    m = [float(np.mean(v)) for v in values_by_date.values()]
    if len(m) < 3 or np.std(m, ddof=1) == 0:
        return None
    return float(np.mean(m) / (np.std(m, ddof=1) / math.sqrt(len(m))))


def grade(closed: list[dict]) -> dict:
    n = len(closed)
    out = {"closed_baskets": n, "next_review_at": next((r for r in REVIEWS if n < r), None),
           "review_deadline": REVIEW_DEADLINE}
    if not n:
        return out
    ret = [b["ret_pct"] for b in closed]
    exc = [b["excess_pts"] for b in closed if b.get("excess_pts") is not None]
    by_date: dict[str, list[float]] = {}
    for b in closed:
        if b.get("excess_pts") is not None:
            by_date.setdefault(b["trigger_date"], []).append(b["excess_pts"])
    t = clustered_t(by_date)
    mean_exc = float(np.mean(exc)) if exc else None
    tot = sum(exc) if exc else 0.0
    by_sec: dict[str, float] = {}
    for b in closed:
        if b.get("excess_pts") is not None:
            by_sec[b["sector"]] = by_sec.get(b["sector"], 0.0) + b["excess_pts"]
    top = max(by_sec.items(), key=lambda kv: kv[1]) if by_sec else None
    share = (100 * top[1] / tot) if top and tot > 0 else None
    out.update({
        "mean_ret_pct": round(float(np.mean(ret)), 3),
        "mean_excess_pts": None if mean_exc is None else round(mean_exc, 3),
        "baskets_without_a_control": n - len(exc),
        "clustered_t": None if t is None else round(t, 2),
        "win_rate_pct": round(100 * float(np.mean([r > 0 for r in ret])), 1),
        "worst_basket_pct": round(min(ret), 2),
        "largest_sector_share_of_excess_pct": None if share is None else round(share, 1),
        "largest_sector": top[0] if top else None,
    })
    g = {"F2": {"pass": out["win_rate_pct"] >= 55, "win_rate_pct": out["win_rate_pct"], "bar": ">= 55%"},
         "F3": {"pass": out["worst_basket_pct"] >= -12, "worst_basket_pct": out["worst_basket_pct"], "bar": ">= -12%"}}
    if mean_exc is not None:
        g["F1"] = ({"pass": bool(mean_exc >= 0.75 and t is not None and t >= 1.5), "bar": ">= +0.75 pts and t >= 1.5"}
                   if n >= 30 else {"pass": bool(mean_exc > 0), "bar": "> 0 (at 15 baskets)"})
        g["F1"].update(mean_excess_pts=out["mean_excess_pts"], clustered_t=out["clustered_t"])
        if n >= 30:
            g["F4"] = {"pass": bool(share is not None and share <= 50), "share_pct": out["largest_sector_share_of_excess_pct"],
                       "sector": out["largest_sector"], "bar": "no sector > 50% of total excess"}
            g["F5"] = {"pass": bool(F5_INTERVAL[0] <= mean_exc <= F5_INTERVAL[1]),
                       "interval_pts": list(F5_INTERVAL), "bar": "inside the hold-out's 90% interval"}
    out["gates"] = g
    out["graded"] = n >= REVIEWS[0]
    if not out["graded"]:
        out["note"] = f"{n} closed basket(s): the first review is at {REVIEWS[0]}; the figures above are not a verdict"
    return out


def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items() if k not in ("t", "exit_t")}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if not math.isfinite(float(o)) else round(float(o), 4)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


# ── one night ────────────────────────────────────────────────────────────────
def evaluate(eng: W.Engine, info: dict, record: dict[str, list[dict]], last_published: str | None,
             book: dict, now: datetime | None = None) -> tuple[dict, list[dict]]:
    """(artifact, new candidate-log rows). `record[key]` are the baskets on the
    log for each variant key; `last_published` is the session of the previous
    publish (None before the first)."""
    session = str(eng.cal[-1])
    t = len(eng.cal) - 1
    start = FORWARD_START
    if last_published and last_published >= FORWARD_START:
        start = str(np.datetime64(last_published, "D") + 1)
    started = session >= FORWARD_START
    per, rows = {}, []
    for v in (W.TESTED, *W.SHADOWS):
        held = [b for r in record.get(log_key(v), [])
                if (b := eng.recorded(r["sector"], r["trigger_date"], r["symbols"], v)) is not None]
        new = eng.run(start, v=v, held=held) if started else []
        for b in new:
            b["book_overlap"] = overlap(b, book)
        rows += log_rows(new, v, book)
        per[v.key] = [with_excess(eng, b) for b in held + new]
    tested = per["tested"]
    gate = eng.gate(t)
    open_secs = {b["sector"] for b in tested if b["open"]}
    cooling = {b["sector"] for b in tested if not b["open"] and b["exit_t"] is not None and b["exit_t"] >= t}
    sectors = []
    for f in eng.funds:
        d = eng.facts(f, t)
        d["open_paper_basket"] = f in open_secs or f in cooling
        d["dipping_names"] = [s for s, _ in eng.sig_at[f].get(t, [])]
        sectors.append(d)
    today = [b for b in tested if b["trigger_date"] == session and not b.get("recorded")]
    closed = [b for b in tested if not b["open"]]
    opened = [b for b in tested if b["open"]]
    g = grade(closed)
    if not gate["above"]:
        head = (f"market gate off: SPY {gate['spy_close']} is not above its 200-day average "
                f"{gate['spy_200d_average']}; no sector can trigger and nothing is published as a candidate")
    elif not started:
        head = f"market gate on; the forward test starts on the session of {FORWARD_START}"
    elif today:
        head = "market gate on; triggered today: " + "; ".join(
            f"{b['sector']} ({', '.join(x['symbol'] for x in b['names'])})" for b in today)
    else:
        head = "market gate on; no sector triggered today"
    head += f". Open paper baskets: {len(opened)}; closed: {len(closed)}"
    if closed:
        head += (f" (mean {g['mean_ret_pct']:+.2f}%, excess "
                 + (f"{g['mean_excess_pts']:+.2f} pts" if g.get("mean_excess_pts") is not None else "not measurable")
                 + f", {g['win_rate_pct']:.0f}% won)")
    art = {
        "as_of_utc": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
        "strategy": STRATEGY, "spec": SPEC, "signal_bar": session, "headline": head + ".",
        "forward_test_started": started, "forward_start": FORWARD_START,
        "market_gate": {**gate, "state": "on" if gate["above"] else "off"},
        "sectors": sectors, "triggers": today,
        # the generic archive reads `candidates[*].symbol` on `signal_bar`
        "candidates": [{"symbol": x["symbol"], "close": x["entry_price"], "sector": b["sector"]}
                       for b in today for x in b["names"]],
        "open_baskets": opened, "closed_baskets": closed, "record": g,
        "shadow_variants": {
            "note": "logged only; never graded and never promoted from this test",
            **{v.key: {"triggered_today": [b for b in per[v.key] if b["trigger_date"] == session and not b.get("recorded")],
                       "open": sum(b["open"] for b in per[v.key]),
                       "closed": sum(not b["open"] for b in per[v.key]),
                       "mean_ret_pct": (round(float(np.mean([b["ret_pct"] for b in per[v.key] if not b["open"]])), 3)
                                        if any(not b["open"] for b in per[v.key]) else None)}
               for v in W.SHADOWS}},
        "data": info, "book": {k: book.get(k) for k in ("read", "note", "as_of")},
        "rule": "I2/sw/a1.b2.c3.d3 of SECTOR_WASHOUT_V1, frozen; see get_strategy_rules('sector_washout')",
        "placed_orders": 0,
    }
    return _clean(art), rows


# ── I/O around it ────────────────────────────────────────────────────────────
def _hdr(token):
    return {"Authorization": f"Bearer {token}"} if token else {}


def read_members(base: str, token: str | None) -> dict[str, str | None]:
    import requests
    r = requests.get(f"{base.rstrip('/')}/api/universes/sp500", headers=_hdr(token), timeout=60)
    r.raise_for_status()
    rows = r.json().get("symbols") or []
    out = {str(x["ticker"]).upper(): x.get("sector") for x in rows if x.get("effective", True)}
    if len(out) < 400:
        raise RuntimeError(f"the S&P 500 list holds {len(out)} names; refusing to evaluate breadth on it")
    return out


def read_record(base: str, token: str | None) -> dict[str, list[dict]]:
    import requests
    out = {}
    for v in (W.TESTED, *W.SHADOWS):
        r = requests.get(f"{base.rstrip('/')}/api/candidate-log/{log_key(v)}", params={"days": 1200},
                         headers=_hdr(token), timeout=60)
        r.raise_for_status()
        out[log_key(v)] = baskets_from_log(r.json().get("candidates") or [])
    return out


def read_last_published(base: str, token: str | None) -> str | None:
    import requests
    r = requests.get(f"{base.rstrip('/')}/api/today-setups/{STRATEGY}/latest", headers=_hdr(token), timeout=30)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return ((r.json() or {}).get("artifact") or {}).get("signal_bar")


def read_book(base: str, token: str | None) -> dict:
    """{read, over_cap: {SYMBOL: segment}, as_of} from the latest live-book
    publish; never 'clear' when it could not be read."""
    import requests
    try:
        art = (requests.get(f"{base.rstrip('/')}/api/today-setups/live-book-risk/latest", headers=_hdr(token),
                            timeout=30).json() or {}).get("artifact") or {}
        ex = art.get("exposure") or {}
        if not ex:
            return {"read": False, "over_cap": {}, "note": "the live book publish holds no exposure"}
        over = {}
        for s in ex.get("segments") or []:
            if s.get("over_cap"):
                over.update({str(n).upper(): str(s.get("segment")) for n in s.get("names") or []})
        return {"read": True, "over_cap": over, "as_of": art.get("report_date") or art.get("as_of_utc")}
    except Exception as e:  # noqa: BLE001 — the trigger still publishes; the flag says the book was not read
        return {"read": False, "over_cap": {}, "note": f"live book not read ({str(e)[:80]})"}


def _harvest(argv: list[str]) -> int:
    from .cli.harvest_5m import _run_cli
    return _run_cli("tradepro-bar-cache-harvest", "tradepro_strategies.cli.bar_cache_harvest", argv)


def build(base: str, token: str | None, *, loader: Callable | None = None,
          harvest: Callable | None = _harvest) -> tuple[dict, list[dict]]:
    if loader is None:
        from .daily_bars import load_bars
        loader = lambda sym, asset_class="us_etf", fetched_by="sector_washout": load_bars(  # noqa: E731
            sym, "1d", asset_class=asset_class, fetched_by=fetched_by)
    all_members = read_members(base, token)
    members = tracked(all_members)
    record = read_record(base, token)
    on_record = tuple(sorted({s for bs in record.values() for b in bs for s in b["symbols"]} - set(W.FUNDS)))
    spy = loader("SPY")
    if spy is None or spy.empty:
        raise RuntimeError("no SPY bars in the store: nothing evaluated")
    session = str(spy.index[-1])[:10]
    got = ensure_member_bars(sorted(set(members) | set(on_record)), session, loader=loader, harvest=harvest)
    mb, sources = member_frame(got["frames"])
    if mb.empty:
        raise RuntimeError("no member bars in the store: nothing evaluated")
    funds = {f: loader(f) for f in W.FUNDS}
    eng, info = make_engine(spy, funds, mb, members, on_record)
    current = int((mb.groupby("symbol")["date"].max().astype(str).str[:10] >= session).sum())
    info["members_with_a_bar_for_the_session"] = current
    info["member_bar_providers"] = sources
    info["member_harvest"] = got["note"]
    info["member_set"] = (f"{len(members)} of {len(all_members)} S&P 500 members: the ones the desk harvests "
                          f"every night (from 22 Dec 2026)")
    mapped = info["members_mapped_to_a_fund"]
    if current < 0.9 * mapped:
        raise RuntimeError(f"only {current} of {mapped} members have a bar for {session}: breadth cannot be "
                           f"measured, nothing published")
    return evaluate(eng, info, record, read_last_published(base, token), read_book(base, token))


def text(art: dict) -> str:
    lines = [f"SECTOR WASHOUT (paper, forward test) — session {art['signal_bar']}", art["headline"]]
    for b in art["triggers"]:
        ov = b.get("book_overlap") or {}
        lines.append(f"  trigger {b['sector']}: fund 10-day {b['facts']['fund_10d_return_pct']}%, "
                     f"{b['facts']['members_dipping']} of {b['facts']['members_priced']} members dipping → "
                     + ", ".join(f"{x['symbol']} @ {x['entry_price']}" for x in b["names"])
                     + ("  [live book: sector names already over cap: " + ", ".join(ov["names_in_segments_over_cap"]) + "]"
                        if ov.get("over_cap") else ("  [live book not read]" if not ov.get("read") else "")))
    for b in art["open_baskets"]:
        lines.append(f"  open {b['sector']} from {b['trigger_date']}: "
                     + ", ".join(f"{x['symbol']} {x.get('mark_pct', x.get('ret_pct'))}%" for x in b["names"]))
    d = art["data"]
    miss = d["members_without_a_bar_for_the_session"]
    if miss:
        lines.append(f"  no bar for the session for {len(miss)} member(s): {', '.join(miss[:12])}")
    for f, flag in (d.get("flagged_price_joins") or {}).items():
        lines.append(f"  {f}: trigger withheld, price join flagged on {flag['session']}")
    return "\n".join(lines)
