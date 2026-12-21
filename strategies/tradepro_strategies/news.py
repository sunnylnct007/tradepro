"""Per-symbol news headlines (no sentiment scoring — that's Phase 6).

Source order (NEWS_IBKR_V1, 20 Dec 2026): IBKR through the TradePro API,
then Finnhub, then Yahoo. See read_news().

The Yahoo reader pulls from Yahoo's news feed via yfinance.Ticker.news. Returns the
most recent N items so a user can see *what's been said* about a
symbol alongside the rule-based verdict, without the system pretending
to interpret the news.

Each item:
- title       — headline
- publisher   — Reuters / Yahoo Finance / Bloomberg / etc.
- link        — URL to the source article
- published   — ISO timestamp
- thumbnail   — small preview image URL (best-effort)

Schema diverges across yfinance versions — newer versions wrap
everything under `content.{title,clickThroughUrl,...}`. We try both
shapes and surface whatever is present.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


@dataclass
class NewsItem:
    title: str
    publisher: str | None
    link: str | None
    published_at: str | None
    thumbnail: str | None
    # NEWS_IBKR_V1: which feed served the headline (ibkr | finnhub | yahoo),
    # IBKR's item id and its source code (DJ-N, REUTERS, BZ...).
    id: str | None = None
    source_code: str | None = None
    feed: str | None = None

    @property
    def source_label(self) -> str | None:
        """What the desk shows: "IBKR · Dow Jones", "Finnhub", "Yahoo"."""
        if self.feed == "ibkr":
            return "IBKR · " + (self.publisher or self.source_code or "source not named")
        return FEED_NAMES.get(self.feed or "")

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "publisher": self.publisher,
            "link": self.link,
            "published_at": self.published_at,
            "thumbnail": self.thumbnail,
            "id": self.id,
            "source_code": self.source_code,
            "feed": self.feed,
            "source_label": self.source_label,
        }


FEED_NAMES = {"ibkr": "IBKR", "finnhub": "Finnhub", "yahoo": "Yahoo"}


def _epoch_to_iso(epoch) -> str | None:
    if epoch is None:
        return None
    try:
        return datetime.fromtimestamp(int(epoch), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _from_legacy(raw: dict) -> NewsItem | None:
    title = raw.get("title")
    if not title:
        return None
    thumb = None
    th = raw.get("thumbnail") or {}
    res = th.get("resolutions") or [] if isinstance(th, dict) else []
    if res:
        thumb = res[0].get("url")
    return NewsItem(
        title=title,
        publisher=raw.get("publisher"),
        link=raw.get("link"),
        published_at=_epoch_to_iso(raw.get("providerPublishTime")),
        thumbnail=thumb,
    )


def _from_modern(raw: dict) -> NewsItem | None:
    """Newer yfinance shape: items are { id, content: { title, ... } }."""
    content = raw.get("content") or {}
    title = content.get("title")
    if not title:
        return None
    provider = (content.get("provider") or {}).get("displayName")
    click = content.get("clickThroughUrl") or {}
    link = click.get("url") if isinstance(click, dict) else None
    if not link:
        link = (content.get("canonicalUrl") or {}).get("url") if isinstance(content.get("canonicalUrl"), dict) else None
    published = content.get("pubDate") or content.get("displayTime")
    # pubDate may be ISO already; pass-through if so, else try epoch.
    if isinstance(published, str) and "T" in published:
        published_at = published
    else:
        published_at = _epoch_to_iso(published)
    thumb = None
    th = content.get("thumbnail") or {}
    if isinstance(th, dict):
        res = th.get("resolutions") or []
        if res:
            thumb = res[0].get("url")
    return NewsItem(
        title=title,
        publisher=provider,
        link=link,
        published_at=published_at,
        thumbnail=thumb,
    )


# ETF → benchmark / theme-proxy used as a news fallback when Yahoo
# returns nothing for the ETF itself. Index ETFs like VUKE/ISF
# (FTSE 100) have no fund-level news but the index they track
# generates plenty of it. Mapping is conservative — only includes
# symbols where the fallback's news is genuinely relevant to the ETF
# (S&P 500 trackers → ^GSPC). Niche / multi-region ETFs without a
# clean proxy stay un-mapped and just show empty news, which is
# honest. Bug #13.
NEWS_FALLBACK: dict[str, str] = {
    # UK FTSE 100 trackers
    "VUKE.L": "^FTSE", "ISF.L": "^FTSE", "IUKD.L": "^FTSE",
    # UK FTSE 250
    "VMID.L": "^FTMC",
    # S&P 500 trackers (LSE-listed)
    "VUSA.L": "^GSPC", "CSPX.L": "^GSPC",
    # MSCI World trackers — US dominates the index so S&P-500 news is
    # the most relevant proxy
    "VWRP.L": "^GSPC", "VWRL.L": "^GSPC", "SWDA.L": "^GSPC",
    "HMWO.L": "^GSPC", "SWLD.L": "^GSPC",
    # US S&P 500
    "VOO": "^GSPC", "IVV": "^GSPC", "VTI": "^GSPC", "SCHD": "^GSPC",
    # Nasdaq 100
    "QQQ": "^IXIC",
    # Russell 2000
    "IWM": "^RUT",
    # Europe
    "VEUR.L": "^STOXX",
    # Japan
    "VJPN.L": "^N225",
    # Gold
    "IGLN.L": "GC=F", "GLD": "GC=F",
    # UK Gilts → US Treasuries proxy (different curves, but bond-market
    # tone tends to correlate; better than nothing)
    "IGLT.L": "TLT",
    # Clean energy thematic — INRG.L (UK) → ICLN (US) tracks the same
    # theme with deeper news coverage
    "INRG.L": "ICLN",
}


def _fetch_yahoo(
    symbol: str,
    limit: int = 8,
    max_age_days: int = 14,
) -> tuple[list[NewsItem], str | None]:
    """Yahoo headlines and, when the read failed, why.

    Yahoo's `Ticker.news` returns whatever is in its store, in no
    particular order, with no freshness guarantee — users reported
    seeing 55-day-old items rendered as if current. To compensate:
      * over-fetch (3× limit) so we have headroom after filtering,
      * drop items older than `max_age_days` (default 14d),
      * sort newest-first,
      * trim to `limit`.

    Items with no `published_at` are kept and treated as recent
    (Yahoo's older shape sometimes omits the timestamp; dropping them
    would empty the news list for those symbols).
    """
    try:
        import yfinance as yf
    except ImportError:
        return [], "yahoo: yfinance not installed"
    try:
        items = yf.Ticker(symbol).news or []
    except Exception as exc:  # noqa: BLE001
        return [], f"yahoo: {type(exc).__name__}: {str(exc).strip('* ')[:80]}"

    parsed: list[NewsItem] = []
    # Over-fetch — yfinance ignores extra so this is a no-op when the
    # store has fewer than 3*limit items, but on liquid names it gives
    # us a wider candidate pool to drop old items from.
    for raw in items[: max(limit * 3, limit)]:
        if not isinstance(raw, dict):
            continue
        item = _from_modern(raw) if "content" in raw else None
        if item is None:
            item = _from_legacy(raw)
        if item is not None:
            parsed.append(item)

    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)

    def _ts(item: NewsItem) -> datetime | None:
        if not item.published_at:
            return None
        try:
            ts = datetime.fromisoformat(item.published_at.replace("Z", "+00:00"))
            return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            return None

    fresh: list[tuple[NewsItem, datetime | None]] = []
    for item in parsed:
        ts = _ts(item)
        if ts is None or ts >= cutoff:
            fresh.append((item, ts))

    # Sort: timestamped items newest-first, untimestamped items last.
    # `datetime.min` sorts oldest, so we use (-ts.timestamp(), 0) for
    # timestamped and (inf, 1) for untimestamped to keep them at the
    # tail without losing them entirely.
    fresh.sort(key=lambda pair: (
        -(pair[1].timestamp() if pair[1] else float("-inf")),
        0 if pair[1] else 1,
    ))
    return [item for item, _ in fresh[:limit]], None


# ── one read, every source, and the reason when it comes back empty ─────
# 20 Nov 2026, the worst AI sell-off week of the year: the desk's news read
# returned ZERO headlines for NVDA, AMD and SPY. Yahoo answered "currently
# down"; the Finnhub fallback needed a key the Mac never had; both failures
# were swallowed into [], which every caller rendered as a quiet tape and the
# sentiment scorer read as "nothing material". A read that FAILED is not "no
# news" — it now says which source failed and why, and the backend (which holds
# the Finnhub key in AWS) is the second source wherever this runs.

@dataclass
class NewsRead:
    items: list[NewsItem]
    source: str | None
    errors: list[str]
    gateway_note: str | None = None

    @property
    def failed(self) -> bool:
        """Nothing came back AND at least one source could not be read."""
        return not self.items and bool(self.errors)

    @property
    def note(self) -> str | None:
        """Says so when IBKR, the main source, failed and another feed filled in."""
        if self.gateway_note:
            return self.gateway_note
        ibkr = next((e for e in self.errors if e.startswith("ibkr")), None)
        if ibkr and self.items and self.source != "ibkr":
            return f"IBKR news could not be read ({ibkr[:140]}); headlines are from {FEED_NAMES.get(self.source or '', self.source)}"
        return None

    @property
    def label(self) -> str | None:
        """Source line for the desk: the feed, and for IBKR its providers."""
        if not self.items:
            return None
        if self.source != "ibkr":
            return FEED_NAMES.get(self.source or "", self.source)
        names: list[str] = []
        for i in self.items:
            n = i.publisher or i.source_code
            if n and n not in names and i.feed in (None, "ibkr"):
                names.append(n)
        own = "IBKR · " + ", ".join(names[:4]) + (" and others" if len(names) > 4 else "") if names else "IBKR"
        others = [FEED_NAMES.get(f, f) for f in dict.fromkeys(i.feed for i in self.items) if f not in (None, "ibkr")]
        return own + "".join(f" + {o}" for o in others)

    def to_dict(self) -> dict:
        return {"source": self.source, "label": self.label, "note": self.note, "errors": self.errors,
                "failed": self.failed, "count": len(self.items)}


def _ibkr(symbol: str, limit: int, max_age_days: int) -> tuple[list[NewsItem], str | None]:
    """IBKR headlines through the TradePro API (NEWS_IBKR_V1), the same feed
    the owner reads on screen. The API holds the one IBKR session; every IBKR
    call stays in IBKRClient.cs. A failed read returns the reason."""
    sym = (symbol or "").strip().upper()
    _GATEWAY_READ.pop(sym, None)
    if not sym or any(c in sym for c in "^=/") or sym.endswith(".L"):
        return [], None          # a Yahoo-style index or London ticker: not asked of IBKR's US lookup
    try:
        import requests
        from urllib.parse import quote

        base, token = _api_base_and_token()
        r = requests.get(f"{base.rstrip('/')}/api/integrations/ibkr/news/{quote(sym)}",
                         params={"limit": max(1, min(limit, 100))},
                         headers={"Authorization": f"Bearer {token}"} if token else {},
                         timeout=30)
        if r.status_code != 200:
            return [], f"ibkr via api: HTTP {r.status_code}"
        d = r.json()
        if not d.get("ok"):
            return [], f"ibkr: {d.get('reason') or 'failed with no reason given'}"
        cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat()
        out = []
        for row in d.get("items") or []:
            at = row.get("publishedAt")
            if not row.get("headline") or (at and str(at) < cutoff[:19]):
                continue
            out.append(NewsItem(title=row["headline"], publisher=row.get("provider") or row.get("sourceCode"),
                                link=row.get("link"), published_at=at, thumbnail=None,
                                id=row.get("id"), source_code=row.get("sourceCode"), feed="ibkr"))
        if d.get("route") == "gateway" and d.get("readAtUtc"):
            # Read over the Gateway before the open and stored: nothing after
            # that time is in it. read_news fills the gap from the next feed.
            _GATEWAY_READ[sym] = str(d["readAtUtc"])
        return out[:limit], None
    except Exception as exc:  # noqa: BLE001
        return [], f"ibkr via api: {type(exc).__name__}: {str(exc)[:120]}"


# symbol -> when its stored Gateway headlines were read (set by _ibkr).
_GATEWAY_READ: dict[str, str] = {}


def _hhmm(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone.utc).strftime("%d %b %H:%M UTC")
    except Exception:  # noqa: BLE001
        return iso


def _later_than_gateway(symbol: str, items: list[NewsItem], read_at: str, limit: int,
                        max_age_days: int) -> tuple[list[NewsItem], str, list[str]]:
    """IBKR headlines stop at the Gateway read. Add what Finnhub has since, and
    say which is which. Returns (items newest first, note, errors)."""
    try:
        cut = datetime.fromisoformat(read_at.replace("Z", "+00:00"))
    except Exception:  # noqa: BLE001
        return items, f"IBKR headlines were read over the Gateway at an unreadable time ({read_at})", []
    later, err = _finnhub(symbol, limit, max_age_days)
    fresh = [i for i in later if (_when(i) or cut) > cut]
    for i in fresh:
        if i.feed is None:
            i.feed = "finnhub"
    note = f"IBKR headlines as read over the Gateway at {_hhmm(read_at)}"
    if err:
        note += f"; anything later could not be read ({err[:100]})"
    elif fresh:
        note += f"; {len(fresh)} later headline{'s' if len(fresh) != 1 else ''} from Finnhub"
    else:
        note += "; Finnhub has nothing later"
    merged = sorted(fresh + items, key=lambda i: _when(i) or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return merged[:limit], note, [err] if err else []


DEDUPE_WINDOW_MINUTES = 10


def _when(item: NewsItem) -> datetime | None:
    try:
        ts = datetime.fromisoformat(str(item.published_at).replace("Z", "+00:00"))
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


def dedupe(items: list[NewsItem], window_minutes: int = DEDUPE_WINDOW_MINUTES) -> list[NewsItem]:
    """One row per story: the same headline (letters and digits only, case
    ignored) within `window_minutes` is the same item. The first one wins, so
    put the preferred feed first. Two undated copies of a headline also match;
    a dated and an undated copy do not."""
    kept: list[NewsItem] = []
    seen: dict[str, list[datetime | None]] = {}
    for it in items:
        key = "".join(ch for ch in (it.title or "").lower() if ch.isalnum())
        if not key:
            continue
        ts = _when(it)
        twin = any((ts is None and t is None) or
                   (ts is not None and t is not None and abs((ts - t).total_seconds()) <= window_minutes * 60)
                   for t in seen.get(key, []))
        if twin:
            continue
        seen.setdefault(key, []).append(ts)
        kept.append(it)
    return kept


def _finnhub_via_api(symbol: str, limit: int, days: int) -> tuple[list[NewsItem], str | None]:
    """Finnhub company news through the TradePro API, which holds the key."""
    try:
        import requests

        base, token = _api_base_and_token()
        r = requests.get(f"{base.rstrip('/')}/api/integrations/finnhub/company-news",
                         params={"symbol": symbol, "days": days},
                         headers={"Authorization": f"Bearer {token}"} if token else {},
                         timeout=20)
        if r.status_code != 200:
            return [], f"finnhub via api: HTTP {r.status_code}"
        d = r.json()
        if d.get("error"):
            return [], f"finnhub via api: {d['error']}"
        out = []
        for row in d.get("items") or []:
            ts = row.get("datetime")
            out.append(NewsItem(
                title=row.get("headline") or "",
                publisher=row.get("source"),
                link=row.get("url"),
                published_at=(datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
                              if ts else None),
                thumbnail=None))
        out.sort(key=lambda i: i.published_at or "", reverse=True)
        return out[:limit], None
    except Exception as exc:  # noqa: BLE001
        return [], f"finnhub via api: {type(exc).__name__}: {str(exc)[:120]}"


def _api_base_and_token() -> tuple[str, str | None]:
    """The API the MCP tools talk to. The remote MCP container has no
    ~/.tradepro/credentials: it is configured by TRADEPRO_API_URL (+ token), so
    that is tried FIRST; the laptop's credential chain is the fallback. Before
    this, the container's Finnhub fallback failed on a credentials lookup and
    a symbol in a sell-off read as 'no news' (owner: "claude complained about
    the news endpoint", 23 Nov 2026)."""
    import os
    url = os.environ.get("TRADEPRO_API_URL")
    if url:
        try:
            from .mcp.tools import _resolve_api_token
            return url, _resolve_api_token()
        except Exception:  # noqa: BLE001
            return url, os.environ.get("TRADEPRO_API_TOKEN")
    from .cli.push_to_api import load_credentials
    return load_credentials()


def _finnhub(symbol: str, limit: int, max_age_days: int) -> tuple[list[NewsItem], str | None]:
    import os
    key = os.environ.get("TRADEPRO_FINNHUB_API_KEY", "")
    days = max(1, min(max_age_days, 7))
    if not key:
        return _finnhub_via_api(symbol, limit, days)
    try:
        from .catalysts_finnhub import fetch_company_news
        return fetch_company_news(symbol, api_key=key, days_back=days)[:limit], None
    except Exception as exc:  # noqa: BLE001
        return [], f"finnhub: {type(exc).__name__}"


def read_news(symbol: str, limit: int = 8, max_age_days: int = 14) -> NewsRead:
    """IBKR, then Finnhub, then Yahoo (NEWS_IBKR_V1). Returns the first source
    with headlines, and the errors of every source that could not be read, so
    a fallback is never passed off as the main feed."""
    errors: list[str] = []
    for name, fn in (("ibkr", _ibkr), ("finnhub", _finnhub), ("yahoo", _fetch_yahoo)):
        items, err = fn(symbol, limit, max_age_days)
        if err:
            errors.append(err)
        if items:
            for it in items:
                if it.feed is None:
                    it.feed = name
            read_at = _GATEWAY_READ.pop((symbol or "").strip().upper(), None) if name == "ibkr" else None
            if read_at:
                items, gnote, more = _later_than_gateway(symbol, items, read_at, limit, max_age_days)
                return NewsRead(dedupe(items), name, errors + more, gateway_note=gnote)
            return NewsRead(dedupe(items), name, errors)
    return NewsRead([], None, errors)


def fetch_news(
    symbol: str,
    limit: int = 8,
    max_age_days: int = 14,
) -> list[NewsItem]:
    """Headlines from the first source that has them. Kept as a list for its
    callers; a read where every source FAILED is logged loudly, never passed
    off silently as a quiet tape. Callers that must tell the two apart use
    read_news()."""
    r = read_news(symbol, limit=limit, max_age_days=max_age_days)
    if r.failed:
        import logging
        logging.getLogger("tradepro.news").warning(
            "news for %s could NOT be read (not 'no news'): %s", symbol, "; ".join(r.errors))
    return r.items


def fetch_news_with_fallback(
    symbol: str,
    limit: int = 8,
    max_age_days: int = 14,
) -> tuple[list[NewsItem], str | None]:
    """Like fetch_news but transparently falls back to an index/sector
    proxy when the symbol itself returns no fresh news.

    Returns (items, fallback_used). When fallback_used is non-None,
    `items` came from the proxy symbol and the renderer should label
    them (e.g. "via ^FTSE") so the user doesn't think Apple news is
    about VUKE.L.

    Bug #13. ETFs like VUKE.L / SWDA.L have no fund-level Yahoo news
    — without the fallback their news card sits empty forever.
    """
    primary = fetch_news(symbol, limit=limit, max_age_days=max_age_days)
    if primary:
        return primary, None
    # Multi-source enrichment (2026-06-14): when Yahoo has nothing for the
    # symbol, pull its REAL company news from Finnhub before resorting to a
    # sector proxy — it's the symbol's own news, just a different source, so it's
    # strictly better than "via ^FTSE". Fires ONLY for empty-Yahoo names, so it
    # adds at most one Finnhub call per sparse symbol (not one per symbol).
    fallback = NEWS_FALLBACK.get(symbol.upper())
    if not fallback:
        return [], None
    proxy_items = fetch_news(fallback, limit=limit, max_age_days=max_age_days)
    return proxy_items, (fallback if proxy_items else None)
