from __future__ import annotations

from pathlib import Path
from typing import Any

from app.ai.investigation.models import (
    InvestigationEvidence,
    InvestigationResult,
)
from app.ai.investigation.strategies.base import (
    InvestigationStrategy,
)
from app.tools.executor import ToolExecutor


class SyntaxStrategy(InvestigationStrategy):
    """Investigate suspected source-code syntax problems."""

    def __init__(
        self,
        root: Path,
        tool_executor: ToolExecutor,
    ) -> None:
        self.root = root
        self.tool_executor = tool_executor

    @property
    def finding_types(self) -> tuple[str, ...]:
        return (
            "syntax_issue",
            "syntax_problem",
            "syntax_error",
        )

    async def investigate(
        self,
        finding: dict[str, Any],
    ) -> InvestigationResult:

        evidence: list[InvestigationEvidence] = []

        file_path = finding.get("file")

        if not file_path:
            evidence.append(
                InvestigationEvidence(
                    tool="syntax_validator",
                    success=False,
                    data=None,
                    error="Finding does not specify a file.",
                )
            )

            return InvestigationResult(
                finding=finding,
                classification="INSUFFICIENT_EVIDENCE",
                confidence=0.20,
                evidence=evidence,
            )

        try:
            result = await self.tool_executor.execute(
                "syntax_validator",
                root=str(self.root),
                file=str(file_path),
                language=finding.get("language"),
            )
        except Exception as exc:
            evidence.append(
                InvestigationEvidence(
                    tool="syntax_validator",
                    success=False,
                    data=None,
                    error=str(exc),
                )
            )

            return InvestigationResult(
                finding=finding,
                classification="INSUFFICIENT_EVIDENCE",
                confidence=0.20,
                evidence=evidence,
            )

        if not result.success:
            evidence.append(
                InvestigationEvidence(
                    tool="syntax_validator",
                    success=False,
                    data=None,
                    error=result.error,
                )
            )

            return InvestigationResult(
                finding=finding,
                classification="INSUFFICIENT_EVIDENCE",
                confidence=0.30,
                evidence=evidence,
            )

        evidence.append(
            InvestigationEvidence(
                tool="syntax_validator",
                success=True,
                data=result.data,
                error=None,
            )
        )

        data = result.data

        if not isinstance(data, dict):
            return InvestigationResult(
                finding=finding,
                classification="INSUFFICIENT_EVIDENCE",
                confidence=0.30,
                evidence=evidence,
            )

        valid = data.get("valid")

        if valid is False:
            return InvestigationResult(
                finding=finding,
                classification="CONFIRMED_BUG",
                confidence=0.98,
                evidence=evidence,
            )

        if valid is True:
            return InvestigationResult(
                finding=finding,
                classification="NO_CONFIRMED_PROBLEM",
                confidence=0.98,
                evidence=evidence,
            )

        return InvestigationResult(
            finding=finding,
            classification="INSUFFICIENT_EVIDENCE",
            confidence=0.40,
            evidence=evidence,
        )