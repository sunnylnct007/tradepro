"""Stock splits in the golden bar store — detect, apply, and flag what nothing explains.

WHY (4 Dec 2026). A 1d series in the store showed a name falling ~90% from one
session to the next: an 8-for-1 split. The candles endpoint, every EMA,
RSI and 200-day reading saw a 90% crash.

Every provider hands us closes that are split-adjusted AS OF THE FETCH. The
store keeps what it fetched: settled months are never fetched again, and the
open month's delta merge keeps the rows it already holds. So a split that
happens after a month was written leaves that month in pre-split units forever.
Nothing in the store knew about splits at all.

The fix lives in the WRITER (the Python harvester is the store's only writer,
11 Nov ruling), so both readers (BarStore and the API's parquet reader) see
adjusted bars with no second copy of the logic:

  1. ``scan_jumps``: cheap, on the last few weeks of daily bars. A
     consecutive-close ratio beyond ×1.4 / ÷1.4 makes a name a CANDIDATE.
  2. ``fetch_splits``: the corporate-action record for candidates only.
  3. ``adjust_for_splits``: divides the pre-split rows that are still in
     pre-split units (and multiplies their volume). Rows already adjusted (a
     month fetched after the split) are detected by continuity and left alone.
  4. Whatever moved more than 50% with NO split on that date is reported, not
     touched: a data fault or a real crash, and a person should look.
"""
from __future__ import annotations

import bisect
import math
from dataclasses import dataclass
from datetime import date
from typing import Callable, Iterable, Optional

import pandas as pd

#: a consecutive-close ratio beyond this (either way) makes a name a split candidate.
#: 1.4 sits under the smallest common split (3-for-2 = 1.5).
CANDIDATE_RATIO = 1.4
#: the data check: a close-to-close change larger than this with no split is flagged.
UNEXPLAINED_CHANGE = 0.50

_PRICE_COLS = ("open", "high", "low", "close")


@dataclass(frozen=True)
class Split:
    """``ratio`` = new shares per old share: 8.0 for 8-for-1, 0.1 for a 1-for-10 reverse.
    ``ex_date`` is the first session priced in post-split units."""
    ex_date: date
    ratio: float


def _dates(idx: pd.DatetimeIndex) -> list[date]:
    i = idx.tz_convert("UTC") if idx.tz is not None else idx
    return list(i.date)


def _near(x: float, target: float, tol: float) -> bool:
    return x > 0 and target > 0 and abs(math.log(x) - math.log(target)) < tol


def _closer_to_ratio(x: float, r: float) -> bool:
    """x (a price ratio) sits nearer r than 1, in log distance."""
    return x > 0 and abs(math.log(x) - math.log(r)) < abs(math.log(x))


def adjust_for_splits(df: pd.DataFrame, splits: Iterable[Split], *,
                      witness: Optional[pd.Series] = None) -> tuple[pd.DataFrame, list[dict]]:
    """Return (adjusted copy, what was applied). Pure.

    WITH a ``witness`` (the already-adjusted daily close, indexed by session
    date; used for intraday resolutions), each pre-split row is judged against
    its own session's daily close: nearer ``ratio`` × than 1 × means old
    units. That survives data gaps: one name's 5m store jumped from Oct 30 (old
    units) to Nov 18 (new units) across a 12-session hole, which no continuity
    rule can tell from a real move.

    WITHOUT one (daily bars), the rows before the ex-date are walked back from
    the boundary. The boundary decides the starting state (last pre-split close
    vs the first post-split open); walking back, a consecutive ratio of ≈1/ratio
    or ≈ratio marks a fetch seam where the units flip, so a month fetched after
    the split is never divided twice.
    """
    if df is None or df.empty or "close" not in df.columns:
        return df, []
    out = df.sort_index().copy()
    applied: list[dict] = []
    for sp in sorted(splits, key=lambda s: s.ex_date, reverse=True):
        r = float(sp.ratio)
        if not (r > 0) or abs(math.log(r)) < 1e-9:
            continue
        days = _dates(out.index)
        pre = [i for i, d in enumerate(days) if d < sp.ex_date]
        post = [i for i, d in enumerate(days) if d >= sp.ex_date]
        if not pre or not post:
            continue  # nothing on one side to compare: the series is self-consistent
        close = out["close"].to_numpy(dtype=float)
        opn = out["open"].to_numpy(dtype=float) if "open" in out.columns else close
        last_pre, first_post = pre[-1], post[0]
        flags = [False] * len(out)
        if witness is not None and len(witness):
            w = {(k.date() if hasattr(k, "date") else k): float(v) for k, v in witness.items()}
            wdays = sorted(d for d, v in w.items() if v > 0)

            def yardstick(d: date) -> Optional[float]:
                """the daily close of d, else the nearest one within a week"""
                if d in w:
                    return w[d]
                j = bisect.bisect_left(wdays, d)
                near = [wdays[k] for k in (j - 1, j) if 0 <= k < len(wdays)]
                near = [n for n in near if abs((n - d).days) <= 7]
                return w[min(near, key=lambda n: abs((n - d).days))] if near else None

            judged: dict[int, bool] = {}
            for i in pre:
                wv = yardstick(days[i])
                if wv and wv > 0 and close[i] > 0:
                    judged[i] = _closer_to_ratio(close[i] / wv, r)
            if not judged:
                continue
            # a row with no daily close on its date takes the nearest judged row's verdict
            state = judged[max(judged)]
            for i in reversed(pre):
                state = judged.get(i, state)
                flags[i] = state
        else:
            x = close[last_pre] / opn[first_post] if opn[first_post] > 0 else float("nan")
            if not (x > 0):
                continue
            # a seam inside the pre-split rows must match the ratio tightly
            tol = min(math.log(1.2), abs(math.log(r)) / 3)
            state = _closer_to_ratio(x, r)
            flags[last_pre] = state
            for k in range(len(pre) - 1, 0, -1):
                newer, older = pre[k], pre[k - 1]
                y = close[older] / opn[newer] if opn[newer] > 0 else float("nan")
                if state and _near(y, 1.0 / r, tol):
                    state = False   # older row already adjusted, newer one not
                elif not state and _near(y, r, tol):
                    state = True    # older row still in pre-split units
                flags[older] = state
        mask = pd.Series(flags, index=out.index)
        n = int(mask.sum())
        if n == 0:
            continue
        for c in _PRICE_COLS:
            if c in out.columns:
                out.loc[mask, c] = out.loc[mask, c].astype(float) / r
        if "volume" in out.columns:
            vol = out.loc[mask, "volume"].astype(float) * r
            out["volume"] = out["volume"].astype("float64")
            out.loc[mask, "volume"] = vol.round()
            if pd.api.types.is_integer_dtype(df["volume"].dtype):
                out["volume"] = out["volume"].astype(df["volume"].dtype)
        rows = out.index[mask.to_numpy()]
        applied.append({"ex_date": sp.ex_date.isoformat(), "ratio": r, "rows": n,
                        "first": str(rows.min()), "last": str(rows.max())})
    return out, applied


def scan_jumps(df: pd.DataFrame, *, min_ratio: float = CANDIDATE_RATIO) -> list[dict]:
    """Consecutive closes whose ratio exceeds ``min_ratio`` either way."""
    if df is None or len(df) < 2 or "close" not in df.columns:
        return []
    s = df.sort_index()["close"].astype(float)
    days = _dates(s.index)
    out = []
    for k in range(1, len(s)):
        a, b = s.iloc[k - 1], s.iloc[k]
        if a > 0 and b > 0 and max(a / b, b / a) > min_ratio:
            out.append({"from": days[k - 1].isoformat(), "to": days[k].isoformat(),
                        "prev_close": round(float(a), 4), "close": round(float(b), 4),
                        "change_pct": round((b / a - 1) * 100, 1)})
    return out


def unexplained_jumps(df: pd.DataFrame, splits: Iterable[Split], *,
                      threshold: float = UNEXPLAINED_CHANGE) -> list[dict]:
    """Close-to-close changes larger than ``threshold`` (0.5 = 50%) with NO split
    ex-date in (previous session, this session]. A data fault or a real crash:
    reported, never corrected."""
    ex = sorted(s.ex_date for s in splits)
    out = []
    for j in scan_jumps(df, min_ratio=1.0):
        if abs(j["change_pct"]) <= threshold * 100:
            continue
        lo, hi = date.fromisoformat(j["from"]), date.fromisoformat(j["to"])
        if not any(lo < d <= hi for d in ex):
            out.append(j)
    return out


def fetch_splits(symbol: str) -> list[Split]:
    """Split history for one US listing from Yahoo's corporate-action record.

    Yahoo is NOT a price source here (21 Nov ruling: candles come from the golden
    store only); it remains the corporate-actions source, as on the price chart.
    Raises on failure: an unreadable record must not read as "no splits"."""
    import yfinance as yf  # local: heavy import, harvester-only path

    from .providers.yfinance_provider import YFinanceProvider
    sess = YFinanceProvider._session()
    t = yf.Ticker(symbol, session=sess) if sess is not None else yf.Ticker(symbol)
    s = t.splits
    if s is None:
        raise RuntimeError(f"no corporate-action record returned for {symbol}")
    out = []
    for ts, ratio in s.items():
        try:
            r = float(ratio)
        except (TypeError, ValueError):
            continue
        if r > 0 and abs(r - 1.0) > 1e-9:
            out.append(Split(ex_date=pd.Timestamp(ts).date(), ratio=r))
    return out


SplitSource = Callable[[str], list[Split]]


def intraday_off_daily(bars: pd.DataFrame, daily: pd.DataFrame, *,
                       min_ratio: float = CANDIDATE_RATIO) -> bool:
    """True when an intraday series looks split-broken over its window.

    Primary test: a session-last close ×``min_ratio`` away from the 1d close of
    the same session (a session's last 5m close and its daily close differ by
    cents, never by 40%). Only when no session overlaps the daily series does
    it fall back to session-to-session jumps; that fallback would also fire on
    a real move across a hole in the intraday data, nightly, for nothing."""
    if bars is None or bars.empty or "close" not in bars.columns:
        return False
    b = bars.sort_index()["close"].astype(float)
    last = b.groupby(_dates(b.index)).last()
    last = last[last > 0]
    if daily is not None and not daily.empty and "close" in daily.columns:
        d = daily.sort_index()["close"].astype(float)
        dl = d.groupby(_dates(d.index)).last()
        both = pd.concat([last.rename("i"), dl.rename("d")], axis=1, join="inner")
        both = both[(both["i"] > 0) & (both["d"] > 0)]
        if len(both):
            x = both["i"] / both["d"]
            return bool(((x > min_ratio) | (x < 1 / min_ratio)).any())
    if len(last) >= 2:
        r = (last / last.shift(1)).dropna()
        return bool(((r > min_ratio) | (r < 1 / min_ratio)).any())
    return False


def check_and_repair(store, symbols: Iterable[str], asset_class: str, *,
                     window_days: int = 45, resolutions: Optional[Iterable[str]] = None,
                     split_source: SplitSource = fetch_splits, dry_run: bool = False,
                     today: Optional[date] = None) -> dict:
    """The nightly check. For each symbol, CANDIDACY IS DECIDED PER RESOLUTION:

    * 1d: a ×1.4 jump between consecutive closes in the last ``window_days``;
    * each intraday resolution: its session-last closes over the same window
      either jump ×1.4, or sit ×1.4 away from the stored 1d close of the same
      session.

    The second test matters because writers race. The 5m repair lane runs in
    the same minute as the nightly 1d harvest and rewrites recent 5m months by
    merge. If it saves last it can put pre-split 5m rows back; the next night
    1d shows no jump (already repaired), and a 1d-only test would never look
    at 5m again. Compared with the daily close, a 5m month in old units is
    caught on any later night.

    For a candidate the split record is read (once per symbol) and only the
    candidate resolutions are repaired. Then the >50% daily moves no split
    explains are listed.

    Returns a report: ``applied`` (per symbol and resolution), ``unexplained``,
    ``errors`` (a split record that could not be read is an error, not a pass).
    """
    from datetime import datetime, timedelta, timezone

    today = today or datetime.now(timezone.utc).date()
    since = datetime.combine(today - timedelta(days=window_days), datetime.min.time(), tzinfo=timezone.utc)
    report: dict = {"checked": 0, "candidates": [], "applied": [], "unexplained": [], "errors": []}
    intraday = [r for r in (resolutions or ("1d", "5m", "1m")) if r != "1d"]
    want_daily = resolutions is None or "1d" in resolutions
    for sym in symbols:
        try:
            recent = store.read(sym, asset_class, "1d", since=since, fetched_by="split_check").df
        except Exception as exc:  # noqa: BLE001 — one unreadable name must not stop the rest
            report["errors"].append({"symbol": sym, "stage": "read", "error": str(exc)[:200]})
            continue
        if recent is None or recent.empty:
            continue
        report["checked"] += 1
        todo: list[str] = ["1d"] if want_daily and scan_jumps(recent) else []
        for res in intraday:
            try:
                if not store.stored_partitions(sym, asset_class, res):
                    continue
                bars = store.read(sym, asset_class, res, since=since, fetched_by="split_check").df
            except Exception as exc:  # noqa: BLE001
                report["errors"].append({"symbol": sym, "stage": f"read {res}", "error": str(exc)[:200]})
                continue
            if intraday_off_daily(bars, recent):
                todo.append(res)
        if not todo:
            continue
        report["candidates"].append(sym)
        try:
            splits = split_source(sym)
        except Exception as exc:  # noqa: BLE001
            report["errors"].append({"symbol": sym, "stage": "split_record", "error": str(exc)[:200]})
            splits = []
        if splits:
            for res in todo:
                try:
                    changed = store.apply_splits(sym, asset_class, res, splits, dry_run=dry_run)
                except Exception as exc:  # noqa: BLE001
                    report["errors"].append({"symbol": sym, "stage": f"apply {res}", "error": str(exc)[:200]})
                    continue
                if changed:
                    report["applied"].append({"symbol": sym, "resolution": res, **changed})
            if not dry_run:
                recent = store.read(sym, asset_class, "1d", since=since, fetched_by="split_check").df
        for j in unexplained_jumps(recent, splits):
            report["unexplained"].append({"symbol": sym, **j})
    return report


def summarise(report: dict) -> tuple[str, str, Optional[str]]:
    """(status, summary, error) for the run log. A >50% move nothing explains, or
    a split record we could not read, is 'warn' — never 'ok'."""
    applied = report.get("applied", [])
    names = sorted({a["symbol"] for a in applied})
    unexplained = report.get("unexplained", [])
    errors = report.get("errors", [])
    summary = (f"{report.get('checked', 0)} sym checked; "
               f"{len(report.get('candidates', []))} candidate(s); "
               f"splits applied to {len(names)}"
               + (f" ({', '.join(names[:8])})" if names else "")
               + f"; {len(unexplained)} unexplained >50% move(s)")
    problems = [f"{u['symbol']} {u['from']}→{u['to']} {u['change_pct']:+.1f}% with no split on record"
                for u in unexplained[:8]]
    problems += [f"{e['symbol']} {e['stage']}: {e['error']}" for e in errors[:5]]
    status = "warn" if problems else "ok"
    return status, summary, ("; ".join(problems) if problems else None)
