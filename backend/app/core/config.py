from pathlib import Path

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "DevMind AI"
    environment: str = "development"
    debug: bool = True

    # Comma-separated list of frontend origins allowed to call the backend.
    # Default preserves localhost development; set CORS_ALLOWED_ORIGINS to the
    # deployed Cloudflare frontend origin in production. Wildcard origins are
    # never allowed when allow_credentials is true.
    cors_allowed_origins: str = "http://localhost:3000"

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

    # ------------------------------------------------------------------
    # Email — Transactional Email (Stage 1)
    # ------------------------------------------------------------------
    # Resend is the selected provider. A mock provider exists for
    # automated tests and local development only and is refused in
    # production. Credentials must be set in backend/.env; never commit
    # secrets and never log API keys, passwords, or email tokens.
    # Token lifetimes and rate limits are fixed by approved decisions.
    email_provider: str = "mock"
    resend_api_key: str | None = None
    resend_from_email: str | None = None
    resend_base_url: str = "https://api.resend.com"
    resend_timeout_seconds: float = 10.0
    frontend_base_url: str = "http://localhost:3000"
    email_verification_token_expires_minutes: int = 30
    password_reset_token_expires_minutes: int = 30
    email_resend_cooldown_seconds: int = 60
    email_max_attempts_per_hour: int = 5

    # ------------------------------------------------------------------
    # Verification — authorized project roots (Stage 2 hardening)
    # ------------------------------------------------------------------
    # Comma-separated absolute directories the evidence-linked check
    # runner is allowed to inspect. A verification run whose project
    # root resolves outside every listed root is rejected with 403.
    # Empty (default) means no directory is authorized: runs are
    # refused until the operator registers at least one project root.
    # Never point this at server configuration directories.
    verification_project_roots: str = ""

    # ------------------------------------------------------------------
    # Agent Console — supervised execution and correction loop
    # ------------------------------------------------------------------
    # The lifecycle controller reuses AgentExecutor through a safe
    # adapter: executions run one at a time (global lock), inside an
    # authorized project root, under a wall-clock timeout, with Git
    # publishing disabled unless explicitly enabled here.
    agent_execution_timeout_seconds: int = 300
    agent_publish_enabled: bool = False
    agent_max_correction_attempts: int = 3
    agent_correction_budget_seconds: int = 1800

    # ------------------------------------------------------------------
    # Investigation Engine — LLM-driven vs GEDEM mathematical decision
    # ------------------------------------------------------------------
    # Controls which engine drives standalone `devactive investigate`.
    # "llm"   — existing LLM-driven reasoning (provider proposes inspections)
    # "gedem" — mathematical decision engine (executable code computes
    #           Score(a) = estimated_information_gain / measured_cost and
    #           selects argmax)
    investigation_engine: str = Field(
        "llm",
        validation_alias=AliasChoices(
            "DEVACTIVE_INVESTIGATION_ENGINE",
            "INVESTIGATION_ENGINE",
        ),
    )

    # Maximum expected information gain per inspection (normalized 0-1).
    gedem_max_info_gain: float = 1.0

    # Cost weights for measured inspection cost factors.
    gedem_cost_weight_bytes: float = 0.4
    gedem_cost_weight_entries: float = 0.3
    gedem_cost_weight_tokens: float = 0.3

    # Stopping thresholds for GEDEM.
    gedem_min_info_gain_threshold: float = 0.05
    gedem_max_iterations: int = 10
    gedem_max_provider_calls: int = 10
    gedem_max_evidence_items: int = 50
    gedem_max_evidence_payload_bytes: int = 50_000

    @field_validator("investigation_engine")
    @classmethod
    def _validate_investigation_engine(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in ("llm", "gedem"):
            raise ValueError(
                f"Invalid investigation_engine '{value}'. "
                "Valid values: 'llm', 'gedem'."
            )
        return normalized

    model_config = SettingsConfigDict(
        env_file=str(Path(__file__).resolve().parents[2] / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()


def validate_production_settings(settings_obj: "Settings") -> None:
    """Reject unsafe production configuration at app startup.

    Only enforced when ENVIRONMENT=production, so local development
    defaults (Ollama, localhost database, mock email) keep working.
    Render-supplied environment variables are read directly; backend/.env
    is not required.
    """
    if settings_obj.environment != "production":
        return

    errors: list[str] = []

    # DATABASE_URL must not resolve to a localhost development database.
    if (
        not settings_obj.database_url
        or "localhost" in settings_obj.database_url
        or "127.0.0.1" in settings_obj.database_url
    ):
        errors.append(
            "DATABASE_URL must point to a managed PostgreSQL instance in production"
        )

    # JWT_SECRET must not be the development default.
    if not settings_obj.jwt_secret or settings_obj.jwt_secret == "change-this-secret":
        errors.append(
            "JWT_SECRET must be set to a strong value in production"
        )

    # Production must explicitly select a cloud AI provider; Ollama is not
    # a production provider and is never a fallback.
    provider = str(settings_obj.ai_provider or "").strip().lower()
    if provider in ("local", "ollama"):
        errors.append(
            "AI_PROVIDER must be 'gemini' or 'baseten' in production; "
            "Ollama is not a production provider"
        )
    elif provider == "gemini" and not settings_obj.gemini_api_key:
        errors.append(
            "GEMINI_API_KEY is required when AI_PROVIDER=gemini in production"
        )
    elif provider == "baseten" and not settings_obj.baseten_api_key:
        errors.append(
            "BASETEN_API_KEY is required when AI_PROVIDER=baseten in production"
        )
    elif provider not in ("gemini", "baseten"):
        errors.append(
            "AI_PROVIDER must be 'gemini' or 'baseten' in production"
        )

    # Production email requires Resend with credentials.
    if str(settings_obj.email_provider or "").lower() != "resend":
        errors.append(
            "EMAIL_PROVIDER must be 'resend' in production"
        )
    if not settings_obj.resend_api_key:
        errors.append("RESEND_API_KEY is required in production")
    if not settings_obj.resend_from_email:
        errors.append("RESEND_FROM_EMAIL is required in production")

    # FRONTEND_BASE_URL must not be the development default.
    if (
        not settings_obj.frontend_base_url
        or settings_obj.frontend_base_url == "http://localhost:3000"
    ):
        errors.append(
            "FRONTEND_BASE_URL must be set to the production frontend origin"
        )

    if errors:
        raise ValueError(
            "Invalid production configuration: " + "; ".join(errors)
        )