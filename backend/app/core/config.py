from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str
    DEBUG: bool
    API_VERSION: str
    DATABASE_URL: str
    GEMINI_API_KEY: str
    MIN_SIMILARITY: float = 0.70
    NEIGHBOR_CHUNKS: int = 1

    model_config = SettingsConfigDict(
        env_file=".env"
    )


settings = Settings()
