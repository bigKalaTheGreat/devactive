from __future__ import annotations
from .projects import ProjectGrouper, TechnologyProject

from pathlib import Path
from typing import Any

from app.ai.tools.dependency_audit.auditor import DependencyAuditor
from app.ai.tools.dependency_audit.detector import EcosystemDetector


from .rules import RULES, TechnologyRule


class TechnologyDetector:
    """
    Detects technologies present in a project.

    This is an internal intelligence layer for DevActive.

    It does not:
        - modify files
        - install dependencies
        - execute commands
        - fix code

    It identifies technologies from project structure,
    dependency-audit results, manifests, and source files.
    """

    IGNORED_DIRECTORIES = {
        ".git",
        ".venv",
        ".venv-1",
        "venv",
        "env",
        "__pycache__",
        "node_modules",
        ".next",
        "dist",
        "build",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".idea",
        ".vscode",
        "coverage",
        "target",
        "bin",
        "obj",
        ".gradle",
        ".cargo",
        ".tox",
        ".eggs",
        ".build",
        ".swiftpm",
        "DerivedData",
        "vendor",
        "deps",
        "_build",
        ".dart_tool",
        "cmake-build-debug",
        "cmake-build-release",
    }

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

        self.ecosystem_detector = EcosystemDetector(
            self.root
        )

        self.project_grouper = ProjectGrouper(
            self.root
        )
        self.dependency_auditor = DependencyAuditor(
            self.root
        )

    def detect(self) -> dict[str, Any]:
        """
        Detect technologies across the repository.

        Manifests are discovered first and then grouped
        into logical projects.
        """
        dependency_audit = self.dependency_auditor.audit()
        manifests = self.ecosystem_detector.manifests()

        technology_projects = self.project_grouper.group(
            manifests
        )

        projects: list[dict[str, Any]] = []

        for technology_project in technology_projects:
            project = self._detect_project(
                technology_project,
                dependency_audit,
            )

            projects.append(project)

        if not projects:
            projects.append(
                self._detect_manifestless_project()
            )

        return {
            "success": True,
            "technologies": self._merge_projects(
                projects
            ),
            "projects": projects,
        }
    def _detect_project(
        self,
        technology_project: TechnologyProject,
        dependency_audit: dict[str, Any],
    ) -> dict[str, Any]:
        project_root = technology_project.root
        ecosystem = technology_project.ecosystem
        primary_manifest = technology_project.primary_manifest
        audit_project = self._find_audit_project(
            technology_project,
            dependency_audit,
        )

        languages: set[str] = set()
        frameworks: set[str] = set()
        libraries: set[str] = set()
        tools: set[str] = set()

        for rule in RULES:
            if ecosystem not in rule.ecosystems:
                continue

            if not self._matches_rule(
                rule,
                project_root,
                audit_project,
            ):
                continue

            self._add_rule_result(
                rule,
                languages,
                frameworks,
                libraries,
                tools,
            )

        return {
            "path": str(project_root),
            "ecosystem": ecosystem,
            "manifest": primary_manifest.name,
            "manifests": sorted(
                manifest.name
                for manifest in technology_project.manifests
            ),
            "languages": sorted(languages),
            "frameworks": sorted(frameworks),
            "libraries": sorted(libraries),
            "tools": sorted(tools),
        }
    def _find_audit_project(
        self,
        technology_project: TechnologyProject,
        dependency_audit: dict[str, Any],
    ) -> dict[str, Any] | None:

        project_root = technology_project.root.resolve()
        ecosystem = technology_project.ecosystem

        for audit_project in dependency_audit.get("projects", []):
            audit_root = Path(
                audit_project.get("project_root", "")
            ).resolve()

            if audit_root == project_root:
                return audit_project

        for result in dependency_audit.get("results", []):
            if result.get("ecosystem") == ecosystem:
                return result

        return None

    def _detect_manifestless_project(
        self,
    ) -> dict[str, Any]:
        """
        Detect technologies when no dependency manifest
        exists.

        This is particularly useful for simple source-only
        projects.
        """

        languages: set[str] = set()

        for rule in RULES:
            if rule.category != "language":
                continue

            if not rule.file_extensions:
                continue

            if self._has_source_file(
                self.root,
                rule.file_extensions,
            ):
                languages.add(rule.name)

        return {
            "path": str(self.root),
            "ecosystem": None,
            "manifest": None,
            "languages": sorted(languages),
            "frameworks": [],
            "libraries": [],
            "tools": [],
        }

    def _matches_rule(
        self,
        rule: TechnologyRule,
        project_root: Path,
        audit_project: dict[str, Any] | None,
    ) -> bool:
        if self._matches_dependency_rule(
            rule,
            audit_project,
        ):
            return True

        if self._matches_filename_rule(
            rule,
            project_root,
        ):
            return True

        if self._matches_extension_rule(
            rule,
            project_root,
        ):
            return True

        return False

    def _matches_dependency_rule(
        self,
        rule: TechnologyRule,
        audit_project: dict[str, Any] | None,
    ) -> bool:
        if not rule.dependency_names:
            return False

        if not audit_project:
            return False

        dependencies = set(
            audit_project.get(
                "external_modules",
                [],
            )
        )

        dependencies.update(
            audit_project.get(
                "declared_dependencies",
                [],
            )
        )

        normalized_dependencies = {
            self._normalize_dependency(
                dependency
            )
            for dependency in dependencies
        }

        for dependency_name in rule.dependency_names:
            normalized_name = (
                self._normalize_dependency(
                    dependency_name
                )
            )

            if normalized_name in normalized_dependencies:
                return True

            for dependency in normalized_dependencies:
                if dependency.startswith(
                    normalized_name + ":"
                ):
                    return True

        return False

    def _matches_filename_rule(
        self,
        rule: TechnologyRule,
        project_root: Path,
    ) -> bool:
        for filename in rule.file_names:
            if (project_root / filename).is_file():
                return True

        return False

    def _matches_extension_rule(
        self,
        rule: TechnologyRule,
        project_root: Path,
    ) -> bool:
        if not rule.file_extensions:
            return False

        return self._has_source_file(
            project_root,
            rule.file_extensions,
        )

    def _has_source_file(
        self,
        root: Path,
        extensions: tuple[str, ...],
    ) -> bool:
        for current_root, directories, files in self._walk(
            root
        ):
            for filename in files:
                if filename.lower().endswith(
                    extensions
                ):
                    return True

        return False

    def _walk(self, root: Path):
        import os

        for current_root, directories, files in os.walk(
            root
        ):
            directories[:] = [
                directory
                for directory in directories
                if directory not in self.IGNORED_DIRECTORIES
            ]

            yield (
                current_root,
                directories,
                files,
            )

    def _add_rule_result(
        self,
        rule: TechnologyRule,
        languages: set[str],
        frameworks: set[str],
        libraries: set[str],
        tools: set[str],
    ) -> None:
        if rule.category == "language":
            languages.add(rule.name)

        elif rule.category == "framework":
            frameworks.add(rule.name)

        elif rule.category == "library":
            libraries.add(rule.name)

        elif rule.category == "tool":
            tools.add(rule.name)

    def _is_primary_manifest(
        self,
        manifest: Manifest,
    ) -> bool:
        supporting_manifests = {
            "package-lock.json",
            "yarn.lock",
            "pnpm-lock.yaml",
            "go.sum",
            "Cargo.lock",
            "composer.lock",
            "Gemfile.lock",
            "mix.lock",
            "pubspec.lock",
            "Package.resolved",
            "requirements-dev.txt",
            "requirements-test.txt",
        }

        return manifest.name not in supporting_manifests

    def _merge_projects(
        self,
        projects: list[dict[str, Any]],
    ) -> dict[str, list[str]]:
        languages: set[str] = set()
        frameworks: set[str] = set()
        libraries: set[str] = set()
        tools: set[str] = set()

        for project in projects:
            languages.update(
                project.get("languages", [])
            )

            frameworks.update(
                project.get("frameworks", [])
            )

            libraries.update(
                project.get("libraries", [])
            )

            tools.update(
                project.get("tools", [])
            )

        return {
            "languages": sorted(languages),
            "frameworks": sorted(frameworks),
            "libraries": sorted(libraries),
            "tools": sorted(tools),
        }

    @staticmethod
    def _normalize_dependency(
        dependency: str,
    ) -> str:
        return (
            dependency
            .strip()
            .lower()
            .replace("_", "-")
        )