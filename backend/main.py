from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.router import api_router
from app.core.config import settings
from app.database.database import SessionLocal
from app.models.document import Document
from app.services.embedding_service import EmbeddingService


@asynccontextmanager
async def lifespan(app: FastAPI):

    # Load the embedding model at startup instead of on the first request
    embedding_service = EmbeddingService()
    embedding_service.embed_query("warmup")

    # A server restart kills in-flight background ingestion — mark any
    # documents stuck in "processing" as failed so the UI doesn't spin
    # forever.
    db = SessionLocal()

    try:
        stuck = (
            db.query(Document)
            .filter(Document.status == "processing")
            .all()
        )

        for document in stuck:
            document.status = "failed"
            document.error_message = "Processing interrupted by server restart"

        if stuck:
            db.commit()

    finally:
        db.close()

    yield


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.API_VERSION,
    lifespan=lifespan,
)

# The frontend calls "/api" (services/api.ts falls back to it when
# VITE_API_BASE_URL is unset), so owning that prefix here lets one process
# serve both halves from one origin — no proxy, no CORS.
app.include_router(api_router, prefix="/api")

# Resolved from this file, not the CWD: the rest of the backend is already
# CWD-relative (.env, uploads/, alembic.ini) and one more way to get that
# wrong is one too many.
frontend_dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"

# Registered last on purpose — a mount at "/" matches everything, so the API
# routes above must already be in the table. Missing dist is the normal case
# during development (vite serves the UI itself), so skip the mount then.
if frontend_dist.is_dir():
    app.mount(
        "/",
        StaticFiles(directory=frontend_dist, html=True),
        name="frontend",
    )
