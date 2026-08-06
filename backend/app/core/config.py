from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str
    DEBUG: bool
    API_VERSION: str
    DATABASE_URL: str
    GEMINI_API_KEY: str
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
        env_file=".env"
    )


settings = Settings()
