from fastapi import APIRouter

from app.api.routes import chat, conversations, document, health, search

api_router = APIRouter()

api_router.include_router(health.router)
api_router.include_router(document.router)
api_router.include_router(search.router)
api_router.include_router(chat.router)
api_router.include_router(conversations.router)
