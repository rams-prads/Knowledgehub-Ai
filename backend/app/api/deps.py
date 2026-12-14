"""Shared request dependencies."""


def current_user_id() -> str | None:
    """The signed-in user's id, or None when login is off."""

    return None
