"""Resend email provider adapter (Stage 1).

All Resend-specific request/response handling lives here. Callers use
``EmailProvider.send`` and never build Resend payloads themselves.
"""

from __future__ import annotations

import logging

import httpx

from app.email.base import EmailMessage, EmailProvider, EmailResult

logger = logging.getLogger(__name__)


class ResendEmailProvider(EmailProvider):
    """Deliver transactional email through the Resend API."""

    name = "resend"

    def __init__(
        self,
        api_key: str | None,
        from_email: str | None,
        base_url: str = "https://api.resend.com",
        timeout_seconds: float = 10.0,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ValueError("RESEND_API_KEY is not set")

        if not from_email or not from_email.strip():
            raise ValueError("RESEND_FROM_EMAIL is not set")

        self._api_key = api_key.strip()
        self._from_email = from_email.strip()
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds

    async def send(self, message: EmailMessage) -> EmailResult:
        """Send one email via Resend without logging secrets."""
        payload = {
            "from": self._from_email,
            "to": [message.to],
            "subject": message.subject,
            "html": message.html,
        }

        if message.text is not None:
            payload["text"] = message.text

        try:
            async with httpx.AsyncClient(
                timeout=self._timeout_seconds
            ) as client:
                response = await client.post(
                    f"{self._base_url}/emails",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json=payload,
                )
        except httpx.TimeoutException:
            # Never include the API key, recipient internals, or token
            # material in logs; report delivery failure explicitly.
            logger.warning("Resend email delivery timed out")
            return EmailResult(
                success=False,
                provider=self.name,
                error="email delivery timed out",
                retryable=True,
            )
        except httpx.HTTPError:
            logger.warning("Resend email delivery failed")
            return EmailResult(
                success=False,
                provider=self.name,
                error="email delivery failed",
                retryable=True,
            )

        if 200 <= response.status_code < 300:
            message_id: str | None = None

            try:
                body = response.json()

                if isinstance(body, dict):
                    raw_id = body.get("id")
                    message_id = str(raw_id) if raw_id is not None else None
            except ValueError:
                message_id = None

            return EmailResult(
                success=True,
                provider=self.name,
                message_id=message_id,
                status_code=response.status_code,
            )

        logger.warning(
            "Resend email delivery rejected with status %s",
            response.status_code,
        )
        return EmailResult(
            success=False,
            provider=self.name,
            error=f"email delivery rejected ({response.status_code})",
            retryable=response.status_code == 429
            or 500 <= response.status_code < 600,
            status_code=response.status_code,
        )
