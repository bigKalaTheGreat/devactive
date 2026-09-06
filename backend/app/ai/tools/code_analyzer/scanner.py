from __future__ import annotations

import os
from pathlib import Path

from .models import SourceFile


class ProjectScanner:
    """
    Read-only project filesystem scanner.

    It discovers source files, test files, directories,
    and likely entry points without modifying the project.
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

    SOURCE_EXTENSIONS = {
        ".py": "Python",
        ".js": "JavaScript",
        ".jsx": "JavaScript",
        ".mjs": "JavaScript",
        ".cjs": "JavaScript",
        ".ts": "TypeScript",
        ".tsx": "TypeScript",
        ".go": "Go",
        ".rs": "Rust",
        ".java": "Java",
        ".kt": "Kotlin",
        ".kts": "Kotlin",
        ".cs": "C#",
        ".fs": "F#",
        ".fsx": "F#",
        ".vb": "Visual Basic",
        ".php": "PHP",
        ".rb": "Ruby",
        ".ex": "Elixir",
        ".exs": "Elixir",
        ".dart": "Dart",
        ".swift": "Swift",
        ".c": "C",
        ".h": "C",
        ".cc": "C++",
        ".cpp": "C++",
        ".cxx": "C++",
        ".hh": "C++",
        ".hpp": "C++",
        ".hxx": "C++",
    }

    ENTRY_POINT_NAMES = {
        "main.py",
        "main.go",
        "main.rs",
        "main.java",
        "index.js",
        "index.jsx",
        "index.ts",
        "index.tsx",
        "server.js",
        "server.ts",
        "app.py",
        "Program.cs",
        "Program.fs",
        "main.cpp",
        "main.c",
    }

    TEST_NAME_MARKERS = {
        "test",
        "tests",
        "spec",
        "specs",
    }

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

    def scan(self) -> list[SourceFile]:
        source_files: list[SourceFile] = []

        for current_root, directories, files in self._walk():
            current_path = Path(current_root)

            for filename in files:
                path = current_path / filename

                language = self._detect_language(path)

                if language is None:
                    continue

                source_files.append(
                    SourceFile(
                        path=path,
                        language=language,
                        lines=self._count_lines(path),
                        is_test=self._is_test_file(path),
                    )
                )

        return sorted(
            source_files,
            key=lambda source_file: str(
                source_file.path
            ).lower(),
        )

    def directories(self) -> list[Path]:
        directories: set[Path] = set()

        for current_root, child_directories, _ in self._walk():
            current_path = Path(current_root)

            directories.add(current_path)

            for directory in child_directories:
                directories.add(
                    current_path / directory
                )

        return sorted(
            directories,
            key=lambda path: str(path).lower(),
        )

    def entry_points(self) -> list[Path]:
        entry_points: list[Path] = []

        for source_file in self.scan():
            if source_file.path.name in self.ENTRY_POINT_NAMES:
                entry_points.append(
                    source_file.path
                )

        return sorted(
            entry_points,
            key=lambda path: str(path).lower(),
        )

    def _walk(self):
        for current_root, directories, files in os.walk(
            self.root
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

    def _detect_language(
        self,
        path: Path,
    ) -> str | None:
        return self.SOURCE_EXTENSIONS.get(
            path.suffix.lower()
        )

    def _count_lines(self, path: Path) -> int:
        try:
            return len(
                path.read_text(
                    encoding="utf-8-sig",
                    errors="ignore",
                ).splitlines()
            )
        except OSError:
            return 0

    def _is_test_file(self, path: Path) -> bool:
        parts = {
            part.lower()
            for part in path.parts
        }

        if parts.intersection(
            self.TEST_NAME_MARKERS
        ):
            return True

        filename = path.name.lower()

        return (
            filename.startswith("test_")
            or filename.endswith("_test.py")
            or filename.endswith(".test.js")
            or filename.endswith(".test.jsx")
            or filename.endswith(".test.ts")
            or filename.endswith(".test.tsx")
            or filename.endswith(".spec.js")
            or filename.endswith(".spec.jsx")
            or filename.endswith(".spec.ts")
            or filename.endswith(".spec.tsx")
            or filename.endswith("_test.go")
            or filename.endswith("_test.rs")
        )