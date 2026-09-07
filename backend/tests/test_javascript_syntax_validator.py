from pathlib import Path

import pytest

from app.tools.syntax_validator import SyntaxValidatorTool


@pytest.mark.asyncio
async def test_valid_javascript_file(tmp_path: Path):
    source = tmp_path / "main.js"

    source.write_text(
        """
const message = "Hello";

function greet(name) {
    return `${message}, ${name}`;
}

console.log(greet("DevActive"));
""",
        encoding="utf-8",
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="main.js",
    )

    assert result.success is True
    assert result.data["valid"] is True
    assert result.data["language"] == "javascript"


@pytest.mark.asyncio
async def test_invalid_javascript_file(tmp_path: Path):
    source = tmp_path / "main.js"

    source.write_text(
        """
function greet(name) {
    return `Hello, ${name}`;
""",
        encoding="utf-8",
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="main.js",
    )

    assert result.success is True
    assert result.data["valid"] is False
    assert result.data["language"] == "javascript"
    assert result.data["error"]["type"] == "SyntaxError"