"""Headline scores for a reader: filter, score with a local model, and the
stored result (NEWS_IBKR_V1).

INFORMATION ONLY (owner, 23 Dec 2026): "Show scores for information only. They
shouldn't block or trigger trades until they've been tested against later price
moves." So this module is deliberately NOT `news_sentiment`: nothing here is
imported by `desk_verdict`, the paper LLM gate or any order path, and a test
holds that line.

Before scoring (same ruling): insider share filings are dropped and a repeated
headline counts once.

Measured 23 Dec 2026 on local Ollama models, my own expected answers: with the
old `news_sentiment` prompt gemma3:12b got 24 of 40 and 18 of 55 (hold-out);
with PROMPT below 37 of 40 and 38 of 55, six of those 17 misses being insider
filings this module now drops. Not tested against later price moves.
"""
from __future__ import annotations

import re

PROMPT_VERSION = "v2"
DEFAULT_MODEL = "gemma3:12b"
USE = "information only: not tested against later price moves; no rule or order reads it"

# Dow Jones insider lines: "VP Smith Surrenders 8,914 Of Acme Inc >ACME".
# The share count and "Of" are required so "Acme Acquires Widget Co" is kept.
# "Sells", "Buys", "Disposes" and the round-ups ("Substantial Insider Sales",
# "Insider Review For Week Ended ...") were added 23 Dec 2026 after the owner's
# reader found them still scored.
_INSIDER = re.compile(r"\b(Registers|Acquires|Surrenders|Gifts|Sells|Buys|Disposes)\s+[\d][\d,.]*[KMB]?\s+Of\b"
                      r"|\bInsider\s+(Sales|Review|Buying|Selling|Purchases|Trades|Transactions)\b", re.IGNORECASE)


def is_insider_filing(title: str | None) -> bool:
    return bool(_INSIDER.search(title or ""))


# A headline that only reports a price move ("Dell Climbs 8.4%", "Acme Inc.
# Stock Slides 5.8%, Underperforms Peers", "Dow's 400-Point Rally Led By Gains
# In ...") describes the past. The model gave these +/-0.6 to 0.7; they are
# stored neutral instead, without asking the model (owner's reader, 23 Dec 2026).
# A move WITH its cause ("... Leaps 25% on Trial Results") is news and is scored.
_MOVE_VERBS = (r"Rall(?:y|ies)|Climbs?|Advances?|Rises?|Gains?|Jumps?|Surges?|Soars?|Leaps?|Pops?|"
               r"Slips?|Slides?|Falls?|Sheds?|Sinks?|Drops?|Tumbles?|Plunges?|Declines?|Dips?|Loses?")
_MOVE = re.compile(r"^\*?\s*(?P<who>[\w .,&'/\-]{2,70}?)\s+(?:(?:Is|Are)\s+)?(?:" + _MOVE_VERBS + r"|Up|Down)\s+"
                   r"(?:(?:Over|Nearly|About|Almost|More Than)\s+)?\d[\d.]*%(?P<rest>.*)$", re.IGNORECASE)
_NOT_A_SHARE_PRICE = re.compile(r"\b(Sales|Revenue|Spending|Profit|Earnings|Income|Rates?|Prices|Output|Orders|"
                                r"Shipments|Deliveries|Margin|Stake|Says|Target)\b", re.IGNORECASE)
_CAUSE = re.compile(r"\b(on|after|as|amid|following|because|despite|why|but|with|ahead of|over)\b", re.IGNORECASE)
_INDEX_MOVE = re.compile(r"\bDow\b.*\d[\d,]*[- ]Points?\b.*\b(Gains|Losses)\b|\b(Gains|Losses)\b.*\bDow\b.*\d[\d,]*[- ]Points?\b",
                         re.IGNORECASE)
PRICE_MOVE_THEME = "price move"
PRICE_MOVE_SCORE = {"about": "subject", "direction": "neutral", "sentiment": 0.0, "material": False,
                    "themes": [PRICE_MOVE_THEME]}


def is_price_move(title: str | None) -> bool:
    t = re.sub(r"\s+--\s+[\w .&']{2,40}$", "", (title or "").strip())
    if _INDEX_MOVE.search(t):
        return True
    m = _MOVE.match(t)
    return bool(m and not _NOT_A_SHARE_PRICE.search(m.group("who")) and not _CAUSE.search(m.group("rest")))


def headline_key(title: str | None) -> str:
    """Two wordings of one headline share a key: case, punctuation, a leading
    '*' flash mark and a trailing '-- Source' credit are ignored."""
    t = re.sub(r"\s+--\s+[\w .&']{2,40}$", "", (title or "").strip().lstrip("*").strip())
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def feed_id(title: str | None) -> str:
    """An id for a headline from a feed that gives none (Finnhub): the same
    headline always gets the same id, so its score can be found again."""
    import hashlib
    return "FH$" + hashlib.sha1(headline_key(title).encode()).hexdigest()[:16]


# Words that say nothing about which story a headline tells.
_STORY_STOP = frozenset("""the and for with from that this its his her their are was were will has have had not but new now says said
say inc corp corporation company ltd plc co the stock stocks share shares press release update news today report
after amid over into more than about what why how who""".split())
STORY_WINDOW_HOURS = 18
STORY_SHARED_MIN = 4
STORY_OVERLAP_MIN = 0.6


_BROKER = re.compile(r" by ([a-z0-9 ]{2,40})$")


def _story(title: str | None) -> tuple[str, frozenset]:
    """(key, words) for telling two wordings of one story apart from two
    stories: the 'Press Release:' label, '>TICK' tags and (R) marks are dropped."""
    t = re.sub(r"\s*>[A-Z .]+$", "", (title or "").strip())
    t = re.sub(r"^\*?\s*press release:\s*", "", t, flags=re.IGNORECASE)
    key = headline_key(re.sub(r"\((?:R|TM)\)", "", t))
    words = frozenset(w[:-1] if len(w) > 4 and w.endswith("s") else w
                      for w in key.split() if len(w) >= 3 and w not in _STORY_STOP)
    return key, words


def _when(value) -> float | None:
    from datetime import datetime, timezone
    try:
        if isinstance(value, (int, float)):
            return float(value)
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
    except (TypeError, ValueError):
        return None


def same_story(a: tuple, b: tuple) -> bool:
    """Two (key, words, time) headlines tell one story when they were published
    within STORY_WINDOW_HOURS and either one is the cut-off start of the other,
    or they share at least STORY_SHARED_MIN telling words making up
    STORY_OVERLAP_MIN of the shorter. Measured on the 23 Dec store: six versions
    of one drug-review story fold to two (wire and newspaper wordings share too
    few words to join); the window is short so a daily column does not join
    yesterday's; it is meant to miss rather than join two stories."""
    (ka, wa, ta), (kb, wb, tb) = a, b
    if ta is None or tb is None or abs(ta - tb) > STORY_WINDOW_HOURS * 3600:
        return False
    by_a, by_b = _BROKER.search(ka), _BROKER.search(kb)
    if by_a and by_b and by_a.group(1) != by_b.group(1):
        return False              # two brokers' rating changes are two items, however alike the wording
    short, long_ = (ka, kb) if len(ka) <= len(kb) else (kb, ka)
    if len(short) >= 20 and long_.startswith(short):
        return True
    shared = len(wa & wb)
    return shared >= STORY_SHARED_MIN and shared / max(1, min(len(wa), len(wb))) >= STORY_OVERLAP_MIN


def clean(items: list[dict], title_key: str = "headline", time_key: str = "publishedAt") -> tuple[list[dict], dict]:
    """Drop insider filings; keep the first of each repeated headline (same
    words, or another wording of the same story: `same_story`) and put the
    number of copies on it as `repeats` and their ids as `also_ids`, so a score
    stored under any copy can be shown on the kept one. Order is kept."""
    out: list[dict] = []; seen: dict[str, dict] = {}; stories: list[tuple[tuple, dict]] = []
    filings = dupes = 0
    for it in items:
        title = it.get(title_key)
        if is_insider_filing(title):
            filings += 1
            continue
        k = headline_key(title)
        if not k:
            continue
        sk, words = _story(title)
        mark = (sk, words, _when(it.get(time_key)))
        row = seen.get(k) or next((r for m, r in stories if same_story(mark, m)), None)
        if row is not None:
            row["repeats"] += 1; dupes += 1
            if it.get("id") and it.get("id") != row.get("id"):
                row["also_ids"].append(it["id"])
            stories.append((mark, row))
            continue
        row = {**it, "repeats": 1, "also_ids": []}
        seen[k] = row; out.append(row); stories.append((mark, row))
    return out, {"insider_filings_dropped": filings, "repeats_folded": dupes}


def stored_score(row: dict, scores: dict):
    """The stored score for a kept headline: its own, else one stored under a
    folded copy of it."""
    return next((scores[i] for i in [row.get("id"), *(row.get("also_ids") or [])] if i and scores.get(i)), None)


PROMPT = """You score one news headline for its effect on one stock: {symbol}.

Headline: {headline}
Publisher: {publisher}

Work in this order.
1. about: is {symbol} the company this headline is about?
   "subject"  = the headline is mainly about {symbol}, or about an event that directly hits its business
                (its sector's regulation, its main product market, a named customer or supplier deal).
   "mentioned" = {symbol} is one of several names, or in a list or comparison.
   "other"    = the headline is about a different company, a fund, personal finance or a general topic.
2. direction: for {symbol} only. "positive", "negative" or "neutral".
   Read what the headline says happened. Good results, a win, an upgrade, strong demand = positive.
   A miss, a ban or curb on its products, a downgrade, a doubt about its finances = negative.
   A question, a list, a comparison or a price-target kept unchanged = neutral.
   If about is "other", direction is "neutral".
3. sentiment: a number from -1 to 1 that agrees with direction.
   neutral = 0. Mild = 0.2 to 0.4. Clear = 0.5 to 0.7. Major (earnings shock, ban, takeover) = 0.8 to 1. Negative for negative.
4. material: true only if about is "subject" and this could move {symbol}'s price. Lists and opinion pieces are false.
5. themes: 1 to 3 short lowercase tags.

Answer with ONLY a JSON object with the keys about, direction, sentiment, material, themes.
"""
# Types, not sample values: a sample number in the hint became the answer for
# most headlines under the old prompt.
SCHEMA_HINT = {"about": "subject | mentioned | other", "direction": "positive | negative | neutral",
               "sentiment": "number between -1 and 1", "material": "true or false", "themes": ["tag"]}


def normalise(data: dict) -> dict | None:
    """The model's JSON as a stored score, or None when it cannot be read.
    `direction` rules the sign; "other" and "neutral" are 0 and not material."""
    about = str(data.get("about") or "").strip().lower()
    about = next((a for a in ("subject", "mentioned", "other") if about.startswith(a)), None)
    direction = str(data.get("direction") or "").strip().lower()
    direction = next((d for d in ("positive", "negative", "neutral") if direction.startswith(d[:3])), None)
    try:
        s = float(data.get("sentiment"))
    except (TypeError, ValueError):
        return None
    if about is None or direction is None or s != s:
        return None
    s = max(-1.0, min(1.0, s))
    if about == "other" or direction == "neutral":
        s, direction = 0.0, "neutral"
    else:
        s = abs(s) if direction == "positive" else -abs(s)
    themes = data.get("themes") if isinstance(data.get("themes"), list) else []
    mat = data.get("material")
    material = (mat is True or str(mat).strip().lower() == "true") and about == "subject" and s != 0.0
    return {"about": about, "direction": direction, "sentiment": round(s, 2), "material": material,
            "themes": [str(t).strip().lower()[:32] for t in themes if str(t).strip()][:3]}


def score_headline(provider, symbol: str, headline: str, publisher: str | None) -> dict | None:
    r = provider.complete_json(PROMPT.format(symbol=symbol, headline=headline, publisher=publisher or "Unknown"),
                               schema_hint=SCHEMA_HINT, max_tokens=160)
    return normalise(r.data) if r.ok and isinstance(r.data, dict) else None
