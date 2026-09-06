from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class InvestigationEvidence:
    tool: str
    success: bool
    data: Any = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "success": self.success,
            "data": self.data,
            "error": self.error,
        }


@dataclass
class InvestigationResult:
    finding: dict[str, Any]
    classification: str
    confidence: float
    evidence: list[InvestigationEvidence] = field(
        default_factory=list
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "finding": self.finding,
            "classification": self.classification,
            "confidence": self.confidence,
            "evidence": [
                item.to_dict()
                for item in self.evidence
            ],
        }