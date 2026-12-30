"""The sector-washout rule — one definition, used by the 2019–2026 replay and
by the nightly paper feed (SECTOR_WASHOUT_FORWARD_V1.md §1).

It is configuration I2/sw/a1.b2.c3.d3 of SECTOR_WASHOUT_V1 and nothing else:

    after the close of day t, for each sector fund
      fund close < its 50-day average                       (a1)
      fund 10-session return <= -5%                         (b2)
      >= 3 members meet the live swing dip on day t, and
         >= 5 members are priced that day                   (c3)
      SPY close > its 200-day average                       (d3)
      no open paper basket in the same sector               (cool-down)
    buy the dipping members, up to 5, largest 60-session median dollar
    volume first, equal weight, at the close of t
    each name leaves by the live swing exit: close >= mean20, or
    close <= entry x 0.92, or 20 sessions

The dip and the exit are `signals.mean_reversion`'s own functions, called, not
copied. A sector is free again the session AFTER its last name has exited.
Nothing here reads a file or a network: the caller supplies the series.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import mean_reversion as SW

FUNDS = ("XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC", "SMH")
#: SMH's members are this fixed list, as in the study (the fund holds names
#: outside the S&P 500; the rule only ever buys S&P members).
SMH_NAMES = frozenset("NVDA AMD INTC MU AVGO QCOM TXN ADI MCHP NXPI ON AMAT LRCX KLAC TER SWKS QRVO MPWR MRVL".split())

FUND_MA = 50
DROP_WINDOW = 10
FUND_DROP = -0.05
MIN_BREADTH = 3
MIN_PRICED = 5
SHARE_BREADTH = 0.20
MAX_NAMES = 5
DV_WINDOW = 60
MIN_BARS = SW.MIN_BARS
MARKET_MA = 200
#: Which SPY closes the 200-day test reads (30 Dec 2026): the golden bar store's
#: closes, adjusted for splits and not for dividends, as the study read them.
#: relative_drop reads dividend-adjusted closes, as ITS study did; see there.
SPY_SERIES = ("closes adjusted for splits, not dividends, as in this rule's study; an average on "
              "dividend-adjusted closes (relative drop) sits about 0.25% lower and can disagree near the line")
COST = 0.0005          # a side, the study's cost model


@dataclass(frozen=True)
class Variant:
    """The tested rule, or one of the three shadow variants (logged only)."""
    key: str = "tested"
    breadth: str = "count"        # "count" = >= 3 names; "share" = >= 20% of priced members
    gate: str = "above"           # SPY "above" or "below" its 200-day average
    instrument: str = "members"   # "members" or the sector "fund" itself


TESTED = Variant()
SHADOWS = (Variant("shadow_fund", instrument="fund"),
           Variant("shadow_breadth_20pct", breadth="share"),
           Variant("shadow_spy_below_200d", gate="below"))


@dataclass
class Name:
    sym: str
    dates: np.ndarray                 # datetime64[D], ascending
    close: np.ndarray
    volume: np.ndarray | None = None
    member: np.ndarray | None = None  # S&P member on each of its dates; None = always
    funds: tuple[str, ...] = ()
    ci: np.ndarray = field(default=None, repr=False)   # position of each date on the calendar, -1 if absent


def roll(c: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(c), np.nan)
    if len(c) >= n:
        cs = np.cumsum(np.insert(c, 0, 0.0))
        out[n - 1:] = (cs[n:] - cs[:-n]) / n
    return out


def sma_finite(c: np.ndarray, n: int) -> np.ndarray:
    """The n-bar average over the series' own bars, skipping sessions it has
    none for (a fund that did not exist yet)."""
    out = np.full(len(c), np.nan)
    ok = np.isfinite(c)
    if ok.sum() >= n:
        out[ok] = roll(c[ok], n)
    return out


def dip_flags(close: np.ndarray) -> np.ndarray:
    """The live swing dip on every bar: `SW.entry_signal` itself, asked only
    where a slightly looser vector test says it could fire (the looser test
    cannot miss a signal: it widens both of the rule's inequalities)."""
    c = np.asarray(close, float)
    m, m2 = roll(c, SW.BB_WINDOW), roll(c * c, SW.BB_WINDOW)
    sd = np.sqrt(np.clip(m2 - m * m, 0, None))
    with np.errstate(invalid="ignore"):
        maybe = (c < m - (SW.SIGMA - 0.05) * sd) & (c > roll(c, SW.TREND_WINDOW) * 0.999)
    out = np.zeros(len(c), bool)
    cl = c.tolist()
    for i in np.flatnonzero(maybe):
        out[i] = SW.entry_signal(cl, int(i))
    return out


def swing_exit(cl: list[float], i: int) -> tuple[int, str] | None:
    """The bar on which a position entered at the close of bar i leaves, and
    why; None while it is still open at the end of the series."""
    px = cl[i]
    for j in range(i + 1, len(cl)):
        done, why = SW.exit_decision(cl, j, fill_price=px, bars_held=j - i)
        if done:
            return j, str(why)
    return None


class Engine:
    """The rule on one calendar. `cal` is the trading calendar (datetime64[D]);
    fund and SPY series are aligned to it (NaN where a series has no bar)."""

    def __init__(self, cal, funds: dict[str, np.ndarray], spy_close, spy_ma200, names: list[Name]):
        self.cal = np.asarray(cal, "datetime64[D]")
        n = len(self.cal)
        self.funds = {f: np.asarray(funds[f], float) for f in FUNDS if f in funds}
        self.m50 = {f: sma_finite(c, FUND_MA) for f, c in self.funds.items()}
        self.r10, self.fund_ok = {}, {}
        for f, c in self.funds.items():
            r = np.full(n, np.nan)
            r[DROP_WINDOW:] = c[DROP_WINDOW:] / c[:-DROP_WINDOW] - 1
            self.r10[f] = r
            self.fund_ok[f] = np.cumsum(np.isfinite(c)) >= MIN_BARS
        self.spy, self.spy_ma = np.asarray(spy_close, float), np.asarray(spy_ma200, float)
        pos = {d: i for i, d in enumerate(self.cal)}
        self.names = {}
        self.n_priced = {f: np.zeros(n) for f in self.funds}
        self.n_sig = {f: np.zeros(n) for f in self.funds}
        self.sig_at: dict[str, dict[int, list[tuple[str, int]]]] = {f: {} for f in self.funds}
        self.series: dict[str, Name] = {}
        self.sig: dict[str, np.ndarray] = {}
        self.withheld: dict[str, set[int]] = {}   # fund -> sessions on which its price cannot be trusted
        for nm in names:
            nm.dates = np.asarray(nm.dates, "datetime64[D]")
            nm.close = np.asarray(nm.close, float)
            nm.ci = np.array([pos.get(d, -1) for d in nm.dates], dtype=int)
            self.series[nm.sym] = nm
            secs = [f for f in nm.funds if f in self.funds]
            if not secs:
                continue
            idx = np.arange(len(nm.close))
            member = np.ones(len(idx), bool) if nm.member is None else np.asarray(nm.member, bool)
            priced = member & (idx >= MIN_BARS) & (nm.ci >= 0)
            sig = dip_flags(nm.close) & priced
            self.names[nm.sym] = nm
            self.sig[nm.sym] = sig
            for f in secs:
                np.add.at(self.n_priced[f], nm.ci[priced], 1)
                np.add.at(self.n_sig[f], nm.ci[sig], 1)
                for i in np.flatnonzero(sig):
                    self.sig_at[f].setdefault(int(nm.ci[i]), []).append((nm.sym, int(i)))

    # ── one day ──────────────────────────────────────────────────────────────
    def gate(self, t: int) -> dict:
        c, m = float(self.spy[t]), float(self.spy_ma[t])
        ok = np.isfinite(c) and np.isfinite(m)
        return {"spy_close": round(c, 2) if np.isfinite(c) else None,
                "spy_200d_average": round(m, 2) if np.isfinite(m) else None,
                "above": bool(ok and c > m), "below": bool(ok and c < m), "spy_series": SPY_SERIES}

    def facts(self, f: str, t: int, v: Variant = TESTED) -> dict:
        c, m50, r10 = float(self.funds[f][t]), float(self.m50[f][t]), float(self.r10[f][t])
        priced, dipping = int(self.n_priced[f][t]), int(self.n_sig[f][t])
        enough = priced >= MIN_PRICED
        if v.breadth == "share":
            breadth = bool(enough and dipping / max(priced, 1) >= SHARE_BREADTH)
        else:
            breadth = bool(enough and dipping >= MIN_BREADTH)
        g = self.gate(t)
        with np.errstate(invalid="ignore"):
            d = {"fund": f, "fund_close": round(c, 2) if np.isfinite(c) else None,
                 "fund_50d_average": round(m50, 2) if np.isfinite(m50) else None,
                 "fund_10d_return_pct": round(100 * r10, 2) if np.isfinite(r10) else None,
                 "members_priced": priced, "members_dipping": dipping,
                 "below_50d": bool(c < m50), "fell_5pct_in_10d": bool(r10 <= FUND_DROP),
                 "breadth": breadth, "market_gate": bool(g[v.gate]),
                 "enough_history": bool(self.fund_ok[f][t])}
        d["fires"] = bool(d["below_50d"] and d["fell_5pct_in_10d"] and d["breadth"]
                          and d["market_gate"] and d["enough_history"])
        if t in self.withheld.get(f, ()):
            d["would_fire"], d["fires"] = d["fires"], False
            d["withheld"] = "a price join in the fund's last 10 sessions is flagged as a possible false move"
        return d

    def dollar_volume(self, nm: Name, i: int) -> float:
        if nm.volume is None:
            return 0.0
        lo = max(0, i - DV_WINDOW + 1)
        dv = nm.close[lo:i + 1] * np.asarray(nm.volume[lo:i + 1], float)
        return float(np.nan_to_num(np.nanmedian(dv))) if np.isfinite(dv).any() else 0.0

    def pick(self, f: str, t: int) -> list[tuple[Name, int, float]]:
        cands = [(self.names[s], i) for s, i in self.sig_at[f].get(t, [])]
        ranked = sorted(((nm, i, self.dollar_volume(nm, i)) for nm, i in cands), key=lambda r: -r[2])
        return ranked[:MAX_NAMES]

    def _leg(self, sym: str, dates, cl: list[float], ci, i: int, dv: float | None) -> dict:
        leg = {"symbol": sym, "entry_date": str(dates[i]), "entry_price": round(cl[i], 4)}
        if dv is not None:
            leg["median_dollar_volume_60d"] = round(dv)
        x = swing_exit(cl, i)
        if x is None or ci[x[0]] < 0:
            leg.update(open=True, exit_t=None, last_date=str(dates[-1]), last_close=round(cl[-1], 4),
                       sessions_held=len(cl) - 1 - i, mark_pct=round(100 * (cl[-1] / cl[i] - 1), 2))
            return leg
        j, why = x
        leg.update(open=False, exit_t=int(ci[j]), exit_date=str(dates[j]), exit_price=round(cl[j], 4),
                   exit_reason=why, sessions_held=j - i,
                   ret_pct=100 * (cl[j] / cl[i] - 1 - 2 * COST))
        return leg

    def basket(self, f: str, t: int, v: Variant = TESTED) -> dict:
        if v.instrument == "fund":
            c = self.funds[f]
            ok = np.flatnonzero(np.isfinite(c))
            i = int(np.searchsorted(ok, t))
            legs = [self._leg(f, self.cal[ok], c[ok].tolist(), ok, i, None)]
        else:
            legs = [self._leg(nm.sym, nm.dates, nm.close.tolist(), nm.ci, i, dv) for nm, i, dv in self.pick(f, t)]
        done = all(not leg["open"] for leg in legs)
        b = {"sector": f, "trigger_date": str(self.cal[t]), "t": t, "variant": v.key, "names": legs,
             "open": not done, "exit_t": max(leg["exit_t"] for leg in legs) if done else None}
        if done:
            b["exit_date"] = str(self.cal[b["exit_t"]])
            b["ret_pct"] = float(np.mean([leg["ret_pct"] for leg in legs]))
            b["worst_name_pct"] = float(min(leg["ret_pct"] for leg in legs))
        return b

    def recorded(self, f: str, trigger_date: str, symbols: list[str], v: Variant = TESTED) -> dict | None:
        """A basket already on the published record, re-priced: the names are
        the ones logged, never re-chosen. None when the date is not a session."""
        t = int(np.searchsorted(self.cal, np.datetime64(trigger_date, "D")))
        if t >= len(self.cal) or str(self.cal[t]) != str(trigger_date)[:10]:
            return None
        legs = []
        if v.instrument == "fund":
            return {**self.basket(f, t, v), "recorded": True}
        for s in symbols:
            nm = self.series.get(s)
            i = None if nm is None else np.flatnonzero(nm.ci == t)
            if nm is None or not len(i):
                legs.append({"symbol": s, "entry_date": str(trigger_date)[:10], "open": True, "exit_t": None,
                             "no_bars": True})
                continue
            legs.append(self._leg(s, nm.dates, nm.close.tolist(), nm.ci, int(i[0]), None))
        done = all(not leg["open"] for leg in legs)
        b = {"sector": f, "trigger_date": str(self.cal[t]), "t": t, "variant": v.key, "names": legs,
             "open": not done, "exit_t": max(leg["exit_t"] for leg in legs) if done else None, "recorded": True}
        if done:
            b["exit_date"] = str(self.cal[b["exit_t"]])
            b["ret_pct"] = float(np.mean([leg["ret_pct"] for leg in legs]))
            b["worst_name_pct"] = float(min(leg["ret_pct"] for leg in legs))
        return b

    def control_pct(self, sym: str, hold: int) -> float | None:
        """The name's mean `hold`-session return over its days above the
        200-day average that were not dip days (the study's control), percent."""
        nm = self.series.get(sym)
        if nm is None or hold <= 0 or len(nm.close) <= hold + MIN_BARS:
            return None
        c = nm.close
        sig = self.sig.get(sym, np.zeros(len(c), bool))
        with np.errstate(invalid="ignore"):
            base = (c > roll(c, SW.TREND_WINDOW)) & (np.arange(len(c)) >= MIN_BARS) & ~sig
        f = c[hold:] / c[:-hold] - 1
        m = base[:-hold] & np.isfinite(f) & (np.abs(f) < 1.05)
        return 100 * float(f[m].mean()) if m.any() else None

    # ── the walk ─────────────────────────────────────────────────────────────
    def run(self, start, end=None, v: Variant = TESTED, held: list[dict] | None = None) -> list[dict]:
        """Every basket the rule opens from `start` to `end`, in order, with
        the cool-down applied. `held` are baskets already on the record (from
        the published log): they are not re-decided, they only block their
        sector until the session after their last name's exit."""
        t0 = int(np.searchsorted(self.cal, np.datetime64(start, "D")))
        t1 = len(self.cal) - 1 if end is None else int(np.searchsorted(self.cal, np.datetime64(end, "D"), side="right")) - 1
        free = {f: 0 for f in self.funds}       # first session the sector may trigger again
        blocked = set()
        for b in held or []:
            if b.get("open") or b.get("exit_t") is None:
                blocked.add(b["sector"])
            else:
                free[b["sector"]] = max(free[b["sector"]], int(b["exit_t"]) + 1)
        out = []
        for t in range(t0, t1 + 1):
            for f in self.funds:
                if f in blocked or t < free[f] or not self.facts(f, t, v)["fires"]:
                    continue
                b = self.basket(f, t, v)
                if not b["names"]:
                    continue
                b["facts"] = self.facts(f, t, v)
                out.append(b)
                if b["open"]:
                    blocked.add(f)
                else:
                    free[f] = b["exit_t"] + 1
        return out
