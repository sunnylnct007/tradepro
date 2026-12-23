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
_INSIDER = re.compile(r"\b(Registers|Acquires|Surrenders|Gifts)\s+[\d][\d,.]*[KMB]?\s+Of\b", re.IGNORECASE)


def is_insider_filing(title: str | None) -> bool:
    return bool(_INSIDER.search(title or ""))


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


def clean(items: list[dict], title_key: str = "headline") -> tuple[list[dict], dict]:
    """Drop insider filings; keep the first of each repeated headline and put
    the number of copies on it as `repeats`. Order is kept."""
    out: list[dict] = []; seen: dict[str, dict] = {}; filings = dupes = 0
    for it in items:
        title = it.get(title_key)
        if is_insider_filing(title):
            filings += 1
            continue
        k = headline_key(title)
        if not k:
            continue
        if k in seen:
            seen[k]["repeats"] += 1; dupes += 1
            continue
        row = {**it, "repeats": 1}
        seen[k] = row; out.append(row)
    return out, {"insider_filings_dropped": filings, "repeats_folded": dupes}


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
