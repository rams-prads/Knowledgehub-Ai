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

    def generate_stream(self, prompt, system=None, history=None, models=None, deadline=None):
        outcome = self._outcome(models)
        if outcome == "missing":
            raise LLMNotConfiguredError("no key")
        if outcome == "partial":
            yield "half "
            raise LLMUnavailableError("dropped")
        if outcome != "ok":
            raise LLMUnavailableError("busy")
        yield f"gemini {models[0]}"

    def generate_json(self, prompt, schema, system=None, models=None):
        raise LLMUnavailableError("busy")


class FakeGroq:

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

    def generate_json(self, prompt, schema, system=None):
        self.calls += 1
        return {}


MAIN = "gemini-main"
LITE = "gemini-lite"


@pytest.fixture()
def chain(monkeypatch):

    monkeypatch.setattr(settings, "GEMINI_MODEL", MAIN)
    monkeypatch.setattr(settings, "GEMINI_FALLBACK_MODELS", LITE)
    monkeypatch.setattr(settings, "GEMINI_FAST_MODEL", LITE)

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


def test_groq_answers_when_gemini_main_is_out_of_quota(chain):

    service = chain({MAIN: "busy", LITE: "ok"}, "ok")
    compact = lambda size: "short"

    assert service.generate_answer("q", compact=compact) == "groq"
    assert service.groq.compact is compact
    assert stream(service) == ["groq"]
    # Gemini's lighter model was not needed.
    assert [LITE] not in service.provider.calls


def test_gemini_lite_is_the_last_resort(chain):

    service = chain({MAIN: "busy", LITE: "ok"}, "busy")

    assert service.generate_answer("q") == f"gemini {LITE}"
    assert stream(service) == [f"gemini {LITE}"]


def test_a_half_answer_is_dropped_before_the_next_model_writes(chain):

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


def test_query_rewriting_leaves_groq_for_answers(chain):

    service = chain({MAIN: "busy", LITE: "busy"}, "ok")

    with pytest.raises(LLMUnavailableError):
        service.generate_json("q", schema={})

    assert service.groq.calls == 0


def test_compact_prompt_keeps_the_most_relevant_extracts():

    from types import SimpleNamespace

    from app.services.chat_service import ChatService, Prepared

    def hit(index, text):
        chunk = SimpleNamespace(
            document_id="doc", chunk_index=index * 10, section_title=f"Statute {index}",
            document=SimpleNamespace(original_filename="act.txt"),
            page_start=index, page_end=index, text=text,
        )
        return SimpleNamespace(chunk=chunk)

    # Relevance order: Statute 5 is the best match, Statute 1 the weakest.
    hits = [hit(5, "quorum " * 100), hit(3, "notice " * 100), hit(1, "filler " * 100)]
    service = ChatService.__new__(ChatService)
    from app.prompts.prompt_builder import PromptBuilder
    from app.services.context_builder_service import ContextBuilderService

    service.prompt_builder = PromptBuilder()
    service.context_builder = ContextBuilderService()

    prepared = Prepared(
        plan=SimpleNamespace(standalone="What is the quorum?"),
        result=SimpleNamespace(hits=hits),
    )
    request = SimpleNamespace(query="What is the quorum?")
    compact = service._compactor(request, prepared)

    short = compact(2200)

    assert len(short) <= 2200
    assert "Statute 5" in short and "Statute 3" in short
    assert "Statute 1" not in short
    assert short.rstrip().endswith("What is the quorum?")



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
