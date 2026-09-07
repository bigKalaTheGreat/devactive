from __future__ import annotations

import re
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

    REVISION_PATTERN = re.compile(
        r'^\s*revision\s*=\s*["\']([^"\']+)["\']',
        re.MULTILINE,
    )

    DOWN_REVISION_PATTERN = re.compile(
        r'^\s*down_revision\s*=\s*["\']([^"\']+)["\']',
        re.MULTILINE,
    )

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
            "migration_graph",
        )

    async def investigate(
        self,
        finding: dict[str, Any],
    ) -> InvestigationResult:

        finding_type = str(
            finding.get("type", "")
        )

        if finding_type == "duplicate_migration":
            return await self._investigate_duplicate_migration(
                finding
            )

        if finding_type == "migration_configuration":
            return await self._investigate_configuration(
                finding
            )
        if finding_type == "migration_graph":
            return await self._investigate_migration_graph(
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

        revision_map: dict[str, list[str]] = {}
        unreadable_files: list[str] = []
        files_without_revision: list[str] = []

        for path in migration_files:
            relative_path = str(
                path.relative_to(self.root)
            )

            try:
                content = path.read_text(
                    encoding="utf-8"
                )
            except (OSError, UnicodeDecodeError):
                unreadable_files.append(
                    relative_path
                )
                continue

            revision = self._extract_revision(content)

            if revision is None:
                files_without_revision.append(
                    relative_path
                )
                continue

            revision_map.setdefault(
                revision,
                [],
            ).append(
                relative_path
            )

        duplicate_revisions = {
            revision: paths
            for revision, paths in revision_map.items()
            if len(paths) > 1
        }

        evidence.append(
            InvestigationEvidence(
                tool="filesystem",
                success=True,
                data={
                    "migration_files": [
                        str(path.relative_to(self.root))
                        for path in migration_files
                    ],
                    "revision_map": revision_map,
                    "duplicate_revisions": duplicate_revisions,
                    "files_without_revision": files_without_revision,
                    "unreadable_files": unreadable_files,
                },
                error=None,
            )
        )

        if duplicate_revisions:
            return InvestigationResult(
                finding=finding,
                classification="CONFIRMED_BUG",
                confidence=0.98,
                evidence=evidence,
            )

        if unreadable_files:
            return InvestigationResult(
                finding=finding,
                classification="INSUFFICIENT_EVIDENCE",
                confidence=0.35,
                evidence=evidence,
            )

        return InvestigationResult(
            finding=finding,
            classification="NO_CONFIRMED_PROBLEM",
            confidence=0.92,
            evidence=evidence,
        )

    async def _investigate_configuration(
        self,
        finding: dict[str, Any],
    ) -> InvestigationResult:

        evidence: list[InvestigationEvidence] = []

        config_files: list[Path] = []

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

    def _extract_revision(
        self,
        content: str,
    ) -> str | None:

        match = self.REVISION_PATTERN.search(
            content
        )

        if not match:
            return None

        return match.group(1).strip()

    def _extract_down_revision(
        self,
        content: str,
    ) -> str | None:

        match = self.DOWN_REVISION_PATTERN.search(
            content
        )

        if not match:
            return None

        return match.group(1).strip()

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
    def _analyze_migration_graph(
        self,
        migration_files: list[Path],
    ) -> dict[str, Any]:
        revisions: dict[str, str] = {}
        parents: dict[str, str | None] = {}
        malformed_files: list[str] = []

        for path in migration_files:
            relative_path = str(
                path.relative_to(self.root)
            )

            try:
                content = path.read_text(
                    encoding="utf-8"
                )
            except (OSError, UnicodeDecodeError):
                malformed_files.append(relative_path)
                continue

            revision = self._extract_revision(content)

            if revision is None:
                malformed_files.append(relative_path)
                continue

            down_revision = self._extract_down_revision(
                content
            )

            revisions[revision] = relative_path
            parents[revision] = down_revision

        referenced_revisions = {
            parent
            for parent in parents.values()
            if parent is not None
        }

        missing_parents = {
            revision: parent
            for revision, parent in parents.items()
            if parent is not None
            and parent not in revisions
        }

        heads = [
            revision
            for revision in revisions
            if revision not in referenced_revisions
        ]

        return {
            "revisions": revisions,
            "parents": parents,
            "heads": heads,
            "head_count": len(heads),
            "missing_parents": missing_parents,
            "malformed_files": malformed_files,
        }
    async def _investigate_migration_graph(
        self,
        finding: dict[str, Any],
    ) -> InvestigationResult:

        evidence: list[InvestigationEvidence] = []

        migration_files = self._find_migration_files()

        graph = self._analyze_migration_graph(
            migration_files
        )

        evidence.append(
            InvestigationEvidence(
                tool="filesystem",
                success=True,
                data={
                    "migration_files": [
                        str(
                            path.relative_to(self.root)
                        )
                        for path in migration_files
                    ],
                    "graph": graph,
                },
                error=None,
            )
        )

        missing_parents = graph["missing_parents"]

        if missing_parents:
            return InvestigationResult(
                finding=finding,
                classification="CONFIRMED_BUG",
                confidence=0.98,
                evidence=evidence,
            )

        if graph["malformed_files"]:
            return InvestigationResult(
                finding=finding,
                classification="INSUFFICIENT_EVIDENCE",
                confidence=0.45,
                evidence=evidence,
            )

        if graph["head_count"] > 1:
            return InvestigationResult(
                finding=finding,
                classification="ARCHITECTURAL_RISK",
                confidence=0.85,
                evidence=evidence,
            )

        if graph["head_count"] == 1:
            return InvestigationResult(
                finding=finding,
                classification="NO_CONFIRMED_PROBLEM",
                confidence=0.92,
                evidence=evidence,
            )

        return InvestigationResult(
            finding=finding,
            classification="INSUFFICIENT_EVIDENCE",
            confidence=0.40,
            evidence=evidence,
        )