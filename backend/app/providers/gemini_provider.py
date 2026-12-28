"""Gemini access with the free tier in mind.

- The system prompt goes in as a real system instruction, and earlier
  conversation turns as real user/model turns.
- Transient failures (rate limits, overload, timeouts) are retried with
  backoff, then the next model in GEMINI_FALLBACK_MODELS is tried. Free-tier
  quotas are per model, so the fallback keeps answers coming when the main
  model's daily quota runs out.
- The client is created on first use, so the app starts (and search works)
  without an API key.
"""

import json
import logging
import math
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass

import httpx
from google import genai
from google.genai import errors, types

from app.core import tuning
from app.core.config import settings

logger = logging.getLogger(__name__)

# HTTP codes worth retrying or falling back on.
TRANSIENT_CODES = {408, 429, 500, 502, 503, 504}
# Google refuses a request that asks for a shorter deadline than this.
MIN_SERVER_SECONDS = 10


class LLMNotConfiguredError(RuntimeError):
    pass


class LLMUnavailableError(RuntimeError):
    pass


class StreamRestart:
    """Yielded by generate_stream when Gemini dropped an answer partway and
    it is being written again from the start: the caller throws away the
    text it has received so far."""

    def __repr__(self):
        return "RESTART"


RESTART = StreamRestart()


@dataclass
class ChatTurn:
    role: str  # "user" or "assistant"
    content: str


class GeminiProvider:

    def __init__(self):

        self._client = None

    @property
    def client(self):

        if not settings.GEMINI_API_KEY:
            raise LLMNotConfiguredError(
                "No Gemini API key is configured. Add GEMINI_API_KEY to backend/.env "
                "(free key: https://aistudio.google.com/apikey) and restart the server."
            )

        if self._client is None:
            self._client = genai.Client(
                api_key=settings.GEMINI_API_KEY,
                http_options=types.HttpOptions(timeout=settings.LLM_TIMEOUT_SECONDS * 1000),
            )

        return self._client

    # ------------------------------------------------------------ helpers

    def _contents(self, prompt: str, history: list[ChatTurn] | None):

        contents = []

        for turn in history or []:

            if not turn.content.strip():
                continue

            contents.append(
                types.Content(
                    role="model" if turn.role == "assistant" else "user",
                    parts=[types.Part(text=turn.content)],
                )
            )

        contents.append(types.Content(role="user", parts=[types.Part(text=prompt)]))

        return contents

    def _config(
        self,
        system: str | None,
        json_schema: dict | None = None,
        temperature=None,
        thinking: str | None = None,
    ):

        options = {}

        thinking = (thinking or "").strip().upper()

        if thinking:
            options["thinking_config"] = types.ThinkingConfig(thinking_level=thinking)

        if system:
            options["system_instruction"] = system

        temperature = settings.GEMINI_TEMPERATURE if temperature is None else temperature

        if temperature is not None:
            options["temperature"] = temperature

        if json_schema is not None:
            options["response_mime_type"] = "application/json"
            options["response_json_schema"] = json_schema

        return types.GenerateContentConfig(**options)

    @staticmethod
    def _is_transient(error: Exception) -> bool:

        if isinstance(error, errors.APIError):
            return error.code in TRANSIENT_CODES

        # Network-level failures (timeouts, dropped connections).
        return isinstance(error, (httpx.TransportError, TimeoutError, ConnectionError))

    @staticmethod
    def _thinking_refused(error: Exception, config) -> bool:
        """A model that takes no thinking level refuses the request (400)."""

        return (
            getattr(config, "thinking_config", None) is not None
            and isinstance(error, errors.APIError)
            and error.code == 400
            and "thinking" in str(error).lower()
        )

    @staticmethod
    def _without_thinking(config):

        return config.model_copy(update={"thinking_config": None})

    @staticmethod
    def _is_quota(error: Exception) -> bool:

        return isinstance(error, errors.APIError) and error.code == 429

    def _skip_model(self, error: Exception) -> bool:
        """True when retrying the same model is unlikely to help soon: an
        exhausted free quota, Google reporting the model overloaded (503),
        or the model running out of time (504, or no reply in time).

        A model that timed out once on the free tier usually times out
        again, and each try can cost the full timeout, so the next model is
        asked instead of the same one."""

        if self._is_quota(error) and "quota" in str(error).lower():
            return True

        if isinstance(error, errors.APIError):
            return error.code in (503, 504)

        return isinstance(error, (httpx.TransportError, TimeoutError, ConnectionError))

    @staticmethod
    def _deadline() -> float | None:

        if settings.LLM_DEADLINE_SECONDS > 0:
            return time.monotonic() + settings.LLM_DEADLINE_SECONDS

        return None

    @staticmethod
    def _check_deadline(deadline: float | None, last_error: Exception | None):

        if deadline is not None and time.monotonic() >= deadline:
            raise LLMUnavailableError(
                "Gemini is too busy to answer right now. Wait a minute and ask again."
            ) from last_error

    def _call_config(self, config, deadline: float | None, silence: float | None = None):
        """Shorten the HTTP timeout so one slow call cannot use up the time
        left for the question.

        With silence (streams only), the connection is given up when no
        bytes arrive for that many seconds, while Google is still told the
        whole time left, so a long answer that keeps arriving is not cut
        off by its server."""

        if silence:
            remaining = settings.LLM_TIMEOUT_SECONDS

            if deadline is not None:
                remaining = max(5, int(deadline - time.monotonic()))

            silence = min(silence, remaining)

            return config.model_copy(update={"http_options": types.HttpOptions(
                timeout=int(silence * 1000),
                headers={"X-Server-Timeout": str(max(MIN_SERVER_SECONDS, remaining))},
            )})

        if deadline is None:
            return config

        remaining = max(5, int(deadline - time.monotonic()))

        if remaining >= settings.LLM_TIMEOUT_SECONDS:
            return config

        return config.model_copy(update={"http_options": types.HttpOptions(
            timeout=remaining * 1000,
            headers={"X-Server-Timeout": str(max(MIN_SERVER_SECONDS, remaining))},
        )})

    def _with_fallback(self, models: list[str], call, deadline: float | None = None, state: dict | None = None):
        """Run call(model) across the fallback chain with retries. When
        state holds the request config and a model refuses its thinking
        level, the config loses the thinking level and the call is retried."""

        last_error = None
        deadline = deadline if deadline is not None else self._deadline()

        for model in models:

            for attempt in range(settings.LLM_MAX_RETRIES + 1):

                self._check_deadline(deadline, last_error)

                try:
                    return call(model, deadline)

                except LLMNotConfiguredError:
                    raise

                except Exception as error:

                    last_error = error

                    if state is not None and self._thinking_refused(error, state["config"]):
                        logger.warning("Gemini %s takes no thinking level, asking without one", model)
                        state["config"] = self._without_thinking(state["config"])
                        continue

                    if not self._is_transient(error):
                        raise

                    logger.warning("Gemini %s failed (attempt %s): %s", model, attempt + 1, error)

                    # An exhausted free quota or an overloaded model will not
                    # recover in seconds: move straight to the next model.
                    if self._skip_model(error):
                        break

                    if attempt < settings.LLM_MAX_RETRIES:
                        time.sleep(1.5 * (2 ** attempt))

        raise LLMUnavailableError(
            "Gemini is busy or out of free quota on every configured model. "
            "Wait a minute and try again."
        ) from last_error

    # ---------------------------------------------------------------- API

    def generate(
        self,
        prompt: str,
        system: str | None = None,
        history: list[ChatTurn] | None = None,
        models: list[str] | None = None,
        deadline: float | None = None,
    ) -> str:

        contents = self._contents(prompt, history)
        state = {"config": self._config(system, thinking=tuning.get("GEMINI_THINKING_LEVEL"))}

        def call(model, deadline):
            response = self.client.models.generate_content(
                model=model, contents=contents, config=self._call_config(state["config"], deadline)
            )
            return response.text or ""

        return self._with_fallback(models or settings.gemini_models, call, deadline, state)

    def generate_json(
        self,
        prompt: str,
        schema: dict,
        system: str | None = None,
        models: list[str] | None = None,
        budget: float | None = None,
    ) -> dict:
        """One small JSON answer, quickly.

        Models are asked one after the other, but a slow one is not waited
        for: after FAST_CALL_HEDGE_SECONDS the next is asked as well and the
        first good reply wins. A failed one brings the next forward."""

        models = models or settings.fast_models
        budget = budget or settings.QUERY_REWRITE_BUDGET_SECONDS or settings.LLM_TIMEOUT_SECONDS
        contents = self._contents(prompt, None)
        config = self._config(system, json_schema=schema, thinking=tuning.get("GEMINI_FAST_THINKING_LEVEL"))
        deadline = time.monotonic() + budget
        client = self.client

        def ask(model):

            remaining = max(1.0, deadline - time.monotonic())
            options = types.HttpOptions(
                timeout=int(remaining * 1000),
                # Google turns down a deadline under 10 s, so it is told at
                # least that; our own side still stops waiting on time.
                headers={"X-Server-Timeout": str(max(MIN_SERVER_SECONDS, math.ceil(remaining)))},
            )

            def call(config):
                response = client.models.generate_content(
                    model=model, contents=contents,
                    config=config.model_copy(update={"http_options": options}),
                )
                return json.loads(response.text or "{}")

            try:
                return call(config)
            except Exception as error:
                if self._thinking_refused(error, config):
                    return call(self._without_thinking(config))
                raise

        # Not a "with" block: leaving one would wait for the slow call.
        pool = ThreadPoolExecutor(max_workers=len(models), thread_name_prefix="fast-json")
        waiting = list(models)
        running = {}
        last_error = None

        try:
            while waiting or running:

                now = time.monotonic()

                if now >= deadline:
                    break

                if waiting:
                    model = waiting.pop(0)
                    running[pool.submit(ask, model)] = model

                patience = deadline - time.monotonic()

                if waiting:
                    patience = min(patience, settings.FAST_CALL_HEDGE_SECONDS)

                done, _ = wait(running, timeout=max(0.0, patience), return_when=FIRST_COMPLETED)

                for future in done:

                    model = running.pop(future)

                    try:
                        return future.result()
                    except Exception as error:
                        last_error = error
                        logger.warning("Gemini %s gave no JSON: %s", model, error)

        finally:
            pool.shutdown(wait=False, cancel_futures=True)

        raise LLMUnavailableError(
            f"Gemini's small models did not answer in time ({str(last_error)[:120]})"
            if last_error else "Gemini's small models did not answer in time"
        ) from last_error

    def generate_stream(
        self,
        prompt: str,
        system: str | None = None,
        history: list[ChatTurn] | None = None,
        models: list[str] | None = None,
        deadline: float | None = None,
        silence: float | None = None,
    ):
        """Yield text pieces.

        A model that fails before producing text is retried, then the next
        model is tried. A model that fails partway through (Gemini's free
        tier sometimes drops a stream with 504 DEADLINE_EXCEEDED or a read
        timeout) is retried too: RESTART is yielded first, so the caller
        drops the half-written text instead of repeating it, and the answer
        is written again from the start. That happens at most
        LLM_STREAM_RESTARTS times per question, and never past the
        LLM_DEADLINE_SECONDS budget (or the deadline passed in)."""

        contents = self._contents(prompt, history)
        config = self._config(system, thinking=tuning.get("GEMINI_THINKING_LEVEL"))
        last_error = None
        deadline = deadline if deadline is not None else self._deadline()
        restarts = 0
        models = models or settings.gemini_models
        patience = silence or settings.GEMINI_STREAM_SILENCE_SECONDS or None

        for model in models:

            # Wait less for a stalled model while another can still be asked.
            if patience and model != models[-1]:
                quick = "lite" in model
                silence = min(patience, (
                    settings.GEMINI_LITE_FIRST_WORDS_SECONDS if quick else settings.GEMINI_FIRST_WORDS_SECONDS
                ))
            else:
                silence = patience

            for attempt in range(settings.LLM_MAX_RETRIES + 1):

                self._check_deadline(deadline, last_error)
                produced = False

                try:
                    for piece in self.client.models.generate_content_stream(
                        model=model,
                        contents=contents,
                        config=self._call_config(
                            config, deadline,
                            silence=silence,
                        ),
                    ):
                        if piece.text:
                            produced = True
                            yield piece.text

                    return

                except LLMNotConfiguredError:
                    raise

                except Exception as error:

                    if not produced and self._thinking_refused(error, config):
                        logger.warning("Gemini %s takes no thinking level, asking without one", model)
                        config = self._without_thinking(config)
                        last_error = error
                        continue

                    if not self._is_transient(error):
                        raise

                    last_error = error

                    if produced:

                        if restarts >= settings.LLM_STREAM_RESTARTS:
                            raise LLMUnavailableError(
                                "Gemini kept stopping partway through the answer. Wait a minute and ask again."
                            ) from error

                        restarts += 1
                        logger.warning(
                            "Gemini stream %s stopped partway (attempt %s), writing the answer again: %s",
                            model, attempt + 1, error,
                        )
                        yield RESTART

                    else:
                        logger.warning("Gemini stream %s failed (attempt %s): %s", model, attempt + 1, error)

                    if self._skip_model(error):
                        break

                    if attempt < settings.LLM_MAX_RETRIES:
                        time.sleep(1.5 * (2 ** attempt))

        raise LLMUnavailableError(
            "Gemini is busy or out of free quota on every configured model. "
            "Wait a minute and try again."
        ) from last_error
