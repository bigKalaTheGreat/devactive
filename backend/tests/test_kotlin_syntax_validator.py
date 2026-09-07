from pathlib import Path
import shutil

import pytest

from app.tools.syntax_validator import SyntaxValidatorTool


@pytest.mark.asyncio
async def test_valid_kotlin_file(
    tmp_path: Path,
):
    if shutil.which("kotlinc") is None:
        pytest.skip("Kotlin compiler is not installed.")

    source = tmp_path / "Main.kt"

    source.write_text(
        """
fun main() {
    println("Hello, DevActive!")
}
""",
        encoding="utf-8",
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="Main.kt",
    )

    assert result.success is True
    assert result.data["valid"] is True
    assert result.data["language"] == "kotlin"


@pytest.mark.asyncio
async def test_invalid_kotlin_file(
    tmp_path: Path,
):
    if shutil.which("kotlinc") is None:
        pytest.skip("Kotlin compiler is not installed.")

    source = tmp_path / "Main.kt"

    source.write_text(
        """
fun main() {
    println("Hello, DevActive!"
}
""",
        encoding="utf-8",
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="Main.kt",
    )

    assert result.success is True
    assert result.data["valid"] is False
    assert result.data["language"] == "kotlin"


@pytest.mark.asyncio
async def test_missing_kotlin_compiler(
    tmp_path: Path,
    monkeypatch,
):
    source = tmp_path / "Main.kt"

    source.write_text(
        """
fun main() {
}
""",
        encoding="utf-8",
    )

    original_which = shutil.which

    monkeypatch.setattr(
        shutil,
        "which",
        lambda name: (
            None
            if name == "kotlinc"
            else original_which(name)
        ),
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="Main.kt",
    )

    assert result.success is False
    assert result.data is None
    assert result.error is not None
    assert "Kotlin compiler" in result.error