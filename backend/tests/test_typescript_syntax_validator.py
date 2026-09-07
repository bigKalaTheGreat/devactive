from pathlib import Path

import pytest

from app.tools.syntax_validator import SyntaxValidatorTool


@pytest.mark.asyncio
async def test_typescript_validator_reports_missing_compiler(
    tmp_path: Path,
):
    source = tmp_path / "main.ts"

    source.write_text(
        """
const message: string = "Hello";

function greet(name: string): string {
    return `${message}, ${name}`;
}
""",
        encoding="utf-8",
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="main.ts",
    )

    assert result.success is False
    assert result.data is None
    assert result.error is not None
    assert "TypeScript compiler" in result.error