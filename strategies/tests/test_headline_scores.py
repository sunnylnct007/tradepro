"""Headline scores: what is dropped and folded before scoring, how a model's
answer becomes a stored score, and that the scores stay out of every rule."""
import pathlib

from tradepro_strategies import headline_scores as HS
from tradepro_strategies.cli import news_score as NS
from tradepro_strategies.mcp import tools as T


def test_insider_filings_are_dropped_and_real_deals_kept():
    for t in ["VP Smith Registers 6,700 Of Acme Inc >ACME", "Officer Lee Surrenders 376 Of Acme Inc >ACME",
              "Dir Poe Acquires 1,200 Of Acme Inc >ACME", "CEO Roe Gifts 10,000 Of Acme Inc >ACME"]:
        assert HS.is_insider_filing(t), t
    for t in ["Acme Acquires Widget Co for $2 Billion", "Acme Registers Record Holiday Sales",
              None, ""]:
        assert not HS.is_insider_filing(t), t


def test_repeats_count_once():
    items = [{"id": "1", "headline": "Acme, Beta Settle Patent Dispute Without Payment"},
             {"id": "2", "headline": "* Acme, Beta settle patent dispute without payment"},
             {"id": "3", "headline": "Acme, Beta Settle Patent Dispute Without Payment -- Barrons.com"},
             {"id": "4", "headline": "VP Smith Surrenders 8,914 Of Acme Inc >ACME"},
             {"id": "5", "headline": "Acme Beats On Sales"}]
    kept, counts = HS.clean(items)
    assert [k["id"] for k in kept] == ["1", "5"] and kept[0]["repeats"] == 3 and kept[1]["repeats"] == 1
    assert counts == {"insider_filings_dropped": 1, "repeats_folded": 2}


def test_direction_rules_the_sign_and_other_is_zero():
    n = HS.normalise
    assert n({"about": "subject", "direction": "negative", "sentiment": 0.6, "material": True, "themes": ["Export Curbs"]}) == \
        {"about": "subject", "direction": "negative", "sentiment": -0.6, "material": True, "themes": ["export curbs"]}
    assert n({"about": "other", "direction": "positive", "sentiment": 0.8, "material": True})["sentiment"] == 0.0
    assert n({"about": "other", "direction": "positive", "sentiment": 0.8, "material": True})["material"] is False
    assert n({"about": "mentioned", "direction": "positive", "sentiment": -0.4, "material": "true"}) == \
        {"about": "mentioned", "direction": "positive", "sentiment": 0.4, "material": False, "themes": []}
    assert n({"about": "subject", "direction": "neutral", "sentiment": 0.5})["sentiment"] == 0.0
    assert n({"about": "subject", "direction": "positive", "sentiment": 7})["sentiment"] == 1.0
    for bad in [{}, {"about": "subject", "direction": "up", "sentiment": 0.2}, {"about": "x", "direction": "positive", "sentiment": 0.2},
                {"about": "subject", "direction": "positive", "sentiment": "high"}]:
        assert n(bad) is None


def test_the_hint_carries_no_sample_number():
    assert not any(isinstance(v, (int, float)) and not isinstance(v, bool) for v in HS.SCHEMA_HINT.values())


def test_only_unscored_recent_headlines_are_owed():
    items = [{"id": "a", "headline": "Acme Beats On Sales", "publishedAt": "2026-12-22T10:00:00+00:00"},
             {"id": "b", "headline": "Acme Cut To Sell", "publishedAt": "2026-12-22T11:00:00+00:00"},
             {"id": "c", "headline": "Acme Old Story", "publishedAt": "2026-12-01T11:00:00+00:00"},
             {"id": "d", "headline": "VP Smith Gifts 100 Of Acme Inc >ACME", "publishedAt": "2026-12-22T11:00:00+00:00"},
             {"id": "e", "headline": "Acme Wins Contract", "publishedAt": "2026-12-22T12:00:00+00:00"},
             {"id": None, "headline": "No Id Story", "publishedAt": "2026-12-22T12:00:00+00:00"}]
    scored = {"a": {"model": "gemma3:12b", "prompt": HS.PROMPT_VERSION}, "e": {"model": "llama3.1:8b", "prompt": HS.PROMPT_VERSION}}
    owed, counts = NS.to_score(items, scored, "gemma3:12b", "2026-12-16")
    assert [o["id"] for o in owed] == ["b", "e"] and counts["insider_filings_dropped"] == 1


def test_scores_stay_out_of_every_rule_and_order_path():
    """Owner, 23 Dec 2026: information only until tested against later price
    moves. Nothing that decides a verdict or an order may read them."""
    root = pathlib.Path(HS.__file__).parent
    allowed = {"headline_scores.py", "mcp/tools.py", "cli/news_score.py"}
    for f in root.rglob("*.py"):
        rel = f.relative_to(root).as_posix()
        text = f.read_text()
        if rel not in allowed:
            assert "headline_scores" not in text and "news-scores" not in text and "ibkr_news_scores" not in text, rel
    for rel in ("desk_verdict.py", "paper/llm_gate.py", "news_sentiment.py"):
        assert "_stored_headline_scores" not in (root / rel).read_text()


def test_private_ollama_is_not_the_default_port():
    assert NS.PRIVATE_HOST.endswith(":11435")


def test_mcp_headlines_carry_the_stored_score_as_information(monkeypatch):
    def get(path, params=None, **k):
        if "news-scores" in path:
            return {"ok": True, "items": [{"id": "1", "sentiment": -0.6, "direction": "negative", "about": "subject",
                                           "material": True, "themes": "curbs,china", "model": "gemma3:12b", "prompt": "v2",
                                           "scoredAtUtc": "2026-12-23T12:50:00+00:00"}]}
        return {"ok": True, "route": "gateway", "items": [
            {"id": "1", "headline": "Acme Hit By Export Curbs", "publishedAt": "2026-12-22T10:00:00+00:00"},
            {"id": "2", "headline": "* Acme hit by export curbs", "publishedAt": "2026-12-22T10:01:00+00:00"},
            {"id": "3", "headline": "VP Smith Registers 6,700 Of Acme Inc >ACME"},
            {"id": "4", "headline": "Acme Opens Store"}]}
    monkeypatch.setattr(T, "_get", get)
    r = T.get_ibkr_headlines("acme")
    assert [i["id"] for i in r["items"]] == ["1", "4"] and r["items"][0]["repeats"] == 2
    assert r["items"][0]["score"]["sentiment"] == -0.6 and r["items"][0]["score"]["themes"] == ["curbs", "china"]
    assert r["items"][1]["score"] is None and r["scored"] == 1
    assert r["insider_filings_dropped"] == 1 and r["score_use"].startswith("information only")


def test_mcp_headlines_survive_unreadable_scores(monkeypatch):
    def get(path, params=None, **k):
        if "news-scores" in path:
            raise RuntimeError("boom")
        return {"ok": True, "items": [{"id": "1", "headline": "Acme Opens Store"}]}
    monkeypatch.setattr(T, "_get", get)
    r = T.get_ibkr_headlines("ACME")
    assert r["ok"] and r["count"] == 1 and r["scored"] == 0 and "could not be read" in r["scores_note"]


def test_a_feed_without_ids_gets_a_stable_one():
    a, b = HS.feed_id("Acme Beats On Sales"), HS.feed_id("* acme beats on sales -- Barrons.com")
    assert a == b and a.startswith("FH$") and HS.feed_id("Acme Misses") != a


def test_a_headline_both_feeds_carry_is_scored_once_under_the_ibkr_id():
    items = [{"id": "DJ$1", "headline": "Acme Beats On Sales", "publishedAt": "2026-12-23T10:00:00+00:00"},
             {"id": HS.feed_id("Acme beats on sales"), "headline": "Acme beats on sales", "publishedAt": "2026-12-23T10:05:00+00:00"},
             {"id": HS.feed_id("Acme Guides Higher"), "headline": "Acme Guides Higher", "publishedAt": "2026-12-23T15:00:00+00:00"}]
    owed, counts = NS.to_score(items, {}, "gemma3:12b", "2026-12-20")
    assert [o["id"] for o in owed] == ["DJ$1", HS.feed_id("Acme Guides Higher")] and counts["repeats_folded"] == 1


def test_a_backlog_is_scored_newest_first_across_names():
    owed = {"BBB": [{"id": "b1", "publishedAt": "2026-12-21"}, {"id": "b3", "publishedAt": "2026-12-23"}],
            "AAA": [{"id": "a2", "publishedAt": "2026-12-22"}, {"id": "a3", "publishedAt": "2026-12-23"},
                    {"id": "a1", "publishedAt": "2026-12-21"}]}
    assert [(s, i["id"]) for s, i in NS.newest_first(owed)] == \
        [("AAA", "a3"), ("BBB", "b3"), ("AAA", "a2"), ("BBB", "b1"), ("AAA", "a1")]
    assert NS.newest_first({}) == []


def test_sales_and_insider_round_ups_are_filings_too():
    # the owner's reader, 23 Dec 2026: "Sells" and the round-ups were still scored
    for t in ("VP Morris Sells 3,687 Of Acme Holdings PLC >ACME", "Chmn Lee Disposes 1,538 Of Acme Co >ACME",
              "Substantial Insider Sales: Morning Report", "CFA Retail:Insider Review For Week Ended 18-Dec"):
        assert HS.is_insider_filing(t), t
    for t in ("Acme Sells 3 Factories Of Its Widget Arm", "Did Acme Insiders Breach Their Duties?"):
        assert not HS.is_insider_filing(t), t


def test_a_headline_that_only_reports_a_price_move_is_neutral_and_a_move_with_its_cause_is_not():
    for t in ("Acme Climbs 8.4%", "Acme Inc. Stock Slides 5.8%, Underperforms Peers", "Acme Technology Down Over 8%, Snaps Three-Day Winning Streak -- Data Talk",
              "Dow's 400-Point Rally Led By Gains In Shares Of Acme Corp., Widget", "Acme, Widget Share Losses Lead Dow's 131-Point Drop"):
        assert HS.is_price_move(t), t
    for t in ("Acme Stock Price Leaps 25% on Vaccine Results -- WSJ", "Acme Says Holiday Sales Rose 5.8% This Year",
              "* Acme: U.S. Holiday Retail Sales Rise 5.7%, Fueled by Strong Tech Spending", "Acme Wins a Large Order"):
        assert not HS.is_price_move(t), t
    assert HS.PRICE_MOVE_SCORE["sentiment"] == 0.0 and HS.PRICE_MOVE_SCORE["material"] is False


def test_another_wording_of_one_story_is_folded_and_two_stories_are_not():
    day = "2026-12-22T"
    items = [{"id": "a", "headline": "Acme and Widget Cancer Vaccine to Get Speedy FDA Review -- WSJ", "publishedAt": day + "13:32:00Z"},
             {"id": "b", "headline": "Acme and Widget's Cancer Vaccine Wins Another FDA Boon -- IBD", "publishedAt": day + "11:50:00Z"},
             {"id": "c", "headline": "Press Release: Acme and Widget Receive U.S. FDA", "publishedAt": day + "11:45:00Z"},
             {"id": "d", "headline": "Press Release: Acme and Widget Receive U.S. FDA Priority Review for Intismeran in Melanoma", "publishedAt": day + "11:45:00Z"},
             {"id": "e", "headline": "Acme Opens a Plant in Ohio", "publishedAt": day + "10:00:00Z"},
             {"id": "f", "headline": "Acme and Widget Cancer Vaccine Gets Speedy FDA Review", "publishedAt": "2026-12-10T10:00:00Z"},
             {"id": "g", "headline": "Acme Price Target Cut to $430.00/Share From $475.00 by Alpha Bank", "publishedAt": day + "09:00:00Z"},
             {"id": "h", "headline": "Acme Price Target Cut to $430.00/Share From $445.00 by Beta Bank", "publishedAt": day + "09:05:00Z"}]
    kept, counts = HS.clean(items)
    assert [k["id"] for k in kept] == ["a", "c", "e", "f", "g", "h"]      # f is twelve days away; two brokers stay two
    assert kept[0]["also_ids"] == ["b"] and kept[1]["also_ids"] == ["d"] and counts["repeats_folded"] == 2
    # a score stored under the folded copy shows on the kept headline, and is not owed again
    assert HS.stored_score(kept[0], {"b": {"sentiment": 0.5}}) == {"sentiment": 0.5}
    from tradepro_strategies.cli import news_score as NS
    owed, counts = NS.to_score(items[:2], {"b": {"model": "m", "prompt": HS.PROMPT_VERSION, "sentiment": 0.5, "themes": "fda"}}, "m", "2026-12-01")
    assert owed == []
    # ...and it is copied to the kept headline's own id, so a reader of one feed alone still finds it
    assert [(c["id"], c["sentiment"], c["themes"]) for c in counts["carried"]] == [("a", 0.5, ["fda"])]


def test_a_price_move_scored_by_the_model_is_owed_again_and_older_headlines_are_in_scope():
    from tradepro_strategies.cli import news_score as NS
    it = [{"id": "x", "headline": "Acme Climbs 8.4%", "publishedAt": "2026-12-15T10:00:00Z"}]
    old = {"x": {"model": "m", "prompt": HS.PROMPT_VERSION, "themes": "rally"}}
    assert [o["id"] for o in NS.to_score(it, old, "m", "2026-12-01")[0]] == ["x"]
    done = {"x": {"model": "m", "prompt": HS.PROMPT_VERSION, "themes": HS.PRICE_MOVE_THEME}}
    assert NS.to_score(it, done, "m", "2026-12-01")[0] == []
    import inspect
    assert "default=45" in inspect.getsource(NS._main)      # 7 days left a quiet name's older headlines unscored
