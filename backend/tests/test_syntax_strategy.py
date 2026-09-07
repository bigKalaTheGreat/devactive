import pytest

from app.ai.investigation.strategies.syntax import (
    SyntaxStrategy,
)
from app.tools.executor import ToolExecutor
from app.tools.loader import load_tools
from app.tools.registry import tool_registry

@pytest.fixture(autouse=True)
def register_tools():
    if tool_registry.get("syntax_validator") is None:
        load_tools()


@pytest.mark.asyncio
async def test_investigate_valid_python(tmp_path):
    source = tmp_path / "example.py"

    source.write_text(
        """
def hello():
    return "hello"
""",
        encoding="utf-8",
    )

    strategy = SyntaxStrategy(
        tmp_path,
        ToolExecutor(),
    )

    result = await strategy.investigate(
        {
            "type": "syntax_issue",
            "file": "example.py",
            "language": "python",
        }
    )

    assert result.classification == "NO_CONFIRMED_PROBLEM"
    assert result.confidence == 0.98
    assert len(result.evidence) == 1
    assert result.evidence[0].success is True


@pytest.mark.asyncio
async def test_investigate_invalid_python(tmp_path):
    source = tmp_path / "example.py"

    source.write_text(
        """
def hello(
    return "hello"
""",
        encoding="utf-8",
    )

    strategy = SyntaxStrategy(
        tmp_path,
        ToolExecutor(),
    )

    result = await strategy.investigate(
        {
            "type": "syntax_issue",
            "file": "example.py",
            "language": "python",
        }
    )

    assert result.classification == "CONFIRMED_BUG"
    assert result.confidence == 0.98

    evidence = result.evidence[0]

    assert evidence.success is True
    assert evidence.data["valid"] is False
    assert evidence.data["error"]["type"] == "SyntaxError"


@pytest.mark.asyncio
async def test_investigate_missing_file(tmp_path):
    strategy = SyntaxStrategy(
        tmp_path,
        ToolExecutor(),
    )

    result = await strategy.investigate(
        {
            "type": "syntax_issue",
            "file": "missing.py",
            "language": "python",
        }
    )

    assert result.classification == "INSUFFICIENT_EVIDENCE"

    evidence = result.evidence[0]

    assert evidence.success is False
    assert evidence.tool == "syntax_validator"


@pytest.mark.asyncio
async def test_investigate_missing_file_field(tmp_path):
    strategy = SyntaxStrategy(
        tmp_path,
        ToolExecutor(),
    )

    result = await strategy.investigate(
        {
            "type": "syntax_issue",
            "language": "python",
        }
    )

    assert result.classification == "INSUFFICIENT_EVIDENCE"
    assert result.evidence[0].success is False