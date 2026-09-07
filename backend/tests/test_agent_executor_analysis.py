from pathlib import Path

import pytest

from app.ai.agent.executor import AgentExecutor
from app.ai.agent.router import AgentRouter, Intent
from app.ai.investigation.models import (
    InvestigationEvidence,
    InvestigationResult,
)


class FakeToolResult:
    def __init__(
        self,
        success=True,
        data=None,
        error=None,
    ):
        self.success = success
        self.data = data
        self.error = error


class FakeToolExecutor:
    async def execute(
        self,
        tool_name,
        **kwargs,
    ):
        assert tool_name == "project_intelligence"

        return FakeToolResult(
            success=True,
            data={
                "success": True,
                "context": {
                    "languages": ["python"],
                    "ecosystems": ["python"],
                    "frameworks": ["fastapi"],
                    "libraries": ["sqlalchemy"],
                    "tools": [],
                    "dependency_summary": {},
                    "code_summary": {
                        "source_files": 1,
                        "test_files": 0,
                        "production_files": 1,
                    },
                    "entry_points": ["main.py"],
                    "architectural_signals": [],
                    "hotspots": [],
                    "files": [
                        {
                            "file": "main.py",
                            "language": "python",
                            "is_test": False,
                        }
                    ],
                    "issues": [],
                },
            },
        )


class FakeProjectTool:
    root = Path(".")


class FakePlanner:
    def __init__(self, root):
        self.root = root

    def plan(
        self,
        project_context,
        objective,
    ):
        assert project_context is not None
        assert objective == "Analyze my project"

        return {
            "success": True,
            "plan": {
                "project_root": str(self.root),
                "objective": objective,
                "priority": "medium",
                "step_count": 1,
                "steps": [
                    {
                        "order": 1,
                        "action": "validate syntax",
                        "target": "main.py",
                        "reason": "Validate source syntax.",
                        "priority": "medium",
                        "evidence": [],
                    }
                ],
                "warnings": [],
            },
            "findings": [
                {
                    "type": "syntax_issue",
                    "severity": "high",
                    "file": "main.py",
                    "language": "python",
                    "message": (
                        "Validate source syntax using "
                        "the python validator."
                    ),
                }
            ],
        }


class FakeInvestigationEngine:
    def __init__(self, root):
        self.root = root

    async def investigate_all(
        self,
        findings,
    ):
        assert len(findings) == 1

        finding = findings[0]

        assert finding["type"] == "syntax_issue"
        assert finding["file"] == "main.py"
        assert finding["language"] == "python"

        return [
            InvestigationResult(
                finding=finding,
                classification="NO_CONFIRMED_PROBLEM",
                confidence=0.98,
                evidence=[
                    InvestigationEvidence(
                        tool="syntax_validator",
                        success=True,
                        data={
                            "valid": True,
                            "language": "python",
                        },
                    )
                ],
            )
        ]


class FakeAIProvider:
    async def generate(
        self,
        prompt,
    ):
        assert "PROJECT INTELLIGENCE" in prompt
        assert "ENGINEERING PLAN" in prompt
        assert "INVESTIGATION RESULTS" in prompt

        assert "syntax_validator" in prompt
        assert "NO_CONFIRMED_PROBLEM" in prompt
        assert "0.98" in prompt

        return (
            "PROJECT SUMMARY\n"
            "The project contains Python source code.\n\n"
            "NO CONFIRMED PROBLEMS\n"
            "The investigated Python source passed "
            "syntax validation.\n\n"
            "SAFETY STATUS\n"
            "Analysis only. No files were modified."
        )


class FakeAIService:
    def __init__(self):
        self.provider = FakeAIProvider()


@pytest.mark.asyncio
async def test_project_analysis_flows_through_executor_pipeline(
    monkeypatch,
):
    import app.ai.agent.executor as executor_module

    project_root = Path.cwd()

    fake_project_tool = FakeProjectTool()
    fake_project_tool.root = project_root

    monkeypatch.setattr(
        executor_module,
        "project_tool",
        fake_project_tool,
    )

    monkeypatch.setattr(
        executor_module,
        "tool_executor",
        FakeToolExecutor(),
    )

    monkeypatch.setattr(
        executor_module,
        "EngineeringPlanner",
        FakePlanner,
    )

    monkeypatch.setattr(
        executor_module,
        "InvestigationEngine",
        FakeInvestigationEngine,
    )

    monkeypatch.setattr(
        executor_module,
        "ai_service",
        FakeAIService(),
    )

    router = AgentRouter()

    message = "Analyze my project"

    intent = router.classify(message)

    assert intent == Intent.PROJECT_ANALYSIS

    executor = AgentExecutor()

    result = await executor.execute(
        intent,
        message,
    )

    assert result is not None

    assert "PROJECT SUMMARY" in result
    assert "NO CONFIRMED PROBLEMS" in result
    assert "SAFETY STATUS" in result

    assert "Analysis only" in result
    assert "No files were modified" in result