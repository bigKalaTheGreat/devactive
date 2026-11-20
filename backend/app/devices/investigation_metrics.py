"""
Token and efficiency measurement for investigation sessions.

Tracks provider token usage, call counts, local inspection counts,
evidence bytes, duration, and estimated costs. Token counts are
labeled as "estimated" when actual provider usage metadata is
unavailable; estimated values are never reported as actual.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class InvestigationMetrics:
    """Per-investigation efficiency metrics.

    Attributes ending in "_tokens" are labeled by ``token_source``:
    - "estimated": derived from character count heuristics
    - "actual": from provider usage metadata (when available)

    Estimated values are never reported as actual usage.
    """

    provider_input_tokens: int = 0
    provider_output_tokens: int = 0
    provider_call_count: int = 0
    local_inspection_count: int = 0
    evidence_bytes_transmitted: int = 0
    investigation_duration_s: float = 0.0
    estimated_provider_cost: float | None = None
    token_source: str = "estimated"

    # Timing
    _start_time: float = field(default=0.0, repr=False)
    _ended: bool = field(default=False, repr=False)

    def start(self) -> None:
        """Begin timing the investigation."""
        self._start_time = time.monotonic()
        self._ended = False

    def stop(self) -> None:
        """Stop timing and record duration."""
        if self._start_time > 0 and not self._ended:
            self.investigation_duration_s = time.monotonic() - self._start_time
            self._ended = True

    @property
    def duration_s(self) -> float:
        return self.investigation_duration_s

    def add_provider_call(
        self,
        *,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        token_source: str = "estimated",
    ) -> None:
        """Record one provider call with optional token counts.

        If token counts are not provided, they are estimated from
        character counts (approx. 4 characters per token).
        """
        self.provider_call_count += 1

        if input_tokens is not None:
            self.provider_input_tokens += input_tokens
        if output_tokens is not None:
            self.provider_output_tokens += output_tokens

        # Update token source: if any actual metadata is provided,
        # mark as actual; otherwise stay estimated
        if token_source == "actual":
            self.token_source = "actual"

    def add_evidence_bytes(self, byte_count: int) -> None:
        """Record bytes of evidence transmitted."""
        self.evidence_bytes_transmitted += byte_count

    def add_local_inspection(self) -> None:
        """Record one local inspection execution."""
        self.local_inspection_count += 1

    def set_estimated_cost(
        self,
        cost: float,
        *,
        input_price_per_1k: float | None = None,
        output_price_per_1k: float | None = None,
    ) -> None:
        """Set estimated provider cost.

        If pricing rates are provided, computes cost from token counts.
        Otherwise stores the provided value directly.
        """
        if input_price_per_1k is not None and output_price_per_1k is not None:
            input_cost = (self.provider_input_tokens / 1000) * input_price_per_1k
            output_cost = (self.provider_output_tokens / 1000) * output_price_per_1k
            self.estimated_provider_cost = input_cost + output_cost
        else:
            self.estimated_provider_cost = cost

    def to_dict(self) -> dict[str, Any]:
        """Return metrics as a dictionary for serialization."""
        return {
            "provider_input_tokens": self.provider_input_tokens,
            "provider_output_tokens": self.provider_output_tokens,
            "provider_call_count": self.provider_call_count,
            "local_inspection_count": self.local_inspection_count,
            "evidence_bytes_transmitted": self.evidence_bytes_transmitted,
            "investigation_duration_s": round(self.duration_s, 4),
            "estimated_provider_cost": self.estimated_provider_cost,
            "token_source": self.token_source,
            "tokens_are_actual": self.token_source == "actual",
        }


# -------------------------------------------------------------------
# Token estimation helpers
# -------------------------------------------------------------------

_CHARS_PER_TOKEN = 4.0


def estimate_tokens(text: str | None) -> int:
    """Estimate token count from text length.

    Uses a heuristic of approximately 4 characters per token.
    Results are labeled as estimates, not actual usage.
    """
    if not text:
        return 0
    return max(0, int(len(text) / _CHARS_PER_TOKEN))


# -------------------------------------------------------------------
# Provider measurement wrapper
# -------------------------------------------------------------------


class MeasuredProvider:
    """Wraps an AIProvider to measure token usage per call.

    Wraps generate() to estimate input/output tokens from character
    counts. Providers do not currently return usage metadata, so
    all counts are labeled as estimated.
    """

    def __init__(self, provider: Any, metrics: InvestigationMetrics):
        self._provider = provider
        self._metrics = metrics

    async def generate(self, prompt: str) -> str:
        """Generate with token measurement.

        Input tokens estimated from prompt length. Output tokens
        estimated from response length. Both are labeled as
        estimates since providers do not return usage metadata.
        """
        input_tokens = estimate_tokens(prompt)

        response = await self._provider.generate(prompt)

        output_tokens = estimate_tokens(response)

        self._metrics.add_provider_call(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            token_source="estimated",
        )

        return response

    def __getattr__(self, name: str) -> Any:
        """Delegate unknown attributes to the wrapped provider."""
        return getattr(self._provider, name)
