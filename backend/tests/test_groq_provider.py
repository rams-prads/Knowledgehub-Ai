import json

import httpx
import pytest

from app.core.config import settings
from app.providers.gemini_provider import ChatTurn, LLMNotConfiguredError, LLMUnavailableError
from app.providers.groq_provider import CHARS_PER_TOKEN, GroqProvider, cut_context

QUESTION = "================ USER QUESTION ===================\n\nWhat is the quorum?\n"


def prompt_with(extracts: int, size: int = 1000) -> str:

    blocks = "".join(
        f"[Document: act.txt | Section: Statute {i} | Page: {i}]\n{'x' * size}\n\n"
        for i in range(extracts)
    )

    return f"================ DOCUMENT CONTEXT ================\n\n{blocks}{QUESTION}"


def groq_with(handler, monkeypatch):

    monkeypatch.setattr(settings, "GROQ_API_KEY", "test-groq-key")
    provider = GroqProvider()
    provider._client = httpx.Client(
        base_url="https://groq.test/openai/v1", transport=httpx.MockTransport(handler)
    )
    return provider


def sse(*pieces, error=None):

    lines = [
        "data: " + json.dumps({"choices": [{"delta": {"content": piece}}]})
        for piece in pieces
    ]

    if error:
        lines.append("data: " + json.dumps({"error": {"message": error}}))
    else:
        lines.append("data: [DONE]")

    return "\n\n".join(lines) + "\n\n"


def test_small_request_is_sent_as_is(monkeypatch):

    monkeypatch.setattr(settings, "GROQ_MAX_INPUT_TOKENS", 5000)
    history = [ChatTurn("user", "earlier"), ChatTurn("assistant", "reply")]
    prompt = prompt_with(2)

    system, sent, turns = GroqProvider.fit("rules", prompt, history)

    assert sent == prompt
    assert [t.content for t in turns] == ["earlier", "reply"]


def test_history_goes_first_then_the_least_relevant_extracts(monkeypatch):

    monkeypatch.setattr(settings, "GROQ_MAX_INPUT_TOKENS", 2000)
    budget = int(2000 * CHARS_PER_TOKEN)
    asked = []

    def compact(max_chars):
        asked.append(max_chars)
        return prompt_with(3)

    system, sent, turns = GroqProvider.fit("rules", prompt_with(20), [ChatTurn("user", "y" * 500)], compact)

    assert turns == []
    assert asked and asked[0] <= budget
    assert sent == prompt_with(3)


def test_cut_context_keeps_the_question_and_whole_extracts():

    prompt = prompt_with(10)
    cut = cut_context(prompt, 3500)

    assert len(cut) <= 3500
    assert cut.endswith(QUESTION)
    assert "Statute 0" in cut
    assert "Statute 9" not in cut
    # Ends on a whole extract, not halfway through one.
    assert cut.count("[Document:") == cut.count("x" * 1000)


def test_gpt_oss_keeps_its_reasoning_short_and_hidden(monkeypatch):

    monkeypatch.setattr(settings, "GROQ_MODEL", "openai/gpt-oss-120b")
    body = GroqProvider._body([{"role": "user", "content": "hi"}], stream=True)

    assert body["reasoning_effort"] == settings.GROQ_REASONING_EFFORT
    assert body["include_reasoning"] is False
    assert body["max_completion_tokens"] == settings.GROQ_MAX_COMPLETION_TOKENS

    monkeypatch.setattr(settings, "GROQ_MODEL", "llama-3.3-70b-versatile")
    assert "reasoning_effort" not in GroqProvider._body([], stream=False)


def test_stream_yields_the_answer(monkeypatch):

    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, text=sse("The quorum ", "is one-third."))

    provider = groq_with(handler, monkeypatch)
    provider._client.headers["Authorization"] = "Bearer test-groq-key"

    answer = "".join(provider.generate_stream(prompt_with(1), system="rules", history=[ChatTurn("user", "hi")]))

    assert answer == "The quorum is one-third."
    assert seen["body"]["stream"] is True
    assert [m["role"] for m in seen["body"]["messages"]] == ["system", "user", "user"]


@pytest.mark.parametrize("status", [413, 429, 401, 500])
def test_any_refusal_moves_on_to_the_next_model(monkeypatch, status):

    provider = groq_with(
        lambda request: httpx.Response(status, json={"error": {"message": "nope"}}), monkeypatch
    )

    with pytest.raises(LLMUnavailableError):
        list(provider.generate_stream(prompt_with(1)))

    with pytest.raises(LLMUnavailableError):
        provider.generate(prompt_with(1))


def test_an_error_partway_through_the_stream_is_reported(monkeypatch):

    provider = groq_with(lambda request: httpx.Response(200, text=sse("Half", error="over capacity")), monkeypatch)
    stream = provider.generate_stream(prompt_with(1))

    assert next(stream) == "Half"

    with pytest.raises(LLMUnavailableError):
        list(stream)


def test_without_a_key_groq_is_skipped(monkeypatch):

    monkeypatch.setattr(settings, "GROQ_API_KEY", "")

    with pytest.raises(LLMNotConfiguredError):
        GroqProvider().generate("question")


def test_json_mode_returns_the_object(monkeypatch):

    def handler(request):
        body = json.loads(request.content)
        assert body["response_format"] == {"type": "json_object"}
        assert "JSON schema" in body["messages"][0]["content"]
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"a": 1}'}}]})

    provider = groq_with(handler, monkeypatch)

    assert provider.generate_json("q", schema={"type": "object"}) == {"a": 1}
