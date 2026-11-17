"""Local project discovery (Stage 3.3).

Directory listings only: marker file *names* are matched, but no
file is ever opened and no code is executed. Results are metadata
(name, path, technologies, markers, timestamp) for cloud sync.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone

MARKER_TECHNOLOGIES = {
    "pyproject.toml": "python",
    "requirements.txt": "python",
    "package.json": "node",
    "go.mod": "go",
    "Cargo.toml": "rust",
    "pom.xml": "java",
    "composer.json": "php",
}

# Presence markers that do not imply a language.
PRESENCE_MARKERS = (".git",)

EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        ".next",
        ".venv",
        "venv",
        "vendor",
        "dist",
        "build",
        "__pycache__",
        ".cache",
        ".tox",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "target",
        "bin",
        "obj",
        ".idea",
        ".vscode",
    }
)

MAX_DEPTH = 6
MAX_PROJECTS = 200


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _within_root(real: str, root_real: str) -> bool:
    return real == root_real or real.startswith(root_real + os.sep)


def discover_projects(roots: list[str]) -> list[dict]:
    """Scan configured roots for marker-based project metadata."""
    found: dict[str, dict] = {}
    for root in roots:
        try:
            root_real = os.path.realpath(root)
        except OSError:
            continue
        if not os.path.isdir(root_real):
            continue
        stack: list[tuple[str, int]] = [(root_real, 0)]
        while stack and len(found) < MAX_PROJECTS:
            current, depth = stack.pop()
            if depth > MAX_DEPTH:
                continue
            try:
                entries = os.listdir(current)
            except OSError:
                continue
            names = set(entries)
            markers = sorted(
                m
                for m in list(MARKER_TECHNOLOGIES) + list(PRESENCE_MARKERS)
                if m in names
            )
            if markers:
                technologies = sorted(
                    {
                        MARKER_TECHNOLOGIES[m]
                        for m in markers
                        if m in MARKER_TECHNOLOGIES
                    }
                )
                key = os.path.realpath(current)
                if key not in found:
                    found[key] = {
                        "name": os.path.basename(key) or key,
                        "local_path": key,
                        "technologies": technologies,
                        "markers": markers,
                        "discovered_at": _utcnow_iso(),
                    }
            if depth >= MAX_DEPTH:
                continue
            for entry in entries:
                if entry in EXCLUDED_DIRS:
                    continue
                full = os.path.join(current, entry)
                try:
                    if not os.path.isdir(full):
                        continue
                    # Never follow a symlink that escapes its root.
                    real = os.path.realpath(full)
                    if not _within_root(real, root_real):
                        continue
                except OSError:
                    continue
                stack.append((full, depth + 1))
    return sorted(found.values(), key=lambda p: p["local_path"])
