"""Mock email provider for tests and local development (Stage 1).

Never use in production. The factory refuses the mock provider when the
configured environment is production.
"""

from __future__ import annotations

from app.email.base import EmailMessage, EmailProvider, EmailResult


class MockEmailProvider(EmailProvider):
    """Record sent messages in memory instead of delivering email."""

    name = "mock"

    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    async def send(self, message: EmailMessage) -> EmailResult:
        self.sent.append(message)
        return EmailResult(
            success=True,
            provider=self.name,
            message_id=f"mock-{len(self.sent)}",
        )
