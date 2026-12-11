"""CYCLE_AND_SHORT_HOLD_V1 — two MODEL tests of the owner's 10 Dec 2026 addendum.

Test F: a put spread sold at a red close and closed on the next green close,
against the same spread sold on any day and against holding it to expiry.
Test D4: buying back a mostly-captured call spread on a red close and
reselling on a green one, against holding it.

Rules: strategies/CYCLE_AND_SHORT_HOLD_GATES_V1.md incl. Amendment 1 and 2
(committed before any result). Every option price here is Black–Scholes at the
stock's 20-session volatility, the same volatility in and out: a change in
implied volatility, which is most of the claimed edge, is NOT measured.
Research only. Places nothing.
"""
from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from . import red_green_timing as RG

START, SPLIT, MIN_BARS = RG.START, RG.SPLIT, RG.MIN_BARS
SINGLES = ("MU", "SNDK", "STX", "WDC", "AMD", "NVDA")
CONTROLS = ("SPY", "QQQ", "IWM")
F_LIFE, F_ATR, F_LOW, F_STEPS = 21, 14, 20, 2
STOP_SINGLE, STOP_INDEX = 2.0, 3.0
GREEN_MARGIN = 0.10                    # dollars over the round-trip haircut before the first green close exits
ENTRY_LABELS = ("market", "sector")
EARN_MIN_SESSIONS, EARN_WINDOW = 2, 2
EDGE, T_MIN, MIN_INDEP = 0.01, 2.0, 30
D_EDGE, D_T_MIN, D_PLACEBO = 0.02, 3.0, 0.007      # Amendment 3: the model 'finds' 0.7% of width on random walks
COMM = RG.COMM_PER_LEG                 # dollars a share, each leg, each way
IV_BUMP = 0.02                         # sensitivity only: +2 points at a red entry, −2 at a green exit
D_LIFE, D_CAPTURED, D_MIN_LEFT, D_NEAR = RG.LIFE, 0.25, 5, 0.02
MIN_CAPTURE_SESSIONS = 5


def strike_step(price: float, sym: str) -> float:
    if sym in CONTROLS:
        return 5.0
    return 5.0 if price > 200 else (2.5 if price >= 50 else 1.0)


# ── earnings calendar on a name's own sessions ─────────────────────────────

def earnings_arrays(index: pd.DatetimeIndex, earnings: list[str] | None) -> dict:
    """`to_next`: sessions from each day to the first session on or after the
    next earnings date (inf if none). `pre`: the last close before a date.
    `since`: sessions since the last date on or before the day. `known`: the
    calendar covers the day (from its first date to 100 days past its last)."""
    n = len(index)
    out = {"to_next": np.full(n, np.inf), "pre": np.zeros(n, bool), "since": np.full(n, np.inf),
           "known": np.zeros(n, bool)}
    if not earnings:
        return out
    days = index.values.astype("datetime64[D]")
    ed = np.array(sorted(set(earnings)), dtype="datetime64[D]")
    at = np.searchsorted(days, ed, side="left")              # first session on or after each date
    at = np.unique(at[(at < n) & (ed <= days[-1])])
    pos = np.arange(n)
    nxt = np.searchsorted(at, pos, side="right")
    has = nxt < len(at)
    out["to_next"][has] = at[nxt[has]] - pos[has]
    out["pre"][at[at > 0] - 1] = True
    prev = np.searchsorted(at, pos, side="right") - 1
    hp = prev >= 0
    out["since"][hp] = pos[hp] - at[prev[hp]]
    out["known"] = (days >= ed[0]) & (days <= ed[-1] + np.timedelta64(100, "D"))
    return out


# ── Test F ─────────────────────────────────────────────────────────────────

def f_frame(sym: str, df: pd.DataFrame, labels: pd.Series, earnings: list[str] | None, haircut: float,
            *, stop: float | None = None, hold: bool = False, bump: float = 0.0) -> pd.DataFrame:
    """One row per possible entry close: the spread of the registered shape
    sold at that close and run through the registered exits. `hold=True` is FH
    (stop and earnings exit kept, no green exit). P&L is in shares of width."""
    stop = stop if stop is not None else (STOP_INDEX if sym in CONTROLS else STOP_SINGLE)
    c, h, lo = (df[k].to_numpy(float) for k in ("close", "high", "low"))
    n = len(c)
    pc = np.concatenate([[np.nan], c[:-1]])
    tr = np.nanmax(np.vstack([h - lo, np.abs(h - pc), np.abs(lo - pc)]), axis=0)
    atr = pd.Series(tr).rolling(F_ATR).mean().to_numpy()
    low20 = pd.Series(lo).rolling(F_LOW).min().to_numpy()
    r = c / pc - 1
    vol = pd.Series(r).rolling(20).std().to_numpy() * math.sqrt(252)
    red, green = r < 0, r > 0
    E = earnings_arrays(df.index, earnings)
    lab = labels.reindex(df.index).to_numpy()
    rows = []
    for t in range(MIN_BARS, n - F_LIFE):
        if not (np.isfinite(atr[t]) and np.isfinite(vol[t]) and vol[t] > 0) or E["to_next"][t] < EARN_MIN_SESSIONS:
            continue
        step = strike_step(c[t], sym)
        ks = math.floor(min(c[t] - atr[t], low20[t]) / step + 1e-9) * step
        w = F_STEPS * step
        kl = ks - w
        if kl <= 0:
            continue
        v_in = vol[t] + (bump if red[t] else 0.0)
        credit = float(RG.bs(c[t], ks, v_in, F_LIFE / 252, "P") - RG.bs(c[t], kl, v_in, F_LIFE / 252, "P"))
        if not credit > 0:
            continue
        hc = haircut * credit                                  # dollars, paid on the way in and again on the way out
        greens, saw_green, reason, exit_v, j = 0, False, "expiry", None, 0
        for j in range(1, F_LIFE + 1):
            i = t + j
            if j == F_LIFE:
                exit_v = float(max(ks - c[i], 0) - max(kl - c[i], 0))
                break
            left = (F_LIFE - j) / 252
            v = float(RG.bs(c[i], ks, vol[t], left, "P") - RG.bs(c[i], kl, vol[t], left, "P"))
            if v >= stop * credit:
                reason, exit_v = "stop", v
                break
            if E["pre"][i]:
                reason, exit_v = "earnings", v
                break
            if green[i]:
                greens += 1
                saw_green = True
                if hold:
                    continue
                vg = v if not bump else float(RG.bs(c[i], ks, max(vol[t] - bump, 0.01), left, "P")
                                              - RG.bs(c[i], kl, max(vol[t] - bump, 0.01), left, "P"))
                if greens >= 2 or vg <= credit - (2 * hc + GREEN_MARGIN):
                    reason, exit_v = ("green1" if greens == 1 else "green2"), vg
                    break
        early = reason != "expiry"
        pnl = credit - hc - 2 * COMM - exit_v - ((hc + 2 * COMM) if early else 0.0)
        g5 = bool(green[t + 1: t + 6].any())
        rows.append((df.index[t], sym, t, bool(red[t]), lab[t], pnl / w, (credit - exit_v) / w, credit / w, j, reason,
                     reason == "stop" and not saw_green, not g5, c[t + j] / c[t] - 1,
                     bool(E["known"][t]), bool(E["since"][t] <= EARN_WINDOW)))
    cols = ["date", "name", "pos", "red", "label", "pnl", "pnl_mid", "credit", "days", "reason", "stop_no_green",
            "no_green_5", "stock_ret", "earn_known", "earn_window"]
    return pd.DataFrame(rows, columns=cols).set_index("date")


def _prep(T: pd.DataFrame, col: str) -> pd.DataFrame:
    T = T[T.index >= START].copy()
    T["month"] = T.index.to_period("M")
    months = pd.period_range(T["month"].min(), T["month"].max(), freq="M")
    T["_m"] = T["month"].map({p: i for i, p in enumerate(months)}).astype(int)
    T["dm"] = T[col] - T.groupby("name", sort=False)[col].transform("mean")
    T.attrs["split_m"] = int((months < pd.Period(SPLIT, "M")).sum())
    return T


def _indep(T: pd.DataFrame, mask: np.ndarray, gap: int) -> int:
    total = 0
    for _, pos in T.loc[mask].groupby("name", sort=False)["pos"]:
        last = -10 ** 9
        for p in np.sort(pos.to_numpy()):
            if p - last >= gap:
                total += 1
                last = p
    return total


def _desc(T: pd.DataFrame, m: np.ndarray) -> dict:
    s = T[m]
    if s.empty:
        return {"n": 0}
    return {"n": int(len(s)), "pnl": round(float(s["pnl"].mean()), 4), "pnl_mid": round(float(s["pnl_mid"].mean()), 4),
            "credit": round(float(s["credit"].mean()), 4), "win_rate": round(float((s["pnl"] > 0).mean()), 3),
            "days": round(float(s["days"].mean()), 2), "pnl_per_day": round(float(s["pnl"].sum() / s["days"].sum()), 5),
            "stop_rate": round(float((s["reason"] == "stop").mean()), 3),
            "stop_without_green": round(float(s["stop_no_green"].mean()), 3),
            "no_green_in_5": round(float(s["no_green_5"].mean()), 3),
            "stock_ret": round(float(s["stock_ret"].mean()), 4),
            "exits": {k: int(v) for k, v in s["reason"].value_counts().items()}}


def f_grade(T: pd.DataFrame, TH: pd.DataFrame | None = None) -> dict:
    """F (red close, market or sector move) against F0 (any close) on the same
    names, graded as RED_GREEN_TIMING Amendment 2: each trade against its own
    name's all-day mean, means over trades, delete-one-month jackknife t."""
    T = _prep(T, "pnl")
    allm = np.ones(len(T), bool)
    red = T["red"].to_numpy()
    lab = T["label"].to_numpy()
    f = red & np.isin(lab, ENTRY_LABELS)
    s = RG.contrast(T, "dm", f, allm)
    indep = _indep(T, f, F_LIFE)
    ok = bool(s["diff"] is not None and s["t"] is not None and s["diff"] >= EDGE and s["t"] >= T_MIN
              and (s["h1"] or 0) > 0 and (s["h2"] or 0) > 0 and indep >= MIN_INDEP)
    out = {"F": _desc(T, f), "F0": _desc(T, allm), "F_vs_F0": s, "independent": indep,
           "months": s["months"], "passes_vs_F0": ok,
           "any_red": {**_desc(T, red), "vs_F0": RG.contrast(T, "dm", red, allm)},
           "by_label": {k: {**_desc(T, red & (lab == k)), "vs_F0": RG.contrast(T, "dm", red & (lab == k), allm)}
                        for k in ("market", "sector", "idiosyncratic", "quiet", "unlabelled")},
           "earnings_window": _desc(T, red & T["earn_window"].to_numpy()),
           "earnings_unknown_share": round(float(1 - T.loc[f, "earn_known"].mean()), 3) if f.any() else None,
           "halves": {"2014-2019": _desc(T, f & (T.index < SPLIT)), "2020-": _desc(T, f & (T.index >= SPLIT))},
           "by_name": {k: _desc(T, f & (T["name"].to_numpy() == k)) for k in sorted(T["name"].unique())},
           "model_credit_under_10pct_of_width": round(float((T.loc[f, "credit"] < 0.10).mean()), 3) if f.any() else None}
    if TH is not None:
        TH = _prep(TH, "pnl")
        fh = TH["red"].to_numpy() & np.isin(TH["label"].to_numpy(), ENTRY_LABELS)
        out["FH"] = _desc(TH, fh)
        a, b = out["F"].get("pnl_per_day"), out["FH"].get("pnl_per_day")
        out["beats_FH_per_day"] = bool(a is not None and b is not None and a > b)
    return out


# ── Test D4 ────────────────────────────────────────────────────────────────

def d4_events(sym: str, df: pd.DataFrame, labels: pd.Series, earnings: list[str] | None, haircut: float) -> pd.DataFrame:
    """One row per call spread (opened on a green close) that reached the
    event: the first red close with the spread at or under 25% of its credit
    and at least 5 sessions left. `gain` = CYCLE less HOLD from that close, in
    shares of the original width, after costs; `gain_mid` before them."""
    c = df["close"].to_numpy(float)
    n, L = len(c), D_LIFE
    if n <= L + MIN_BARS:
        return pd.DataFrame()
    pc = np.concatenate([[np.nan], c[:-1]])
    r = c / pc - 1
    dvol = pd.Series(r).rolling(20).std().to_numpy()
    vol = dvol * math.sqrt(252)
    red, green = r < 0, r > 0
    cs = pd.Series(c)
    near = np.zeros(n, bool)
    for k in (20, 50):
        gap = c / cs.rolling(k).mean().to_numpy() - 1
        near |= (gap >= -D_NEAR) & (gap <= 0)
    E = earnings_arrays(df.index, earnings)
    lab = labels.reindex(df.index).to_numpy()
    life_sig = dvol * math.sqrt(L)
    ks, w = c * (1 + RG.SHORT_SIG * life_sig), c * RG.WIDTH_SIG * life_sig
    kl = ks + w
    credit = RG.bs(c, ks, vol, L / 252, "C") - RG.bs(c, kl, vol, L / 252, "C")
    fut = np.full((n, L), np.nan)
    fut[: n - L] = sliding_window_view(c, L + 1)[:, 1:]
    left = (L - np.arange(1, L + 1)) / 252.0
    path = RG.bs(fut, ks[:, None], vol[:, None], left[None, :], "C") - RG.bs(fut, kl[:, None], vol[:, None], left[None, :], "C")
    rows = []
    for t in range(MIN_BARS, n - L):
        if not (green[t] and np.isfinite(credit[t]) and credit[t] > 0 and w[t] > 0) or E["to_next"][t] < EARN_MIN_SESSIONS:
            continue
        pre = np.flatnonzero(E["pre"][t + 1: t + L])
        end = int(pre[0]) + 1 if len(pre) else L                 # sessions from entry to the last close held
        hit = np.flatnonzero(red[t + 1: t + end] & (path[t, : end - 1] <= D_CAPTURED * credit[t])) + 1
        hit = hit[(L - hit) >= D_MIN_LEFT]
        if not len(hit):
            continue
        j = int(hit[0])
        i = t + j
        hc = haircut * credit[t]
        closed_early = end < L
        v_end = float(path[t, end - 1])
        hold = -v_end - ((hc + 2 * COMM) if closed_early else 0.0)
        hold_mid = -v_end
        v_j = float(path[t, j - 1])
        cyc, cyc_mid, resold, itm, wait, resale_mid = -v_j - hc - 2 * COMM, -v_j, False, False, None, 0.0
        for m in range(j + 1, end):
            q = t + m
            if not (green[q] and near[q] and np.isfinite(dvol[q]) and dvol[q] > 0):
                continue
            rem = L - m
            sg = dvol[q] * math.sqrt(rem)
            k2, w2 = c[q] * (1 + RG.SHORT_SIG * sg), c[q] * RG.WIDTH_SIG * sg
            cr2 = float(RG.bs(c[q], k2, vol[q], rem / 252, "C") - RG.bs(c[q], k2 + w2, vol[q], rem / 252, "C"))
            if not cr2 > 0:
                continue
            left2 = (L - end) / 252
            x = c[t + end]
            v2 = float(RG.bs(x, k2, vol[q], left2, "C") - RG.bs(x, k2 + w2, vol[q], left2, "C"))
            hc2 = haircut * cr2
            cyc += cr2 - hc2 - 2 * COMM - v2 - ((hc2 + 2 * COMM) if closed_early else 0.0)
            cyc_mid += cr2 - v2
            resale_mid = cr2 - v2
            resold, itm, wait = True, (not closed_early) and v2 > 0, m - j
            break
        rows.append((df.index[i], sym, i, (cyc - hold) / w[t], (cyc_mid - hold_mid) / w[t], resold, itm, wait,
                     lab[i], bool(E["known"][i]), bool(E["since"][i] <= EARN_WINDOW), v_j / credit[t], L - j,
                     (v_end - v_j) / w[t], resale_mid / w[t]))
    cols = ["date", "name", "pos", "gain", "gain_mid", "resold", "resold_itm", "wait", "label", "earn_known",
            "earn_window", "value_share_of_credit", "sessions_left", "buyback_mid", "resale_mid"]
    return pd.DataFrame(rows, columns=cols).set_index("date")


def mean_stat(T: pd.DataFrame, col: str, mask: np.ndarray) -> dict:
    """Mean over events with a delete-one-month jackknife t (events sharing a
    month are one block) and the two halves."""
    x, mon = T[col].to_numpy(float)[mask], T["_m"].to_numpy()[mask]
    if len(x) == 0:
        return {"n": 0, "months": 0, "mean": None, "t": None, "h1": None, "h2": None}
    nm = int(T["_m"].max()) + 1
    s, k = np.bincount(mon, weights=x, minlength=nm), np.bincount(mon, minlength=nm).astype(float)
    used = np.flatnonzero(k > 0)
    mean = s.sum() / k.sum()
    t = None
    if len(used) > 2:
        with np.errstate(divide="ignore", invalid="ignore"):
            jk = (s.sum() - s[used]) / (k.sum() - k[used])
        jk = jk[np.isfinite(jk)]
        se = math.sqrt((len(jk) - 1) / len(jk) * float(((jk - jk.mean()) ** 2).sum()))
        t = round(float(mean / se), 2) if se > 0 else None
    first = np.arange(nm) < int(T.attrs["split_m"])

    def half(keep):
        return round(float(s[keep].sum() / k[keep].sum()), 4) if k[keep].sum() > 0 else None
    return {"n": int(len(x)), "months": int(len(used)), "mean": round(float(mean), 4), "t": t,
            "h1": half(first), "h2": half(~first)}


def d4_grade(Ev: pd.DataFrame) -> dict:
    T = _prep(Ev, "gain")
    allm = np.ones(len(T), bool)
    s = mean_stat(T, "gain", allm)
    indep = _indep(T, allm, D_LIFE)
    ok = bool(s["mean"] is not None and s["t"] is not None and s["mean"] >= D_EDGE and s["t"] >= D_T_MIN
              and (s["h1"] or 0) > 0 and (s["h2"] or 0) > 0 and indep >= MIN_INDEP)
    lab = T["label"].to_numpy()
    res = T["resold"].to_numpy()
    return {"events": int(len(T)), "names": int(T["name"].nunique()), "independent": indep,
            "gain_after_costs": s, "gain_at_mid": mean_stat(T, "gain_mid", allm), "placebo_gain_at_mid": D_PLACEBO,
            "passes": ok,
            "no_resale_share": round(float(1 - res.mean()), 3),
            "resold_finished_in_the_money_share": round(float(T.loc[res, "resold_itm"].mean()), 3) if res.any() else None,
            "sessions_waited_for_resale": round(float(T.loc[res, "wait"].mean()), 2) if res.any() else None,
            "gain_when_resold": mean_stat(T, "gain", res), "gain_when_not_resold": mean_stat(T, "gain", ~res),
            "by_label": {k: mean_stat(T, "gain", lab == k) for k in ("market", "sector", "idiosyncratic", "quiet", "unlabelled")},
            "earnings_window": mean_stat(T, "gain", T["earn_window"].to_numpy()),
            "earnings_unknown_share": round(float(1 - T["earn_known"].mean()), 3)}


# ── cost haircut from the captured chain store ─────────────────────────────

def _latest_per_day(quotes: list[dict]) -> dict[str, dict]:
    """{capture day: {(right, expiry, strike): quote}}, two-sided only, an IBKR row over a Yahoo one."""
    from .spread_candidates import _two_sided
    out: dict[str, dict] = {}
    for q in quotes:
        if not _two_sided(q) or not q.get("capture_date"):
            continue
        d = str(q["capture_date"])[:10]
        key = (str(q.get("right")).upper(), str(q.get("expiry"))[:10], float(q["strike"]))
        cur = out.setdefault(d, {}).get(key)
        if cur is None or (str(q.get("source") or "").startswith("g3") and not str(cur.get("source") or "").startswith("g3")):
            out[d][key] = q
    return out


def _hair(short: dict, long: dict) -> float | None:
    mid = (float(short["bid"]) + float(short["ask"])) / 2 - (float(long["bid"]) + float(long["ask"])) / 2
    nat = float(short["bid"]) - float(long["ask"])
    return (mid - nat) / mid if mid > 0.01 else None


def haircut_samples(sym: str, quotes: list[dict], df: pd.DataFrame, shape: str) -> list[float]:
    """(mid − natural) ÷ mid, one per captured session, for the spread of the
    tested shape (`F` put spread, `D4` call spread) at the expiry nearest its life."""
    c, h, lo = (df[k] for k in ("close", "high", "low"))
    pc = c.shift(1)
    atr = pd.concat([h - lo, (h - pc).abs(), (lo - pc).abs()], axis=1).max(axis=1).rolling(F_ATR).mean()
    low20, dvol = lo.rolling(F_LOW).min(), c.pct_change().rolling(20).std()
    out = []
    for d, book in sorted(_latest_per_day(quotes).items()):
        ts = pd.Timestamp(d)
        if ts not in df.index or not np.isfinite(atr.get(ts, np.nan)):
            continue
        right = "P" if shape == "F" else "C"
        target = 30 if shape == "F" else 28
        exps = sorted({e for (rt, e, _) in book if rt == right}, key=lambda e: abs((date.fromisoformat(e) - ts.date()).days - target))
        exps = [e for e in exps if 14 <= (date.fromisoformat(e) - ts.date()).days <= 50]
        if not exps:
            continue
        e = exps[0]
        ks = sorted(k for (rt, x, k) in book if rt == right and x == e)
        px = float(c[ts])
        if shape == "F":
            step = strike_step(px, sym)
            ref = min(px - float(atr[ts]), float(low20[ts]))
            shorts = [k for k in ks if k <= ref]
            if not shorts:
                continue
            s = shorts[-1]
            longs = [k for k in ks if k <= s - F_STEPS * step + 1e-9]
            lg = longs[-1] if longs else None
        else:
            sg = float(dvol[ts]) * math.sqrt(D_LIFE)
            shorts = [k for k in ks if k >= px * (1 + RG.SHORT_SIG * sg)]
            if not shorts:
                continue
            s = shorts[0]
            longs = [k for k in ks if k >= s + px * RG.WIDTH_SIG * sg and k > s]
            lg = longs[0] if longs else None
        if lg is None:
            continue
        v = _hair(book[(right, e, s)], book[(right, e, lg)])
        if v is not None:
            out.append(v)
    return out


def measure_haircuts(base: str, token: str, names: list[str], shape: str, bars) -> dict:
    """Per-name median haircut; a name under 5 captured sessions takes the median across names and is flagged."""
    import requests
    hdr = {"Authorization": f"Bearer {token}"} if token else {}
    per: dict[str, dict] = {}
    for s in names:
        df = bars(s)
        try:
            r = requests.get(f"{base.rstrip('/')}/api/options/quotes-daily/{s}", params={"days": 90}, headers=hdr, timeout=90)
            r.raise_for_status()
            xs = haircut_samples(s, (r.json() or {}).get("quotes") or [], df, shape) if df is not None else []
        except Exception as exc:  # noqa: BLE001 — no quotes for this name: it takes the cross-name median, flagged
            xs = []
            per[s] = {"error": str(exc)[:80]}
        per.setdefault(s, {}).update({"sessions": len(xs), "median": round(float(np.median(xs)), 4) if xs else None})
    own = [v["median"] for v in per.values() if v["sessions"] >= MIN_CAPTURE_SESSIONS and v["median"] is not None]
    pooled = round(float(np.median(own)), 4) if own else None
    for v in per.values():
        v["pooled"] = v["sessions"] < MIN_CAPTURE_SESSIONS
        v["used"] = pooled if v["pooled"] else v["median"]
    return {"shape": shape, "pooled_median": pooled, "names": per}


# ── I/O ────────────────────────────────────────────────────────────────────

def earnings_for(sym: str, api_base: str | None) -> list[str]:
    """The API's calendar joined with the stored yfinance earnings history (from Sep 2020)."""
    from . import research_store
    hist = (research_store.load("earnings_history.json") or {}).get(sym) or []
    return sorted({str(x)[:10] for x in hist} | set(RG._earnings(api_base, sym)))


def _labels(sym: str, df: pd.DataFrame, get) -> pd.Series:
    from .sector_rs import sector_etf_for
    spy = get("SPY")
    ref_sym = None if sym == "SPY" else ("SPY" if sym in RG.FUNDS else sector_etf_for(sym)[0])
    ref = get(ref_sym) if ref_sym else None
    c = df["close"]
    r = c.pct_change()
    sc = ref["close"].reindex(c.index) if ref is not None else pd.Series(np.nan, index=c.index)
    sr, pr = sc.pct_change(fill_method=None), spy["close"].reindex(c.index).pct_change(fill_method=None)
    beta = {k: r.rolling(60).cov(x) / x.rolling(60).var() for k, x in (("sec", sr), ("spy", pr))}
    sig = RG.atr_pct(df)
    sig_sec = RG.atr_pct(ref).reindex(c.index) if ref is not None else pd.Series(np.nan, index=c.index)
    return RG.move_labels(r, sig, sr.fillna(0.0), sig_sec.fillna(np.inf), beta["sec"].fillna(0.0),
                          pr.fillna(0.0), beta["spy"].fillna(0.0))


def run_f(api_base: str | None, haircuts: dict[str, float]) -> dict:
    cache: dict = {}

    def get(s):
        if s not in cache:
            cache[s] = RG._bars(s)
        return cache[s]
    out: dict = {"short_history": {}, "skipped": []}
    for group, names in (("singles", SINGLES), ("controls", CONTROLS)):
        runs: dict[str, list] = {k: [] for k in ("F", "FH", "stop3", "bump", "mid")}
        for s in names:
            df = get(s)
            if df is None:
                out["skipped"].append(s)
                continue
            if len(df) < 2000:
                out["short_history"][s] = f"{len(df)} sessions from {df.index[0].date()}"
            lab, ed, hc = _labels(s, df, get), earnings_for(s, api_base), haircuts[s]
            runs["F"].append(f_frame(s, df, lab, ed, hc))
            runs["FH"].append(f_frame(s, df, lab, ed, hc, hold=True))
            runs["bump"].append(f_frame(s, df, lab, ed, hc, bump=IV_BUMP))
            if group == "singles":
                runs["stop3"].append(f_frame(s, df, lab, ed, hc, stop=STOP_INDEX))
        cat = {k: pd.concat(v) for k, v in runs.items() if v}
        g = f_grade(cat["F"], cat["FH"])
        g["sensitivity_iv_2_points_not_graded"] = {k: f_grade(cat["bump"])[k] for k in ("F", "F0", "F_vs_F0")}
        if "stop3" in cat:
            g["stop_3x_on_single_names"] = {k: f_grade(cat["stop3"])[k] for k in ("F", "F0", "F_vs_F0")}
        out[group] = g
    return out


def run_d4(api_base: str | None, haircuts: dict[str, float], names: list[str]) -> dict:
    cache: dict = {}

    def get(s):
        if s not in cache:
            cache[s] = RG._bars(s)
        return cache[s]
    evs, skipped = [], []
    for s in names:
        df = get(s)
        if df is None:
            skipped.append(s)
            continue
        ed = [] if s in RG.FUNDS else earnings_for(s, api_base)
        evs.append(d4_events(s, df, _labels(s, df, get), ed, haircuts[s]))
    out = d4_grade(pd.concat([e for e in evs if len(e)]))
    out["skipped_no_bars"] = skipped
    return out


def run(api_base: str, token: str = "") -> dict:
    from .spread_candidates import universe
    f_names = list(SINGLES + CONTROLS)
    d_names = sorted(set(universe()[0]) | set(RG.FUNDS))
    hf = measure_haircuts(api_base, token, f_names, "F", RG._bars)
    hd = measure_haircuts(api_base, token, d_names, "D4", RG._bars)
    out = {"model_result": True, "start": START, "split": SPLIT,
           "haircut_F": hf, "haircut_D4": {"pooled_median": hd["pooled_median"],
                                           "names_with_own_haircut": sum(not v["pooled"] for v in hd["names"].values()),
                                           "names": hd["names"]}}
    if hf["pooled_median"] is None or hd["pooled_median"] is None:
        out["error"] = "no captured quotes of the tested shape: the haircut cannot be measured, so nothing was run"
        return out
    # Amendment 2: full measured haircut is graded; half and mid are shown beside it and cannot pass
    for tag, scale in (("", 1.0), ("_half_haircut", 0.5), ("_mid", 0.0)):
        out["test_F" + tag] = run_f(api_base, {k: v["used"] * scale for k, v in hf["names"].items()})
        out["test_D4" + tag] = run_d4(api_base, {k: v["used"] * scale for k, v in hd["names"].items()}, d_names)
    return out


if __name__ == "__main__":
    import json
    import os
    import sys
    res = run(os.environ["TRADEPRO_API_URL"], os.environ.get("TRADEPRO_API_TOKEN", ""))
    if len(sys.argv) > 1:
        open(sys.argv[1], "w").write(json.dumps(res, indent=1, default=str) + "\n")
    print(json.dumps({k: v for k, v in res.items() if k.startswith("haircut")}, default=str)[:600])
