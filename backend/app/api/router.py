from fastapi import APIRouter, Depends

from app.api.deps import require_admin, require_user
from app.api.routes import auth, bench, bootstrap, chat, conversations, document, health, search
from app.api.routes import settings as settings_routes
from app.services.settings_service import refresh_saved_settings


def saved_settings() -> None:
    """Lay the settings saved on the Settings page over the environment.
    Re-read at most every few seconds, on a session of its own, so a
    streamed answer does not hold a database connection for this."""

    refresh_saved_settings()


api_router = APIRouter(dependencies=[Depends(saved_settings)])

# Open to everyone: health checks and signing in.
api_router.include_router(health.router)
api_router.include_router(auth.router)
# Signs nobody in; returns the lists only to a signed-in user.
api_router.include_router(bootstrap.router)

# Need a signed-in user when AUTH_ENABLED is on.
signed_in = [Depends(require_user)]
api_router.include_router(document.router, dependencies=signed_in)
api_router.include_router(search.router, dependencies=signed_in)
api_router.include_router(chat.router, dependencies=signed_in)
api_router.include_router(conversations.router, dependencies=signed_in)

# Speed test: administrators only.
api_router.include_router(bench.router, dependencies=[Depends(require_admin)])

# Settings page: administrators only.
api_router.include_router(settings_routes.router, dependencies=[Depends(require_admin)])
