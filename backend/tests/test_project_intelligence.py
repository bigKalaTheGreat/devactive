from pathlib import Path

from app.ai.tools.project_intelligence.builder import (
    ProjectIntelligenceBuilder,
)


def test_project_intelligence_builds_python_project(
    tmp_path: Path,
):
    (tmp_path / "requirements.txt").write_text(
        "fastapi==1.0.0\nsqlalchemy==2.0.0\n",
        encoding="utf-8",
    )

    (tmp_path / "main.py").write_text(
        """
from fastapi import FastAPI

app = FastAPI()


def health_check():
    return {"status": "ok"}
""".strip(),
        encoding="utf-8",
    )

    result = ProjectIntelligenceBuilder(
        tmp_path
    ).build()

    assert result["success"] is True

    context = result["context"]

    assert "Python" in context["languages"]

    assert context["code_summary"]["source_files"] == 1

    assert "main.py" in context["entry_points"]


def test_project_intelligence_contains_code_analysis(
    tmp_path: Path,
):
    (tmp_path / "main.py").write_text(
        """
class UserService:
    pass


def create_user():
    pass
""".strip(),
        encoding="utf-8",
    )

    result = ProjectIntelligenceBuilder(
        tmp_path
    ).build()

    context = result["context"]

    assert context["code_summary"]["source_files"] == 1

    files = context["files"]

    assert len(files) == 1
    assert "UserService" in files[0]["classes"]
    assert "create_user" in files[0]["functions"]


def test_project_intelligence_contains_hotspots(
    tmp_path: Path,
):
    (tmp_path / "large.py").write_text(
        "\n".join(
            f"def function_{index}():\n    pass"
            for index in range(25)
        ),
        encoding="utf-8",
    )

    result = ProjectIntelligenceBuilder(
        tmp_path
    ).build()

    context = result["context"]

    assert len(context["hotspots"]) >= 1

    assert any(
        hotspot["file"] == "large.py"
        for hotspot in context["hotspots"]
    )