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
import time
from dataclasses import dataclass

import httpx
from google import genai
from google.genai import errors, types

from app.core.config import settings

logger = logging.getLogger(__name__)

# HTTP codes worth retrying or falling back on.
TRANSIENT_CODES = {408, 429, 500, 502, 503, 504}


class LLMNotConfiguredError(RuntimeError):
    pass


class LLMUnavailableError(RuntimeError):
    pass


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

    def _config(self, system: str | None, json_schema: dict | None = None, temperature=None):

        options = {}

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
    def _is_quota(error: Exception) -> bool:

        return isinstance(error, errors.APIError) and error.code == 429

    def _with_fallback(self, models: list[str], call):
        """Run call(model) across the fallback chain with retries."""

        last_error = None

        for model in models:

            for attempt in range(settings.LLM_MAX_RETRIES + 1):

                try:
                    return call(model)

                except LLMNotConfiguredError:
                    raise

                except Exception as error:

                    last_error = error

                    if not self._is_transient(error):
                        raise

                    logger.warning("Gemini %s failed (attempt %s): %s", model, attempt + 1, error)

                    # An exhausted free quota will not recover in seconds:
                    # move straight to the next model.
                    if self._is_quota(error) and "quota" in str(error).lower():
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
    ) -> str:

        contents = self._contents(prompt, history)
        config = self._config(system)

        def call(model):
            response = self.client.models.generate_content(
                model=model, contents=contents, config=config
            )
            return response.text or ""

        return self._with_fallback(models or settings.gemini_models, call)

    def generate_json(
        self,
        prompt: str,
        schema: dict,
        system: str | None = None,
        models: list[str] | None = None,
    ) -> dict:

        contents = self._contents(prompt, None)
        config = self._config(system, json_schema=schema)

        def call(model):
            response = self.client.models.generate_content(
                model=model, contents=contents, config=config
            )
            return json.loads(response.text or "{}")

        return self._with_fallback(
            models or [settings.GEMINI_FAST_MODEL, *settings.gemini_models],
            call,
        )

    def generate_stream(
        self,
        prompt: str,
        system: str | None = None,
        history: list[ChatTurn] | None = None,
        models: list[str] | None = None,
    ):
        """Yield text pieces. Falls back to the next model only if a model
        fails before producing any text (a half-written answer can't be
        restarted on another model without repeating itself)."""

        contents = self._contents(prompt, history)
        config = self._config(system)
        last_error = None

        for model in models or settings.gemini_models:

            for attempt in range(settings.LLM_MAX_RETRIES + 1):

                produced = False

                try:
                    for piece in self.client.models.generate_content_stream(
                        model=model, contents=contents, config=config
                    ):
                        if piece.text:
                            produced = True
                            yield piece.text

                    return

                except LLMNotConfiguredError:
                    raise

                except Exception as error:

                    if produced or not self._is_transient(error):
                        raise

                    last_error = error
                    logger.warning("Gemini stream %s failed (attempt %s): %s", model, attempt + 1, error)

                    if self._is_quota(error) and "quota" in str(error).lower():
                        break

                    if attempt < settings.LLM_MAX_RETRIES:
                        time.sleep(1.5 * (2 ** attempt))

        raise LLMUnavailableError(
            "Gemini is busy or out of free quota on every configured model. "
            "Wait a minute and try again."
        ) from last_error
