from __future__ import annotations

from pathlib import Path
from typing import Any

from app.tools.executor import ToolExecutor
from app.ai.investigation.strategies.migration import MigrationStrategy

from .models import InvestigationEvidence, InvestigationResult
from .strategies import (
    DependencyStrategy,
    DuplicateFileStrategy,
    InvestigationStrategy,
)
from app.ai.investigation.strategies.syntax import (
    SyntaxStrategy,
)


class InvestigationEngine:
    """
    Performs controlled, read-only investigation of
    engineering findings.
    """

    def __init__(
        self,
        root: str | Path,
        tool_executor: ToolExecutor | None = None,
    ):
        self.root = Path(root).resolve()

        self.tool_executor = (
            tool_executor
            if tool_executor is not None
            else ToolExecutor()
        )

        self.strategies: list[InvestigationStrategy] = [
            DuplicateFileStrategy(
                self.root,
                self.tool_executor,
            ),
            DependencyStrategy(
                self.root,
                self.tool_executor,
            ),
            MigrationStrategy(
                self.root,
                self.tool_executor,
            ),
            SyntaxStrategy(
                self.root,
                self.tool_executor,
            ),
        ]

    async def investigate(
        self,
        finding: dict[str, Any],
    ) -> InvestigationResult:

        for strategy in self.strategies:
            if strategy.supports(finding):
                return await strategy.investigate(
                    finding
                )

        finding_type = str(
            finding.get(
                "type",
                "unknown",
            )
        )

        if finding_type == "code_hotspot":
            return await self._investigate_hotspot(
                finding
            )

        if finding_type in {
            "todo",
            "fixme",
            "hack",
            "xxx",
        }:
            return await self._investigate_marker(
                finding
            )

        if finding_type in {
            "large_file",
            "very_large_file",
            "function_dense",
            "class_dense",
            "import_heavy",
        }:
            return await self._investigate_structure(
                finding
            )

        return await self._investigate_unknown(
            finding
        )

    async def investigate_all(
        self,
        findings: list[dict[str, Any]],
    ) -> list[InvestigationResult]:

        results = []

        for finding in findings:
            result = await self.investigate(
                finding
            )

            results.append(result)

        return results

    async def _investigate_marker(
        self,
        finding: dict[str, Any],
    ) -> InvestigationResult:

        evidence = []

        file = finding.get("file")

        if file:
            result = await self.tool_executor.execute(
                "project_read",
                root=str(self.root),
                path=file,
                start_line=1,
                max_lines=100,
            )

            evidence.append(
                InvestigationEvidence(
                    tool="project_read",
                    success=result.success,
                    data=result.data,
                    error=result.error,
                )
            )

        return InvestigationResult(
            finding=finding,
            classification="POTENTIAL_BUG",
            confidence=0.50,
            evidence=evidence,
        )

    async def _investigate_hotspot(
        self,
        finding: dict[str, Any],
    ) -> InvestigationResult:

        evidence = []

        file = finding.get("file")

        if file:
            result = await self.tool_executor.execute(
                "project_read",
                root=str(self.root),
                path=file,
                start_line=1,
                max_lines=200,
            )

            evidence.append(
                InvestigationEvidence(
                    tool="project_read",
                    success=result.success,
                    data=result.data,
                    error=result.error,
                )
            )

        return InvestigationResult(
            finding=finding,
            classification="MAINTAINABILITY_HOTSPOT",
            confidence=0.85,
            evidence=evidence,
        )

    async def _investigate_structure(
        self,
        finding: dict[str, Any],
    ) -> InvestigationResult:

        evidence = []

        file = finding.get("file")

        if file:
            result = await self.tool_executor.execute(
                "project_read",
                root=str(self.root),
                path=file,
                start_line=1,
                max_lines=200,
            )

            evidence.append(
                InvestigationEvidence(
                    tool="project_read",
                    success=result.success,
                    data=result.data,
                    error=result.error,
                )
            )

        return InvestigationResult(
            finding=finding,
            classification="ARCHITECTURAL_RISK",
            confidence=0.70,
            evidence=evidence,
        )

    async def _investigate_unknown(
        self,
        finding: dict[str, Any],
    ) -> InvestigationResult:

        evidence = []

        message = str(
            finding.get(
                "message",
                "",
            )
        )

        if message:
            result = await self.tool_executor.execute(
                "project_search",
                root=str(self.root),
                query=message,
                search_content=True,
                max_results=20,
            )

            evidence.append(
                InvestigationEvidence(
                    tool="project_search",
                    success=result.success,
                    data=result.data,
                    error=result.error,
                )
            )

        return InvestigationResult(
            finding=finding,
            classification="POTENTIAL_BUG",
            confidence=0.30,
            evidence=evidence,
        )