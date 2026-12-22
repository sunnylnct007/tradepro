"""Flag a false one-day move where two price sources join in a stored series.

    tradepro-bar-cache-seam-check --funds
    tradepro-bar-cache-seam-check --symbols XLU,XLK

A daily series in the bar store is built from more than one source (Yahoo
history, IBKR sessions). Where rows in two price conventions meet, the join
shows as a one-day move that never traded: a dividend-adjusted Yahoo row beside
a raw IBKR row moved XLU 2.8% in one session in a stale copy of the store
(19 Dec 2026). A rule that reads "the fund fell 5% in 10 days" fires on that.

The check: at every session whose source differs from the session before, the
close-to-close move is compared with 3 times the standard deviation of the 60
daily moves before it. A larger move is flagged, then compared with Yahoo's raw
close for the same two sessions: if Yahoo shows the same move it traded and is
reported as real; if not it is a false move and the step fails.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys

import numpy as np
import pandas as pd

SIGMAS = 3.0
WINDOW = 60
#: A stored move and Yahoo's move for the same sessions agree within this.
AGREE_PTS = 0.5
ASSET = "us_etf"

#: Flags a person has read and accepted (owner, 22 Dec 2026). Each is a real
#: move day where the stored move and Yahoo's differ by just over AGREE_PTS and
#: the IBKR row is within 1% of Yahoo's close: two closes for one session, not
#: a seam. Keyed by (symbol, session) so nothing else in the series is excused;
#: the tolerance itself is not loosened, because 0.5 points is what catches a
#: dividend seam. A listed flag is counted as `reviewed`, never hidden.
REVIEWED = {
    ("AMZN", "2026-02-05"): "stored −4.95%, Yahoo −4.42%",
    ("DELL", "2023-12-01"): "stored −6.02%, Yahoo −5.19%",
}

SECTOR_FUNDS = ("XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC", "SMH")


def join_flags(df: pd.DataFrame, *, sigmas: float = SIGMAS, window: int = WINDOW) -> list[dict]:
    """Sessions where the source changes and the move is over `sigmas` times
    the standard deviation of the `window` moves before it."""
    if df is None or len(df) < window + 2 or "source" not in df.columns:
        return []
    df = df[~df.index.duplicated(keep="last")].sort_index()
    c = df["close"].astype(float)
    r = c.pct_change()
    sd = r.rolling(window).std().shift(1)
    src = df["source"].astype(str)
    join = (src != src.shift()).to_numpy().copy()
    join[0] = False
    hit = join & (r.abs() > sigmas * sd).to_numpy()
    out = []
    for i in np.flatnonzero(hit):
        out.append({"session": str(df.index[i])[:10], "previous_session": str(df.index[i - 1])[:10],
                    "move_pct": round(100 * float(r.iloc[i]), 2), "sigma_60d_pct": round(100 * float(sd.iloc[i]), 2),
                    "from_source": src.iloc[i - 1], "to_source": src.iloc[i]})
    return out


def recent_join_flag(df: pd.DataFrame, sessions: int) -> dict | None:
    """The latest flagged join inside the last `sessions` sessions, if any."""
    if df is None or not len(df):
        return None
    idx = df[~df.index.duplicated(keep="last")].sort_index().index
    floor = str(idx[-min(sessions, len(idx))])[:10]
    late = [f for f in join_flags(df) if f["session"] >= floor]
    return late[-1] if late else None


def confirm(flags: list[dict], yahoo: pd.DataFrame | None) -> list[dict]:
    """Add `false_move` (True / False / None when Yahoo cannot say)."""
    for f in flags:
        f["false_move"] = None
        if yahoo is None:
            continue
        try:
            a = float(yahoo["close"].loc[pd.Timestamp(f["previous_session"])])
            b = float(yahoo["close"].loc[pd.Timestamp(f["session"])])
        except (KeyError, TypeError, ValueError):
            continue
        f["yahoo_move_pct"] = round(100 * (b / a - 1), 2)
        f["false_move"] = bool(abs(f["move_pct"] - f["yahoo_move_pct"]) > AGREE_PTS)
    return flags


def run(symbols: list[str], *, reader=None, yahoo_of=None) -> tuple[int, dict]:
    """(exit code, summary). Fails on a false move or one Yahoo cannot confirm."""
    if reader is None:
        from ..bar_cache import asset_classes  # noqa: F401 — registers plugins
        from ..ibkr_bars import bar_store
        reader = bar_store()
    if yahoo_of is None:
        from .bar_cache_reconvention import _yahoo_raw
        yahoo_of = _yahoo_raw
    out = {"checked": 0, "no_bars": [], "false_moves": {}, "unconfirmed": {}, "real_moves_at_a_join": 0,
           "reviewed": {}}
    for sym in dict.fromkeys(s.upper() for s in symbols):
        try:
            df = reader.read(sym, ASSET, "1d", fetched_by="seam-check").df
        except Exception:  # noqa: BLE001 — an unreadable series is reported, not fatal
            df = None
        if df is None or df.empty:
            out["no_bars"].append(sym)
            continue
        out["checked"] += 1
        flags = join_flags(df)
        if not flags:
            continue
        try:
            y = yahoo_of(sym)
        except Exception:  # noqa: BLE001
            y = None
        for f in confirm(flags, y):
            if f["false_move"] is True and (sym, str(f["session"])[:10]) in REVIEWED:
                out["reviewed"].setdefault(sym, []).append(f)
            elif f["false_move"] is True:
                out["false_moves"].setdefault(sym, []).append(f)
            elif f["false_move"] is None:
                out["unconfirmed"].setdefault(sym, []).append(f)
            else:
                out["real_moves_at_a_join"] += 1
    return (1 if out["false_moves"] or out["unconfirmed"] else 0), out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--symbols", help="comma-separated")
    g.add_argument("--funds", action="store_true", help="the twelve sector funds, SPY and QQQ")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    syms = list(SECTOR_FUNDS) + ["SPY", "QQQ"] if a.funds else [s.strip() for s in a.symbols.split(",") if s.strip()]
    rc, out = run(syms)
    print("bar seams: " + json.dumps(out))
    try:
        from ..run_log import log_run
        log_run("bar-seams", "read", "fail" if rc else "ok",
                summary=(f"{out['checked']} series checked, {sum(map(len, out['false_moves'].values()))} false moves in "
                         f"{len(out['false_moves'])} series, {sum(map(len, out['unconfirmed'].values()))} unconfirmed, "
                         f"{sum(map(len, out['reviewed'].values()))} reviewed and accepted"))
    except Exception:  # noqa: BLE001 — the log is extra
        pass
    return rc


if __name__ == "__main__":
    sys.exit(main())
