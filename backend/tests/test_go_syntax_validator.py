from pathlib import Path
import shutil

import pytest

from app.tools.syntax_validator import SyntaxValidatorTool


@pytest.mark.asyncio
async def test_valid_go_file(
    tmp_path: Path,
):
    if shutil.which("go") is None:
        pytest.skip("Go toolchain is not installed.")

    source = tmp_path / "main.go"

    source.write_text(
        """
package main

func main() {
}
""",
        encoding="utf-8",
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="main.go",
    )

    assert result.success is True
    assert result.data["valid"] is True
    assert result.data["language"] == "go"


@pytest.mark.asyncio
async def test_invalid_go_file(
    tmp_path: Path,
):
    if shutil.which("go") is None:
        pytest.skip("Go toolchain is not installed.")

    source = tmp_path / "main.go"

    source.write_text(
        """
package main

func main( {
}
""",
        encoding="utf-8",
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="main.go",
    )

    assert result.success is True
    assert result.data["valid"] is False
    assert result.data["language"] == "go"


@pytest.mark.asyncio
async def test_missing_go_compiler(
    tmp_path: Path,
    monkeypatch,
):
    source = tmp_path / "main.go"

    source.write_text(
        """
package main

func main() {
}
""",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        shutil,
        "which",
        lambda name: None
        if name == "go"
        else shutil.which(name),
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="main.go",
    )

    assert result.success is False
    assert result.data is None
    assert result.error is not None
    assert "Go toolchain" in result.error