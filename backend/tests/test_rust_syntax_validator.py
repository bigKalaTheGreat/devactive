from pathlib import Path
import shutil

import pytest

from app.tools.syntax_validator import SyntaxValidatorTool


@pytest.mark.asyncio
async def test_valid_rust_file(
    tmp_path: Path,
):
    if shutil.which("rustc") is None:
        pytest.skip("Rust compiler is not installed.")

    source = tmp_path / "main.rs"

    source.write_text(
        """
fn main() {
    println!("Hello, DevActive!");
}
""",
        encoding="utf-8",
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="main.rs",
    )

    assert result.success is True
    assert result.data["valid"] is True
    assert result.data["language"] == "rust"


@pytest.mark.asyncio
async def test_invalid_rust_file(
    tmp_path: Path,
):
    if shutil.which("rustc") is None:
        pytest.skip("Rust compiler is not installed.")

    source = tmp_path / "main.rs"

    source.write_text(
        """
fn main() {
    println!("Hello"
}
""",
        encoding="utf-8",
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="main.rs",
    )

    assert result.success is True
    assert result.data["valid"] is False
    assert result.data["language"] == "rust"


@pytest.mark.asyncio
async def test_missing_rust_compiler(
    tmp_path: Path,
    monkeypatch,
):
    source = tmp_path / "main.rs"

    source.write_text(
        """
fn main() {}
""",
        encoding="utf-8",
    )

    original_which = shutil.which

    monkeypatch.setattr(
        shutil,
        "which",
        lambda name: (
            None
            if name == "rustc"
            else original_which(name)
        ),
    )

    tool = SyntaxValidatorTool()

    result = await tool.execute(
        root=str(tmp_path),
        file="main.rs",
    )

    assert result.success is False
    assert result.data is None
    assert result.error is not None
    assert "Rust compiler" in result.error