from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Manifest:
    ecosystem: str
    path: Path
    name: str


class ManifestDiscovery:
    """
    Discovers dependency manifests throughout a repository.

    This class is language-agnostic.

    It does not:
        - parse dependencies
        - install packages
        - modify files
        - inspect source imports

    It only discovers manifests.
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
    }

    MANIFESTS = {
        "python": {
            "requirements.txt",
            "requirements-dev.txt",
            "requirements-test.txt",
            "pyproject.toml",
            "Pipfile",
            "setup.py",
            "setup.cfg",
        },
        "node": {
            "package.json",
            "package-lock.json",
            "yarn.lock",
            "pnpm-lock.yaml",
        },
        "go": {
            "go.mod",
            "go.sum",
        },
        "rust": {
            "Cargo.toml",
            "Cargo.lock",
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
            "composer.lock",
        },
        "ruby": {
            "Gemfile",
            "Gemfile.lock",
        },
        "elixir": {
            "mix.exs",
            "mix.lock",
        },
        "dart": {
            "pubspec.yaml",
            "pubspec.lock",
        },
        "swift": {
            "Package.swift",
            "Package.resolved",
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

    def discover(self) -> list[Manifest]:
        manifests: list[Manifest] = []

        for path in self._walk():
            ecosystem = self._ecosystem_for(path)

            if ecosystem is None:
                continue

            manifests.append(
                Manifest(
                    ecosystem=ecosystem,
                    path=path,
                    name=path.name,
                )
            )

        return sorted(
            manifests,
            key=lambda manifest: (
                manifest.ecosystem,
                str(manifest.path).lower(),
            ),
        )

    def ecosystems(self) -> set[str]:
        return {
            manifest.ecosystem
            for manifest in self.discover()
        }

    def _walk(self):
        for current_root, directories, files in __import__("os").walk(
            self.root
        ):
            directories[:] = [
                directory
                for directory in directories
                if directory not in self.IGNORED_DIRECTORIES
            ]

            current_path = Path(current_root)

            for filename in files:
                yield current_path / filename

    def _ecosystem_for(self, path: Path) -> str | None:
        filename = path.name

        for ecosystem, patterns in self.MANIFESTS.items():
            for pattern in patterns:
                if self._matches(filename, pattern):
                    return ecosystem

        return None

    @staticmethod
    def _matches(filename: str, pattern: str) -> bool:
        if "*" not in pattern:
            return filename == pattern

        if pattern.startswith("*."):
            return filename.endswith(pattern[1:])

        return False