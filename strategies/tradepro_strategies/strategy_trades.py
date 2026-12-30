"""One trade log for every recorded strategy — NO orders.

Spec: SHADOW_BOOKS_V1_TRADE_LOG.md; labels: EVALUATION_CONDITIONS_V2.md. Both
were committed (22 Dec 2026) before any labelled trade was stored.

Each book is replayed from its start every night (shadow_books). This module
turns a book's trades into rows of one format, labels each with the market,
sector and stock conditions AT ITS SIGNAL SESSION, and hands one book at a
time to the store. The store keeps the first entry and labels it was given: a
later replay that disagrees is logged as a revision there, not written over.

Every label reads settled bars up to and including the signal session and
nothing later: each series is cut at the session before any figure is taken.
A missing input gives "unknown", never a guess. This module imports no broker
or order code.

Books written: swing, pullback, relative_drop (build step 1); rule7_breakout and
rule2_gap_short (step 2); downtrend_short (step 4); rotation, rotation_defensive,
playbook_fast, playbook_trend and desk_verdict (step 5). Owner, 23 Dec 2026:
"tradepro shd be capturing as many tardes on a daily basis so that we can have
a dcent strategy evaliutauon".
"""
from __future__ import annotations

import math
from typing import Callable

import numpy as np
import pandas as pd

CONDITIONS_VERSION = "EVALUATION_CONDITIONS_V2"
#: The day this log started. A trade is `forward` only when its signal came on
#: or after BOTH this date and the date its rule was frozen; older trades load
#: as history and are never added to forward ones.
LOG_START = "2026-12-22"
MIN_CELL = 30                    # a cell with fewer closed trades shows a count only
UNKNOWN = "unknown"
TEXT_LABELS = ("market_trend", "volatility", "day_type", "sector_selloff", "spy_state", "spy_vol_third",
               "sector_trend", "atr_third", "stock_trend", "earnings_near")
EARNINGS_SESSIONS = 5
EARNINGS_DUE_AFTER_DAYS = 75     # nothing scheduled this long after the last report: the next one may be near
ATR_PERIOD, ATR_YEAR, ATR_MIN_HISTORY = 14, 252, 126
EXCESS_MIN_OBS = 100
#: The two intraday rules were frozen with intraday_shadow (16 Nov 2026); they carry no
#: version constant of their own, so the log names one.
INTRADAY_VERSION = "INTRADAY_SHADOW_V1"


# ── labels ─────────────────────────────────────────────────────────────


def cut(df: pd.DataFrame | None, session: str) -> pd.DataFrame | None:
    """The frame up to and including `session`, or None unless that session is its last row.
    Everything a label reads goes through here: a later bar cannot reach a label."""
    if df is None or not len(df):
        return None
    out = df[df.index <= pd.Timestamp(session)]
    if not len(out) or out.index[-1] != pd.Timestamp(session):
        return None
    return out


def v1_labels(spy: pd.Series | None, qqq: pd.Series | None, sector: pd.Series | None) -> dict:
    """EVALUATION_CONDITIONS_V1, unchanged (the formulas of daily_evaluation.conditions).
    Each series is closes already cut at the session."""
    out = {"market_trend": UNKNOWN, "volatility": UNKNOWN, "day_type": UNKNOWN, "sector_selloff": UNKNOWN}
    if spy is not None:
        if len(spy) >= 200:
            out["market_trend"] = "up" if spy.iloc[-1] >= spy.tail(200).mean() else "down"
        if len(spy) >= 21:
            vol = float(spy.pct_change().tail(20).std() * math.sqrt(252))
            out["volatility"] = "calm" if vol < 0.15 else "normal" if vol <= 0.25 else "stressed"
    if qqq is not None and len(qqq) > 1:
        r = float(qqq.iloc[-1] / qqq.iloc[-2] - 1)
        out["day_type"] = "Up" if r > 0.005 else "Down" if r < -0.005 else "Flat"
    if sector is not None and len(sector) > 5:
        out["sector_selloff"] = "yes" if float(sector.iloc[-1] / sector.iloc[-6] - 1) <= -0.03 else "no"
    return out


def spy_state_labels(spy: pd.DataFrame | None) -> dict:
    """SPY's state and volatility third from spy_regime.state_at, at the frame's last bar."""
    from .spy_regime import state_at
    out = {"spy_state": UNKNOWN, "spy_vol_third": UNKNOWN}
    if spy is None or not {"high", "low", "close"} <= set(spy.columns):
        return out
    c, h, l = (list(map(float, spy[k])) for k in ("close", "high", "low"))
    s = state_at(c, h, l, len(c) - 1)
    if s:
        out["spy_vol_third"], out["spy_state"] = {"med": "medium"}.get(s[0], s[0]), s[1]
    return out


def sector_trend_label(sector: pd.Series | None) -> str:
    if sector is None or len(sector) < 50:
        return UNKNOWN
    return "above" if sector.iloc[-1] >= sector.tail(50).mean() else "below"


def stock_labels(stock: pd.DataFrame | None) -> dict:
    """ATR(14) as % of close, where that sits in the stock's own past year, and the 200-day trend."""
    from .indicators import atr
    out = {"atr_pct": None, "atr_third": UNKNOWN, "stock_trend": UNKNOWN}
    if stock is None:
        return out
    c = stock["close"].astype(float)
    if len(c) >= 200:
        out["stock_trend"] = "above" if c.iloc[-1] >= c.tail(200).mean() else "below"
    if {"high", "low"} <= set(stock.columns):
        pct = (atr(stock["high"].astype(float), stock["low"].astype(float), c, ATR_PERIOD) / c * 100).dropna()
        if len(pct) and pct.index[-1] == c.index[-1] and math.isfinite(float(pct.iloc[-1])):
            now = float(pct.iloc[-1])
            out["atr_pct"] = round(now, 3)
            hist = sorted(float(x) for x in pct.iloc[-1 - ATR_YEAR:-1])     # the year BEFORE this session
            if len(hist) >= ATR_MIN_HISTORY:
                lo, hi = hist[len(hist) // 3], hist[2 * len(hist) // 3]
                out["atr_third"] = "low" if now <= lo else "high" if now >= hi else "medium"
    return out


def earnings_near(dates: list[str] | None, session: str) -> str:
    """A report within 5 sessions of the signal: `before` (the report is still to come), `after`
    (it has happened, the signal day included), `none`, or `unknown`. No dates held is unknown;
    so is nothing scheduled when the last report is old enough that the next may be due."""
    if not dates:
        return UNKNOWN
    d0 = np.datetime64(session)
    ahead, back = np.busday_offset(d0, EARNINGS_SESSIONS, roll="forward"), np.busday_offset(d0, -EARNINGS_SESSIONS, roll="backward")
    ds = sorted(np.datetime64(str(d)[:10]) for d in dates)
    if any(d0 < d <= ahead for d in ds):
        return "before"
    if any(back <= d <= d0 for d in ds):
        return "after"
    past = [d for d in ds if d <= d0]
    if not any(d > d0 for d in ds) and (not past or (d0 - past[-1]).astype(int) >= EARNINGS_DUE_AFTER_DAYS):
        return UNKNOWN
    return "none"


class Context:
    """The data the labels read, loaded once per symbol. `ohlc(sym)` gives adjusted
    open/high/low/close indexed by session, or None; `sector_of(sym)` the sector name
    or None; `earnings(sym)` the report dates held, or None when the store was not read."""

    def __init__(self, ohlc: Callable, sector_of: Callable, earnings: Callable):
        self._ohlc, self.sector_of, self._earnings = ohlc, sector_of, earnings
        self._frames: dict = {}
        self._dates: dict = {}
        self._labels: dict = {}

    def ohlc(self, sym: str | None):
        if not sym:
            return None
        if sym not in self._frames:
            try:
                self._frames[sym] = self._ohlc(sym)
            except Exception:  # noqa: BLE001 — unread is unknown, by name of the label
                self._frames[sym] = None
        return self._frames[sym]

    def earnings(self, sym: str):
        if sym not in self._dates:
            try:
                self._dates[sym] = self._earnings(sym)
            except Exception:  # noqa: BLE001
                self._dates[sym] = None
        return self._dates[sym]


def prior_session(ctx: Context, day: str) -> str | None:
    """The session before `day` on SPY's calendar. An intraday trade is labelled from it:
    its own session's close is not known when the trade is entered."""
    spy = ctx.ohlc("SPY")
    if spy is None:
        return None
    before = spy.index[spy.index < pd.Timestamp(str(day)[:10])]
    return str(before[-1].date()) if len(before) else None


def labels(sym: str, session: str | None, ctx: Context) -> dict:
    """Every V2 label for one trade, from data up to and including `session`."""
    if not session:
        return {"conditions_version": CONDITIONS_VERSION, **{k: UNKNOWN for k in TEXT_LABELS}, "atr_pct": None}
    key = (sym, session)
    if key in ctx._labels:
        return ctx._labels[key]
    from .momentum_rotation import SECTOR_ETF
    close = lambda df: None if df is None else df["close"].astype(float)   # noqa: E731
    spy, qqq = cut(ctx.ohlc("SPY"), session), cut(ctx.ohlc("QQQ"), session)
    etf = SECTOR_ETF.get(ctx.sector_of(sym) or "")
    sec = close(cut(ctx.ohlc(etf), session))
    out = {"conditions_version": CONDITIONS_VERSION, **v1_labels(close(spy), close(qqq), sec),
           **spy_state_labels(spy), "sector_trend": sector_trend_label(sec),
           **stock_labels(cut(ctx.ohlc(sym), session)),
           "earnings_near": earnings_near(ctx.earnings(sym), session) if etf else UNKNOWN}
    ctx._labels[key] = out
    return out


#: Books whose trades carry the entry gate of GATED_DIP_PAPER_V1 (step 1: the swing book).
GATED_BOOKS = ("swing", "swing_5_session")
GATE_LABEL = {True: "on", False: "off", None: "not set"}


def gate(signal_date: str, ctx: Context) -> dict:
    """The entry gate for a signal: SPY's state at the SESSION BEFORE the signal (the study's
    note 5), from bars up to that session only. The signal day's own bar cannot reach it.
    Unknown (no SPY bars, too little history) stays empty: never a guess."""
    from .spy_regime import gate_on, state_at
    day = prior_session(ctx, signal_date)
    spy = cut(ctx.ohlc("SPY"), day) if day else None
    if spy is None or not {"high", "low", "close"} <= set(spy.columns):
        return {"gate_date": None, "gate_on": None}
    c, h, l = (list(map(float, spy[k])) for k in ("close", "high", "low"))
    on = gate_on(state_at(c, h, l, len(c) - 1))
    return {"gate_date": day if on is not None else None, "gate_on": on}


# ── rows ───────────────────────────────────────────────────────────────


def signed_pct(side: str, entry: float, exit_: float, cost: float = 0.0) -> float:
    """Percent result, positive when the trade makes money: a short at 100 covered at 95 is +5."""
    move = exit_ / entry - 1
    return round(100 * ((-move if side == "short" else move) - cost), 3)


def excess(sym: str, side: str, pct: float | None, sessions: int | None, until: str | None, ctx: Context) -> float | None:
    """The result minus the same stock's average over the same number of sessions (close to
    close, on bars up to the exit). For a short the comparison is shorting it on an average
    day. Empty when the stock holds too few bars for a fair average."""
    if pct is None or not sessions or sessions < 1 or not until:
        return None
    df = ctx.ohlc(sym)
    if df is None:
        return None
    c = df["close"].astype(float)
    r = c[c.index <= pd.Timestamp(until)].pct_change(int(sessions)).dropna()
    if len(r) < EXCESS_MIN_OBS:
        return None
    avg = 100 * float(r.mean())
    return round(pct - (-avg if side == "short" else avg), 3)


def _at(day: str | None) -> str | None:
    """Daily books trade at a session's open: the row carries the session date at 00:00 UTC."""
    return f"{str(day)[:10]}T00:00:00Z" if day else None


def rows_for(book: str, rule_version: str, rule_start: str, closed: list[dict], open_: list[dict], ctx: Context,
             *, side: str = "long", sha: str | None = None, timed_exit: str | None = None) -> list[dict]:
    """A book's closed and open trades as trade-log rows. `timed_exit`: the reason stored for a
    book whose only exit is its holding length."""
    forward_from = max(rule_start, LOG_START)
    out = []
    for status, trades in (("closed", closed), ("open", open_)):
        for r in trades:
            sym, sig = r["symbol"], str(r["signal_date"])[:10]
            sessions = r.get("sessions", r.get("sessions_held"))
            pct = r.get("pct")
            mine = r.get("side") or side                      # a book that trades both ways names the side per trade
            row = {"book": book, "rule_version": rule_version, "symbol": sym, "side": mine, "kind": r.get("kind"),
                   "signal_date": sig, "entry_at": r.get("entry_at") or _at(r["entry_date"]), "git_sha": sha,
                   "status": status,
                   "entry": r.get("entry"), "exit": None, "exit_at": None, "exit_why": None, "sessions": None,
                   "pct": pct, "excess_pct": None, "mark": None, "mark_date": None,
                   **labels(sym, r["label_session"] if "label_session" in r else sig, ctx),
                   **(gate(sig, ctx) if book in GATED_BOOKS else {"gate_date": None, "gate_on": None}),
                   "forward": sig >= forward_from}
            if status == "closed":
                row.update(exit=r.get("exit"), sessions=sessions,
                           exit_at=r["exit_at"] if "exit_at" in r else _at(r.get("exit_date")),
                           exit_why=r.get("exit_why") or timed_exit,
                           excess_pct=excess(sym, mine, pct, sessions, r.get("exit_date"), ctx))
            else:
                row.update(mark=r.get("mark"), mark_date=r.get("mark_date"))
            out.append(row)
    return out


# ── each source's trades in the one shape rows_for reads ───────────────


def intraday_trades(trades: list[dict], ctx: Context) -> list[dict]:
    """intraday_shadow's finished trades. Entered and closed inside one session, so the
    labels come from the session BEFORE (the trade's own close is not known at entry),
    the holding length is 0 sessions and there is no fair same-length comparison."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    ny, out = ZoneInfo("America/New_York"), []
    for t in trades:
        day = str(t["date"])[:10]
        at = datetime.fromisoformat(f"{day}T{t['entry_time']}:00").replace(tzinfo=ny).astimezone(ZoneInfo("UTC"))
        out.append({"symbol": t["symbol"], "side": t["side"], "kind": "intraday", "signal_date": day, "entry_date": day,
                    "entry_at": at.strftime("%Y-%m-%dT%H:%M:%SZ"), "entry": t.get("entry"), "exit": t.get("exit"),
                    "exit_date": day, "exit_at": None, "exit_why": t.get("exit_why"), "sessions": 0, "pct": t.get("pct"),
                    "label_session": prior_session(ctx, day)})
    return out


def lane_trades(lane: dict | None, as_of: str | None) -> dict:
    """A published lane's open and closed lists (swing playbook lanes, desk verdict paper
    book). These lanes enter at the close of the signal session, so signal and entry are
    one date. A trade with no entry price (its bar was missing) is not a trade yet."""
    out = {"closed": [], "open": []}
    for x in (lane or {}).get("closed") or []:
        if x.get("entry_price") is None or x.get("ret_pct") is None:
            continue
        out["closed"].append({"symbol": x["symbol"], "signal_date": x["entry_date"], "entry_date": x["entry_date"],
                              "entry": x["entry_price"], "exit_date": x.get("exit_date"), "exit": x.get("exit_price"),
                              "exit_why": x.get("exit_reason"), "pct": x["ret_pct"],
                              "sessions": x.get("sessions_held", x.get("sessions"))})
    for x in (lane or {}).get("open") or []:
        e = x.get("entry_price")
        if e is None:
            continue
        mark = x.get("last_close")
        pct = x.get("mark_pct")
        if mark is None and pct is not None:
            mark = round(float(e) * (1 + float(pct) / 100), 4)
        if pct is None and mark is not None:
            pct = round(100 * (float(mark) / float(e) - 1), 3)
        out["open"].append({"symbol": x["symbol"], "signal_date": x["entry_date"], "entry_date": x["entry_date"],
                            "entry": e, "mark": mark, "mark_date": x.get("last_date") or as_of, "pct": pct})
    return out


def board_books(get: Callable[[str], dict | None], sink: dict) -> dict:
    """Add the books that are published as boards (not replayed here) to `sink`. `get(universe)`
    returns the latest board or None. A board that cannot be read leaves its books out of the
    sink, so they are named as not written and nothing stored is flagged as vanished."""
    problems = {}
    for universe, lanes in (("swing_playbook", {"playbook_fast": "fast_lane", "playbook_trend": "trend_lane"}),
                            ("desk_verdicts", {"desk_verdict": "paper_lane"})):
        try:
            art = get(universe)
            if not isinstance(art, dict):
                raise RuntimeError("no board published")
            for book, key in lanes.items():
                if not isinstance(art.get(key), dict):
                    raise RuntimeError(f"the board has no {key}")
                sink[book] = lane_trades(art[key], art.get("signal_bar") or art[key].get("signal_bar"))
        except Exception as exc:  # noqa: BLE001 — named per board; the other books are still written
            problems[universe] = f"{type(exc).__name__}: {str(exc)[:200]}"
    return problems


def books_spec() -> dict:
    """Every book written: (rule_version, rule start, the reason stored for a timed-only exit,
    side when the trades do not name their own, a shaping step for the source's trades)."""
    from . import desk_verdict as DV
    from . import downtrend_short as DS
    from . import intraday_shadow as IS
    from . import relative_drop as RD
    from . import shadow_books as SB
    from . import swing_playbook_feed as PF
    playbook = PF.SPEC.removesuffix(".md")
    return {"swing": (SB.VERSION, SB.DAILY_BOOKS["swing"]["start"], None, "long", None),
            SB.FIVE_SESSION_BOOK: (SB.FIVE_SESSION_VERSION, SB.FIVE_SESSION_START, None, "long", None),
            "pullback": (SB.VERSION, SB.DAILY_BOOKS["pullback"]["start"], None, "long", None),
            "relative_drop": (RD.VERSION, RD.START, f"{RD.HOLD} sessions held", "long", None),
            "rule7_breakout": (INTRADAY_VERSION, IS.RECORD_START, None, "long", intraday_trades),
            "rule2_gap_short": (INTRADAY_VERSION, IS.RECORD_START, None, "short", intraday_trades),
            "downtrend_short": (DS.VERSION, DS.START, None, "short", None),
            "rotation": (SB.VERSION, SB.ROTATION_START, None, "long", None),
            "rotation_defensive": (SB.VERSION, SB.ROTATION_START, None, "long", None),
            "playbook_fast": (playbook, PF.FORWARD_START, None, "long", None),
            "playbook_trend": (playbook, PF.FORWARD_START, None, "long", None),
            "desk_verdict": (DV.VERSION, DV.FORWARD_START, None, "long", None)}


def write_books(sink: dict, ctx: Context, post: Callable[[str, str, list[dict]], dict], *, sha: str | None = None,
                spec: dict | None = None) -> dict:
    """Write each book on its own. A book its source did not produce, or one that raises here,
    is NAMED in the result and the others are still written."""
    out = {}
    for book, (version, start, timed, *more) in (spec or books_spec()).items():
        side, shape = (more[0] if more else "long"), (more[1] if len(more) > 1 else None)
        if book not in sink:
            out[book] = {"ok": False, "error": "its source produced no trades list for this book tonight"}
            continue
        try:
            closed, open_ = sink[book]["closed"], sink[book]["open"]
            if shape:
                closed, open_ = shape(closed, ctx), shape(open_, ctx)
            rows = _plain(rows_for(book, version, start, closed, open_, ctx, side=side, sha=sha, timed_exit=timed))
            out[book] = {"ok": True, "rows": len(rows), "closed": sum(r["status"] == "closed" for r in rows),
                         **(post(book, version, rows) or {})}
        except Exception as exc:  # noqa: BLE001 — one failing book must not stop the others; it is named
            out[book] = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:240]}"}
    return out


def _plain(o):
    """numpy scalars as plain numbers, NaN as None: a numpy integer in a record stopped the
    whole shadow-books publish on 17 and 18 Dec 2026."""
    if isinstance(o, dict):
        return {k: _plain(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_plain(v) for v in o]
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, (float, np.floating)):
        return None if not math.isfinite(float(o)) else float(o)
    return o


# ── reading ────────────────────────────────────────────────────────────


def cell(rows: list[dict]) -> dict:
    """One cell of the record: closed trades only. Under MIN_CELL it is a count and nothing else.
    Trades from one day are close to one event, so signal dates sit beside the trade count."""
    closed = [r for r in rows if r.get("status") == "closed" and r.get("pct") is not None]
    out = {"closed": len(closed), "signal_dates": len({str(r["signal_date"])[:10] for r in closed})}
    if len(closed) >= MIN_CELL:
        p = np.array([float(r["pct"]) for r in closed])
        out.update(avg_pct=round(float(p.mean()), 3), win_pct=round(float((p > 0).mean() * 100), 1))
    else:
        out["note"] = f"under {MIN_CELL} closed trades: count only"
    return out


def _value(row: dict, by: str) -> str:
    """A row's cell name. The gate is a yes/no column, read as on / off / not set."""
    return GATE_LABEL.get(row.get(by), "not set") if by == "gate_on" else str(row.get(by))


def summary(rows: list[dict], by: str = "spy_state") -> dict:
    """Per book: the whole record and one cell per value of the label `by`. The caller passes
    forward rows OR history rows; the two are never added together."""
    out = {}
    for book in sorted({r["book"] for r in rows}):
        mine = [r for r in rows if r["book"] == book]
        out[book] = {"all": cell(mine), "open": sum(r.get("status") == "open" for r in mine),
                     "by": {v: cell([r for r in mine if _value(r, by) == v])
                            for v in sorted({_value(r, by) for r in mine})}}
    return out


def pairs(live: list[dict], second: list[dict]) -> dict:
    """The same trades under two exits (GATED_DIP_PAPER_V1 §5b), matched on symbol and signal
    date. Only pairs closed under BOTH exits are compared; under MIN_CELL it is a count only.
    `diff_pct` is the second exit's result minus the live exit's."""
    key = lambda r: (r["symbol"], str(r["signal_date"])[:10])   # noqa: E731
    b = {key(r): r for r in second}
    both = [(r, b[key(r)]) for r in live if key(r) in b]
    done = [(x, y) for x, y in both if x.get("status") == "closed" and y.get("status") == "closed"
            and x.get("pct") is not None and y.get("pct") is not None]
    out = {"matched": len(both), "closed_under_both": len(done),
           "signal_dates": len({str(x["signal_date"])[:10] for x, _ in done}),
           "second_closed_live_still_open": sum(x.get("status") == "open" and y.get("status") == "closed" for x, y in both),
           "same_exit": sum(x.get("exit_at") == y.get("exit_at") for x, y in done),
           "live_only": len(live) - len(both), "second_only": len(second) - len(both)}
    if len(done) >= MIN_CELL:
        lv, sc = np.array([float(x["pct"]) for x, _ in done]), np.array([float(y["pct"]) for _, y in done])
        d = sc - lv
        out.update(live_avg_pct=round(float(lv.mean()), 3), second_avg_pct=round(float(sc.mean()), 3),
                   diff_pct=round(float(d.mean()), 3), second_better_pct=round(float((d > 0).mean() * 100), 1),
                   second_worse_pct=round(float((d < 0).mean() * 100), 1))
    else:
        out["note"] = f"under {MIN_CELL} pairs closed under both exits: count only"
    return out


# ── the live context (the only part that reads the store) ─────────────


def live_context(base: str, token: str | None) -> Context:
    import requests

    from .daily_bars import load_daily
    from .universe import load_universe

    def ohlc(sym):
        df = load_daily(sym, require_ohlc=True, lookback_days=1500 if sym == "SPY" else 720, fetched_by="strategy-trades")
        if df is None or not len(df):
            return None
        f = df["adj_factor"].fillna(1.0).astype(float) if "adj_factor" in df.columns else 1.0
        out = pd.DataFrame({k: df[k].astype(float) * f for k in ("open", "high", "low", "close") if k in df.columns})
        out.index = pd.to_datetime([str(t)[:10] for t in df.index])
        return out[~out.index.duplicated(keep="last")].sort_index()

    sectors = {r["symbol"]: r.get("sector") for r in load_universe()["symbols"]}

    def earnings(sym):
        from .events import one_row_per_print
        r = requests.get(f"{base.rstrip('/')}/api/earnings-calendar/{sym}", timeout=30,
                         headers={"Authorization": f"Bearer {token}"} if token else {}, params={"back": 800, "ahead": 400})
        if r.status_code != 200:
            return None
        ev = one_row_per_print((r.json() or {}).get("events") or [])
        return sorted({str(e.get("report_date") or "")[:10] for e in ev if e.get("report_date")})

    return Context(ohlc, sectors.get, earnings)
