from fastapi import APIRouter
from app.api.routes import document
from app.api.routes import health
from app.api.routes import search

api_router = APIRouter()

api_router.include_router(
    health.router
)

api_router.include_router(
    document.router
)
api_router.include_router(search.router)
