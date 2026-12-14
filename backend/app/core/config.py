from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "KnowledgeHub AI"
    DEBUG: bool = False
    API_VERSION: str = "v1"
    DATABASE_URL: str = "postgresql://postgres:postgres@localhost:5432/knowledgehub"
    # Empty means "no LLM configured": retrieval and search still work, and
    # chat answers with a clear error instead of crashing at import time.
    GEMINI_API_KEY: str = ""
    # Noise floor for the vector leg, calibrated for bge-small-en-v1.5
    # (its cosine similarities cluster lower than MiniLM's did).
    # Deliberately permissive: a blocked legit query is worse than one
    # LLM call over weak context — the prompt handles the latter.
    MIN_SIMILARITY: float = 0.52
    NEIGHBOR_CHUNKS: int = 1
    EMBEDDING_MODEL_NAME: str = "BAAI/bge-small-en-v1.5"
    BGE_QUERY_PREFIX: str = (
        "Represent this sentence for searching relevant passages: "
    )
    EMBED_BATCH_SIZE: int = 64
    RRF_K: int = 60
    CANDIDATE_POOL: int = 30
    CONTEXT_MAX_CHARS: int = 30000

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
    )


settings = Settings()
