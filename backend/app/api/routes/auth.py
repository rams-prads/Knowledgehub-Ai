from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import SESSION_COOKIE, current_user, require_admin, require_user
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
from app.services.auth_service import AuthError, AuthService, make_token, verify_password

router = APIRouter(tags=["Auth"])

service = AuthService()


def login_disabled():

    raise HTTPException(status_code=404, detail="Login is turned off on this server.")


@router.get("/auth/session", response_model=SessionResponse)
def session(user: User | None = Depends(current_user)):
    """Whether login is on, and who is signed in. Never fails."""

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

    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.SESSION_HOURS * 3600,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/",
    )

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
