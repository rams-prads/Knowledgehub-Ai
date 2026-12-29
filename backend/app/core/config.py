from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "KnowledgeHub AI"
    DEBUG: bool = False
    API_VERSION: str = "v1"
    DATABASE_URL: str = "postgresql://postgres:postgres@localhost:5432/knowledgehub"

    # ---------------------------------------------------------------- LLM
    # Empty means "no LLM configured": retrieval and search still work, and
    # chat answers with a clear error instead of crashing at import time.
    GEMINI_API_KEY: str = ""
    # Main answer model, then fallbacks tried in order when a model is
    # rate-limited, out of free quota, or unavailable. Free-tier quotas are
    # per model, so a fallback chain keeps answers coming on a busy day.
    GEMINI_MODEL: str = "gemini-3.6-flash"
    GEMINI_FALLBACK_MODELS: str = "gemini-3.5-flash-lite,gemini-3.1-flash-lite"
    # Small, fast model for query rewriting (one cheap call per question).
    GEMINI_FAST_MODEL: str = "gemini-3.5-flash-lite"
    # Asked when the fast model is slow, busy or out of its own free quota.
    GEMINI_FAST_BACKUP_MODELS: str = "gemini-3.1-flash-lite"
    # Unset = the model's own default (recommended for Gemini 3 models).
    GEMINI_TEMPERATURE: float | None = None
    LLM_MAX_RETRIES: int = 2
    # How many times an answer that Gemini drops partway is written again.
    LLM_STREAM_RESTARTS: int = 2
    LLM_TIMEOUT_SECONDS: int = 120
    # A streamed Gemini answer that sends nothing for this long is given up
    # and the next model (Groq) asked. It bounds the wait for the first
    # words and any silence after them; the answer as a whole may still
    # run up to the question's time budget. 0 = use LLM_TIMEOUT_SECONDS.
    GEMINI_STREAM_SILENCE_SECONDS: int = 25
    # The same limit while another model is still waiting to be asked: there
    # is no point in waiting long for one that has stalled.
    GEMINI_FIRST_WORDS_SECONDS: int = 14
    # Gemini's small models normally start within two seconds.
    GEMINI_LITE_FIRST_WORDS_SECONDS: int = 8
    # A model that stalled and wrote nothing is asked last for this long, so
    # the next questions don't wait for it too (0 = always ask in order).
    MODEL_REST_SECONDS: int = 600
    # Most seconds a small helper call (rewriting the question, picking the
    # passages) may take across models before search goes on without it.
    QUERY_REWRITE_BUDGET_SECONDS: int = 12
    # The free tier sometimes sits on a request for many seconds. When a
    # helper call has not answered after this long, the next small model is
    # asked as well and the first reply wins.
    FAST_CALL_HEDGE_SECONDS: float = 2.5
    # Total seconds one question may spend waiting on Gemini across retries
    # and fallback models (0 = no limit). Set it below the host's request
    # limit (Vercel Hobby stops a request at 300 s) so the user gets a clear
    # message instead of a request that is cut off.
    LLM_DEADLINE_SECONDS: int = 0
    # How much Gemini 3 models think before answering: minimal, low,
    # medium or high. Empty = the model's own default. Thinking happens
    # before the first word, so it is most of the wait for an answer.
    GEMINI_THINKING_LEVEL: str = ""
    # The same for the query rewrite on GEMINI_FAST_MODEL.
    GEMINI_FAST_THINKING_LEVEL: str = ""
    # Order the answer models are tried in: gemini (GEMINI_MODEL), groq,
    # lite (GEMINI_FALLBACK_MODELS). Models left out are not used. On the
    # same questions the lite models kept closer to the text than Groq did,
    # so they come before it.
    ANSWER_CHAIN: str = "gemini,lite,groq"

    # Groq answers when Google's models are out of free quota or
    # overloaded. Empty key = Groq is skipped.
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "openai/gpt-oss-120b"
    GROQ_BASE_URL: str = "https://api.groq.com/openai/v1"
    # Groq's free tier caps tokens per minute (8K on openai/gpt-oss-120b),
    # counting the prompt and the answer together. The prompt is trimmed to
    # GROQ_MAX_INPUT_TOKENS, dropping the least relevant extracts first.
    GROQ_MAX_INPUT_TOKENS: int = 5000
    GROQ_MAX_COMPLETION_TOKENS: int = 2400
    # gpt-oss models take low, medium or high. On low it misread rules it
    # got right on medium, for about a second more.
    GROQ_REASONING_EFFORT: str = "medium"
    GROQ_TIMEOUT_SECONDS: int = 60

    # ---------------------------------------------------------- Embeddings
    # How the embedding model and the reranker run on the CPU:
    #   onnx  - ONNX Runtime through fastembed (default). Small install,
    #           fast, and fits serverless hosts such as Vercel.
    #   torch - PyTorch through sentence-transformers. Needs torch and
    #           sentence-transformers installed (see requirements-torch.txt).
    MODEL_RUNTIME: str = "onnx"
    # Where downloaded models are cached. Empty = the library default.
    # Serverless hosts can only write to /tmp.
    MODEL_CACHE_DIR: str = ""
    # No longer used: both models now load on a side thread at start-up
    # (see main.load_models_in_background), which slows no request.
    WARM_UP_MODELS: bool = True
    # Changing the model needs a re-embed: Changing it needs a re-embed:
    #     python -m scripts.reembed_all --rebuild
    # Good free choices on CPU: BAAI/bge-small-en-v1.5 (384, fastest),
    # BAAI/bge-base-en-v1.5 (768, better), BAAI/bge-m3 (1024, best, slow).
    EMBEDDING_MODEL_NAME: str = "BAAI/bge-small-en-v1.5"
    EMBEDDING_QUERY_PREFIX: str = Field(
        default="Represent this sentence for searching relevant passages: ",
        validation_alias=AliasChoices("EMBEDDING_QUERY_PREFIX", "BGE_QUERY_PREFIX"),
    )
    EMBEDDING_PASSAGE_PREFIX: str = ""
    # How long sections are cut when a document is indexed: "windows" (every
    # 1,000 characters) or "clauses" (at sub-clauses and sentences, with a
    # label). Documents must be indexed again for a change to show.
    CHUNK_STYLE: str = "windows"
    # Compare an answer's own sentences with the passages: "off", "smart"
    # (a model is asked only when a figure or a quote does not check out) or
    # "always" (one more small-model call for every answer).
    CLAIM_CHECK: str = "off"
    CLAIM_CHECK_BUDGET_SECONDS: int = 8
    CLAIM_CHECK_MAX_CHARS: int = 24000
    # Speed test only: search a trial index instead of the library (see
    # app/services/trial_library.py). Set per request, never here.
    TRIAL_LIBRARY: str = ""
    EMBED_BATCH_SIZE: int = 64

    # ----------------------------------------------------------- Retrieval
    TOP_K: int = 6
    DISPUTE_TOP_K: int = 12
    MAX_TOP_K: int = 20
    # Noise floor for the vector leg, calibrated for bge-small-en-v1.5.
    # Deliberately permissive: the reranker and the prompt handle weak hits.
    MIN_SIMILARITY: float = 0.45
    NEIGHBOR_CHUNKS: int = 1
    RRF_K: int = 60
    CANDIDATE_POOL: int = 30

    # Cross-encoder reranker: reads question and passage together, so it
    # ranks far better than vector distance. Runs locally, free.
    RERANKER_ENABLED: bool = True
    RERANKER_MODEL: str = "BAAI/bge-reranker-base"
    # ~2-4 s on a laptop CPU for bge-reranker-base. For a slow machine or a
    # serverless host, use RERANKER_MODEL=Xenova/ms-marco-MiniLM-L-12-v2
    # (onnx runtime) or cross-encoder/ms-marco-MiniLM-L-12-v2 (torch).
    RERANK_POOL: int = 30
    # Best reranker score below this means "the documents don't cover it":
    # answer "not found" without spending a Gemini call. Tune with the
    # eval harness (it prints suggested_min_score).
    RERANK_MIN_SCORE: float = 0.02

    # Read the candidate passages with a language model and keep the ones
    # that answer the question, instead of trusting the small reranker. The
    # reranker takes over when that model cannot be reached.
    PASSAGE_PICKER_ENABLED: bool = True
    # Candidates the picker reads, and how much of each.
    PICKER_POOL: int = 36
    PICKER_PASSAGE_CHARS: int = 1800
    # Search again in other words when the first search finds no answer.
    SECOND_SEARCH_ENABLED: bool = True
    # Characters of an instrument sent for an overview of all of it.
    OVERVIEW_MAX_CHARS: int = 45000

    # Query understanding: turns follow-ups into standalone questions and
    # adds alternative phrasings in statutory vocabulary.
    QUERY_REWRITE_ENABLED: bool = True
    # Who rewrites the question: gemini (GEMINI_FAST_MODEL) or groq.
    QUERY_REWRITE_PROVIDER: str = "gemini"
    MULTI_QUERY_COUNT: int = 3
    # Earlier messages sent along with each question (conversation memory).
    HISTORY_MESSAGES: int = 8

    CONTEXT_MAX_CHARS: int = 30000

    # ------------------------------------------------------------ Ingestion
    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_MB: int = 100
    # Also keep each uploaded file in Postgres. Turn on for hosts that wipe
    # their disk on restart (the Docker image turns it on by default).
    STORE_FILES_IN_DB: bool = False
    # ----------------------------------------------------- OCR (scans)
    # How scanned pages (pictures with no text layer) are read:
    #   auto      - Gemini vision reads each page and Tesseract cross-checks
    #               it; Tesseract alone when there is no Gemini key or quota
    #   gemini    - Gemini only (no cross-check)
    #   tesseract - Tesseract only (free, local, weaker on tables)
    #   off       - scanned pages are skipped with a warning
    # Tesseract is built into PyMuPDF; its English data ships in app/ocr.
    OCR_MODE: str = "auto"
    # Gemini models for OCR, tried in order. Flash-Lite keeps the main
    # answer model's small free quota for answers.
    OCR_GEMINI_MODELS: str = "gemini-3.1-flash-lite"
    # Tried only for a page the models above decline to write out (Gemini's
    # RECITATION stop on text it has seen published). Its free daily limit
    # is shared with answers, so it is not used for anything else.
    OCR_BACKUP_GEMINI_MODELS: str = "gemini-3.6-flash"
    OCR_LANGUAGE: str = "eng"
    OCR_TESSDATA_DIR: str = ""
    # Tesseract renders the page at this resolution.
    OCR_DPI: int = 300
    # The page image sent to Gemini.
    OCR_IMAGE_DPI: int = 200
    OCR_TIMEOUT_SECONDS: int = 90
    OCR_MAX_OUTPUT_TOKENS: int = 8192
    # Empty = the model's default.
    OCR_THINKING_LEVEL: str = "low"
    OCR_RETRIES: int = 3
    # Extra Gemini readings of a page that disagrees with Tesseract.
    OCR_REREADS: int = 1
    # Below this share of matching words the readers "disagree".
    OCR_MIN_AGREEMENT: float = 0.9
    # Keep a disagreeing Gemini reading only if it has at least this share
    # of Tesseract's words (otherwise Gemini skipped part of the page).
    OCR_MIN_RECALL: float = 0.75
    # Pages read by Gemini at the same time.
    OCR_CONCURRENCY: int = 2
    # Pages with fewer extractable characters than this are treated as scans.
    OCR_MIN_TEXT_CHARS: int = 25
    EXTRACT_TABLES: bool = True
    # Index an upload inside the upload request instead of after it. Needed
    # on serverless hosts, which stop work once a response is sent.
    PROCESS_INLINE: bool = False
    # With PROCESS_INLINE, how long one request may spend indexing before it
    # returns and lets the browser ask it to carry on (Vercel stops a
    # request at 300 s; the model download on a cold start counts too).
    INDEX_TIME_BUDGET_SECONDS: float = 200
    # Large files are sent in parts of this size (serverless hosts cap a
    # request body at about 4.5 MB).
    UPLOAD_PART_MB: float = 3.5

    # Apply database migrations when the server starts (serverless hosts
    # have no separate release step). Safe with several instances.
    RUN_MIGRATIONS_ON_START: bool = False

    # ----------------------------------------------------------------- Auth
    # Off by default for single-user local use. Turn on before exposing the
    # app on a network, then create users with: python -m scripts.create_user
    AUTH_ENABLED: bool = False
    SECRET_KEY: str = ""
    SESSION_HOURS: int = 12
    # First admin, made at startup when login is on and nobody can sign in
    # yet. Set ADMIN_PASSWORD as a secret on the host; never commit it.
    ADMIN_USERNAME: str = "admin"
    ADMIN_PASSWORD: str = ""
    # Allowed browser origins when the frontend is served from elsewhere.
    CORS_ORIGINS: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        populate_by_name=True,
    )

    @field_validator("DATABASE_URL")
    @classmethod
    def normalise_database_url(cls, value: str) -> str:

        # Hosted Postgres providers often hand out postgres://, which
        # SQLAlchemy 2 no longer accepts.
        if value.startswith("postgres://"):
            return "postgresql://" + value[len("postgres://"):]

        return value

    @property
    def gemini_models(self) -> list[str]:

        models = [self.GEMINI_MODEL] + [
            name.strip()
            for name in self.GEMINI_FALLBACK_MODELS.split(",")
            if name.strip()
        ]

        # Keep order, drop duplicates.
        return list(dict.fromkeys(models))

    @property
    def fast_models(self) -> list[str]:
        """Small models for helper calls, in the order they are asked."""

        names = [self.GEMINI_FAST_MODEL, *self.GEMINI_FAST_BACKUP_MODELS.split(",")]

        return list(dict.fromkeys(name.strip() for name in names if name.strip()))

    @property
    def cors_origins(self) -> list[str]:

        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


settings = Settings()
