import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.router import api_router
from app.core.config import settings
from app.database.database import SessionLocal
from app.database.vector_schema import column_dimension, create_hnsw_index, rebuild_vector_column
from app.models.chunk import Chunk
from app.models.document import Document
from app.services.embedding_service import EmbeddingService
from app.services.reranker_service import RerankerService

logging.basicConfig(
    level=logging.DEBUG if settings.DEBUG else logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("knowledgehub")


def check_vector_dimension(db, dimension: int) -> None:
    """Refuse to serve garbage when the embedding model changed but the
    stored vectors did not."""

    current = column_dimension(db)

    if current == dimension:
        return

    if db.query(Chunk).filter(Chunk.embedding.isnot(None)).count() == 0:
        # Nothing stored yet: just size the column for the model.
        logger.info("Sizing the vector column for %s dimensions", dimension)
        rebuild_vector_column(db, dimension)
        create_hnsw_index(db)
        return

    raise RuntimeError(
        f"The embedding model ({settings.EMBEDDING_MODEL_NAME}, {dimension} dimensions) "
        f"does not match the stored vectors ({current} dimensions). Run "
        "'python -m scripts.reembed_all --rebuild' from backend/, or switch "
        "EMBEDDING_MODEL_NAME back."
    )


@asynccontextmanager
async def lifespan(app: FastAPI):

    # Load the embedding model at startup instead of on the first request
    embedding_service = EmbeddingService()
    embedding_service.embed_query("warmup")

    # The reranker is larger; load it in the background so startup stays
    # quick. A question asked before it finishes loading waits for it.
    threading.Thread(target=RerankerService().warm_up, daemon=True).start()

    db = SessionLocal()

    try:
        check_vector_dimension(db, embedding_service.dimension)

        # A server restart kills in-flight background ingestion — mark any
        # documents stuck in "processing" as failed so the UI doesn't spin
        # forever.
        stuck = (
            db.query(Document)
            .filter(Document.status == "processing")
            .all()
        )

        for document in stuck:
            document.status = "failed"
            document.error_message = "Processing interrupted by server restart. Use Re-index to try again."

        if stuck:
            db.commit()

    finally:
        db.close()

    if not settings.GEMINI_API_KEY:
        logger.warning("GEMINI_API_KEY is not set: search works, chat answers will not.")

    yield


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.API_VERSION,
    lifespan=lifespan,
)

# Only needed when the frontend is served from another origin (for
# example a separate static host). Same-origin hosting needs none.
if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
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
