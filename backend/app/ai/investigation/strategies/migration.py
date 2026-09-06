from __future__ import annotations

from pathlib import Path
from typing import Any

from app.ai.investigation.models import (
    InvestigationEvidence,
    InvestigationResult,
)
from app.ai.investigation.strategies.base import InvestigationStrategy
from app.tools.executor import ToolExecutor


class MigrationStrategy(InvestigationStrategy):
    """
    Investigates migration-related findings.

    Read-only:
    - does not modify migration files
    - does not execute migrations
    - does not execute database commands
    - does not modify Git state
    """

    def __init__(
        self,
        root: Path,
        tool_executor: ToolExecutor | None = None,
    ) -> None:
        self.root = root.resolve()
        self.tool_executor = tool_executor or ToolExecutor()

    @property
    def finding_types(self) -> tuple[str, ...]:
        return (
            "migration_issue",
            "migration_problem",
            "duplicate_migration",
            "migration_configuration",
        )

    async def investigate(
        self,
        finding: dict[str, Any],
    ) -> InvestigationResult:

        finding_type = str(finding.get("type", ""))

        if finding_type == "duplicate_migration":
            return await self._investigate_duplicate_migration(
                finding
            )

        if finding_type == "migration_configuration":
            return await self._investigate_configuration(
                finding
            )

        return await self._investigate_migration(
            finding
        )

    async def _investigate_migration(
        self,
        finding: dict[str, Any],
    ) -> InvestigationResult:

        evidence: list[InvestigationEvidence] = []

        search_result = await self.tool_executor.execute(
            "project_search",
            root=str(self.root),
            query="alembic migration versions",
        )

        if not search_result.success:
            evidence.append(
                InvestigationEvidence(
                    tool="project_search",
                    success=False,
                    data=None,
                    error=search_result.error,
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
                tool="project_search",
                success=True,
                data=search_result.data,
                error=None,
            )
        )

        migration_dirs = self._find_migration_directories()

        if migration_dirs:
            return InvestigationResult(
                finding=finding,
                classification="NO_CONFIRMED_PROBLEM",
                confidence=0.85,
                evidence=evidence,
            )

        return InvestigationResult(
            finding=finding,
            classification="INSUFFICIENT_EVIDENCE",
            confidence=0.40,
            evidence=evidence,
        )

    async def _investigate_duplicate_migration(
        self,
        finding: dict[str, Any],
    ) -> InvestigationResult:

        evidence: list[InvestigationEvidence] = []

        migration_files = self._find_migration_files()

        evidence.append(
            InvestigationEvidence(
                tool="filesystem",
                success=True,
                data={
                    "migration_files": [
                        str(path.relative_to(self.root))
                        for path in migration_files
                    ]
                },
                error=None,
            )
        )

        target = str(
            finding.get("target", "")
        ).strip()

        if target:
            matching_files = [
                path
                for path in migration_files
                if path.name == target
            ]
        else:
            matching_files = migration_files

        if len(matching_files) < 2:
            return InvestigationResult(
                finding=finding,
                classification="INSUFFICIENT_EVIDENCE",
                confidence=0.40,
                evidence=evidence,
            )

        contents: dict[str, list[str]] = {}

        for path in matching_files:
            try:
                content = path.read_text(
                    encoding="utf-8"
                )
            except (OSError, UnicodeDecodeError):
                continue

            contents.setdefault(
                content,
                [],
            ).append(
                str(path.relative_to(self.root))
            )

        duplicate_groups = [
            paths
            for paths in contents.values()
            if len(paths) > 1
        ]

        if duplicate_groups:
            return InvestigationResult(
                finding=finding,
                classification="CONFIRMED_BUG",
                confidence=0.95,
                evidence=evidence,
            )

        return InvestigationResult(
            finding=finding,
            classification="NO_CONFIRMED_PROBLEM",
            confidence=0.90,
            evidence=evidence,
        )

    async def _investigate_configuration(
        self,
        finding: dict[str, Any],
    ) -> InvestigationResult:

        evidence: list[InvestigationEvidence] = []

        config_files = []

        for path in self.root.rglob("*"):
            if not path.is_file():
                continue

            if path.name.lower() in {
                "alembic.ini",
                "alembic.config",
            }:
                config_files.append(path)

        evidence.append(
            InvestigationEvidence(
                tool="filesystem",
                success=True,
                data={
                    "configuration_files": [
                        str(path.relative_to(self.root))
                        for path in config_files
                    ]
                },
                error=None,
            )
        )

        if config_files:
            return InvestigationResult(
                finding=finding,
                classification="NO_CONFIRMED_PROBLEM",
                confidence=0.90,
                evidence=evidence,
            )

        return InvestigationResult(
            finding=finding,
            classification="INSUFFICIENT_EVIDENCE",
            confidence=0.50,
            evidence=evidence,
        )

    def _find_migration_directories(self) -> list[Path]:
        directories: list[Path] = []

        ignored = {
            ".git",
            ".venv",
            "venv",
            "node_modules",
            "__pycache__",
            ".pytest_cache",
            "dist",
            "build",
        }

        for path in self.root.rglob("*"):
            if not path.is_dir():
                continue

            if any(
                part in ignored
                for part in path.parts
            ):
                continue

            lowered = str(path).lower()

            if (
                path.name.lower() == "versions"
                or "migration" in path.name.lower()
                or "alembic" in path.name.lower()
            ):
                directories.append(path)

        return directories

    def _find_migration_files(self) -> list[Path]:
        migration_files: list[Path] = []

        ignored = {
            ".git",
            ".venv",
            "venv",
            "node_modules",
            "__pycache__",
            ".pytest_cache",
            "dist",
            "build",
        }

        for path in self.root.rglob("*.py"):
            if not path.is_file():
                continue

            if any(
                part in ignored
                for part in path.parts
            ):
                continue

            lowered = str(path).lower()

            if (
                "alembic" in lowered
                or "migration" in lowered
                or "versions" in lowered
            ):
                migration_files.append(path)

        return migration_files