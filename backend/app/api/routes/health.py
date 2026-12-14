import os
import statistics
import time

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.database import get_db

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


@router.get("/health/db")
def health_db(db: Session = Depends(get_db)):
    """Where the server runs and how long one trip to the database takes.
    Every question makes several such trips, so this shows whether the
    server sits next to the database. Times only, nothing from the data."""

    samples = []

    for _ in range(6):
        started = time.perf_counter()
        db.execute(text("SELECT 1"))
        samples.append((time.perf_counter() - started) * 1000)

    return {
        "status": "healthy",
        "region": os.environ.get("VERCEL_REGION") or "local",
        # The first trip may include opening the connection.
        "first_trip_ms": round(samples[0], 1),
        "db_round_trip_ms": round(statistics.median(samples[1:]), 1),
    }


@router.get("/info")
def info():
    """What this server can do, for the UI (no secrets)."""

    return {
        "app_name": settings.APP_NAME,
        "llm_configured": bool(settings.GEMINI_API_KEY or settings.GROQ_API_KEY),
        "answer_model": settings.GEMINI_MODEL,
        # Tried in this order when the answer model is out of quota or busy.
        "fallback_models": (
            ([settings.GROQ_MODEL] if settings.GROQ_API_KEY else [])
            + settings.gemini_models[1:]
        ),
        "embedding_model": settings.EMBEDDING_MODEL_NAME,
        "reranker": settings.RERANKER_MODEL if settings.RERANKER_ENABLED else None,
        "query_rewrite": settings.QUERY_REWRITE_ENABLED,
        "auth_enabled": settings.AUTH_ENABLED,
        "max_upload_mb": settings.MAX_UPLOAD_MB,
        "ocr_enabled": settings.OCR_MODE.strip().lower() != "off",
        "ocr_mode": settings.OCR_MODE,
    }
