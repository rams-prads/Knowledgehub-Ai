from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import SESSION_COOKIE, current_user, request_token, require_admin, require_user
from app.core.config import settings
from app.database.database import get_db
from app.models.user import User
from app.schemas.auth import (
    LoginRequest,
    LoginResponse,
    PasswordChange,
    SessionResponse,
    UserCreate,
    UserResponse,
)
from app.services.auth_service import AuthError, AuthService, make_token, needs_renewal, verify_password

router = APIRouter(tags=["Auth"])

service = AuthService()


def login_disabled():

    raise HTTPException(status_code=404, detail="Login is turned off on this server.")


def set_session_cookie(request: Request, response: Response, token: str) -> None:

    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.SESSION_HOURS * 3600,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/",
    )


def renew_session(request: Request, response: Response, user: User | None) -> None:
    """Give a signed-in browser a fresh cookie once its session is half
    used, so a tab in daily use is not signed out mid-question. Only the
    browser's own cookie is renewed; a script's bearer token is left alone."""

    token = request.cookies.get(SESSION_COOKIE)

    if user is not None and token and request_token(request) == token and needs_renewal(token):
        set_session_cookie(request, response, make_token(user.id))


@router.get("/auth/session", response_model=SessionResponse)
def session(request: Request, response: Response, user: User | None = Depends(current_user)):
    """Whether login is on, and who is signed in."""

    renew_session(request, response, user)
    return {"auth_enabled": settings.AUTH_ENABLED, "user": user}


@router.post("/auth/login", response_model=LoginResponse)
def login(body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):

    if not settings.AUTH_ENABLED:
        login_disabled()

    client = request.client.host if request.client else ""

    try:
        user = service.authenticate(db, body.username, body.password, client)
    except AuthError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error

    token = make_token(user.id)
    set_session_cookie(request, response, token)

    return {"user": user, "token": token, "expires_in_hours": settings.SESSION_HOURS}


@router.post("/auth/logout", status_code=204)
def logout(response: Response):

    response.delete_cookie(SESSION_COOKIE, path="/")
    response.status_code = 204
    return response


@router.post("/auth/password", status_code=204)
def change_password(
    body: PasswordChange,
    db: Session = Depends(get_db),
    user: User | None = Depends(require_user),
):
    if user is None:
        login_disabled()

    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="The current password is wrong.")

    try:
        service.set_password(db, user, body.new_password)
    except AuthError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    return Response(status_code=204)


@router.get("/users", response_model=list[UserResponse], dependencies=[Depends(require_admin)])
def list_users(db: Session = Depends(get_db)):

    if not settings.AUTH_ENABLED:
        login_disabled()

    return db.query(User).order_by(User.username).all()


@router.post("/users", response_model=UserResponse, status_code=201, dependencies=[Depends(require_admin)])
def create_user(body: UserCreate, db: Session = Depends(get_db)):

    if not settings.AUTH_ENABLED:
        login_disabled()

    try:
        return service.create_user(db, body.username, body.password, body.role, body.display_name)
    except AuthError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.delete("/users/{user_id}", status_code=204)
def delete_user(
    user_id: str,
    db: Session = Depends(get_db),
    admin: User | None = Depends(require_admin),
):
    if not settings.AUTH_ENABLED:
        login_disabled()

    if admin is not None and admin.id == user_id:
        raise HTTPException(status_code=400, detail="You cannot delete your own account.")

    user = db.get(User, user_id)

    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    db.delete(user)
    db.commit()
    return Response(status_code=204)
