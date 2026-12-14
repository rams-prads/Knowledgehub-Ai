"""Shared request dependencies: who is asking, and may they?

With AUTH_ENABLED off (the default, single-user local use) every request is
allowed and current_user_id is None. With it on, every API route except
/health, /info and /auth/* needs a signed-in user, and changing documents
or users needs the admin role.
"""

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.database import get_db
from app.models.user import User
from app.services.auth_service import read_token

SESSION_COOKIE = "kh_session"


def request_token(request: Request) -> str | None:

    header = request.headers.get("authorization", "")

    if header.lower().startswith("bearer "):
        return header[7:].strip()

    return request.cookies.get(SESSION_COOKIE)


def current_user(request: Request, db: Session = Depends(get_db)) -> User | None:

    if not settings.AUTH_ENABLED:
        return None

    user_id = read_token(request_token(request))
    return db.get(User, user_id) if user_id else None


def require_user(user: User | None = Depends(current_user)) -> User | None:

    if settings.AUTH_ENABLED and user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Please sign in.",
        )

    return user


def require_admin(user: User | None = Depends(require_user)) -> User | None:

    if settings.AUTH_ENABLED and (user is None or user.role != "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an administrator can do this.",
        )

    return user


def current_user_id(user: User | None = Depends(require_user)) -> str | None:
    """The signed-in user's id, or None when login is off."""

    return user.id if user else None
