"""Login building blocks that need no database."""

import time

import pytest

from app.core.config import settings
from app.services import auth_service
from app.services.auth_service import (
    LoginThrottle,
    hash_password,
    make_token,
    needs_renewal,
    read_token,
    verify_password,
)


@pytest.fixture()
def secret(monkeypatch):
    monkeypatch.setattr(settings, "SECRET_KEY", "s" * 48)


def test_password_hash_round_trip():
    stored = hash_password("correct horse")

    assert stored.startswith("scrypt$")
    assert "correct horse" not in stored
    assert verify_password("correct horse", stored)
    assert not verify_password("wrong horse", stored)
    assert hash_password("correct horse") != stored  # salted


def test_broken_hash_never_verifies():
    assert not verify_password("anything", "not-a-hash")
    assert not verify_password("anything", "")


def test_token_round_trip(secret):
    token = make_token("user_abc")

    assert read_token(token) == "user_abc"


def test_tampered_or_foreign_token_is_refused(secret, monkeypatch):
    token = make_token("user_abc")
    user_id, expires, signature = token.split(".")

    assert read_token(f"user_xyz.{expires}.{signature}") is None
    assert read_token(f"{user_id}.{int(expires) + 999}.{signature}") is None
    assert read_token("garbage") is None
    assert read_token(None) is None

    monkeypatch.setattr(settings, "SECRET_KEY", "t" * 48)
    assert read_token(token) is None


def test_expired_token_is_refused(secret, monkeypatch):
    token = make_token("user_abc", hours=1)
    later = time.time() + 2 * 3600
    monkeypatch.setattr(auth_service.time, "time", lambda: later)

    assert read_token(token) is None


def test_no_secret_means_no_valid_tokens(secret, monkeypatch):
    token = make_token("user_abc")
    monkeypatch.setattr(settings, "SECRET_KEY", "")

    assert read_token(token) is None


def test_throttle_blocks_after_repeated_failures():
    throttle = LoginThrottle()

    for _ in range(auth_service.MAX_FAILURES):
        assert not throttle.blocked("user:dean")
        throttle.fail("user:dean", "client:1.2.3.4")

    assert throttle.blocked("user:dean")
    # The shared address allows more failures than one username does.
    assert not throttle.blocked("client:1.2.3.4")
    assert not throttle.blocked("user:registrar")

    throttle.clear("user:dean")
    assert not throttle.blocked("user:dean")


def test_startup_refuses_login_without_a_secret(monkeypatch):
    import main

    monkeypatch.setattr(settings, "AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "SECRET_KEY", "short")

    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        main.check_auth_settings()

    monkeypatch.setattr(settings, "SECRET_KEY", "s" * 48)
    main.check_auth_settings()


def test_sessions_renew_only_past_half_life(secret, monkeypatch):
    monkeypatch.setattr(settings, "SESSION_HOURS", 12)

    assert not needs_renewal(make_token("user_1", hours=12))
    assert needs_renewal(make_token("user_1", hours=5))
    assert not needs_renewal(make_token("user_1", hours=5) + "x")  # forged
    assert not needs_renewal(None)
