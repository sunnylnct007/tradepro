"""Reported fundamentals as they were known on a given day (FUNDAMENTALS_PIT_V1).

Why this exists (owner, 18 Dec 2026): 45 studies tested price-only timing
rules and none used a fundamental figure, because the only fundamentals the
desk held were today's snapshot. Testing a 2019 price against today's P/E
lets the test see earnings nobody had yet. Every figure here carries the
date it was FILED, and `as_of(day)` uses nothing filed after that day.

Source: the SEC's free XBRL "company facts" file, one per company
(https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json). No key.

What it does with them:
  flows     (sales, net income, operating income, operating cash flow,
            capital spending, diluted EPS) → trailing twelve months:
            the latest year-to-date figure, plus the last full year, minus
            the same year-to-date a year earlier. A full-year figure is used
            as it stands.
  levels    (equity, assets, cash, debt, shares) → the latest balance sheet.
  restated  a period reported twice counts as its most recent filing ON OR
            BEFORE the day asked — what a reader knew then.

What it does not do, said here so no one assumes otherwise:
  * companies label the same thing with different tags; each concept has a
    list tried in order and the tag used is reported. A company using a tag
    outside the list reads as "not found", never as zero;
  * share counts and EPS are as filed, NOT adjusted for later splits — a
    price used with them must be the unadjusted price of the same day, and a
    split between the report and that day has to be handled by the caller;
  * banks and insurers report under different concepts; several figures
    (operating income, capital spending) will be missing for them;
  * a company that has left the SEC's current ticker list cannot be looked
    up by ticker here.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable

VERSION = "FUNDAMENTALS_PIT_V1"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"

# concept → (taxonomy, tags tried in order, unit)
FLOWS: dict[str, tuple[str, tuple[str, ...], str]] = {
    "revenue": ("us-gaap", ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
                            "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueGoodsNet"), "USD"),
    "net_income": ("us-gaap", ("NetIncomeLoss", "ProfitLoss"), "USD"),
    "operating_income": ("us-gaap", ("OperatingIncomeLoss",), "USD"),
    "operating_cash_flow": ("us-gaap", ("NetCashProvidedByUsedInOperatingActivities",
                                        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"), "USD"),
    "capital_spending": ("us-gaap", ("PaymentsToAcquirePropertyPlantAndEquipment",
                                     "PaymentsToAcquireProductiveAssets"), "USD"),
    "eps_diluted": ("us-gaap", ("EarningsPerShareDiluted",), "USD/shares"),
}
LEVELS: dict[str, tuple[str, tuple[str, ...], str]] = {
    "equity": ("us-gaap", ("StockholdersEquity",
                           "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"), "USD"),
    "assets": ("us-gaap", ("Assets",), "USD"),
    "cash": ("us-gaap", ("CashAndCashEquivalentsAtCarryingValue",
                         "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"), "USD"),
    "long_term_debt": ("us-gaap", ("LongTermDebt", "LongTermDebtNoncurrent"), "USD"),
    "shares": ("dei", ("EntityCommonStockSharesOutstanding",), "shares"),
}
YEAR = (350, 380)
STALE_DAYS = 200          # latest period older than this at the day asked: the company has stopped reporting
TOL = 12                  # days of slack when matching period ends (52/53-week years)


def _d(x: Any) -> date:
    return x if isinstance(x, date) else date.fromisoformat(str(x)[:10])


def merged_rows(facts: dict, concept: str) -> tuple[list[dict], list[str]]:
    """All tags of the concept together — a company that changed tag in 2018
    has its history under the old one and its present under the new."""
    tax, tags, unit = (FLOWS | LEVELS)[concept]
    block = (facts.get("facts") or {}).get(tax) or {}
    out, used = [], []
    for rank, tag in enumerate(tags):
        vals = ((block.get(tag) or {}).get("units") or {}).get(unit) or []
        got = [{"start": _d(v["start"]) if v.get("start") else None, "end": _d(v["end"]), "val": float(v["val"]),
                "filed": _d(v["filed"]), "form": v.get("form"), "rank": rank}
               for v in vals if v.get("end") and v.get("filed") and v.get("val") is not None]
        if got:
            used.append(tag)
            out += got
    return out, used


def known(rows: list[dict], day: date) -> dict[tuple, dict]:
    """One value per period, as a reader knew it on `day`: the most recent
    filing on or before it; between tags, the earlier one in the list."""
    best: dict[tuple, dict] = {}
    for r in rows:
        if r["filed"] > day:
            continue
        k = (r["start"], r["end"])
        b = best.get(k)
        if b is None or (r["filed"], -r.get("rank", 0)) > (b["filed"], -b.get("rank", 0)):
            best[k] = r
    return best


def _near(a: date, b: date, tol: int = TOL) -> bool:
    return abs((a - b).days) <= tol


def ttm(rows: list[dict], day: date) -> dict | None:
    """Trailing twelve months of a flow as known on `day`, or None.
    → {value, period_end, known_on, method}."""
    k = {p: r for p, r in known(rows, day).items() if p[0] is not None}
    if not k:
        return None
    end = max(e for _, e in k)
    spans = sorted(((e - s).days, s) for (s, e) in k if e == end and (e - s).days <= YEAR[1])
    if not spans:
        return None
    days, start = spans[-1]                      # the longest: the year-to-date figure
    cur = k[(start, end)]
    if days >= YEAR[0]:
        return {"value": cur["val"], "period_end": end, "known_on": cur["filed"], "method": "full year"}
    full = [r for (s, e), r in k.items() if YEAR[0] <= (e - s).days <= YEAR[1] and _near(e, start - timedelta(days=1))]
    prior = [r for (s, e), r in k.items()
             if _near(s, start - timedelta(days=365)) and _near(e, end - timedelta(days=365))
             and abs((e - s).days - days) <= TOL]
    if not full or not prior:
        return None
    fy, py = max(full, key=lambda r: r["filed"]), max(prior, key=lambda r: r["filed"])
    return {"value": cur["val"] + fy["val"] - py["val"], "period_end": end,
            "known_on": max(cur["filed"], fy["filed"], py["filed"]),
            "method": "year to date + last full year − same year to date a year earlier"}


def level(rows: list[dict], day: date) -> dict | None:
    k = known(rows, day)
    if not k:
        return None
    (_, end), r = max(k.items(), key=lambda kv: (kv[0][1], kv[1]["filed"]))
    return {"value": r["val"], "period_end": end, "known_on": r["filed"]}


def as_of(facts: dict, day: date | str | None = None) -> dict:
    """Every figure as known on `day` (default today). Missing is None with a reason."""
    day = _d(day) if day else date.today()
    out: dict[str, Any] = {"version": VERSION, "as_of": day.isoformat(), "entity": facts.get("entityName"),
                           "figures": {}, "missing": {}, "tags_used": {}}
    for c in FLOWS:
        rows, tags = merged_rows(facts, c)
        v = ttm(rows, day) if rows else None
        out["tags_used"][c] = tags
        if v:
            out["figures"][c] = {**v, "period_end": v["period_end"].isoformat(), "known_on": v["known_on"].isoformat(),
                                 "basis": "trailing twelve months"}
        else:
            out["missing"][c] = ("the company reports no value under any tag tried" if not rows else
                                 "a full trailing year could not be assembled from what was filed by that day")
    for c in LEVELS:
        rows, tags = merged_rows(facts, c)
        v = level(rows, day) if rows else None
        out["tags_used"][c] = tags
        if v:
            out["figures"][c] = {**v, "period_end": v["period_end"].isoformat(), "known_on": v["known_on"].isoformat(),
                                 "basis": "latest balance sheet"}
        else:
            out["missing"][c] = "the company reports no value under any tag tried" if not rows else "nothing filed by that day"
    f = out["figures"]
    if "shares" not in f:
        # Companies with more than one share class report the cover-page count
        # per class, which this file does not carry. The diluted average used
        # for EPS in the latest period is the stand-in, and is labelled.
        block = ((facts.get("facts") or {}).get("us-gaap") or {}).get("WeightedAverageNumberOfDilutedSharesOutstanding") or {}
        rows = [{"start": _d(v["start"]), "end": _d(v["end"]), "val": float(v["val"]), "filed": _d(v["filed"])}
                for v in (block.get("units") or {}).get("shares") or []
                if v.get("start") and v.get("end") and v.get("filed") and v.get("val") is not None]
        k = known(rows, day)
        if k:
            (s0, e0), r0 = max(k.items(), key=lambda kv: (kv[0][1], -(kv[0][1] - kv[0][0]).days))
            f["shares"] = {"value": r0["val"], "period_end": e0.isoformat(), "known_on": r0["filed"].isoformat(),
                           "basis": "diluted average for the latest period (no cover-page count in the file)"}
            out["missing"].pop("shares", None)
    ends = [date.fromisoformat(x["period_end"]) for k, x in f.items() if k in FLOWS]
    out["latest_period_end"] = max(ends).isoformat() if ends else None
    out["last_filing_used"] = max((x["known_on"] for x in f.values()), default=None)
    out["stale"] = bool(not ends or (day - max(ends)).days > STALE_DAYS)

    def val(k):
        return f[k]["value"] if k in f else None
    r: dict[str, float | None] = {}
    r["net_margin_pct"] = _pct(val("net_income"), val("revenue"))
    r["operating_margin_pct"] = _pct(val("operating_income"), val("revenue"))
    r["return_on_equity_pct"] = _pct(val("net_income"), val("equity")) if (val("equity") or 0) > 0 else None
    r["return_on_assets_pct"] = _pct(val("net_income"), val("assets"))
    fcf = (val("operating_cash_flow") - val("capital_spending")) \
        if val("operating_cash_flow") is not None and val("capital_spending") is not None else None
    r["free_cash_flow"] = fcf
    r["debt_to_equity"] = round(val("long_term_debt") / val("equity"), 2) \
        if val("long_term_debt") is not None and (val("equity") or 0) > 0 else None
    out["ratios"] = r
    return out


def _pct(a: float | None, b: float | None) -> float | None:
    return round(a / b * 100, 2) if a is not None and b else None


def valuation(snapshot: dict, price: float | None) -> dict:
    """Price-based ratios. `price` must be the UNADJUSTED close of the day asked."""
    f, r = snapshot.get("figures") or {}, snapshot.get("ratios") or {}
    if not price or price <= 0:
        return {"available": False, "note": "no price for that day"}

    def val(k):
        return f[k]["value"] if k in f else None
    eps, shares = val("eps_diluted"), val("shares")
    cap = price * shares if shares else None
    out = {"available": True, "price": price,
           "pe": round(price / eps, 1) if eps and eps > 0 else None,
           "earnings_yield_pct": round(eps / price * 100, 2) if eps is not None else None,
           "market_value": round(cap, 0) if cap else None,
           "price_to_sales": round(cap / val("revenue"), 2) if cap and val("revenue") else None,
           "price_to_book": round(cap / val("equity"), 2) if cap and (val("equity") or 0) > 0 else None,
           "free_cash_flow_yield_pct": round(r["free_cash_flow"] / cap * 100, 2)
           if cap and r.get("free_cash_flow") is not None else None,
           "note": "share count and EPS are as filed; a split between the report and this day would distort these"}
    if eps is not None and eps <= 0:
        out["pe_note"] = "trailing earnings are negative — no P/E"
    return out


# ── fetching ────────────────────────────────────────────────────────────

def fetch(symbol: str, *, get: Callable[[str], Any] | None = None, cik_for: Callable[[str], str | None] | None = None,
          timeout: float = 30.0) -> tuple[dict | None, str | None]:
    """(company facts, reason when None). Uses the SEC client the events
    calendar already uses (its User-Agent and its ticker list)."""
    from . import catalysts_sec_edgar as E
    cik = (cik_for or E.resolve_cik)(symbol.upper().replace(".", "-"))
    if not cik:
        return None, "not in the SEC's current ticker list (a fund, a foreign listing, or a company no longer listed)"
    data = (get or (lambda u: E._http_get_json(u, timeout=timeout)))(FACTS_URL.format(cik=cik))
    if not isinstance(data, dict) or not data.get("facts"):
        return None, "the SEC returned no reported figures for this company"
    return data, None
