"""How far a short strike is in daily moves, and how often a move that size happened.

Owner, 19 Dec 2026: the options screen shows the strike as a % of the price;
"we need to find probability based on ATR daily move as well", "the daily move
can be correlated with index and sector", "if sector in downtrend or uptrend
daily move will be steep".

Everything here is a FACT read off settled daily bars: a description, not a
gate and not a tested signal. Pure: no I/O.

- distance in ATRs: the strike's distance from the close ÷ the 14-session
  average true range.
- reach: on every past day, a target the same number of that day's ATRs away;
  the share of days the price traded through it, and the share it closed
  beyond it, within the same number of sessions as the option has left.
- the same shares on only those past days when the sector fund (and, apart,
  the index) was in the state it is in today.
- the name's median daily range by sector state, and how closely its daily
  move follows the sector fund and the index.
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

ATR_N = 14
AVG_N, SLOPE_N = 50, 10
LINK_SESSIONS = 250
MIN_INDEPENDENT = 5        # under this many separate windows a share is marked thin
STATES = ("up", "down", "mixed")
LABEL = "fact from daily bars, not a tested signal"


def _dated(s: pd.Series) -> pd.Series:
    s = pd.Series(s.to_numpy(float), index=[str(i)[:10] for i in s.index])
    return s[~s.index.duplicated(keep="last")]


def true_range_pct(bars: pd.DataFrame) -> pd.Series:
    """Each day's true range as a % of the previous close."""
    h, l, c = (_dated(bars[k]) for k in ("high", "low", "close"))
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    return (tr / pc * 100).where(pc.notna())


def trend_state(close: pd.Series) -> pd.Series:
    """up: close above a rising 50-day average. down: below a falling one. Else mixed."""
    c = _dated(close)
    avg = c.rolling(AVG_N).mean()
    rising = avg > avg.shift(SLOPE_N)
    falling = avg < avg.shift(SLOPE_N)
    out = pd.Series("mixed", index=c.index, dtype=object)
    out[(c > avg) & rising] = "up"
    out[(c < avg) & falling] = "down"
    return out.where(avg.shift(SLOPE_N).notna())


def _shares(touched: np.ndarray, beyond: np.ndarray, sessions: int) -> dict[str, Any]:
    n = int(len(touched))
    if n == 0:
        return {"n_days": 0, "n_independent": 0, "p_touch": None, "p_close_beyond": None, "thin": True}
    ind = max(1, n // max(1, sessions))
    return {"n_days": n, "n_independent": int(ind), "p_touch": round(float(touched.mean()), 3),
            "p_close_beyond": round(float(beyond.mean()), 3), "thin": bool(ind < MIN_INDEPENDENT)}


def _link(name_ret: pd.Series, other: pd.Series | None) -> dict[str, Any] | None:
    if other is None:
        return None
    o = _dated(other).pct_change()
    both = pd.concat([name_ret, o], axis=1, join="inner").dropna().tail(LINK_SESSIONS)
    if len(both) < 60 or float(both.iloc[:, 1].var()) == 0:
        return None
    a, b = both.iloc[:, 0], both.iloc[:, 1]
    return {"sessions": int(len(both)), "corr": round(float(a.corr(b)), 2), "beta": round(float(a.cov(b) / b.var()), 2)}


def reach(bars: pd.DataFrame, *, right: str, distance_pct: float, sessions: int,
          fund_close: pd.Series | None = None, index_close: pd.Series | None = None) -> dict[str, Any] | None:
    """The facts above for one short strike. None when there are too few bars.

    right='P': the strike is `distance_pct` below the last close; 'C': above."""
    if bars is None or len(bars) < 250 or sessions < 1 or distance_pct <= 0:
        return None
    c, h, l = (_dated(bars[k]) for k in ("close", "high", "low"))
    trp = true_range_pct(bars)
    atr = trp.rolling(ATR_N).mean()                   # % of price
    atr_now = float(atr.iloc[-1])
    if not np.isfinite(atr_now) or atr_now <= 0:
        return None
    k = distance_pct / atr_now
    cv, hv, lv, av = c.to_numpy(), h.to_numpy(), l.to_numpy(), atr.to_numpy()
    n = len(cv) - sessions
    if n <= ATR_N + 1:
        return None
    start = np.arange(n)
    ok = np.isfinite(av[:n]) & (av[:n] > 0)
    end = cv[sessions:sessions + n]
    if right == "P":
        target = cv[:n] * (1 - k * av[:n] / 100)
        touched = np.lib.stride_tricks.sliding_window_view(lv[1:], sessions)[:n].min(axis=1) <= target
        beyond = end < target
    else:
        target = cv[:n] * (1 + k * av[:n] / 100)
        touched = np.lib.stride_tricks.sliding_window_view(hv[1:], sessions)[:n].max(axis=1) >= target
        beyond = end > target
    dates = c.index[:n]
    out: dict[str, Any] = {"label": LABEL, "atr_sessions": ATR_N, "atr_pct": round(atr_now, 2),
                           "atr_median_1y_pct": round(float(atr.tail(252).median()), 2),
                           "distance_pct": round(float(distance_pct), 1), "distance_atr": round(float(k), 1),
                           "sessions": int(sessions), "from": str(dates[ok][0]) if ok.any() else None, "to": str(c.index[-1]),
                           "all_days": _shares(touched[ok], beyond[ok], sessions)}
    name_ret = c.pct_change()
    for key, other in (("sector", fund_close), ("index", index_close)):
        if other is None or len(other) < AVG_N + SLOPE_N + 1:
            out[key] = None
            continue
        st = trend_state(other)
        now = st.iloc[-1]
        st_at = st.reindex(dates).to_numpy(dtype=object)
        block: dict[str, Any] = {"state": now if isinstance(now, str) else None, "state_as_of": str(st.index[-1]),
                                 "link": _link(name_ret, other)}
        if isinstance(now, str):
            m = ok & (st_at == now)
            block["same_state"] = _shares(touched[m], beyond[m], sessions)
        rng_at = st.reindex(trp.index)
        block["daily_range_pct"] = {s: (None if not (rng_at == s).any() else round(float(trp[rng_at == s].median()), 2)) for s in STATES}
        block["days"] = {s: int((rng_at == s).sum()) for s in STATES}
        out[key] = block
    return out
