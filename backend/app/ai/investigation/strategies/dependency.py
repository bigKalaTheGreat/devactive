from __future__ import annotations

from pathlib import Path
from typing import Any

from app.ai.investigation.models import (
    InvestigationEvidence,
    InvestigationResult,
)
from app.ai.tools.dependency_audit.auditor import DependencyAuditor
from app.tools.executor import ToolExecutor

from .base import InvestigationStrategy


class DependencyStrategy(InvestigationStrategy):
    """
    Evidence-based investigation of dependency findings.

    Read-only:
    - does not install packages
    - does not modify manifests
    - does not modify source
    - does not execute package managers
    - does not perform Git operations
    """

    @property
    def finding_types(self) -> tuple[str, ...]:
        return (
            "dependency_issue",
            "missing_dependency",
            "undeclared_dependency",
            "unused_dependency",
            "dependency_inconsistency",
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

        evidence: list[InvestigationEvidence] = []

        try:
            auditor = DependencyAuditor(self.root)
            audit_result = auditor.audit()

        except Exception as exc:
            evidence.append(
                InvestigationEvidence(
                    tool="dependency_auditor",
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

        evidence.append(
            InvestigationEvidence(
                tool="dependency_auditor",
                success=True,
                data=audit_result,
                error=None,
            )
        )

        results = audit_result.get(
            "results",
            [],
        )

        if not isinstance(results, list):
            return InvestigationResult(
                finding=finding,
                classification="INSUFFICIENT_EVIDENCE",
                confidence=0.30,
                evidence=evidence,
            )

        missing_declarations = self._collect_values(
            results,
            "missing_declarations",
        )

        unresolved_modules = self._collect_values(
            results,
            "unresolved_modules",
        )

        problems = self._collect_values(
            results,
            "problems",
        )

        finding_type = str(
            finding.get("type", "")
        )

        # ---------------------------------------------------------
        # Audit execution failure with no usable evidence
        # ---------------------------------------------------------

        if not (
            missing_declarations
            or unresolved_modules
            or problems
        ) and audit_result.get("status") not in {
            "PASS",
        }:
            return InvestigationResult(
                finding=finding,
                classification="INSUFFICIENT_EVIDENCE",
                confidence=0.30,
                evidence=evidence,
            )

        # ---------------------------------------------------------
        # Missing / undeclared dependency
        # ---------------------------------------------------------

        if finding_type in {
            "missing_dependency",
            "undeclared_dependency",
        }:

            if missing_declarations:
                return InvestigationResult(
                    finding=finding,
                    classification="CONFIRMED_BUG",
                    confidence=0.98,
                    evidence=evidence,
                )

            # Some auditors may report the issue through
            # problems[] even when missing_declarations is absent.
            undeclared_problems = [
                problem
                for problem in problems
                if isinstance(problem, dict)
                and problem.get("type")
                == "undeclared_dependency"
            ]

            if undeclared_problems:
                return InvestigationResult(
                    finding=finding,
                    classification="CONFIRMED_BUG",
                    confidence=0.98,
                    evidence=evidence,
                )

            if unresolved_modules:
                return InvestigationResult(
                    finding=finding,
                    classification="INSUFFICIENT_EVIDENCE",
                    confidence=0.60,
                    evidence=evidence,
                )

            return InvestigationResult(
                finding=finding,
                classification="NO_CONFIRMED_PROBLEM",
                confidence=0.95,
                evidence=evidence,
            )

        # ---------------------------------------------------------
        # Unused dependency
        # ---------------------------------------------------------

        if finding_type == "unused_dependency":

            return InvestigationResult(
                finding=finding,
                classification="POTENTIAL_UNUSED_DEPENDENCY",
                confidence=0.80,
                evidence=evidence,
            )

        # ---------------------------------------------------------
        # Generic dependency issue / inconsistency
        # ---------------------------------------------------------

        if missing_declarations:
            return InvestigationResult(
                finding=finding,
                classification="POTENTIAL_BUG",
                confidence=0.85,
                evidence=evidence,
            )

        if unresolved_modules:
            return InvestigationResult(
                finding=finding,
                classification="INSUFFICIENT_EVIDENCE",
                confidence=0.60,
                evidence=evidence,
            )

        if problems:
            return InvestigationResult(
                finding=finding,
                classification="POTENTIAL_BUG",
                confidence=0.75,
                evidence=evidence,
            )

        return InvestigationResult(
            finding=finding,
            classification="NO_CONFIRMED_PROBLEM",
            confidence=0.95,
            evidence=evidence,
        )

    @staticmethod
    def _collect_values(
        results: list[dict[str, Any]],
        key: str,
    ) -> list[Any]:

        values: list[Any] = []

        for result in results:

            if not isinstance(result, dict):
                continue

            result_values = result.get(
                key,
                [],
            )

            if not isinstance(result_values, list):
                continue

            values.extend(result_values)

        return values