from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "DevMind AI"
    environment: str = "development"
    debug: bool = True

    database_url: str = "postgresql+asyncpg://devmind:devmind@localhost:5432/devmind"

    jwt_secret: str = "change-this-secret"
    jwt_algorithm: str = "HS256"
    jwt_expiration_minutes: int = 60
    refresh_token_expiration_days: int = 7

    model_provider: str = "openai_compatible"
    model_name: str = "default"

    # ------------------------------------------------------------------
    # AI Provider
    # ------------------------------------------------------------------
    # Primary reasoning provider: local | gemini | baseten
    # Phase 0 makes Ollama local reasoning the default while keeping
    # external providers available as explicit alternatives.
    ai_provider: str = "local"

    # ------------------------------------------------------------------
    # Ollama (Local Reasoning)
    # ------------------------------------------------------------------
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"
    ollama_connect_timeout: float = 10.0
    ollama_generate_timeout: float = 120.0
    ollama_keep_alive: str = "5m"

    # ------------------------------------------------------------------
    # Baseten — External Reasoning (OpenAI-compatible)
    # ------------------------------------------------------------------
    # Credentials must be set in backend/.env via BASETEN_API_KEY.
    # The .env file is git-ignored; never commit secrets.
    baseten_api_key: str | None = None
    baseten_model: str = "meta-models/muse-spark-open-1026"
    baseten_base_url: str = "https://inference.baseten.co/v1"
    baseten_connect_timeout: float = 10.0
    baseten_generate_timeout: float = 90.0

    # ------------------------------------------------------------------
    # Gemini — External Reasoning (Optional)
    # ------------------------------------------------------------------
    gemini_api_key: str | None = None

    # ------------------------------------------------------------------
    # Search — Live Internet (Stage C)
    # ------------------------------------------------------------------
    # Configured via backend/.env; never exposed to frontend or logs.
    search_provider: str = "serper"
    serper_api_key: str | None = None
    searxng_url: str = "https://search.sapti.me"

    model_config = SettingsConfigDict(
        env_file=str(Path(__file__).resolve().parents[2] / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()