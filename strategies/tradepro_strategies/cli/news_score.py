"""Score the stored IBKR headlines with a local model and store the scores (NEWS_IBKR_V1).

Runs on the Mac after the Gateway read. For each candidate name: read the
stored headlines from the API, drop insider filings, fold repeats, score what
has no score from this model and prompt yet, push the scores. INFORMATION ONLY:
see `headline_scores`.

The model runs in its OWN Ollama on a private port (11435), started here and
stopped here. The default port stays closed on purpose: `news_sentiment`, which
the desk verdict and the paper gate read, turns itself on when it finds an
Ollama on 11434, and these scores must not reach those paths.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

from .. import headline_scores as HS

PRIVATE_HOST = "127.0.0.1:11435"


def _say(text: str) -> None:
    print(text, flush=True)


def ollama_binary() -> str | None:
    return shutil.which("ollama") or next((p for p in ("/usr/local/bin/ollama", "/opt/homebrew/bin/ollama",
                                                        "/Applications/Ollama.app/Contents/Resources/ollama")
                                           if os.path.exists(p)), None)


def start_private_ollama(binary: str, host: str = PRIVATE_HOST, wait_s: float = 40.0):
    import requests
    proc = subprocess.Popen([binary, "serve"], env={**os.environ, "OLLAMA_HOST": host},
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        try:
            if requests.get(f"http://{host}/api/tags", timeout=2).status_code == 200:
                return proc
        except Exception:  # noqa: BLE001 — not up yet
            pass
        if proc.poll() is not None:
            return None
        time.sleep(1)
    proc.terminate()
    return None


def to_score(items: list[dict], scored: dict[str, dict], model: str, since_iso: str) -> tuple[list[dict], dict]:
    """The headlines still owed a score: recent, not a filing, one per repeated
    headline, with an id, and not already scored by this model and prompt
    (under its own id or a folded copy's). A price-move headline scored by the
    model before 23 Dec is owed again, so it is stored neutral."""
    kept, counts = HS.clean(items)
    owed = []
    carried: list[dict] = []
    for it in kept:
        when = str(it.get("publishedAt") or "")[:10]
        if not it.get("id") or (when and when < since_iso):
            continue
        have = HS.stored_score(it, scored)
        if have and have.get("model") == model and have.get("prompt") == HS.PROMPT_VERSION:
            if not (HS.is_price_move(it.get("headline")) and HS.PRICE_MOVE_THEME not in str(have.get("themes") or "")):
                if have is not scored.get(it["id"]):
                    # The score sits under a folded copy (often the other feed's). A reader of one feed alone
                    # does not see that copy, so the score is also stored under the kept headline's own id.
                    carried.append({"id": it["id"], "about": have.get("about"), "direction": have.get("direction"),
                                    "sentiment": have.get("sentiment"), "material": bool(have.get("material")),
                                    "themes": [t for t in str(have.get("themes") or "").split(",") if t]})
                continue
        owed.append(it)
    return owed, {**counts, "carried": carried}


def newest_first(owed_by_name: dict[str, list[dict]]) -> list[tuple[str, dict]]:
    """Every name's newest headline, then every name's second newest, and so
    on. With a backlog and a limit, the first pass still leaves each name with
    its latest headlines scored; the 23 Dec runs went name by name and two
    passes of 700 never reached the names at the end of the list."""
    ranked = []
    for sym, items in owed_by_name.items():
        for rank, it in enumerate(sorted(items, key=lambda i: str(i.get("publishedAt") or ""), reverse=True)):
            ranked.append((rank, sym, it))
    ranked.sort(key=lambda r: (r[0], r[1]))
    return [(sym, it) for _, sym, it in ranked]


def finnhub_items(sym: str, days: int = 2, limit: int = 40) -> list[dict]:
    """Finnhub's headlines for a name in the shape `to_score` reads, with a
    made id. These are the headlines later than the Gateway read: the Gateway
    cannot be read all session, Finnhub can. A failed read is an empty list
    here; the read tools report the failure themselves."""
    from ..news import _finnhub_via_api
    items, _ = _finnhub_via_api(sym, limit, days)
    return [{"id": HS.feed_id(i.title), "headline": i.title, "publishedAt": i.published_at, "provider": i.publisher}
            for i in items if i.title]


class _OneRun:
    """One scoring run at a time: a first pass can outlast the next schedule."""
    def __enter__(self) -> bool:
        import fcntl, tempfile
        self._f = open(os.path.join(tempfile.gettempdir(), "tradepro-news-score.lock"), "w")
        try:
            fcntl.flock(self._f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def __exit__(self, *exc) -> None:
        self._f.close()


def main(argv: list[str] | None = None) -> int:
    with _OneRun() as mine:
        if not mine:
            return 0          # the earlier run is still scoring; it will reach the new headlines
        return _main(argv)


def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("symbols", nargs="*", help="default: the candidate lists held in TradePro")
    ap.add_argument("--model", default=HS.DEFAULT_MODEL)
    ap.add_argument("--days", type=int, default=45,
                    help="score headlines no older than this (45 = as long as a score is kept; it was 7 until "
                         "23 Dec 2026, which left the older stored headlines of a quiet name unscored for good)")
    ap.add_argument("--max", type=int, default=700, help="most headlines to score in one run")
    ap.add_argument("--no-finnhub", action="store_true", help="score only the stored IBKR headlines")
    ap.add_argument("--host", default=None, help="use an Ollama already running here instead of starting a private one")
    a = ap.parse_args(argv)

    import requests
    from .push_to_api import load_credentials
    from ..llm.ollama_provider import OllamaProvider

    base, token = load_credentials()
    hdr = {"Authorization": f"Bearer {token}"}
    symbols = [s.upper() for s in a.symbols]
    if not symbols:
        from ..desk_verdict import candidates_from, read_lists
        lists, note = read_lists(base, token)
        if not lists:
            _say(f"NOT RUN: {note or 'no candidate lists stored'}. Nothing was scored.")
            return 2
        symbols = [s for s in candidates_from(lists) if not s.endswith(".L")]

    # Read first: most runs find nothing new, and then no model is started.
    since = (datetime.now(timezone.utc) - timedelta(days=a.days)).date().isoformat()
    unread = filings = repeats = 0
    owed_by_name: dict[str, list[dict]] = {}
    fixed: list[dict] = []
    for sym in symbols:
        try:
            news = requests.get(f"{base}/api/integrations/ibkr/news/{sym}", headers=hdr, params={"limit": 100}, timeout=40).json()
            have = requests.get(f"{base}/api/integrations/ibkr/news-scores/{sym}", headers=hdr, timeout=40).json()
        except Exception as exc:  # noqa: BLE001 — one name unread is counted, the rest go on
            unread += 1; _say(f"{sym}: not read ({type(exc).__name__})"); continue
        if not have.get("ok"):
            unread += 1; continue
        items = list(news.get("items") or []) if news.get("ok") else []   # no stored IBKR headlines: Finnhub may still have some
        if not a.no_finnhub:
            # IBKR's copy comes first, so a headline both feeds carry is scored once, under IBKR's id.
            items += finnhub_items(sym)
        owed, counts = to_score(items, {s["id"]: s for s in have.get("items") or []}, a.model, since)
        filings += counts["insider_filings_dropped"]; repeats += counts["repeats_folded"]
        fixed.extend({"symbol": sym, **c, "model": a.model, "prompt": HS.PROMPT_VERSION} for c in counts["carried"])
        # Price-move headlines get the fixed neutral score here; the model is not asked.
        fixed.extend({"symbol": sym, "id": it["id"], **HS.PRICE_MOVE_SCORE, "model": a.model, "prompt": HS.PROMPT_VERSION}
                     for it in owed if HS.is_price_move(it.get("headline")))
        owed = [it for it in owed if not HS.is_price_move(it.get("headline"))]
        if owed:
            owed_by_name[sym] = owed
    for i in range(0, len(fixed), 200):
        requests.post(f"{base}/api/ingest/ibkr-news-scores", headers=hdr, json={"scores": fixed[i:i + 200]}, timeout=60).raise_for_status()
    queue = newest_first(owed_by_name)
    tail = (f"{unread} names not read, {filings} insider filings dropped, {repeats} repeats folded, "
            f"{len(fixed)} stored without the model (price-move headlines neutral, scores carried from a folded copy)")
    if unread == len(symbols):
        _say(f"FAILED: none of the {len(symbols)} names could be read; nothing scored")
        return 1
    if not queue:
        _say(f"scored: 0 headlines for {len(symbols)} names: nothing new ({tail})")
        return 0

    proc = None
    host = a.host
    if not host:
        binary = ollama_binary()
        if not binary:
            _say("NOT RUN: ollama is not installed on this machine. Nothing was scored.")
            return 5
        proc = start_private_ollama(binary)
        if proc is None:
            _say(f"NOT RUN: a private Ollama did not start on {PRIVATE_HOST}. Nothing was scored.")
            return 5
        host = f"http://{PRIVATE_HOST}"
    try:
        provider = OllamaProvider(host=host, model=a.model)
        if not provider.healthy():
            _say(f"NOT RUN: model {a.model} is not available in Ollama at {host}. Nothing was scored.")
            return 5
        done = failed = 0
        batch: list[dict] = []

        def push() -> None:
            nonlocal batch
            if batch:
                r = requests.post(f"{base}/api/ingest/ibkr-news-scores", headers=hdr, json={"scores": batch}, timeout=60)
                r.raise_for_status()
                batch = []

        for sym, it in queue[:a.max]:
            s = HS.score_headline(provider, sym, it["headline"], it.get("provider"))
            if s is None:
                failed += 1; continue
            batch.append({"symbol": sym, "id": it["id"], **s, "model": a.model, "prompt": HS.PROMPT_VERSION})
            done += 1
            if len(batch) >= 20:
                push()            # scores reach the desk as they are made, not at the end
        push()
        left = "" if len(queue) <= a.max else f"; {len(queue) - a.max} older headlines wait for the next run"
        _say(f"scored: {done} headlines for {len(symbols)} names with {a.model} ({failed} unreadable answers, {tail}){left}")
        return 0
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except Exception:  # noqa: BLE001
                proc.kill()


if __name__ == "__main__":
    sys.exit(main())
