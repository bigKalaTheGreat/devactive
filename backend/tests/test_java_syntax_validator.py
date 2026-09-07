from pathlib import Path
import shutil

import pytest

from app.tools.syntax_validator import SyntaxValidatorTool


@pytest.mark.asyncio
async def test_valid_java_file(
    tmp_path: Path,
):
    if shutil.which("javac") is None:
        pytest.skip("Java compiler is not installed.")

    source = tmp_path / "Main.java"

    source.write_text(
        """
public class Main {
    public static void main(String[] args) {
        System.out.println("Hello, DevActive!");
    }
}
""",
        encoding="utf-8",
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="Main.java",
    )

    assert result.success is True
    assert result.data["valid"] is True
    assert result.data["language"] == "java"


@pytest.mark.asyncio
async def test_invalid_java_file(
    tmp_path: Path,
):
    if shutil.which("javac") is None:
        pytest.skip("Java compiler is not installed.")

    source = tmp_path / "Main.java"

    source.write_text(
        """
public class Main {
    public static void main(String[] args) {
        System.out.println("Hello"
    }
}
""",
        encoding="utf-8",
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="Main.java",
    )

    assert result.success is True
    assert result.data["valid"] is False
    assert result.data["language"] == "java"


@pytest.mark.asyncio
async def test_missing_java_compiler(
    tmp_path: Path,
    monkeypatch,
):
    source = tmp_path / "Main.java"

    source.write_text(
        """
public class Main {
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
            if name == "javac"
            else original_which(name)
        ),
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="Main.java",
    )

    assert result.success is False
    assert result.data is None
    assert result.error is not None
    assert "Java compiler" in result.error