from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.ai.tools.dependency_audit.manifests import Manifest


@dataclass
class TechnologyProject:
    root: Path
    ecosystem: str
    primary_manifest: Manifest
    manifests: list[Manifest]


class ProjectGrouper:
    """
    Groups manifests that belong to the same logical project.
    """

    PRIMARY_MANIFESTS = {
        "python": {
            "pyproject.toml",
            "setup.py",
            "setup.cfg",
            "Pipfile",
            "requirements.txt",
        },
        "node": {
            "package.json",
        },
        "go": {
            "go.mod",
        },
        "rust": {
            "Cargo.toml",
        },
        "jvm": {
            "pom.xml",
            "build.gradle",
            "build.gradle.kts",
        },
        "dotnet": {
            "*.csproj",
            "*.fsproj",
            "*.vbproj",
        },
        "php": {
            "composer.json",
        },
        "ruby": {
            "Gemfile",
        },
        "elixir": {
            "mix.exs",
        },
        "dart": {
            "pubspec.yaml",
        },
        "swift": {
            "Package.swift",
        },
        "cpp": {
            "CMakeLists.txt",
            "conanfile.txt",
            "conanfile.py",
            "vcpkg.json",
        },
    }

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

    def group(
        self,
        manifests: list[Manifest],
    ) -> list[TechnologyProject]:

        projects: list[TechnologyProject] = []

        # First find the primary manifests.
        for manifest in manifests:

            if not self._is_primary_manifest(manifest):
                continue

            if self._is_nested_supporting_manifest(
                manifest,
                manifests,
            ):
                continue

            project = TechnologyProject(
                root=manifest.path.parent.resolve(),
                ecosystem=manifest.ecosystem,
                primary_manifest=manifest,
                manifests=[manifest],
            )

            # Check if this project already exists.
            existing = self._find_project(
                project,
                projects,
            )

            if existing is None:
                projects.append(project)

        # Now attach supporting manifests.
        for manifest in manifests:

            if self._is_primary_manifest(manifest):
                continue

            project = self._find_project_for_manifest(
                manifest,
                projects,
            )

            if project is not None:
                project.manifests.append(manifest)

        return sorted(
            projects,
            key=lambda project: str(project.root).lower(),
        )
    def _is_nested_supporting_manifest(
        self,
        manifest: Manifest,
        manifests: list[Manifest],
    ) -> bool:
        """
        Determine whether a primary-looking manifest is actually
        inside another project.

        Example:

            backend/pyproject.toml
            backend/app/core/requirements.txt

        The nested requirements.txt belongs to the backend project
        rather than defining another project.
        """

        manifest_path = manifest.path.resolve()

        if manifest.name != "requirements.txt":
            return False

        for other in manifests:

            if other is manifest:
                continue

            if other.ecosystem != manifest.ecosystem:
                continue

            if other.name not in {
                "pyproject.toml",
                "setup.py",
                "setup.cfg",
                "Pipfile",
            }:
                continue

            other_root = other.path.parent.resolve()

            if self._is_inside(
                manifest_path,
                other_root,
            ):
                return True

        return False

    def _find_project(
        self,
        project: TechnologyProject,
        projects: list[TechnologyProject],
    ) -> TechnologyProject | None:

        for existing in projects:

            if (
                existing.root == project.root
                and existing.ecosystem
                == project.ecosystem
            ):
                return existing

        return None

    def _find_project_for_manifest(
        self,
        manifest: Manifest,
        projects: list[TechnologyProject],
    ) -> TechnologyProject | None:

        manifest_path = manifest.path.resolve()

        candidates = [
            project
            for project in projects
            if (
                project.ecosystem
                == manifest.ecosystem
                and self._is_inside(
                    manifest_path,
                    project.root,
                )
            )
        ]

        if not candidates:
            return None

        # If several projects contain the manifest,
        # choose the closest one.
        return max(
            candidates,
            key=lambda project: len(project.root.parts),
        )

    @staticmethod
    def _is_inside(
        path: Path,
        directory: Path,
    ) -> bool:

        try:
            path.relative_to(directory)
            return True
        except ValueError:
            return False

    def _is_primary_manifest(
        self,
        manifest: Manifest,
    ) -> bool:

        patterns = self.PRIMARY_MANIFESTS.get(
            manifest.ecosystem,
            set(),
        )

        return any(
            self._matches(
                manifest.name,
                pattern,
            )
            for pattern in patterns
        )

    @staticmethod
    def _matches(
        filename: str,
        pattern: str,
    ) -> bool:

        if "*" not in pattern:
            return filename == pattern

        if pattern.startswith("*."):
            return filename.endswith(
                pattern[1:]
            )

        return False