"""Compiler output isolation tests (Stage 2 hardening).

Syntax validation must not drop build artifacts (.rmeta/.o) into the
inspected project or the server working directory. Java/Kotlin
already target temp dirs; Rust (rustc --emit=metadata) and Go
(go tool compile) now direct output into isolated temp dirs.

Skipped when the corresponding toolchain is unavailable.
"""

import os
import shutil
from pathlib import Path

import pytest

from app.tools.syntax_validator import SyntaxValidatorTool


def _cwd_artifacts(suffixes: set[str]) -> set[str]:
    return _snapshot_suffixes(Path(os.getcwd()), suffixes)


def _snapshot_suffixes(directory: Path, suffixes: set[str]) -> set[str]:
    found = set()
    for path in directory.iterdir():
        if path.is_file() and path.suffix in suffixes:
            found.add(path.name)
    return found


@pytest.mark.asyncio
async def test_rust_validation_leaves_no_artifacts(tmp_path):
    if shutil.which("rustc") is None:
        pytest.skip("rustc not available")
    project = tmp_path / "proj"
    project.mkdir()
    target = project / "lib.rs"
    target.write_text(
        "pub fn answer() -> u32 {\n    42\n}\n", encoding="utf-8"
    )
    before_project = _snapshot_suffixes(project, {".rmeta", ".o"})

    before_cwd = _cwd_artifacts({".rmeta", ".o"})

    tool = SyntaxValidatorTool()
    result = await tool.execute(root=str(project), file="lib.rs")
    assert result.success, result.error
    assert result.data["valid"] is True

    assert _snapshot_suffixes(project, {".rmeta", ".o"}) == (
        before_project
    )
    # No compiler droppings in the server working directory either.
    assert _cwd_artifacts({".rmeta", ".o"}) == before_cwd


@pytest.mark.asyncio
async def test_go_validation_leaves_no_artifacts(tmp_path):
    if shutil.which("go") is None:
        pytest.skip("go toolchain not available")
    project = tmp_path / "proj"
    project.mkdir()
    target = project / "main.go"
    target.write_text(
        "package main\n\nfunc main() {}\n", encoding="utf-8"
    )
    before_project = _snapshot_suffixes(project, {".o"})
    before_cwd = _cwd_artifacts({".o"})

    tool = SyntaxValidatorTool()
    result = await tool.execute(root=str(project), file="main.go")
    assert result.success, result.error
    assert result.data["valid"] is True

    assert _snapshot_suffixes(project, {".o"}) == before_project
    assert _cwd_artifacts({".o"}) == before_cwd
