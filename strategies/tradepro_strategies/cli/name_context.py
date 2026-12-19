"""What do we actually know about THIS name? — decision support, not a system.

WHY THIS EXISTS
---------------
Owner, 28 Aug 2026: *"I am manually doing swing trading on MU and making money
but technically that is not a right one"* and *"market condition, sector
condition, fundamental — so many things are there"*.

Both are correct, and no screen served either. The Swing rule is price-only: a
2.5-sigma drop above the 200-day mean, nothing else. It fires on MU about ONCE
A YEAR (14 signals in 16 years, +6.18%/trade). Someone trading MU actively is
not running that strategy, and quoting the rule's backtest as evidence for
their trading was a category error.

This is the opposite of the screen. It does not rank, score or recommend. It
states what is known about one name, what is NOT known, and where the rule
stands — so the judgement stays with the owner and has the context behind it.

WHAT IT REFUSES TO DO
---------------------
No verdict, no conviction score, no BUY/SELL. Every line is a measurement or an
explicit gap. A tool that scores a name invites the score to be trusted.

WHAT IS MISSING, PRINTED ON EVERY RUN
-------------------------------------
No fundamentals feed and no sector feed exist in this repo. Relative strength
versus SPY is a PROXY for market fit, not a sector read. Earnings history is
effectively post-2020. A blank space reads as "fine", so the gaps are named.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import statistics as st

BASE = os.path.expanduser("~/.tradepro/bar_cache/us_etf")
FUND_PATH = os.path.expanduser("~/.tradepro/research/fundamentals.json")


def _load(sym: str):
    """Delegates to the ONE loader (was a byte-identical copy of
    build_universe._load with BASE_DIR renamed to BASE)."""
    from ..daily_bars import load_daily
    return load_daily(sym)


def _earnings(sym: str, today: str) -> dict:
    """Last and next report from the central earnings store (raw rows, so the
    reading is the same one the desk verdict rows show)."""
    from ..desk_verdict import earnings_dates
    try:
        import requests

        from ..news import _api_base_and_token
        base, token = _api_base_and_token()
        r = requests.get(f"{base.rstrip('/')}/api/earnings-calendar/{sym.upper()}", params={"back": 200, "ahead": 200},
                         headers={"Authorization": f"Bearer {token}"} if token else {}, timeout=15)
        r.raise_for_status()
        rows = r.json().get("events") or []
    except Exception:  # noqa: BLE001 — said as NOT READ, never as "none"
        rows = None
    return earnings_dates(rows, today)


def _sma(c, i, n):
    return sum(c[i - n + 1:i + 1]) / n


def _rule_history(c, h, l, o, d):
    """How has the rule ACTUALLY done on this name — the per-name record."""
    from ..signals.mean_reversion import (entry_signal, BB_WINDOW, STOP_PCT,
                                          MAX_HOLD, MIN_BARS)
    out = []
    i = MIN_BARS
    while i < len(c) - 1:
        if not entry_signal(c, i):
            i += 1
            continue
        entry = c[i]; stop = entry * (1 - STOP_PCT); res = None
        for j in range(i + 1, min(len(c), i + MAX_HOLD + 1)):
            tgt = _sma(c, j, BB_WINDOW)
            hs, ht = l[j] <= stop, h[j] >= tgt
            if hs and ht: res = (100 * (min(stop, o[j]) / entry - 1), j - i); break
            if ht:        res = (100 * (max(tgt, o[j]) / entry - 1), j - i); break
            if hs:        res = (100 * (min(stop, o[j]) / entry - 1), j - i); break
        if res is None:
            j = min(len(c) - 1, i + MAX_HOLD)
            res = (100 * (c[j] / entry - 1), j - i)
        out.append((d[i], res[0]))
        i += max(1, res[1]) + 1
    return out


def describe(sym: str, spy) -> None:
    from ..signals.mean_reversion import (SIGMA, BB_WINDOW, TREND_WINDOW,
                                          MIN_BARS, entry_signal,
                                          target_price, stop_price)
    print(f"\n{'=' * 68}\n{sym}")
    df = _load(sym)
    if df is None:
        print("  NO BARS AT ALL. Nothing here can be judged — not a weak read,")
        print("  an absent one. Harvest it before trading it.")
        return

    c = df["close"].tolist(); h = df["high"].tolist()
    l = df["low"].tolist(); o = df["open"].tolist()
    d = [str(x)[:10] for x in df.index]

    # ── 1. CAN WE JUDGE IT AT ALL ────────────────────────────────────────
    # This block exists because of SNDK: 383 bars from Feb 2025, never a
    # signal, and the owner tried to trade it. Nothing on screen said the
    # name was unjudgeable — it just looked quiet.
    yrs = len(c) / 252
    print(f"  history      {d[0]} → {d[-1]}   {len(c)} bars (~{yrs:.1f}y)")

    # STALENESS. NBIS came back from the yfinance fallback with its last bar a
    # MONTH old, and every line below would still have been printed as though
    # it described today. A month-old close quoted as current is worse than no
    # answer: it is an answer you would act on.
    import datetime as _dt
    _age = (_dt.date.today() - _dt.date.fromisoformat(d[-1])).days
    if _age > 5:
        print(f"  ✗ STALE — last bar is {_age} days old. Everything below describes")
        print(f"    {d[-1]}, NOT today. Re-harvest before acting on any of it.")
    if len(c) < MIN_BARS:
        print(f"  ✗ UNJUDGEABLE — the rule needs {MIN_BARS} bars for its 200-day floor.")
        print("    No signal here means 'cannot say', NOT 'no opportunity'.")
        return
    # Clearing MIN_BARS is not the same as being judgeable. SNDK has 383 bars:
    # enough to COMPUTE a 200-day mean, but the mean is then built from nearly
    # the whole record, and there is no independent history left to judge the
    # rule's behaviour on the name. The owner traded it and nothing on screen
    # said the silence meant "cannot say" rather than "no opportunity".
    if yrs < 3:
        print(f"  ⚠ THIN — {yrs:.1f}y of history. The 200-day floor consumes most of it,")
        print("    so the rule has had almost no independent record here. Silence from")
        print("    this name means CANNOT SAY, not 'no opportunity'.")
    if d[0] > "2020-02-01":
        print("  ⚠ never traded through 2020 — no crash in this name's record.")

    # ── 2. WHERE THE RULE STANDS ─────────────────────────────────────────
    i = len(c) - 1
    w = c[i - BB_WINDOW + 1:i + 1]
    m = sum(w) / len(w); sd = st.pstdev(w)
    sig = (m - c[i]) / sd if sd > 0 else 0.0
    s200 = _sma(c, i, TREND_WINDOW)
    fires = entry_signal(c, i)
    print(f"\n  RULE ({d[i]} close {c[i]:.2f})")
    # Sign convention: sigma is measured as (mean - close)/sd, so a NEGATIVE
    # value means the close sits ABOVE the mean. Printing "-0.28σ below the
    # mean" for a name trading above it is the kind of line that gets read
    # backwards at speed, so the word is chosen from the sign.
    where = "below" if sig >= 0 else "ABOVE"
    print(f"    {abs(sig):.2f}σ {where} the 20-day mean {m:.2f}   (fires at {SIGMA}σ below)")
    print(f"    200-SMA {s200:.2f} — {'ABOVE' if c[i] > s200 else 'BELOW (trend floor blocks)'}")
    if fires:
        print(f"    ✓ FIRES — target {target_price(c, i):.2f}  stop {stop_price(c, i):.2f}")
    else:
        need = m - SIGMA * sd
        print(f"    · does not fire — would need a close near {need:.2f} "
              f"({100 * (need / c[i] - 1):+.1f}% from here)")

    # ── 3. THE PER-NAME RECORD ───────────────────────────────────────────
    hist = _rule_history(c, h, l, o, d)
    if hist:
        v = [x[1] for x in hist]
        print(f"\n  THIS NAME'S RULE RECORD   {len(v)} signals over ~{yrs:.0f}y "
              f"(~{len(v) / max(yrs, 0.1):.1f}/yr)")
        print(f"    win {100 * sum(1 for x in v if x > 0) / len(v):.0f}%   "
              f"mean {sum(v) / len(v):+.2f}%   best {max(v):+.1f}%   worst {min(v):+.1f}%")
        print("    last: " + ", ".join(f"{dt} {r:+.1f}%" for dt, r in hist[-4:]))
        if len(v) < 10:
            print(f"    ⚠ {len(v)} signals is a small sample — treat the average loosely.")
    else:
        print("\n  THIS NAME'S RULE RECORD   never fired in the whole record.")

    # ── 4. MARKET FIT (proxy, and labelled as one) ───────────────────────
    if spy is not None:
        sc, sd_ = spy
        smkt = "RISK-ON (SPY above its 200-day)" if sc[-1] > _sma(sc, len(sc) - 1, TREND_WINDOW) \
            else "RISK-OFF (SPY BELOW its 200-day)"
        print(f"\n  MARKET       {smkt}")
        n = min(63, len(c) - 1, len(sc) - 1)
        if n > 20:
            rs = (c[-1] / c[-1 - n] - 1) - (sc[-1] / sc[-1 - n] - 1)
            print(f"    vs SPY over {n} sessions: {100 * rs:+.1f}pt "
                  f"({'outperforming' if rs > 0 else 'lagging'})")
            print("    NOTE: relative strength is a PROXY. There is no sector feed here,")
            print("    so this cannot tell you whether the SECTOR or the name is moving.")

    # ── 5. EARNINGS ──────────────────────────────────────────────────────
    # Measured 28 Aug (EARNINGS_BOUNCE_GATES_V1, commit 512f5af): signals near
    # an earnings event won 59.3% versus 69.6% otherwise. An earnings drop is
    # information; the rule buys noise. So this is a stand-aside flag.
    # 19 Dec 2026: this read a file on the laptop (~/.tradepro/research/
    # earnings_history.json) that no server has, so every name answered "none
    # held" — ACN the day after it reported. It now reads the central earnings
    # store, the one the pre-trade check and the events calendar use.
    today = d[-1]
    e = _earnings(sym, today)
    print("\n  EARNINGS")
    if not e.get("held"):
        print(f"    {e.get('note')} — proximity CANNOT be checked.")
    else:
        import datetime as _dt
        last, nxt = e.get("last"), e.get("next")
        print(f"    last reported {last or 'unknown'}   next {nxt or 'unknown'}"
              + ("  (ESTIMATE: no date on the calendar yet)" if e.get("next_estimated") else ""))
        if last:
            gap = (_dt.date.fromisoformat(today) - _dt.date.fromisoformat(last)).days
            if gap <= 5:
                print(f"    ⚠ reported {gap}d ago — measured: signals near earnings win 59% vs 70%.")
                print("      An earnings drop is information, not noise. Stand aside.")
        if nxt:
            gap = (_dt.date.fromisoformat(nxt) - _dt.date.fromisoformat(today)).days
            if gap <= 10:
                print(f"    ⚠ reports in {gap}d{' (estimated date)' if e.get('next_estimated') else ''} — a hold opened now runs into the print.")

    # ── FUNDAMENTALS (current snapshot) ──────────────────────────────────
    #
    # Owner, 29 Aug: "for fundamental we just need latest data. can understand u
    # want this for running backtest." Exactly right, and it corrected my
    # priority. A CURRENT P/E is useless for a backtest -- stamping today's
    # figure on a 2023 event is look-ahead -- but it is precisely what a human
    # deciding TODAY needs, and this screen exists for the human.
    #
    # Shown as numbers, never scored. No composite, no grade, no "quality:
    # GOOD". A score invites itself to be trusted and this tool does not have
    # the evidence to earn that.
    try:
        fnd = json.load(open(FUND_PATH)).get(sym) or {}
    except Exception:
        fnd = {}
    info = fnd.get("info") or {}
    ann = {k: v for k, v in (fnd.get("annual_eps") or {}).items() if v is not None}
    print("\n  FUNDAMENTALS (snapshot, fetched with the last harvest)")
    if not info or all(info.get(k) is None for k in
                       ("trailingPE", "forwardPE", "priceToBook", "returnOnEquity")):
        print("    none held — ETFs carry none by construction; a single name")
        print("    missing here means the harvest has not reached it.")
    else:
        def _f(k, fmt="{:.2f}", pct=False):
            v = info.get(k)
            if v is None:
                return "n/a"
            try:
                return fmt.format(v * 100 if pct else v) + ("%" if pct else "")
            except Exception:
                return str(v)
        print(f"    P/E  trailing {_f('trailingPE'):<9} forward {_f('forwardPE'):<9}"
              f" P/B {_f('priceToBook')}")
        print(f"    ROE  {_f('returnOnEquity', '{:.1f}', True):<14}"
              f"margin {_f('profitMargins', '{:.1f}', True):<12}"
              f"debt/eq {_f('debtToEquity')}")
        if len(ann) >= 2:
            ks = sorted(ann)
            trend = " → ".join(f"{k[:4]} {ann[k]:.2f}" for k in ks[-4:])
            print(f"    EPS  {trend}")
            if ann[ks[-1]] > ann[ks[-2]]:
                print("         latest reported year GREW on the prior one")
            else:
                print("         latest reported year FELL against the prior one")

    print("\n  NOT KNOWN HERE: sector (no feed), analyst revisions, guidance,")
    print("  and the fundamentals above are a CURRENT snapshot — they describe the")
    print("  company today, not what was known on any past date.")


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Context for names YOU pick. States what is known and what is not.")
    ap.add_argument("symbols", nargs="+")
    args = ap.parse_args()
    sdf = _load("SPY")
    spy = (sdf["close"].tolist(), None) if sdf is not None else None
    for s in args.symbols:
        describe(s.strip().upper(), spy)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
