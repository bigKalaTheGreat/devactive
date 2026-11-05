"""Email provider selection and production config checks (Stage 1)."""

from __future__ import annotations

from app.email.base import EmailProvider
from app.email.mock import MockEmailProvider
from app.email.resend import ResendEmailProvider


def get_email_provider(settings_obj=None) -> EmailProvider:
    """Return the configured email provider.

    The mock provider is allowed in development and test environments
    only. Production refuses it so tests cannot become a verification
    bypass.
    """
    from app.core.config import settings as default_settings

    resolved = settings_obj if settings_obj is not None else default_settings
    provider_name = str(
        getattr(resolved, "email_provider", "mock") or "mock"
    ).lower()
    environment = str(
        getattr(resolved, "environment", "development") or "development"
    ).lower()

    if provider_name == "mock":
        if environment == "production":
            raise RuntimeError(
                "Mock email provider is disabled in production"
            )
        return MockEmailProvider()

    if provider_name == "resend":
        return ResendEmailProvider(
            api_key=getattr(resolved, "resend_api_key", None),
            from_email=getattr(resolved, "resend_from_email", None),
            base_url=getattr(resolved, "resend_base_url", None)
            or "https://api.resend.com",
            timeout_seconds=float(
                getattr(resolved, "resend_timeout_seconds", 10.0) or 10.0
            ),
        )

    raise ValueError(f"Unknown email provider '{provider_name}'")


def production_email_config_errors(settings_obj=None) -> list[str]:
    """Report missing/invalid production email settings by name only.

    Never returns secret values, only configuration names.
    """
    from app.core.config import settings as default_settings

    resolved = settings_obj if settings_obj is not None else default_settings
    errors: list[str] = []

    provider_name = str(
        getattr(resolved, "email_provider", "") or ""
    ).lower()

    if provider_name != "resend":
        errors.append("EMAIL_PROVIDER must be 'resend' in production")

    if not getattr(resolved, "resend_api_key", None) or not str(
        getattr(resolved, "resend_api_key")
    ).strip():
        errors.append("RESEND_API_KEY is not set")

    if not getattr(resolved, "resend_from_email", None) or not str(
        getattr(resolved, "resend_from_email")
    ).strip():
        errors.append("RESEND_FROM_EMAIL is not set")

    return errors
