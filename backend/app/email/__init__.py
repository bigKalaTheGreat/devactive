"""Transactional email provider abstraction (Stage 1).

Resend is the selected provider. Authentication workflows must depend on
``EmailProvider`` only; Resend-specific request formats stay inside the
Resend adapter. A mock provider exists for automated tests and local
development and is refused in production.
"""

from app.email.base import EmailMessage, EmailProvider, EmailResult
from app.email.factory import (
    get_email_provider,
    production_email_config_errors,
)
from app.email.mock import MockEmailProvider
from app.email.resend import ResendEmailProvider

__all__ = [
    "EmailMessage",
    "EmailProvider",
    "EmailResult",
    "MockEmailProvider",
    "ResendEmailProvider",
    "get_email_provider",
    "production_email_config_errors",
]
