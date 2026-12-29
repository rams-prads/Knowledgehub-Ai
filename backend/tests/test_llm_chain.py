import pytest

from app.core.config import settings
from app.providers.gemini_provider import RESTART, LLMNotConfiguredError, LLMUnavailableError
from app.services.llm_service import LLMService


class FakeGemini:
    """Answers or fails per model list, like GeminiProvider."""

    def __init__(self, behaviour):
        self.behaviour = behaviour  # model -> "ok" | "busy" | "partial" | "missing"
        self.calls = []

    def _outcome(self, models):
        self.calls.append(list(models))
        return self.behaviour[models[0]]

    def generate(self, prompt, system=None, history=None, models=None, deadline=None):
        outcome = self._outcome(models)
        if outcome == "missing":
            raise LLMNotConfiguredError("no key")
        if outcome != "ok":
            raise LLMUnavailableError("busy")
        return f"gemini {models[0]}"

    def generate_stream(self, prompt, system=None, history=None, models=None, deadline=None, silence=None):
        outcome = self._outcome(models)
        if outcome == "missing":
            raise LLMNotConfiguredError("no key")
        if outcome == "partial":
            yield "half "
            raise LLMUnavailableError("dropped")
        if outcome != "ok":
            raise LLMUnavailableError("busy")
        yield f"gemini {models[0]}"

    def generate_json(self, prompt, schema, system=None, models=None, budget=None):
        raise LLMUnavailableError("busy")


class FakeGroq:

    configured = True

    def __init__(self, outcome="ok"):
        self.outcome = outcome
        self.compact = None
        self.calls = 0

    def _check(self, compact):
        self.calls += 1
        self.compact = compact
        if self.outcome == "missing":
            raise LLMNotConfiguredError("no key")
        if self.outcome == "busy":
            raise LLMUnavailableError("at its limit")

    def generate(self, prompt, system=None, history=None, compact=None, deadline=None):
        self._check(compact)
        return "groq"

    def generate_stream(self, prompt, system=None, history=None, compact=None, deadline=None):
        self._check(compact)
        if self.outcome == "partial":
            yield "groq half "
            raise LLMUnavailableError("dropped")
        yield "groq"

    def generate_json(self, prompt, schema, system=None, budget=None):
        self.calls += 1
        self.prompt = prompt
        return {"by": "groq"}


MAIN = "gemini-main"
LITE = "gemini-lite"


@pytest.fixture()
def chain(monkeypatch):

    monkeypatch.setattr(settings, "GEMINI_MODEL", MAIN)
    monkeypatch.setattr(settings, "GEMINI_FALLBACK_MODELS", LITE)
    monkeypatch.setattr(settings, "GEMINI_FAST_MODEL", LITE)

    monkeypatch.setattr(LLMService, "_resting", {})

    def build(gemini, groq):
        monkeypatch.setattr(LLMService, "_provider", FakeGemini(gemini))
        monkeypatch.setattr(LLMService, "_groq", FakeGroq(groq))
        return LLMService()

    return build


def stream(service, **kwargs):
    return list(service.generate_answer_stream("q", **kwargs))


def test_gemini_main_answers_first(chain):

    service = chain({MAIN: "ok", LITE: "ok"}, "ok")

    assert service.generate_answer("q") == f"gemini {MAIN}"
    assert stream(service) == [f"gemini {MAIN}"]
    assert service.groq.calls == 0


@pytest.fixture()
def groq_second(monkeypatch):
    """The order that can still be chosen in Settings."""

    monkeypatch.setattr(settings, "ANSWER_CHAIN", "gemini,groq,lite")


def test_the_lighter_gemini_answers_before_groq(chain):

    service = chain({MAIN: "busy", LITE: "ok"}, "ok")

    assert service.generate_answer("q") == f"gemini {LITE}"
    assert stream(service) == [f"gemini {LITE}"]
    assert service.groq.calls == 0


def test_groq_answers_when_every_gemini_is_busy(chain):

    service = chain({MAIN: "busy", LITE: "busy"}, "ok")

    assert service.generate_answer("q") == "groq"
    assert stream(service) == ["groq"]


def test_groq_answers_when_gemini_main_is_out_of_quota(chain, groq_second):

    service = chain({MAIN: "busy", LITE: "ok"}, "ok")
    compact = lambda size: "short"

    assert service.generate_answer("q", compact=compact) == "groq"
    assert service.groq.compact is compact
    assert stream(service) == ["groq"]
    # Gemini's lighter model was not needed.
    assert [LITE] not in service.provider.calls


def test_gemini_lite_is_the_last_resort(chain, groq_second):

    service = chain({MAIN: "busy", LITE: "ok"}, "busy")

    assert service.generate_answer("q") == f"gemini {LITE}"
    assert stream(service) == [f"gemini {LITE}"]


def test_a_half_answer_is_dropped_before_the_next_model_writes(chain, groq_second):

    service = chain({MAIN: "partial", LITE: "ok"}, "partial")

    assert stream(service) == ["half ", RESTART, "groq half ", RESTART, f"gemini {LITE}"]


def test_groq_alone_works_without_a_gemini_key(chain):

    service = chain({MAIN: "missing", LITE: "missing"}, "ok")

    assert service.generate_answer("q") == "groq"


def test_no_model_configured_says_so(chain):

    service = chain({MAIN: "missing", LITE: "missing"}, "missing")

    with pytest.raises(LLMNotConfiguredError):
        service.generate_answer("q")

    with pytest.raises(LLMNotConfiguredError):
        stream(service)


def test_every_model_busy_gives_one_clear_message(chain):

    service = chain({MAIN: "busy", LITE: "busy"}, "busy")

    with pytest.raises(LLMUnavailableError, match="Every AI model is busy"):
        service.generate_answer("q")

    with pytest.raises(LLMUnavailableError, match="Every AI model is busy"):
        stream(service)


def test_helper_calls_leave_groq_for_answers_unless_given_a_short_prompt(chain):

    service = chain({MAIN: "busy", LITE: "busy"}, "ok")

    with pytest.raises(LLMUnavailableError):
        service.generate_json("long prompt", schema={})

    assert service.groq.calls == 0
    assert service.generate_json("long prompt", schema={}, groq_prompt="short") == {"by": "groq"}
    assert service.groq.prompt == "short"


def test_gemini_main_leaves_time_for_groq(chain, monkeypatch):
    """With Groq set up, Gemini's main model gets a deadline that ends
    before the chain's, so a slow Gemini can't use up Groq's time."""

    monkeypatch.setattr(settings, "LLM_DEADLINE_SECONDS", 230)
    service = chain({MAIN: "busy"}, "ok")
    seen = {}

    def main(prompt, system=None, history=None, models=None, deadline=None):
        seen["main"] = deadline
        raise LLMUnavailableError("quota")

    def second(prompt, system=None, history=None, compact=None, deadline=None):
        seen["groq"] = deadline
        return "from groq"

    monkeypatch.setattr(service.provider, "generate", main)
    monkeypatch.setattr(service.groq, "generate", second)
    monkeypatch.setattr(type(service.groq), "configured", True, raising=False)

    assert service.generate_answer("q", system="s") == "from groq"
    assert seen["groq"] - seen["main"] == pytest.approx(70, abs=1)


def test_a_model_that_stalled_goes_last_for_a_while(chain, groq_second, monkeypatch):

    from app.services import llm_service

    clock = {"now": 100.0}
    monkeypatch.setattr(llm_service.time, "monotonic", lambda: clock["now"])
    service = chain({MAIN: "busy", LITE: "ok"}, "ok")
    asked = []

    def stalls(prompt, models=None, **kwargs):
        asked.append(models[0])
        clock["now"] += 14
        raise LLMUnavailableError("no words")
        yield

    monkeypatch.setattr(service.provider, "generate_stream", stalls)

    assert stream(service) == ["groq"]
    assert stream(service) == ["groq"]
    assert asked == [MAIN]

    clock["now"] += settings.MODEL_REST_SECONDS
    assert stream(service) == ["groq"]
    assert asked == [MAIN, MAIN]
