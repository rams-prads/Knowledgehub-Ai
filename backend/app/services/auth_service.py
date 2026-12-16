"""Optional login: users, password hashing and signed session tokens.

Everything here uses the Python standard library (hashlib.scrypt, hmac),
so login adds no dependency and costs nothing to run.

A session token is  <user id>.<expiry unix time>.<HMAC-SHA256 signature>,
signed with SECRET_KEY. It travels in an HttpOnly cookie for the browser,
or as "Authorization: Bearer <token>" for scripts such as the evaluation
harness. Changing SECRET_KEY signs everyone out.
"""

import base64
import hashlib
import hmac
import re
import secrets
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.user import User

ROLES = ("admin", "viewer")
USERNAME_RE = re.compile(r"^[A-Za-z0-9._@-]{3,80}$")
MIN_PASSWORD_LENGTH = 8

# scrypt parameters (about 16 MB and ~50 ms per hash on a laptop).
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1

# Failed logins allowed per username, and per client address (higher,
# because a whole college office can share one address), in the window.
MAX_FAILURES = 5
MAX_CLIENT_FAILURES = 20
FAILURE_WINDOW_SECONDS = 300


class AuthError(Exception):
    pass


def hash_password(password: str) -> str:

    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:

    try:
        _, n, r, p, salt, expected = stored.split("$")
        digest = hashlib.scrypt(
            password.encode(),
            salt=bytes.fromhex(salt),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected) // 2,
        )
    except (ValueError, TypeError):
        return False

    return hmac.compare_digest(digest.hex(), expected)


def _sign(message: str) -> str:

    mac = hmac.new(settings.SECRET_KEY.encode(), message.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def make_token(user_id: str, hours: int | None = None) -> str:

    expires = int(time.time()) + int((hours or settings.SESSION_HOURS) * 3600)
    payload = f"{user_id}.{expires}"
    return f"{payload}.{_sign(payload)}"


def _valid_parts(token: str | None) -> tuple[str, int] | None:
    """(user id, expiry) of a valid, unexpired token, else None."""

    if not token or not settings.SECRET_KEY:
        return None

    try:
        user_id, expires, signature = token.rsplit(".", 2)
    except ValueError:
        return None

    if not hmac.compare_digest(signature, _sign(f"{user_id}.{expires}")):
        return None

    if not expires.isdigit() or int(expires) < time.time():
        return None

    return user_id, int(expires)


def read_token(token: str | None) -> str | None:
    """The user id in a valid, unexpired token, else None."""

    parts = _valid_parts(token)
    return parts[0] if parts else None


def needs_renewal(token: str | None) -> bool:
    """True for a valid token past half its life.

    Sessions slide: someone who keeps using the app stays signed in, and
    only a session left unused for SESSION_HOURS ends."""

    parts = _valid_parts(token)

    if parts is None:
        return False

    return parts[1] - time.time() < settings.SESSION_HOURS * 3600 / 2


class LoginThrottle:
    """Slows down password guessing: after MAX_FAILURES failed attempts for
    a username or a client address, further attempts wait out the window."""

    def __init__(self):
        self._failures: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> deque:
        attempts = self._failures[key]
        while attempts and attempts[0] < now - FAILURE_WINDOW_SECONDS:
            attempts.popleft()
        return attempts

    def blocked(self, *keys: str) -> bool:
        now = time.time()
        with self._lock:
            return any(
                len(self._recent(key, now))
                >= (MAX_CLIENT_FAILURES if key.startswith("client:") else MAX_FAILURES)
                for key in keys
            )

    def fail(self, *keys: str) -> None:
        now = time.time()
        with self._lock:
            for key in keys:
                self._recent(key, now).append(now)

    def clear(self, *keys: str) -> None:
        with self._lock:
            for key in keys:
                self._failures.pop(key, None)


throttle = LoginThrottle()


class AuthService:

    def create_user(
        self,
        db: Session,
        username: str,
        password: str,
        role: str = "viewer",
        display_name: str | None = None,
    ) -> User:

        username = username.strip()

        if not USERNAME_RE.match(username):
            raise AuthError("Usernames are 3 to 80 letters, digits, dots, dashes, underscores or @.")

        if role not in ROLES:
            raise AuthError(f"Role must be one of: {', '.join(ROLES)}.")

        self.check_password(password)

        if self.by_username(db, username) is not None:
            raise AuthError(f"The username {username} is taken.")

        user = User(
            id=f"user_{uuid.uuid4().hex}",
            username=username,
            display_name=(display_name or "").strip() or None,
            password_hash=hash_password(password),
            role=role,
            created_at=datetime.utcnow(),
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user

    @staticmethod
    def check_password(password: str) -> None:

        if len(password) < MIN_PASSWORD_LENGTH:
            raise AuthError(f"Passwords need at least {MIN_PASSWORD_LENGTH} characters.")

    @staticmethod
    def by_username(db: Session, username: str) -> User | None:

        # Case-insensitive exact match (not LIKE, where "_" is a wildcard).
        return db.query(User).filter(func.lower(User.username) == username.strip().lower()).first()

    def authenticate(self, db: Session, username: str, password: str, client: str = "") -> User:

        keys = (f"user:{username.strip().lower()}", f"client:{client}")

        if throttle.blocked(*keys):
            raise AuthError("Too many failed attempts. Wait a few minutes and try again.")

        user = self.by_username(db, username)

        # Hash even when the user does not exist, so timing does not reveal it.
        valid = verify_password(password, user.password_hash if user else hash_password("x" * 12))

        if user is None or not valid:
            throttle.fail(*keys)
            raise AuthError("Wrong username or password.")

        throttle.clear(keys[0])
        user.last_login_at = datetime.utcnow()
        db.commit()
        return user

    def set_password(self, db: Session, user: User, password: str) -> None:

        self.check_password(password)
        user.password_hash = hash_password(password)
        db.commit()
