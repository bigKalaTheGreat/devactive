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

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()