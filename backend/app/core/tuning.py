"""Per-request overrides of a few settings, for the speed test endpoint.

The test endpoint answers a question with, say, Gemini's thinking turned
down, to compare it with the normal settings on the same server. It runs
the whole question in one thread, so a context variable carries the
overrides to every stage. Normal requests set none and read the settings.
"""

from contextvars import ContextVar

from app.core.config import settings

_overrides: ContextVar[dict | None] = ContextVar("kh_setting_overrides", default=None)


def get(name: str):

    overrides = _overrides.get()

    if overrides and name in overrides:
        return overrides[name]

    return getattr(settings, name)


def use(**values):
    """Set overrides; returns a token for reset()."""

    return _overrides.set({**(_overrides.get() or {}), **values})


def reset(token) -> None:

    _overrides.reset(token)
