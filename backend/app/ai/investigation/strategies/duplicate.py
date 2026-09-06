from __future__ import annotations

from pathlib import Path
from typing import Any

from app.ai.investigation.models import (
    InvestigationEvidence,
    InvestigationResult,
)
from app.tools.executor import ToolExecutor

from .base import InvestigationStrategy


class DuplicateFileStrategy(InvestigationStrategy):
    """
    Investigates whether a file is an exact duplicate of
    another file in the project.

    This strategy uses project_compare and therefore bases
    duplicate classification on actual file contents.

    It does not modify files.
    """

    @property
    def finding_types(self) -> tuple[str, ...]:
        return (
            "duplicate_file",
            "possible_duplicate",
        )

    def __init__(
        self,
        root: str | Path,
        tool_executor: ToolExecutor,
    ):
        self.root = Path(root).resolve()
        self.tool_executor = tool_executor

    async def investigate(
        self,
        finding: dict[str, Any],
    ) -> InvestigationResult:

        file_a = finding.get("file")

        candidate = finding.get(
            "candidate_file"
        )

        if not file_a or not candidate:
            return InvestigationResult(
                finding=finding,
                classification="INSUFFICIENT_EVIDENCE",
                confidence=0.10,
                evidence=[],
            )

        result = await self.tool_executor.execute(
            "project_compare",
            root=str(self.root),
            path_a=str(file_a),
            path_b=str(candidate),
        )

        evidence = [
            InvestigationEvidence(
                tool="project_compare",
                success=result.success,
                data=result.data,
                error=result.error,
            )
        ]

        if not result.success:
            return InvestigationResult(
                finding=finding,
                classification="INSUFFICIENT_EVIDENCE",
                confidence=0.20,
                evidence=evidence,
            )

        data = result.data or {}

        identical = bool(
            data.get("identical", False)
        )

        if identical:
            return InvestigationResult(
                finding=finding,
                classification="CONFIRMED_DUPLICATE",
                confidence=0.99,
                evidence=evidence,
            )

        return InvestigationResult(
            finding=finding,
            classification="NO_CONFIRMED_PROBLEM",
            confidence=0.95,
            evidence=evidence,
        )