from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.ai.tools.dependency_audit.manifests import ManifestDiscovery

from .rules import RULES, TechnologyRule


class TechnologyDetector:
    """
    Detects technologies used by a project.

    This is an internal intelligence layer for DevActive.

    It does not:
        - modify files
        - install dependencies
        - execute project commands
        - make fixes

    It identifies technologies from observable project evidence.
    """

    IGNORED_DIRECTORIES = (
        ManifestDiscovery.IGNORED_DIRECTORIES
        | {
            ".git",
            ".gradle",
            ".idea",
            ".vscode",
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
    )

    PACKAGE_MANAGERS = {
        "package-lock.json": "npm",
        "yarn.lock": "yarn",
        "pnpm-lock.yaml": "pnpm",
        "Pipfile.lock": "pipenv",
        "poetry.lock": "poetry",
        "go.sum": "go modules",
        "Cargo.lock": "cargo",
        "composer.lock": "composer",
        "Gemfile.lock": "bundler",
        "mix.lock": "hex",
        "pubspec.lock": "pub",
        "Package.resolved": "swift package manager",
    }

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

        self.manifest_discovery = ManifestDiscovery(
            self.root
        )

    def detect(self) -> dict[str, Any]:
        manifests = self.manifest_discovery.discover()

        projects = []

        for manifest in manifests:
            if not self._is_primary_manifest(manifest.name):
                continue

            projects.append(
                self._detect_project(
                    manifest.path,
                    manifest.ecosystem,
                )
            )

        if not projects:
            projects.append(
                self._detect_root_project()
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
        manifest_path: Path,
        ecosystem: str,
    ) -> dict[str, Any]:
        project_root = manifest_path.parent

        dependencies = self._read_dependencies(
            manifest_path,
            ecosystem,
        )

        languages: set[str] = set()
        frameworks: set[str] = set()
        libraries: set[str] = set()
        tools: set[str] = set()

        for rule in RULES:
            if ecosystem not in rule.ecosystems:
                continue

            if not self._rule_matches(
                rule,
                project_root,
                dependencies,
            ):
                continue

            if rule.category == "language":
                languages.add(rule.name)

            elif rule.category == "framework":
                frameworks.add(rule.name)

            elif rule.category == "library":
                libraries.add(rule.name)

            elif rule.category == "tool":
                tools.add(rule.name)

        package_manager = self._detect_package_manager(
            project_root
        )

        if package_manager:
            tools.add(package_manager)

        return {
            "path": str(project_root),
            "ecosystem": ecosystem,
            "manifest": manifest_path.name,
            "languages": sorted(languages),
            "frameworks": sorted(frameworks),
            "libraries": sorted(libraries),
            "tools": sorted(tools),
        }

    def _detect_root_project(self) -> dict[str, Any]:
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

    def _rule_matches(
        self,
        rule: TechnologyRule,
        project_root: Path,
        dependencies: set[str],
    ) -> bool:
        if rule.dependency_names:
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

                if any(
                    dependency.startswith(
                        normalized_name + ":"
                    )
                    for dependency in normalized_dependencies
                ):
                    return True

        if rule.file_names:
            for filename in rule.file_names:
                if (project_root / filename).is_file():
                    return True

        if rule.file_extensions:
            if self._has_source_file(
                project_root,
                rule.file_extensions,
            ):
                return True

        return False

    def _has_source_file(
        self,
        root: Path,
        extensions: tuple[str, ...],
    ) -> bool:
        for current_root, directories, files in self._walk(root):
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

    def _read_dependencies(
        self,
        manifest_path: Path,
        ecosystem: str,
    ) -> set[str]:
        if ecosystem == "node":
            return self._read_node_dependencies(
                manifest_path
            )

        if ecosystem == "python":
            return self._read_python_dependencies(
                manifest_path
            )

        return set()

    def _read_node_dependencies(
        self,
        manifest_path: Path,
    ) -> set[str]:
        if manifest_path.name != "package.json":
            package_json = (
                manifest_path.parent
                / "package.json"
            )

            if not package_json.is_file():
                return set()

            manifest_path = package_json

        try:
            data = json.loads(
                manifest_path.read_text(
                    encoding="utf-8-sig"
                )
            )
        except (
            OSError,
            json.JSONDecodeError,
        ):
            return set()

        dependencies = set()

        for section in (
            "dependencies",
            "devDependencies",
            "peerDependencies",
            "optionalDependencies",
        ):
            values = data.get(section, {})

            if isinstance(values, dict):
                dependencies.update(
                    values.keys()
                )

        return dependencies

    def _read_python_dependencies(
        self,
        manifest_path: Path,
    ) -> set[str]:
        dependencies: set[str] = set()

        try:
            text = manifest_path.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except OSError:
            return dependencies

        import re

        matches = re.findall(
            r"(?im)^\s*([A-Za-z0-9_.-]+)"
            r"(?:\s*[<>=!~].*)?$",
            text,
        )

        dependencies.update(matches)

        return dependencies

    def _detect_package_manager(
        self,
        project_root: Path,
    ) -> str | None:
        for filename, manager in (
            self.PACKAGE_MANAGERS.items()
        ):
            if (
                project_root / filename
            ).is_file():
                return manager

        return None

    def _is_primary_manifest(
        self,
        filename: str,
    ) -> bool:
        return filename not in {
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
