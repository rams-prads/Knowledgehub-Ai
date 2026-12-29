"""Groq, the second model in the answer chain.

Groq serves open models through an OpenAI-compatible API. Its free tier
allows far more requests a day than Gemini's main model, but it caps tokens
per minute (prompt and answer counted together), so the prompt is trimmed
to GROQ_MAX_INPUT_TOKENS before it is sent: earlier conversation first,
then the least relevant extracts.

Every failure (out of quota, too many tokens this minute, a bad key, a
dropped connection) is raised as LLMUnavailableError without retrying, so
the chain moves straight on to the next model.
"""

import json
import logging
import time
from collections.abc import Callable

import httpx

from app.core import tuning
from app.core.config import settings
from app.providers.gemini_provider import ChatTurn, LLMNotConfiguredError, LLMUnavailableError

logger = logging.getLogger(__name__)

# English legal text runs at about 4 characters a token; 3.5 leaves a
# margin so a trimmed prompt does not land just over the per-minute cap.
CHARS_PER_TOKEN = 3.5
# Role labels and message framing.
MESSAGE_OVERHEAD_CHARS = 40
# Groq gets the last exchange only, shortened: the extracts matter more.
HISTORY_TURNS = 2
HISTORY_TURN_CHARS = 600
# Room for a small JSON reply, the model's short reasoning included.
JSON_MAX_TOKENS = 700

QUESTION_MARKER = "================ USER QUESTION"
EXTRACT_MARKER = "\n[Document: "

# Builds the user prompt again with at most this many characters, keeping
# the most relevant extracts. Supplied by the chat service.
Compact = Callable[[int], str]


def estimate_tokens(text: str) -> int:

    return int(len(text) / CHARS_PER_TOKEN) + 1


def cut_context(prompt: str, max_chars: int) -> str:
    """Shorten the DOCUMENT CONTEXT part of a prompt to fit max_chars,
    ending on a whole extract where possible, and keep the question."""

    if len(prompt) <= max_chars:
        return prompt

    head, marker, tail = prompt.partition(QUESTION_MARKER)

    if not marker:
        # Not a retrieval prompt: keep the end, where the question is.
        return prompt[-max_chars:]

    keep = max(0, max_chars - len(marker) - len(tail))
    head = head[:keep]
    boundary = head.rfind(EXTRACT_MARKER)

    if boundary > 0:
        head = head[:boundary]

    return head.rstrip() + "\n\n" + marker + tail


class GroqProvider:

    def __init__(self):

        self._client = None

    @property
    def configured(self) -> bool:

        return bool(settings.GROQ_API_KEY)

    @property
    def client(self) -> httpx.Client:

        if not self.configured:
            raise LLMNotConfiguredError("No Groq API key is configured (GROQ_API_KEY).")

        if self._client is None:
            self._client = httpx.Client(
                base_url=settings.GROQ_BASE_URL,
                headers={"Authorization": f"Bearer {settings.GROQ_API_KEY}"},
                timeout=settings.GROQ_TIMEOUT_SECONDS,
            )

        return self._client

    # ------------------------------------------------------------ helpers

    @staticmethod
    def fit(
        system: str | None,
        prompt: str,
        history: list[ChatTurn] | None,
        compact: Compact | None = None,
    ) -> tuple[str | None, str, list[ChatTurn]]:
        """Trim the request to GROQ_MAX_INPUT_TOKENS."""

        budget = int(settings.GROQ_MAX_INPUT_TOKENS * CHARS_PER_TOKEN)
        system = system or ""

        turns = [
            ChatTurn(turn.role, turn.content[:HISTORY_TURN_CHARS])
            for turn in (history or [])[-HISTORY_TURNS:]
            if turn.content.strip()
        ]

        def size():
            return (
                len(system) + len(prompt)
                + sum(len(turn.content) + MESSAGE_OVERHEAD_CHARS for turn in turns)
                + 2 * MESSAGE_OVERHEAD_CHARS
            )

        if size() > budget:
            turns = []

        if size() > budget:

            room = max(0, budget - len(system) - 2 * MESSAGE_OVERHEAD_CHARS)

            if compact is not None:
                prompt = compact(room)

            prompt = cut_context(prompt, room)

        return system or None, prompt, turns

    @staticmethod
    def _messages(system: str | None, prompt: str, history: list[ChatTurn]) -> list[dict]:

        messages = [{"role": "system", "content": system}] if system else []

        for turn in history:
            messages.append({
                "role": "assistant" if turn.role == "assistant" else "user",
                "content": turn.content,
            })

        messages.append({"role": "user", "content": prompt})

        return messages

    @staticmethod
    def _body(
        messages: list[dict], stream: bool, json_mode: bool = False, max_tokens: int | None = None
    ) -> dict:

        body = {
            "model": settings.GROQ_MODEL,
            "messages": messages,
            "max_completion_tokens": max_tokens or settings.GROQ_MAX_COMPLETION_TOKENS,
            "stream": stream,
        }

        # gpt-oss models think before they answer. Keep that short, and
        # leave it out of the response.
        if settings.GROQ_MODEL.startswith("openai/gpt-oss"):
            body["reasoning_effort"] = tuning.get("GROQ_REASONING_EFFORT")
            body["include_reasoning"] = False

        if json_mode:
            body["response_format"] = {"type": "json_object"}

        return body

    @staticmethod
    def _failure(response: httpx.Response) -> LLMUnavailableError:

        try:
            detail = response.json().get("error", {}).get("message", "")
        except Exception:
            detail = response.text[:200]

        logger.warning("Groq %s returned %s: %s", settings.GROQ_MODEL, response.status_code, detail)

        if response.status_code in (413, 429):
            reason = "Groq is at its free limit right now."
        elif response.status_code in (401, 403):
            reason = "Groq turned down the API key."
        else:
            reason = "Groq could not answer right now."

        return LLMUnavailableError(reason)

    @staticmethod
    def _timeout(deadline: float | None) -> float:
        """Seconds this call may take: GROQ_TIMEOUT_SECONDS, or less when
        the question's time budget is nearly used up."""

        if deadline is None:
            return settings.GROQ_TIMEOUT_SECONDS

        remaining = deadline - time.monotonic()

        if remaining < 5:
            raise LLMUnavailableError("No time is left to ask Groq.")

        return min(settings.GROQ_TIMEOUT_SECONDS, remaining)

    def _post(self, body: dict, deadline: float | None = None) -> dict:

        timeout = self._timeout(deadline)

        try:
            response = self.client.post("/chat/completions", json=body, timeout=timeout)
        except httpx.HTTPError as error:
            logger.warning("Groq %s request failed: %s", settings.GROQ_MODEL, error)
            raise LLMUnavailableError("Groq could not be reached.") from error

        if response.status_code != 200:
            raise self._failure(response)

        return response.json()

    # ---------------------------------------------------------------- API

    def generate(
        self,
        prompt: str,
        system: str | None = None,
        history: list[ChatTurn] | None = None,
        compact: Compact | None = None,
        deadline: float | None = None,
    ) -> str:

        system, prompt, history = self.fit(system, prompt, history, compact)
        data = self._post(self._body(self._messages(system, prompt, history), stream=False), deadline)

        return data["choices"][0]["message"].get("content") or ""

    def generate_json(
        self, prompt: str, schema: dict, system: str | None = None, budget: float | None = None
    ) -> dict:

        # JSON mode works on every Groq chat model; the schema goes in the
        # instructions so the model knows the shape to return.
        system = (
            (system or "").strip()
            + "\n\nReply with one JSON object only, matching this JSON schema:\n"
            + json.dumps(schema)
        ).strip()

        system, prompt, _ = self.fit(system, prompt, None)
        # Groq counts the room kept for the reply against its per-minute
        # limit, so a small reply asks for little and leaves the rest for
        # the answer itself.
        data = self._post(
            self._body(self._messages(system, prompt, []), stream=False, json_mode=True, max_tokens=JSON_MAX_TOKENS),
            time.monotonic() + max(budget, 5) if budget else None,
        )

        try:
            return json.loads(data["choices"][0]["message"].get("content") or "{}")
        except json.JSONDecodeError as error:
            raise LLMUnavailableError("Groq returned malformed JSON.") from error

    def generate_stream(
        self,
        prompt: str,
        system: str | None = None,
        history: list[ChatTurn] | None = None,
        compact: Compact | None = None,
        deadline: float | None = None,
    ):
        """Yield text pieces. A failure partway raises LLMUnavailableError;
        the chain then drops the half-written text."""

        system, prompt, history = self.fit(system, prompt, history, compact)
        body = self._body(self._messages(system, prompt, history), stream=True)
        timeout = self._timeout(deadline)

        try:
            with self.client.stream("POST", "/chat/completions", json=body, timeout=timeout) as response:

                if response.status_code != 200:
                    response.read()
                    raise self._failure(response)

                for line in response.iter_lines():

                    if not line.startswith("data:"):
                        continue

                    data = line[len("data:"):].strip()

                    if data == "[DONE]":
                        return

                    chunk = json.loads(data)

                    if chunk.get("error"):
                        logger.warning("Groq stream error: %s", chunk["error"])
                        raise LLMUnavailableError("Groq stopped partway through the answer.")

                    for choice in chunk.get("choices") or []:
                        text = (choice.get("delta") or {}).get("content")

                        if text:
                            yield text

        except httpx.HTTPError as error:
            logger.warning("Groq %s stream failed: %s", settings.GROQ_MODEL, error)
            raise LLMUnavailableError("Groq stopped partway through the answer.") from error
