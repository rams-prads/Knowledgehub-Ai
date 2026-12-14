from fastapi import APIRouter

from app.core.config import settings

router = APIRouter(tags=["Health"])


@router.get("/")
def root():
    return {
        "message": "Welcome to KnowledgeHub AI"
    }


@router.get("/health")
def health():
    return {
        "status": "healthy"
    }


@router.get("/info")
def info():
    """What this server can do, for the UI (no secrets)."""

    return {
        "app_name": settings.APP_NAME,
        "llm_configured": bool(settings.GEMINI_API_KEY),
        "answer_model": settings.GEMINI_MODEL,
        "fallback_models": settings.gemini_models[1:],
        "embedding_model": settings.EMBEDDING_MODEL_NAME,
        "reranker": settings.RERANKER_MODEL if settings.RERANKER_ENABLED else None,
        "query_rewrite": settings.QUERY_REWRITE_ENABLED,
        "auth_enabled": settings.AUTH_ENABLED,
        "max_upload_mb": settings.MAX_UPLOAD_MB,
        "ocr_enabled": settings.OCR_ENABLED,
    }
