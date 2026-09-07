from pathlib import Path

import pytest
from app.tools.loader import load_tools
from app.tools.registry import tool_registry

from app.ai.agent.executor import AgentExecutor
from app.ai.agent.router import AgentRouter, Intent


class FakeAIProvider:
    async def generate(self, prompt: str) -> str:
        assert "PROJECT INTELLIGENCE" in prompt
        assert "ENGINEERING PLAN" in prompt
        assert "INVESTIGATION RESULTS" in prompt

        return (
            "PROJECT SUMMARY\n"
            "The project contains Python source code.\n\n"
            "CONFIRMED FINDINGS\n"
            "None.\n\n"
            "POTENTIAL ISSUES\n"
            "None confirmed from the supplied evidence.\n\n"
            "NO CONFIRMED PROBLEMS\n"
            "The investigated source passed syntax validation.\n\n"
            "ARCHITECTURAL OBSERVATIONS\n"
            "No confirmed architectural problem.\n\n"
            "DEPENDENCY OBSERVATIONS\n"
            "Dependency analysis completed.\n\n"
            "RECOMMENDED ENGINEERING PLAN\n"
            "Continue with evidence-based validation.\n\n"
            "SAFETY STATUS\n"
            "Analysis only. No files were modified."
        )


class FakeAIService:
    def __init__(self):
        self.provider = FakeAIProvider()


@pytest.mark.asyncio
async def test_executor_runs_real_analysis_pipeline(
    tmp_path: Path,
    monkeypatch,
):
    project_root = tmp_path

    # ---------------------------------------------------------
    # CREATE A REAL PROJECT
    # ---------------------------------------------------------

    main_file = project_root / "main.py"

    main_file.write_text(
        "def hello():\n"
        "    return 'hello'\n"
        "\n"
        "if __name__ == '__main__':\n"
        "    print(hello())\n",
        encoding="utf-8",
    )

    requirements_file = project_root / "requirements.txt"

    requirements_file.write_text(
        "fastapi==0.116.1\n"
        "sqlalchemy==2.0.43\n",
        encoding="utf-8",
    )

    test_file = project_root / "test_main.py"

    test_file.write_text(
        "from main import hello\n"
        "\n"
        "def test_hello():\n"
        "    assert hello() == 'hello'\n",
        encoding="utf-8",
    )

    # ---------------------------------------------------------
    # PATCH ONLY THE PROJECT ROOT AND AI
    # ---------------------------------------------------------

    import app.ai.agent.executor as executor_module

    class ProjectToolProxy:
        root = project_root

    monkeypatch.setattr(
        executor_module,
        "project_tool",
        ProjectToolProxy(),
    )

    monkeypatch.setattr(
        executor_module,
        "ai_service",
        FakeAIService(),
    )

    # ---------------------------------------------------------
    # ROUTE THE REAL USER REQUEST
    # ---------------------------------------------------------

    router = AgentRouter()

    message = "Analyze my project"

    intent = router.classify(message)

    assert intent == Intent.PROJECT_ANALYSIS
    monkeypatch.setattr(tool_registry, "_tools", {})
    load_tools()

    # ---------------------------------------------------------
    # EXECUTE REAL PIPELINE
    # ---------------------------------------------------------

    executor = AgentExecutor()

    result = await executor.execute(
        intent,
        message,
    )

    # ---------------------------------------------------------
    # VERIFY FINAL RESPONSE
    # ---------------------------------------------------------

    assert result is not None

    assert "PROJECT SUMMARY" in result
    assert "NO CONFIRMED PROBLEMS" in result
    assert "SAFETY STATUS" in result

    # ---------------------------------------------------------
    # VERIFY ANALYSIS DID NOT MODIFY PROJECT
    # ---------------------------------------------------------

    assert main_file.exists()
    assert requirements_file.exists()
    assert test_file.exists()

    assert main_file.read_text(
        encoding="utf-8",
    ) == (
        "def hello():\n"
        "    return 'hello'\n"
        "\n"
        "if __name__ == '__main__':\n"
        "    print(hello())\n"
    )

    assert requirements_file.read_text(
        encoding="utf-8",
    ) == (
        "fastapi==0.116.1\n"
        "sqlalchemy==2.0.43\n"
    )

    assert test_file.read_text(
        encoding="utf-8",
    ) == (
        "from main import hello\n"
        "\n"
        "def test_hello():\n"
        "    assert hello() == 'hello'\n"
    )