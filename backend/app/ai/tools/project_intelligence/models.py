from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class ProjectContext:
    """Structured intelligence describing a software project."""

    project_root: Path

    ecosystems: list[str] = field(default_factory=list)

    languages: list[str] = field(default_factory=list)

    frameworks: list[str] = field(default_factory=list)

    libraries: list[str] = field(default_factory=list)

    tools: list[str] = field(default_factory=list)

    dependency_summary: dict[str, Any] = field(
        default_factory=dict
    )

    code_summary: dict[str, Any] = field(
        default_factory=dict
    )

    entry_points: list[str] = field(
        default_factory=list
    )

    architectural_signals: list[dict[str, Any]] = field(
        default_factory=list
    )

    hotspots: list[dict[str, Any]] = field(
        default_factory=list
    )

    files: list[dict[str, Any]] = field(
        default_factory=list
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_root": str(self.project_root),
            "ecosystems": self.ecosystems,
            "languages": self.languages,
            "frameworks": self.frameworks,
            "libraries": self.libraries,
            "tools": self.tools,
            "dependency_summary": self.dependency_summary,
            "code_summary": self.code_summary,
            "entry_points": self.entry_points,
            "architectural_signals": self.architectural_signals,
            "hotspots": self.hotspots,
            "files": self.files,
        }