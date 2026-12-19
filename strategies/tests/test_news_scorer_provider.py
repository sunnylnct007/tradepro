"""The headline scorer in the cloud: Claude, keyed from the AWS secret bundle,
only for scoring, and only when no local model answers."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from tradepro_strategies.llm import claude_provider as CP
from tradepro_strategies.llm import factory as F
from tradepro_strategies.llm.provider import NoOpProvider


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for k in ("TRADEPRO_LLM", "TRADEPRO_LLM_SENTIMENT", "ANTHROPIC_API_KEY", "TRADEPRO_CLAUDE_MODEL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(F, "_SCORER", {})
    monkeypatch.setattr(CP, "_secret", lambda name: None)
    monkeypatch.setattr(F.OllamaProvider, "healthy", lambda self: False)


def test_no_local_model_and_no_key_is_unavailable_not_a_guess():
    assert isinstance(F.get_scorer(), NoOpProvider)


def test_the_key_comes_from_the_secret_bundle_and_makes_claude_the_scorer(monkeypatch):
    monkeypatch.setattr(CP, "_secret", lambda name: {"anthropic-api-key": "k"}.get(name))
    p = F.get_scorer()
    assert p.name == "claude" and p.model == "claude-opus-5-5" and p.healthy()
    assert F.get_scorer() is p                                  # resolved once per process


def test_the_model_can_be_set_in_the_bundle(monkeypatch):
    monkeypatch.setattr(CP, "_secret", lambda name: {"anthropic-api-key": "k", "claude-model": "claude-haiku-5-5"}.get(name))
    assert F.get_scorer().model == "claude-haiku-5-5"


def test_a_local_model_that_answers_is_used_first(monkeypatch):
    monkeypatch.setattr(CP, "_secret", lambda name: "k")
    monkeypatch.setattr(F.OllamaProvider, "healthy", lambda self: True)
    assert F.get_scorer().name == "ollama"


def test_an_explicit_choice_is_obeyed_and_other_callers_do_not_switch_to_claude(monkeypatch):
    monkeypatch.setattr(CP, "_secret", lambda name: "k")
    assert isinstance(F.get_provider(), NoOpProvider)           # a key alone changes nothing outside scoring
    assert isinstance(F.get_provider("rationale"), NoOpProvider)
    monkeypatch.setenv("TRADEPRO_LLM_SENTIMENT", "noop")
    assert isinstance(F.get_scorer(), NoOpProvider)


class FakeClient:
    def __init__(self, reply):
        self.reply, self.sent = reply, None
        self.messages = SimpleNamespace(create=self.create)

    def create(self, **kw):
        self.sent = kw
        return self.reply


def reply(text, stop="end_turn"):
    return SimpleNamespace(content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)], stop_reason=stop)


def test_the_request_sends_no_sampling_parameter_and_leaves_room_for_thinking():
    p = CP.ClaudeProvider(api_key="k")
    p._client = FakeClient(reply('{"sentiment": -0.5, "themes": ["guidance"], "material": true}'))
    out = p.complete_json("score this", max_tokens=120)
    assert out.ok and out.data["material"] is True and out.model == "claude-opus-5-5"
    sent = p._client.sent
    assert "temperature" not in sent and sent["max_tokens"] >= 4096 and sent["output_config"] == {"effort": "low"}


def test_a_refusal_or_a_cut_off_answer_is_a_failure_not_a_score():
    for stop in ("refusal", "max_tokens"):
        p = CP.ClaudeProvider(api_key="k")
        p._client = FakeClient(reply("", stop))
        out = p.complete_json("score this")
        assert not out.ok and out.error


def test_headlines_are_scored_in_the_order_given(monkeypatch, tmp_path):
    from tradepro_strategies import news_sentiment as NS
    from tradepro_strategies.news import NewsItem
    monkeypatch.setattr(NS, "_cache", NS._DiskCache(tmp_path / "c.json"))

    class P(CP.ClaudeProvider):
        def complete_json(self, prompt, **kw):
            n = int(prompt.split("Headline: h")[1].split("\n")[0])
            return CP.LlmResult(ok=True, data={"sentiment": n / 10, "themes": [], "material": n % 2 == 0}, model=self.model)

    items = [NewsItem(title=f"h{i}", publisher="x", link=None, published_at=None, thumbnail=None) for i in range(9)]
    out = NS.score_news(items, provider=P(api_key="k"), symbol="AAA")
    assert [s.title for s in out] == [f"h{i}" for i in range(9)]
    assert [s.sentiment for s in out] == [i / 10 for i in range(9)]
