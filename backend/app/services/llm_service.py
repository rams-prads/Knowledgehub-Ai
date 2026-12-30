"""The answer chain: Gemini's main model, then Gemini's lighter models,
then Groq (ANSWER_CHAIN).

Gemini's main model writes the best answers but allows few free requests a
day. Once it is out of quota or overloaded, the lighter models answer (far
more free requests a day). Groq, another company's service, is there for
when Google's are all busy. A model that is not configured (no API key) is
skipped.

When a model stops partway through a streamed answer and the next model
takes over, RESTART is yielded first so the reader drops the half answer.
"""

import logging
import time

import httpx
from google.genai import errors as genai_errors

from app.core import tuning
from app.core.config import settings
from app.core.timing import Timer
from app.providers.gemini_provider import (
    RESTART,
    ChatTurn,
    GeminiProvider,
    LLMNotConfiguredError,
    LLMUnavailableError,
)
from app.providers.groq_provider import Compact, GroqProvider

logger = logging.getLogger(__name__)

# Failures that move the chain to the next model. Gemini raises its own
# errors for problems that retrying the same model will not fix (a refused
# request, a bad key); the next model may still answer.
NEXT_MODEL_ERRORS = (LLMUnavailableError, genai_errors.APIError, httpx.HTTPError)

# Seconds of the question's time budget kept back for Groq, so a slow
# Gemini cannot use up all of it.
GROQ_RESERVE_SECONDS = 70
# A failure that took at least this long is a stall, not a refusal.
SLOW_FAILURE_SECONDS = 5
LITE_REST_SECONDS = 90

ALL_BUSY = (
    "Every AI model is busy or out of free quota right now. "
    "Wait a minute and ask again."
)


class LLMService:

    _provider = None
    _groq = None

    def __init__(self):

        # One client each for the whole process.
        if LLMService._provider is None:
            LLMService._provider = GeminiProvider()

        if LLMService._groq is None:
            LLMService._groq = GroqProvider()

    @property
    def provider(self):
        """The Gemini provider (kept for callers and tests that use it)."""

        return LLMService._provider

    @property
    def groq(self):

        return LLMService._groq

    def _stages(self, kind: str, compact: Compact | None = None):
        """(name, call) pairs in the order they are tried. call takes a
        dict of arguments and returns a result or a stream."""

        gemini = self.provider
        main = [tuning.get("GEMINI_MODEL")]
        rest = [m for m in settings.gemini_models if m not in (*main, settings.GEMINI_MODEL)]

        method = "generate_stream" if kind == "stream" else "generate"

        order = [name.strip().lower() for name in str(tuning.get("ANSWER_CHAIN")).split(",")]
        order = list(dict.fromkeys(order))

        def patience(name):
            """A stalled stream is dropped sooner while another model is
            still waiting to be asked."""

            if kind != "stream":
                return {}

            later = [n for n in order[order.index(name) + 1:] if n != "groq" or self.groq.configured] if name in order else []

            return {"silence": settings.GEMINI_FIRST_WORDS_SECONDS} if later else {}

        # One time budget for the whole chain (LLM_DEADLINE_SECONDS), with
        # part of it held back for Groq when Groq is set up.
        deadline = main_deadline = None

        if settings.LLM_DEADLINE_SECONDS > 0:
            deadline = time.monotonic() + settings.LLM_DEADLINE_SECONDS
            main_deadline = deadline

            if self.groq.configured:
                main_deadline = deadline - min(GROQ_RESERVE_SECONDS, settings.LLM_DEADLINE_SECONDS / 2)

        # The lighter models leave Groq its time only when it comes after.
        groq_later = "lite" in order and "groq" in order[order.index("lite"):]
        lite_deadline = main_deadline if groq_later else deadline

        available = {
            "gemini": (f"gemini {main[0]}", lambda a: getattr(gemini, method)(
                a["prompt"], system=a["system"], history=a["history"], models=main,
                deadline=main_deadline, **patience("gemini"),
            )),
            "groq": (f"groq {settings.GROQ_MODEL}", lambda a: getattr(self.groq, method)(
                a["prompt"], system=a["system"], history=a["history"], compact=compact,
                deadline=deadline,
            )),
        }

        if rest:
            available["lite"] = (f"gemini {', '.join(rest)}", lambda a: getattr(gemini, method)(
                a["prompt"], system=a["system"], history=a["history"], models=rest,
                deadline=lite_deadline,
                **patience("lite"),
            ))

        stages = [available[name] for name in order if name in available]

        return stages or list(available.values())

    # Models that kept someone waiting and wrote nothing: name → when they
    # may go first again. Kept per server copy.
    _resting: dict[str, float] = {}

    def _rested(self, stages):
        """The stages with any resting model moved to the end: on a day when
        Gemini's main model stalls, only one question in a while pays for
        finding that out."""

        now = time.monotonic()
        resting = [stage for stage in stages if LLMService._resting.get(stage[0], 0) > now]

        return [stage for stage in stages if stage not in resting] + resting

    @staticmethod
    def _rest(name: str, started: float):
        """Called when a model failed. One that refused at once costs
        nothing to ask again; one that sat on the question does."""

        if settings.MODEL_REST_SECONDS > 0 and time.monotonic() - started >= SLOW_FAILURE_SECONDS:
            # The lighter models recover quickly and are the better backup,
            # so they are asked again sooner.
            most = LITE_REST_SECONDS if "lite" in name else settings.MODEL_REST_SECONDS
            LLMService._resting[name] = time.monotonic() + min(most, settings.MODEL_REST_SECONDS)

    @staticmethod
    def _give_up(configured: bool, last_error: Exception | None, not_configured: Exception | None):

        if not configured:
            raise not_configured or LLMNotConfiguredError("No AI model is configured.")

        raise LLMUnavailableError(ALL_BUSY) from last_error

    def _run(self, stages, arguments, timer: Timer | None = None, label: str = "answer"):

        last_error = not_configured = None
        configured = False

        for name, call in stages:

            if timer:
                timer.event(f"{label}: trying {name}")

            started = time.monotonic()

            try:
                result = call(arguments)
                logger.info("Answered by %s", name)

                if timer:
                    timer.event(f"{label}: done by {name}")
                    timer.note(f"{label}_model", name)

                return result

            except LLMNotConfiguredError as error:
                not_configured = not_configured or error

            except NEXT_MODEL_ERRORS as error:
                configured = True
                last_error = error
                logger.warning("%s unavailable, trying the next model: %s", name, error)

                if timer:
                    timer.event(f"{label}: {name} failed", error=str(error)[:160])

                if label == "answer":
                    self._rest(name, started)

        self._give_up(configured, last_error, not_configured)

    # ---------------------------------------------------------------- API

    def generate_answer(
        self,
        prompt: str,
        system: str | None = None,
        history: list[ChatTurn] | None = None,
        compact: Compact | None = None,
        timer: Timer | None = None,
    ) -> str:

        return self._run(
            self._rested(self._stages("answer", compact)),
            {"prompt": prompt, "system": system, "history": history},
            timer,
        )

    def generate_answer_stream(
        self,
        prompt: str,
        system: str | None = None,
        history: list[ChatTurn] | None = None,
        compact: Compact | None = None,
        timer: Timer | None = None,
    ):

        arguments = {"prompt": prompt, "system": system, "history": history}
        last_error = not_configured = None
        configured = False

        for name, call in self._rested(self._stages("stream", compact)):

            produced = False
            first = True
            started = time.monotonic()

            if timer:
                timer.event(f"answer: trying {name}")

            try:
                for piece in call(arguments):

                    if piece is RESTART:
                        produced = False
                        first = True

                        if timer:
                            timer.event(f"answer: {name} stopped partway, writing again")
                    else:
                        produced = True

                        if first and timer:
                            timer.event(f"answer: first words from {name}")

                        first = False

                    yield piece

                logger.info("Answered by %s", name)

                if timer:
                    timer.event(f"answer: done by {name}")
                    timer.note("answer_model", name)

                return

            except LLMNotConfiguredError as error:
                not_configured = not_configured or error

            except NEXT_MODEL_ERRORS as error:
                configured = True
                last_error = error
                logger.warning("%s unavailable, trying the next model: %s", name, error)

                if timer:
                    timer.event(f"answer: {name} failed", error=str(error)[:160])

                # The next model writes the answer from the start.
                if produced:
                    yield RESTART
                else:
                    self._rest(name, started)

        self._give_up(configured, last_error, not_configured)

    def generate_json(
        self,
        prompt: str,
        schema: dict,
        system: str | None = None,
        timer: Timer | None = None,
        label: str = "rewrite",
        budget: float | None = None,
        groq_prompt: str | None = None,
    ) -> dict:
        """A small structured answer (rewriting a question, picking
        passages) from Gemini's small models.

        groq_prompt is a short version of the prompt for Groq, asked only
        when Gemini fails: Groq's per-minute allowance is mostly needed for
        the answer. Without it Groq is not asked. With
        QUERY_REWRITE_PROVIDER=groq it is asked first."""

        gemini = ("gemini", lambda a: self.provider.generate_json(
            prompt, schema=schema, system=system, budget=budget,
        ))
        stages = [gemini]

        if groq_prompt and self.groq.configured:

            groq = (f"groq {settings.GROQ_MODEL}", lambda a: self.groq.generate_json(
                groq_prompt, schema=schema, system=system, budget=budget,
            ))
            first = str(tuning.get("QUERY_REWRITE_PROVIDER")).strip().lower() == "groq"
            stages = [groq, gemini] if first else [gemini, groq]

        return self._run(stages, {}, timer, label=label)
