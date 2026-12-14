"""The answer chain: Gemini's main model, then Groq, then Gemini's lighter
models.

Gemini's main model writes the best answers but allows few free requests a
day. Once it is out of quota or overloaded, Groq answers (far more free
requests a day). Gemini's lighter models are the last resort. A model that
is not configured (no API key) is skipped.

When a model stops partway through a streamed answer and the next model
takes over, RESTART is yielded first so the reader drops the half answer.
"""

import logging
import time

import httpx
from google.genai import errors as genai_errors

from app.core.config import settings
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
        main = [settings.GEMINI_MODEL]
        rest = [m for m in settings.gemini_models if m not in main]

        if kind == "json":
            # Query rewriting stays on Gemini's fast model, as before. It
            # does not fall back to Groq: Groq's per-minute token cap is kept
            # for the answer, and search has a rule-based fallback anyway.
            return [
                ("gemini", lambda a: gemini.generate_json(
                    a["prompt"], schema=a["schema"], system=a["system"],
                    models=[settings.GEMINI_FAST_MODEL, *settings.gemini_models],
                )),
            ]

        method = "generate_stream" if kind == "stream" else "generate"

        # One time budget for the whole chain (LLM_DEADLINE_SECONDS), with
        # part of it held back for Groq when Groq is set up.
        deadline = main_deadline = None

        if settings.LLM_DEADLINE_SECONDS > 0:
            deadline = time.monotonic() + settings.LLM_DEADLINE_SECONDS
            main_deadline = deadline

            if self.groq.configured:
                main_deadline = deadline - min(GROQ_RESERVE_SECONDS, settings.LLM_DEADLINE_SECONDS / 2)

        stages = [
            (f"gemini {main[0]}", lambda a: getattr(gemini, method)(
                a["prompt"], system=a["system"], history=a["history"], models=main,
                deadline=main_deadline,
            )),
            (f"groq {settings.GROQ_MODEL}", lambda a: getattr(self.groq, method)(
                a["prompt"], system=a["system"], history=a["history"], compact=compact,
                deadline=deadline,
            )),
        ]

        if rest:
            stages.append((f"gemini {', '.join(rest)}", lambda a: getattr(gemini, method)(
                a["prompt"], system=a["system"], history=a["history"], models=rest,
                deadline=deadline,
            )))

        return stages

    @staticmethod
    def _give_up(configured: bool, last_error: Exception | None, not_configured: Exception | None):

        if not configured:
            raise not_configured or LLMNotConfiguredError("No AI model is configured.")

        raise LLMUnavailableError(ALL_BUSY) from last_error

    def _run(self, stages, arguments):

        last_error = not_configured = None
        configured = False

        for name, call in stages:

            try:
                result = call(arguments)
                logger.info("Answered by %s", name)
                return result

            except LLMNotConfiguredError as error:
                not_configured = not_configured or error

            except NEXT_MODEL_ERRORS as error:
                configured = True
                last_error = error
                logger.warning("%s unavailable, trying the next model: %s", name, error)

        self._give_up(configured, last_error, not_configured)

    # ---------------------------------------------------------------- API

    def generate_answer(
        self,
        prompt: str,
        system: str | None = None,
        history: list[ChatTurn] | None = None,
        compact: Compact | None = None,
    ) -> str:

        return self._run(
            self._stages("answer", compact),
            {"prompt": prompt, "system": system, "history": history},
        )

    def generate_answer_stream(
        self,
        prompt: str,
        system: str | None = None,
        history: list[ChatTurn] | None = None,
        compact: Compact | None = None,
    ):

        arguments = {"prompt": prompt, "system": system, "history": history}
        last_error = not_configured = None
        configured = False

        for name, call in self._stages("stream", compact):

            produced = False

            try:
                for piece in call(arguments):

                    if piece is RESTART:
                        produced = False
                    else:
                        produced = True

                    yield piece

                logger.info("Answered by %s", name)
                return

            except LLMNotConfiguredError as error:
                not_configured = not_configured or error

            except NEXT_MODEL_ERRORS as error:
                configured = True
                last_error = error
                logger.warning("%s unavailable, trying the next model: %s", name, error)

                # The next model writes the answer from the start.
                if produced:
                    yield RESTART

        self._give_up(configured, last_error, not_configured)

    def generate_json(self, prompt: str, schema: dict, system: str | None = None) -> dict:

        return self._run(
            self._stages("json"),
            {"prompt": prompt, "schema": schema, "system": system},
        )
