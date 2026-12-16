"""The Gemini fallback chain: an overloaded or timed-out model is skipped
at once, and a question never waits on Gemini past LLM_DEADLINE_SECONDS."""

import pytest
from google.genai import errors

from app.core.config import settings
from app.providers import gemini_provider
from app.providers.gemini_provider import RESTART, GeminiProvider, LLMUnavailableError


def deadline_exceeded():
    return errors.ServerError(
        504, {"error": {"code": 504, "message": "Deadline expired", "status": "DEADLINE_EXCEEDED"}}
    )


def overloaded():
    return errors.ServerError(503, {"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}})


class Piece:

    def __init__(self, text):
        self.text = text


class FakeModels:

    def __init__(self, behaviour):
        self.behaviour = behaviour
        self.calls = []

    def generate_content_stream(self, model, contents, config):
        self.calls.append(model)
        return (Piece(text) for text in self.behaviour(model))

    def generate_content(self, model, contents, config):
        self.calls.append(model)
        result = self.behaviour(model)
        return type("Response", (), {"text": "".join(result)})()


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(settings, "GEMINI_MODEL", "main-model")
    monkeypatch.setattr(settings, "GEMINI_FALLBACK_MODELS", "lite-model")
    monkeypatch.setattr(settings, "LLM_MAX_RETRIES", 2)
    monkeypatch.setattr(gemini_provider.time, "sleep", lambda seconds: None)
    instance = GeminiProvider()
    return instance


def use_models(provider, behaviour):
    models = FakeModels(behaviour)
    provider._client = type("Client", (), {"models": models})()
    return models


def test_stream_skips_an_overloaded_model_without_retrying(provider):

    def behaviour(model):
        if model == "main-model":
            raise overloaded()
        return iter(["The Dean ", "may condone."])

    models = use_models(provider, behaviour)

    assert "".join(provider.generate_stream("q")) == "The Dean may condone."
    assert models.calls == ["main-model", "lite-model"]


def test_generate_skips_an_overloaded_model_without_retrying(provider):

    def behaviour(model):
        if model == "main-model":
            raise overloaded()
        return ["fine"]

    models = use_models(provider, behaviour)

    assert provider.generate("q") == "fine"
    assert models.calls == ["main-model", "lite-model"]


def test_stream_gives_up_with_a_clear_error_after_the_deadline(provider, monkeypatch):

    clock = {"now": 1000.0}
    monkeypatch.setattr(gemini_provider.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(settings, "LLM_DEADLINE_SECONDS", 60)
    monkeypatch.setattr(settings, "LLM_MAX_RETRIES", 5)

    def behaviour(model):
        clock["now"] += 45  # each attempt fails after 45 s
        raise errors.ServerError(500, {"error": {"code": 500, "message": "internal", "status": "INTERNAL"}})

    models = use_models(provider, behaviour)

    with pytest.raises(LLMUnavailableError, match="too busy"):
        list(provider.generate_stream("q"))

    # 45 s, then 90 s: past the 60 s deadline, so no third attempt.
    assert len(models.calls) == 2


def test_a_timed_out_model_is_not_asked_again(provider):

    def behaviour(model):
        if model == "main-model":
            raise TimeoutError("read timed out")
        return iter(["The Dean ", "may condone."])

    models = use_models(provider, behaviour)

    assert "".join(provider.generate_stream("q")) == "The Dean may condone."
    assert models.calls == ["main-model", "lite-model"]


def test_a_deadline_exceeded_model_is_not_asked_again(provider):

    def behaviour(model):
        if model == "main-model":
            raise deadline_exceeded()
        return ["fine"]

    models = use_models(provider, behaviour)

    assert provider.generate("q") == "fine"
    assert models.calls == ["main-model", "lite-model"]


def test_stream_timeout_is_the_silence_limit_and_google_gets_the_time_left(provider, monkeypatch):

    monkeypatch.setattr(gemini_provider.time, "monotonic", lambda: 0.0)
    monkeypatch.setattr(settings, "LLM_TIMEOUT_SECONDS", 45)

    config = provider._config(None)

    streamed = provider._call_config(config, 150.0, silence=25)
    assert streamed.http_options.timeout == 25_000
    assert streamed.http_options.headers["X-Server-Timeout"] == "150"

    # Never longer than the time left.
    assert provider._call_config(config, 10.0, silence=25).http_options.timeout == 10_000


def test_call_timeout_shrinks_to_the_time_left(provider, monkeypatch):

    monkeypatch.setattr(gemini_provider.time, "monotonic", lambda: 0.0)
    monkeypatch.setattr(settings, "LLM_TIMEOUT_SECONDS", 120)

    config = provider._config(None)

    assert provider._call_config(config, None) is config
    assert provider._call_config(config, 30.0).http_options.timeout == 30_000
    assert provider._call_config(config, 500.0) is config


def test_stream_writes_an_answer_again_when_gemini_drops_it_partway(provider):

    tries = {"count": 0}

    def behaviour(model):
        tries["count"] += 1

        def pieces():
            yield "The Dean "
            if tries["count"] == 1:
                raise deadline_exceeded()
            yield "may condone."

        return pieces()

    models = use_models(provider, behaviour)
    received = list(provider.generate_stream("q"))

    # The half answer, then the marker to drop it, then the whole answer
    # from the next model (a model that ran out of time is not asked again).
    assert received == ["The Dean ", RESTART, "The Dean ", "may condone."]
    assert models.calls == ["main-model", "lite-model"]


def test_stream_stops_writing_again_after_the_restart_limit(provider, monkeypatch):

    monkeypatch.setattr(settings, "LLM_STREAM_RESTARTS", 1)

    def behaviour(model):

        def pieces():
            yield "The Dean "
            raise TimeoutError("read timed out")

        return pieces()

    use_models(provider, behaviour)
    received = []

    with pytest.raises(LLMUnavailableError, match="stopping partway"):
        for piece in provider.generate_stream("q"):
            received.append(piece)

    assert received.count(RESTART) == 1


def test_stream_does_not_retry_a_real_error_partway(provider):

    def behaviour(model):

        def pieces():
            yield "The Dean "
            raise errors.ClientError(400, {"error": {"code": 400, "message": "bad", "status": "INVALID_ARGUMENT"}})

        return pieces()

    models = use_models(provider, behaviour)

    with pytest.raises(errors.ClientError):
        list(provider.generate_stream("q"))

    assert models.calls == ["main-model"]
