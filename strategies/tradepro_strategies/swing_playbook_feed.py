"""The swing playbook's nightly PAPER log (SWING_PLAYBOOK_V1.md §8).

After the close: the three switches, the fast-lane setup-A names and the
trend-lane names on the session just settled, each stamped with the switch
state, stop and targets; every earlier row on the candidate log re-priced by
the playbook's own exits; the record against the playbook's review bars.

A list and a log. This module sends no order. On daily closes both lanes
failed their backtest gates (SWING_PLAYBOOK_V1_RESULT.md); the log exists
because the playbook as traded (5-minute entries, intraday stop) cannot be
tested any other way. Prices: the golden bar store only.
"""
from __future__ import annotations

import json
import logging
import math
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Optional

import numpy as np
import pandas as pd

from . import sector_washout_feed as WF
from .signals import sector_washout as W
from .signals import swing_playbook as PB

log = logging.getLogger("tradepro.swing_playbook_feed")

STRATEGY = "swing_playbook"
TREND = "swing_playbook_trend"
SPEC = "SWING_PLAYBOOK_V1.md"
FORWARD_START = "2026-12-21"
REVIEW_AT = 20
WATCH_SECTOR = "Information Technology"      # the watch-list names outside the S&P 500 are all in it
BACKTEST = ("On daily closes both lanes FAILED their gates (fast lane: mean -0.02% a trade, 0.14 points worse than "
            "holding the same names, 12,161 trades; trend lane: no better than holding). This log tests the playbook "
            "forward; it is not a recommendation.")


def fund_of(sym: str, sector: str | None) -> str | None:
    if sym in W.SMH_NAMES:
        return "SMH"
    f = WF.funds_for(sym, sector)
    return f[0] if f else None


def _arr(df: pd.DataFrame, col: str) -> np.ndarray:
    return df[col].astype(float).to_numpy()


def market_switch(spy: pd.DataFrame) -> tuple[dict, pd.Series]:
    """Today's market switch and the whole series of it by date (for the
    switch-off exit). The trend label is the PRIOR session's, as tested."""
    d = WF._dated(spy)
    c, h, l = _arr(d, "close"), _arr(d, "high"), _arr(d, "low")  # noqa: E741
    ma = pd.Series(c).rolling(W.MARKET_MA).mean().to_numpy()
    n = len(c)
    lab = [None] * n
    for i in range(max(1, n - 320), n):
        lab[i] = PB.trend_label(h, l, c, i - 1)
    with np.errstate(invalid="ignore"):
        above = c > ma
    on = np.array([bool(above[i] and lab[i] == "trend") for i in range(n)])
    now = {"on": bool(on[-1]), "spy_close": round(float(c[-1]), 2),
           "spy_200d_average": round(float(ma[-1]), 2) if np.isfinite(ma[-1]) else None,
           "spy_above_200d": bool(above[-1]), "market_state": lab[-1],
           "why_off": None if on[-1] else ("SPY is not above its 200-day average" if not above[-1]
                                           else f"market state is {lab[-1] or 'not measurable'}, not trending")}
    return now, pd.Series(on, index=d.index)


def sector_switches(funds: dict[str, pd.DataFrame]) -> tuple[dict, dict[str, pd.Series], dict[str, pd.Series]]:
    now, series, r20 = {}, {}, {}
    for f in W.FUNDS:
        df = funds.get(f)
        if df is None or df.empty:
            now[f] = {"on": False, "why_off": "no bars"}
            continue
        d = WF._dated(df)
        c = _arr(d, "close")
        on = PB.sector_on(c)
        m50, m20 = W.sma_finite(c, 50), W.sma_finite(c, 20)
        series[f] = pd.Series(on, index=d.index)
        r = np.full(len(c), np.nan)
        r[20:] = c[20:] / c[:-20] - 1
        r20[f] = pd.Series(r, index=d.index)
        now[f] = {"on": bool(on[-1]), "close": round(float(c[-1]), 2), "average_50d": round(float(m50[-1]), 2),
                  "average_20d": round(float(m20[-1]), 2), "return_20d_pct": round(100 * float(r[-1]), 2),
                  "why_off": None if on[-1] else ("fund is below its 50-day average" if not c[-1] > m50[-1]
                                                  else "its 20-day average is below its 50-day")}
    return now, series, r20


def _aligned(s: Optional[pd.Series], idx: pd.DatetimeIndex, fill) -> np.ndarray:
    if s is None:
        return np.full(len(idx), fill)
    return s.reindex(idx).fillna(fill).to_numpy() if fill is not np.nan else s.reindex(idx).to_numpy(float)


def records(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows or []:
        d = r.get("detail")
        try:
            d = json.loads(d) if isinstance(d, str) else (d or {})
        except ValueError:
            d = {}
        out.append({"symbol": str(r.get("symbol")), "date": str(r.get("signal_date") or r.get("signalDate") or "")[:10],
                    "fund": d.get("fund"), "detail": d})
    return sorted(out, key=lambda x: (x["date"], x["symbol"]))


def grade_fast(rec: dict, df: pd.DataFrame, on_all: pd.Series) -> dict:
    d = WF._dated(df)
    c = _arr(d, "close")
    hit = np.flatnonzero(d.index == pd.Timestamp(rec["date"]))
    base = {"symbol": rec["symbol"], "entry_date": rec["date"], "fund": rec.get("fund")}
    if not len(hit):
        return {**base, "open": True, "no_bar_on_entry_date": True}
    i = int(hit[0])
    on = on_all.reindex(d.index).fillna(True).to_numpy()
    j, ret, why, closed = PB.fl_trade(c, W.roll(c, 10), i, lambda q: bool(on[q]))
    out = {**base, "entry_price": round(float(c[i]), 4), "open": not closed, "sessions_held": j - i}
    if closed:
        out.update(exit_date=str(d.index[j])[:10], exit_price=round(float(c[j]), 4), exit_reason=why,
                   ret_pct=round(100 * ret, 3))
    else:
        out.update(last_date=str(d.index[-1])[:10], mark_pct=round(100 * (float(c[-1]) / float(c[i]) - 1), 2),
                   stop_close_at_or_below=round(float(c[i]) * PB.STOP, 2),
                   sessions_left=max(0, PB.DAYS - (len(c) - 1 - i)))
    return out


def grade_trend(rec: dict, df: pd.DataFrame) -> dict:
    d = WF._dated(df)
    c = _arr(d, "close")
    hit = np.flatnonzero(d.index == pd.Timestamp(rec["date"]))
    base = {"symbol": rec["symbol"], "entry_date": rec["date"]}
    if not len(hit):
        return {**base, "open": True, "no_bar_on_entry_date": True}
    i = int(hit[0])
    j, ret, why, closed, armed = PB.tl_trade(c, W.roll(c, 50), i)
    out = {**base, "entry_price": round(float(c[i]), 4), "open": not closed, "sessions_held": j - i,
           "has_closed_above_its_50d": bool(armed)}
    if closed:
        out.update(exit_date=str(d.index[j])[:10], exit_price=round(float(c[j]), 4), exit_reason=why,
                   ret_pct=round(100 * ret, 3))
    else:
        out.update(last_date=str(d.index[-1])[:10], mark_pct=round(100 * (float(c[-1]) / float(c[i]) - 1), 2),
                   worst_close_pct=round(100 * (float(c[i:].min()) / float(c[i]) - 1), 2))
    return out


def review(closed: list[dict], fast: bool) -> dict:
    n = len(closed)
    out = {"closed": n, "review_at": REVIEW_AT if fast else None}
    if not n:
        return out
    r = np.array([x["ret_pct"] for x in closed], float)
    win, loss = r[r > 0], r[r <= 0]
    ratio = float(win.mean() / -loss.mean()) if len(win) and len(loss) and loss.mean() < 0 else None
    out.update(mean_pct=round(float(r.mean()), 3), win_rate_pct=round(100 * float((r > 0).mean()), 1),
               average_win_pct=round(float(win.mean()), 2) if len(win) else None,
               average_loss_pct=round(float(loss.mean()), 2) if len(loss) else None,
               win_over_loss=None if ratio is None else round(ratio, 2),
               longest_hold_sessions=int(max(x["sessions_held"] for x in closed)))
    if fast:
        out["playbook_bars"] = {
            "win_rate_ge_60": bool(out["win_rate_pct"] >= 60), "win_over_loss_ge_1_5": bool((ratio or 0) >= 1.5),
            "mean_gt_1pct": bool(out["mean_pct"] > 1), "none_held_past_5": bool(out["longest_hold_sessions"] <= PB.DAYS)}
        out["judged"] = n >= REVIEW_AT
        if n < REVIEW_AT:
            out["note"] = f"{n} closed: the review is at {REVIEW_AT}; these figures are not a verdict"
    return out


def evaluate(spy: pd.DataFrame, funds: dict[str, pd.DataFrame], frames: dict[str, Optional[pd.DataFrame]],
             members: dict[str, str | None], record: dict[str, list[dict]],
             earnings_for: Callable[[str], dict] | None = None, now: datetime | None = None) -> tuple[dict, list[dict]]:
    """(artifact, new candidate-log rows). `members` is today's S&P list plus
    the watch list, symbol → GICS sector."""
    mkt, mkt_on = market_switch(spy)
    sec, sec_on, f20 = sector_switches(funds)
    sd = WF._dated(spy)
    session = str(sd.index[-1])[:10]
    started = session >= FORWARD_START
    spy_c = sd["close"].astype(float)
    ref = spy_c[spy_c.index <= pd.Timestamp(PB.DV_REF_DATE)]
    dv_bar_now = PB.DV_BAR * float(spy_c.iloc[-1]) / float(ref.iloc[-1]) if len(ref) else PB.DV_BAR

    rec_fast, rec_trend = records(record.get(STRATEGY)), records(record.get(TREND))
    done_fast, done_trend = [], []
    for r in rec_fast:
        df = frames.get(r["symbol"])
        f = r.get("fund")
        if df is None or df.empty:
            done_fast.append({"symbol": r["symbol"], "entry_date": r["date"], "open": True, "no_bars": True})
            continue
        both = (mkt_on & sec_on[f].reindex(mkt_on.index).fillna(True)) if f in sec_on else mkt_on
        done_fast.append(grade_fast(r, df, both))
    for r in rec_trend:
        df = frames.get(r["symbol"])
        done_trend.append(grade_trend(r, df) if df is not None and not df.empty
                          else {"symbol": r["symbol"], "entry_date": r["date"], "open": True, "no_bars": True})
    open_fast = {x["symbol"] for x in done_fast if x["open"]}
    open_trend = {x["symbol"] for x in done_trend if x["open"]}

    fast, trend, cross, stale = [], [], {}, []
    spy_r = spy_c.pct_change()
    for sym, sector in members.items():
        df = frames.get(sym)
        if df is None or df.empty:
            continue
        d = WF._dated(df)
        if str(d.index[-1])[:10] != session:
            stale.append(sym)
            continue
        if len(d) < PB.MIN_BARS + 1:
            continue
        c = _arr(d, "close")
        v = _arr(d, "volume") if "volume" in d.columns else None
        f = PB.feats(c, v)
        fund = fund_of(sym, sector)
        row = {"symbol": sym, "fund": fund, "close": round(float(c[-1]), 2), "day_pct": round(100 * float(f["day"][-1]), 2),
               "return_20d_pct": round(100 * float(f["r20"][-1]), 2), "lower_closes_in_a_row": int(f["streak"][-1]),
               "traded_value_20d_musd": round(float(f["dv20"][-1]) / 1e6), "on_watch_list": sym in PB.WATCH}
        if fund in sec_on:
            fr = float(f20[fund].iloc[-1])
            is_leader = bool(PB.leader(c, f, np.full(len(c), fr), np.full(len(c), dv_bar_now))[-1])
            if bool(PB.setup_a(c, f)[-1]) and is_leader:
                fast.append({**row, "sector_on": bool(sec[fund]["on"]), "fund_return_20d_pct": round(100 * fr, 2),
                             "stop_close_at_or_below": round(float(c[-1]) * PB.STOP, 2),
                             "sell_half_at": round(float(c[-1]) * PB.HALF, 2), "sell_rest_at": round(float(c[-1]) * PB.FULL, 2),
                             "average_10d": round(float(f["m10"][-1]), 2), "average_20d": round(float(f["m20"][-1]), 2)})
        if sym not in W.SMH_NAMES and sym not in PB.MEMORY and sector is not None:
            dv60 = pd.Series(np.nan_to_num(c * (v if v is not None else 0))).rolling(60, min_periods=30).median().iloc[-1]
            r = pd.Series(c, index=d.index).pct_change()
            j = pd.concat([r, spy_r], axis=1, join="inner").dropna().tail(250)
            beta = float(j.iloc[:, 0].cov(j.iloc[:, 1]) / j.iloc[:, 1].var()) if len(j) >= 200 else float("nan")
            cross[sym] = (float(dv60), beta, bool(PB.tl_signal(c, f)[-1]), row, c, f)
    top = set(sorted(cross, key=lambda s: -cross[s][0])[:PB.TL_TOP])
    for sym in sorted(top):
        dv60, beta, sig, row, c, f = cross[sym]
        if sig and math.isfinite(beta) and beta <= PB.TL_BETA:
            trend.append({**row, "beta_250d": round(beta, 2), "rsi14": round(float(PB.rsi14(c)[-1]), 1),
                          "average_50d": round(float(f["m50"][-1]), 2), "average_200d": round(float(f["m200"][-1]), 2),
                          "target": round(float(c[-1]) * PB.TL_TARGET, 2),
                          "exit": "first close below its 50-day once it has closed above it; no stop, as written"})

    switches_on = bool(mkt["on"])
    fast_live = [r for r in fast if switches_on and r["sector_on"] and r["symbol"] not in open_fast]
    for r in fast_live:
        e = earnings_for(r["symbol"]) if earnings_for else {"on": None, "checked": False}
        r["earnings"] = e
    fast_ok = [r for r in fast_live if not (r["earnings"].get("within_5_sessions"))]
    fast_ok.sort(key=lambda r: -r["return_20d_pct"])
    trend_new = [r for r in trend if r["symbol"] not in open_trend]

    stamp = {"market_on": mkt["on"], "spy_above_200d": mkt["spy_above_200d"], "market_state": mkt["market_state"],
             "news": "owner's judgement — not evaluated"}
    rows = []
    if started:
        for r in fast_ok:
            rows.append({"strategy": STRATEGY, "symbol": r["symbol"], "signalDate": session, "spot": r["close"],
                         "targetPrice": r["sell_half_at"], "stopPrice": r["stop_close_at_or_below"],
                         "detail": json.dumps({**r, "setup": "A (at the close)", "switches": {**stamp, "sector_on": True},
                                               "spec": SPEC, "paper_entry": "official close of the signal date"})})
        for r in trend_new:
            rows.append({"strategy": TREND, "symbol": r["symbol"], "signalDate": session, "spot": r["close"],
                         "targetPrice": r["target"], "stopPrice": None,
                         "detail": json.dumps({**r, "lane": "trend", "switches": stamp, "spec": SPEC,
                                               "paper_entry": "official close of the signal date"})})

    cf = [x for x in done_fast if not x["open"]]
    ct = [x for x in done_trend if not x["open"]]
    on_secs = [f for f in W.FUNDS if sec.get(f, {}).get("on")]
    if not mkt["on"]:
        head = f"playbook OFF: {mkt['why_off']} (SPY {mkt['spy_close']} vs 200-day {mkt['spy_200d_average']}); no fast-lane entries"
    else:
        head = (f"playbook ON for {', '.join(on_secs) or 'no sector'}; fast-lane setup A at the close: "
                + (", ".join(r["symbol"] for r in fast_ok) or "none"))
    if not started:
        head += f". The forward log starts on the session of {FORWARD_START}"
    head += f". Fast lane open {len(done_fast) - len(cf)}, closed {len(cf)}; trend lane open {len(done_trend) - len(ct)}, closed {len(ct)}."
    art = {
        "as_of_utc": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
        "strategy": STRATEGY, "spec": SPEC, "signal_bar": session, "headline": head,
        "forward_start": FORWARD_START, "forward_log_started": started,
        "switches": {"market": mkt, "sectors": sec,
                     "news": {"evaluated": False, "note": "owner's judgement: a sector-wide negative catalyst in the last 2 sessions switches the playbook off"}},
        "fast_lane": {"setup": "A, at the close (the 5-minute VWAP entry and setup B are the owner's to time and log)",
                      "candidates": fast_ok if started else [],
                      "left_out_for_earnings": [r["symbol"] for r in fast_live if r not in fast_ok],
                      "setup_present_but_a_switch_is_off": [r["symbol"] for r in fast if not (switches_on and r["sector_on"])],
                      "already_open_on_the_log": sorted(open_fast),
                      "exits": "close <= entry x 0.975; half at +4% then the 10-day average or +6%; close of session 5; "
                               "next close after a switch turns off while below entry",
                      "open": [x for x in done_fast if x["open"]], "closed": cf, "record": review(cf, True)},
        "trend_lane": {"candidates": trend_new if started else [], "already_open_on_the_log": sorted(open_trend),
                       "open": [x for x in done_trend if x["open"]], "closed": ct, "record": review(ct, False)},
        # the generic archive reads `candidates[*].symbol` on `signal_bar`
        "candidates": [{"symbol": r["symbol"], "close": r["close"], "lane": "fast"} for r in (fast_ok if started else [])],
        "limits": {"per_trade": "about 5% of the account", "max_open": 3, "max_per_sector": 2,
                   "note": "the log records every qualifying name; the caps are the owner's to apply"},
        "data": {"session": session, "members_and_watch_list": len(members),
                 "without_a_bar_for_the_session": sorted(stale)[:40], "source": "golden bar store",
                 "traded_value_bar_musd_today": round(dv_bar_now / 1e6)},
        "backtest": BACKTEST, "placed_orders": 0,
    }
    return WF._clean(art), rows


def read_record(base: str, token: str | None) -> dict[str, list[dict]]:
    import requests
    out = {}
    for k in (STRATEGY, TREND):
        r = requests.get(f"{base.rstrip('/')}/api/candidate-log/{k}", params={"days": 1200}, headers=WF._hdr(token), timeout=60)
        r.raise_for_status()
        out[k] = r.json().get("candidates") or []
    return out


def build(base: str, token: str | None, *, loader: Callable | None = None,
          harvest: Callable | None = WF._harvest) -> tuple[dict, list[dict]]:
    if loader is None:
        from .daily_bars import load_bars
        loader = lambda sym, asset_class="us_etf", fetched_by="swing_playbook": load_bars(  # noqa: E731
            sym, "1d", asset_class=asset_class, fetched_by=fetched_by)
    members = WF.tracked(WF.read_members(base, token))      # tracked names only, 22 Dec 2026
    for s in PB.WATCH:
        members.setdefault(s, WATCH_SECTOR)
    record = read_record(base, token)
    on_record = {str(r.get("symbol")) for rows in record.values() for r in rows}
    spy = loader("SPY")
    if spy is None or spy.empty:
        raise RuntimeError("no SPY bars in the store: nothing evaluated")
    session = str(spy.index[-1])[:10]
    got = WF.ensure_member_bars(sorted(set(members) | on_record), session, loader=loader, harvest=harvest)
    funds = {f: loader(f) for f in W.FUNDS}
    today = date.today()

    def earnings_for(sym: str) -> dict:
        try:
            from .events import events_between
            w = events_between(sym, today, today + timedelta(days=12), api_base=base, include_market=False)
            on = min((str(e.on) for e in w.events if getattr(e, "kind", "") == "earnings"), default=None)
            soon = False
            if on:
                from .momentum_rotation import _sessions
                soon = len(list(_sessions(today + timedelta(days=1), date.fromisoformat(on)))) <= PB.EARNINGS_SESSIONS
            return {"on": on, "checked": bool(w.verified), "within_5_sessions": bool(soon)}
        except Exception:  # noqa: BLE001 — unchecked is said, never assumed clear
            return {"on": None, "checked": False, "within_5_sessions": None}

    return evaluate(spy, funds, got["frames"], members, record, earnings_for)


def text(art: dict) -> str:
    lines = [f"SWING PLAYBOOK (paper log) — session {art['signal_bar']}", art["headline"]]
    for r in art["fast_lane"]["candidates"]:
        e = r.get("earnings") or {}
        lines.append(f"  fast {r['symbol']:5} {r['fund']:4} close {r['close']}  stop {r['stop_close_at_or_below']}  "
                     f"half {r['sell_half_at']}  rest {r['sell_rest_at']}"
                     + ("" if e.get("checked") else "  [earnings date NOT checked]"))
    for r in art["trend_lane"]["candidates"]:
        lines.append(f"  trend {r['symbol']:5} close {r['close']}  RSI {r['rsi14']}  target {r['target']}")
    return "\n".join(lines)
