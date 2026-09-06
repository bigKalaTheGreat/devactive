from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class CodeIssue:
    type: str
    file: str
    line: int | None = None
    message: str = ""


@dataclass
class SourceFile:
    path: Path
    language: str | None = None
    lines: int = 0
    is_test: bool = False
    imports: list[str] = field(default_factory=list)
    functions: list[str] = field(default_factory=list)
    classes: list[str] = field(default_factory=list)


@dataclass
class CodeAnalysis:
    project_root: Path
    source_files: list[SourceFile] = field(default_factory=list)
    entry_points: list[Path] = field(default_factory=list)
    issues: list[CodeIssue] = field(default_factory=list)
    directories: list[Path] = field(default_factory=list)

    @property
    def source_file_count(self) -> int:
        return len(self.source_files)

    @property
    def test_file_count(self) -> int:
        return sum(
            1
            for source_file in self.source_files
            if source_file.is_test
        )