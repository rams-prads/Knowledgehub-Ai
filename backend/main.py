import logging
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import or_

from app.api.router import api_router
from app.core.config import settings
from app.database.database import SessionLocal, engine
from app.database.vector_schema import column_dimension, create_hnsw_index, rebuild_vector_column
from app.models.chunk import Chunk
from app.models.document import Document
from app.models.page_text import PageText
from app.models.user import User
from app.services.auth_service import AuthError, AuthService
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


def check_auth_settings() -> None:
    """Refuse to start with login switched on but no way to sign tokens."""

    if not settings.AUTH_ENABLED:
        return

    if len(settings.SECRET_KEY) < 32:
        raise RuntimeError(
            "AUTH_ENABLED is on, so SECRET_KEY must be set to a random value of "
            "at least 32 characters. Make one with: "
            "python -c \"import secrets; print(secrets.token_urlsafe(48))\""
        )


def run_migrations() -> None:
    """Bring the database schema up to date. Hosts without a shell
    (Vercel) can't run 'alembic upgrade head' by hand, so with
    RUN_MIGRATIONS_ON_START the app does it. The advisory lock stops two
    instances that start together from migrating at once."""

    from alembic import command
    from alembic.config import Config

    backend_dir = Path(__file__).resolve().parent
    config = Config(str(backend_dir / "alembic.ini"))
    config.set_main_option("script_location", str(backend_dir / "alembic"))

    with engine.connect() as connection:
        connection.exec_driver_sql("SELECT pg_advisory_lock(842117)")

        try:
            command.upgrade(config, "head")
        finally:
            connection.exec_driver_sql("SELECT pg_advisory_unlock(842117)")
            connection.commit()


def ensure_admin(db) -> None:
    """Create the first admin from ADMIN_USERNAME / ADMIN_PASSWORD when
    login is on and nobody can sign in yet (hosts without a shell can't run
    scripts.create_user)."""

    if not settings.AUTH_ENABLED or not settings.ADMIN_PASSWORD:
        return

    if db.query(User).filter(User.role == "admin").count():
        return

    try:
        AuthService().create_user(db, settings.ADMIN_USERNAME, settings.ADMIN_PASSWORD, "admin")
        logger.info("Created the admin account %s", settings.ADMIN_USERNAME)
    except AuthError as error:
        db.rollback()
        logger.error("Could not create the admin account: %s", error)


def mark_stuck_documents(db) -> int:
    # A server restart kills in-flight background ingestion — mark any
    # documents stuck in "processing" as failed so the UI doesn't spin
    # forever. With several instances (serverless), another one may be
    # indexing right now, so only count documents that have been
    # processing for longer than any request can run.
    stuck_query = db.query(Document).filter(Document.status == "processing")

    if settings.PROCESS_INLINE:
        # Inline indexing runs over several requests: a document that
        # already has its sections saved is resumed by the library page
        # (POST /documents/{id}/continue), so it is not stuck. Only one
        # that never got past reading the file, long ago, is.
        # The same goes for a scan whose pages are being read with OCR.
        has_chunks = db.query(Chunk.id).filter(Chunk.document_id == Document.id).exists()
        has_pages = db.query(PageText.page_index).filter(PageText.document_id == Document.id).exists()
        long_ago = datetime.utcnow() - timedelta(minutes=15)
        stuck_query = stuck_query.filter(
            Document.uploaded_at < long_ago,
            or_(Document.heartbeat_at.is_(None), Document.heartbeat_at < long_ago),
            ~has_chunks,
            ~has_pages,
        )

    stuck = stuck_query.all()

    for document in stuck:
        document.status = "failed"
        document.error_message = "Processing interrupted by server restart. Use Re-index to try again."

    if stuck:
        db.commit()

    return len(stuck)


@asynccontextmanager
async def lifespan(app: FastAPI):

    check_auth_settings()

    if settings.RUN_MIGRATIONS_ON_START:
        run_migrations()

    # Load the embedding model at startup instead of on the first request
    embedding_service = EmbeddingService()
    embedding_service.embed_query("warmup")

    # The reranker is larger; load it in the background so startup stays
    # quick. A question asked before it finishes loading waits for it.
    if settings.WARM_UP_MODELS:
        threading.Thread(target=RerankerService().warm_up, daemon=True).start()

    db = SessionLocal()

    try:
        check_vector_dimension(db, embedding_service.dimension)
        ensure_admin(db)

        mark_stuck_documents(db)

        if settings.AUTH_ENABLED and db.query(User).count() == 0:
            logger.warning(
                "Login is on but there are no users yet. Create the first admin with: "
                "python -m scripts.create_user <username> --role admin"
            )

    finally:
        db.close()

    if not settings.GEMINI_API_KEY and not settings.GROQ_API_KEY:
        logger.warning("No AI model key is set (GEMINI_API_KEY or GROQ_API_KEY): search works, chat answers will not.")
    elif not settings.GEMINI_API_KEY:
        logger.warning("GEMINI_API_KEY is not set: answers will come from Groq only.")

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
