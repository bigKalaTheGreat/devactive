"""Email provider interface and value objects (Stage 1)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass(frozen=True)
class EmailMessage:
    """Single transactional email to deliver."""

    to: str
    subject: str
    html: str
    text: str | None = None


@dataclass(frozen=True)
class EmailResult:
    """Delivery outcome reported by an email provider."""

    success: bool
    provider: str
    message_id: str | None = None
    error: str | None = None
    retryable: bool = False
    status_code: int | None = field(default=None, compare=False)


class EmailProvider(ABC):
    """Reusable interface for transactional email delivery."""

    name: str = "base"

    @abstractmethod
    async def send(self, message: EmailMessage) -> EmailResult:
        """Deliver one email message and report the outcome."""
        raise NotImplementedError
