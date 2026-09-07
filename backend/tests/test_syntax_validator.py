import pytest

from app.tools.syntax_validator import SyntaxValidatorTool


@pytest.mark.asyncio
async def test_valid_python_file(tmp_path):
    source = tmp_path / "example.py"

    source.write_text(
        """
def hello():
    return "hello"
""",
        encoding="utf-8",
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="example.py",
    )

    assert result.success is True
    assert result.data["valid"] is True
    assert result.data["language"] == "python"
    assert result.data["error"] is None


@pytest.mark.asyncio
async def test_invalid_python_file(tmp_path):
    source = tmp_path / "example.py"

    source.write_text(
        """
def hello(
    return "hello"
""",
        encoding="utf-8",
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="example.py",
    )

    assert result.success is True
    assert result.data["valid"] is False
    assert result.data["language"] == "python"

    error = result.data["error"]

    assert error["type"] == "SyntaxError"
    assert error["message"]
    assert error["line"] is not None


@pytest.mark.asyncio
async def test_missing_file(tmp_path):
    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="missing.py",
    )

    assert result.success is False
    assert result.data is None
    assert result.error


@pytest.mark.asyncio
async def test_file_outside_project_root(
    tmp_path,
):
    project = tmp_path / "project"
    outside = tmp_path / "outside.py"

    project.mkdir()

    outside.write_text(
        "print('outside')",
        encoding="utf-8",
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(project),
        file=str(outside),
    )

    assert result.success is False
    assert result.data is None
    assert "outside" in result.error.lower()


@pytest.mark.asyncio
async def test_unsupported_language(
    tmp_path,
):
    source = tmp_path / "example.xyz"

    source.write_text(
        "some random content",
        encoding="utf-8",
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="example.xyz",
    )

    assert result.success is False
    assert result.data is None
    assert result.error is not None
    assert "Unsupported syntax language" in result.error