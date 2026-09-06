from pathlib import Path

import pytest

from app.ai.investigation.engine import InvestigationEngine
from app.tools.loader import load_tools
from app.tools.registry import tool_registry


@pytest.fixture(autouse=True)
def registered_tools():
    tool_registry._tools.clear()

    load_tools()

    yield

    tool_registry._tools.clear()


@pytest.mark.asyncio
async def test_investigate_large_file(tmp_path: Path):

    source = tmp_path / "example.py"

    source.write_text(
        "print('hello')\n",
        encoding="utf-8",
    )

    engine = InvestigationEngine(
        tmp_path
    )

    finding = {
        "type": "large_file",
        "file": "example.py",
        "severity": "medium",
        "message": "Large file.",
    }

    result = await engine.investigate(
        finding
    )

    assert result.classification == (
        "ARCHITECTURAL_RISK"
    )

    assert result.confidence == 0.70

    assert len(result.evidence) == 1

    assert result.evidence[0].tool == (
        "project_read"
    )

    assert result.evidence[0].success is True


@pytest.mark.asyncio
async def test_investigate_code_hotspot(tmp_path: Path):

    source = tmp_path / "hotspot.py"

    source.write_text(
        "def example():\n"
        "    return True\n",
        encoding="utf-8",
    )

    engine = InvestigationEngine(
        tmp_path
    )

    finding = {
        "type": "code_hotspot",
        "file": "hotspot.py",
        "severity": "medium",
        "message": "Code hotspot.",
    }

    result = await engine.investigate(
        finding
    )

    assert result.classification == (
        "MAINTAINABILITY_HOTSPOT"
    )

    assert result.confidence == 0.85

    assert len(result.evidence) == 1

    assert result.evidence[0].tool == (
        "project_read"
    )


@pytest.mark.asyncio
async def test_investigate_marker(tmp_path: Path):

    source = tmp_path / "example.py"

    source.write_text(
        "# TODO: improve this\n"
        "print('hello')\n",
        encoding="utf-8",
    )

    engine = InvestigationEngine(
        tmp_path
    )

    finding = {
        "type": "todo",
        "file": "example.py",
        "severity": "high",
        "message": "unfinished work",
    }

    result = await engine.investigate(
        finding
    )

    assert result.classification == (
        "POTENTIAL_BUG"
    )

    assert result.confidence == 0.50

    assert len(result.evidence) == 1

    assert result.evidence[0].tool == (
        "project_read"
    )


@pytest.mark.asyncio
async def test_investigate_unknown_finding(
    tmp_path: Path,
):

    source = tmp_path / "example.py"

    source.write_text(
        "router = APIRouter()\n",
        encoding="utf-8",
    )

    engine = InvestigationEngine(
        tmp_path
    )

    finding = {
        "type": "unknown_problem",
        "message": "APIRouter",
        "severity": "medium",
    }

    result = await engine.investigate(
        finding
    )

    assert result.classification == (
        "POTENTIAL_BUG"
    )

    assert result.confidence == 0.30

    assert len(result.evidence) == 1

    assert result.evidence[0].tool == (
        "project_search"
    )


@pytest.mark.asyncio
async def test_investigate_all(tmp_path: Path):

    source = tmp_path / "example.py"

    source.write_text(
        "# TODO: improve\n"
        "print('hello')\n",
        encoding="utf-8",
    )

    engine = InvestigationEngine(
        tmp_path
    )

    findings = [
        {
            "type": "todo",
            "file": "example.py",
            "message": "unfinished work",
        },
        {
            "type": "large_file",
            "file": "example.py",
            "message": "large file",
        },
    ]

    results = await engine.investigate_all(
        findings
    )

    assert len(results) == 2

    assert results[0].finding["type"] == "todo"
    assert results[1].finding["type"] == "large_file"


@pytest.mark.asyncio
async def test_investigate_duplicate_files(
    tmp_path: Path,
):

    source_a = tmp_path / "route_a.py"
    source_b = tmp_path / "route_b.py"

    content = (
        "def hello():\n"
        "    return 'hello'\n"
    )

    source_a.write_text(
        content,
        encoding="utf-8",
    )

    source_b.write_text(
        content,
        encoding="utf-8",
    )

    engine = InvestigationEngine(
        tmp_path
    )

    finding = {
        "type": "duplicate_file",
        "file": "route_a.py",
        "candidate_file": "route_b.py",
        "severity": "medium",
        "message": "Possible duplicate files.",
    }

    result = await engine.investigate(
        finding
    )

    assert result.classification == (
        "CONFIRMED_DUPLICATE"
    )

    assert result.confidence == 0.99

    assert len(result.evidence) == 1

    assert result.evidence[0].tool == (
        "project_compare"
    )

    assert result.evidence[0].success is True


@pytest.mark.asyncio
async def test_investigate_non_duplicate_files(
    tmp_path: Path,
):

    source_a = tmp_path / "route_a.py"
    source_b = tmp_path / "route_b.py"

    source_a.write_text(
        "def hello():\n"
        "    return 'hello'\n",
        encoding="utf-8",
    )

    source_b.write_text(
        "def goodbye():\n"
        "    return 'goodbye'\n",
        encoding="utf-8",
    )

    engine = InvestigationEngine(
        tmp_path
    )

    finding = {
        "type": "duplicate_file",
        "file": "route_a.py",
        "candidate_file": "route_b.py",
        "severity": "medium",
        "message": "Possible duplicate files.",
    }

    result = await engine.investigate(
        finding
    )

    assert result.classification == (
        "NO_CONFIRMED_PROBLEM"
    )

    assert result.confidence == 0.95

    assert len(result.evidence) == 1

    assert result.evidence[0].tool == (
        "project_compare"
    )

    assert result.evidence[0].success is True


@pytest.mark.asyncio
async def test_investigate_dependency_issue(
    tmp_path: Path,
):

    manifest = tmp_path / "requirements.txt"

    manifest.write_text(
        "requests==2.32.0\n",
        encoding="utf-8",
    )

    source = tmp_path / "example.py"

    source.write_text(
        "import requests\n"
        "\n"
        "print(requests.__version__)\n",
        encoding="utf-8",
    )

    engine = InvestigationEngine(
        tmp_path
    )

    finding = {
        "type": "dependency_issue",
        "file": "requirements.txt",
        "severity": "medium",
        "message": "Dependency inconsistency.",
    }

    result = await engine.investigate(
        finding
    )

    assert len(result.evidence) == 1

    assert result.evidence[0].tool == (
        "dependency_auditor"
    )

    assert result.evidence[0].success is True


@pytest.mark.asyncio
async def test_investigate_missing_dependency(
    tmp_path: Path,
):

    manifest = tmp_path / "requirements.txt"

    manifest.write_text(
        "flask==3.0.0\n",
        encoding="utf-8",
    )

    source = tmp_path / "example.py"

    source.write_text(
        "import requests\n",
        encoding="utf-8",
    )

    engine = InvestigationEngine(
        tmp_path
    )

    finding = {
        "type": "missing_dependency",
        "file": "example.py",
        "severity": "high",
        "message": "requests is imported but undeclared.",
    }

    result = await engine.investigate(
        finding
    )

    print("\n===== MISSING DEPENDENCY RESULT =====")
    print(result.to_dict())
    print("=====================================\n")

    assert result.classification == (
        "CONFIRMED_BUG"
    )

    assert result.confidence == 0.98

    assert len(result.evidence) == 1

    assert result.evidence[0].tool == (
        "dependency_auditor"
    )

    assert result.evidence[0].success is True


@pytest.mark.asyncio
async def test_investigate_clean_dependency(
    tmp_path: Path,
):

    manifest = tmp_path / "requirements.txt"

    manifest.write_text(
        "requests==2.32.0\n",
        encoding="utf-8",
    )

    source = tmp_path / "example.py"

    source.write_text(
        "import requests\n",
        encoding="utf-8",
    )

    engine = InvestigationEngine(
        tmp_path
    )

    finding = {
        "type": "dependency_inconsistency",
        "file": "requirements.txt",
        "severity": "medium",
        "message": "Check dependency consistency.",
    }

    result = await engine.investigate(
        finding
    )

    print("\n===== DEPENDENCY RESULT =====")
    print(result.to_dict())
    print("=============================\n")

    assert result.classification == (
        "NO_CONFIRMED_PROBLEM"
    )

    assert result.confidence == 0.95

    assert len(result.evidence) == 1

    assert result.evidence[0].tool == (
        "dependency_auditor"
    )

    assert result.evidence[0].success is True
@pytest.mark.asyncio
async def test_investigate_migration_issue(tmp_path):
    migrations = tmp_path / "alembic" / "versions"
    migrations.mkdir(parents=True)

    migration = migrations / "001_initial.py"
    migration.write_text(
        "def upgrade():\n"
        "    pass\n",
        encoding="utf-8",
    )

    engine = InvestigationEngine(tmp_path)

    result = await engine.investigate(
        {
            "type": "migration_issue",
            "target": "alembic",
            "reason": "migration structure requires investigation",
        }
    )

    assert result.classification in {
        "NO_CONFIRMED_PROBLEM",
        "INSUFFICIENT_EVIDENCE",
    }

    assert result.evidence
    assert result.evidence[0].tool == "project_search"
    assert result.evidence[0].success is True


@pytest.mark.asyncio
async def test_investigate_duplicate_migration(tmp_path):
    migrations_a = tmp_path / "alembic" / "versions"
    migrations_b = tmp_path / "backup" / "versions"

    migrations_a.mkdir(parents=True)
    migrations_b.mkdir(parents=True)

    (migrations_a / "001_initial.py").write_text(
        "def upgrade():\n    pass\n",
        encoding="utf-8",
    )

    (migrations_b / "001_initial.py").write_text(
        "def upgrade():\n    pass\n",
        encoding="utf-8",
    )

    engine = InvestigationEngine(tmp_path)

    result = await engine.investigate(
        {
            "type": "duplicate_migration",
            "target": "001_initial.py",
        }
    )

    assert result.classification == "CONFIRMED_BUG"
    assert result.confidence == 0.95
    assert result.evidence
    assert result.evidence[0].success is True


@pytest.mark.asyncio
async def test_backup_migration_directory_is_not_automatically_bug(
    tmp_path,
):
    backup = tmp_path / "alembic" / "versions_backup"
    backup.mkdir(parents=True)

    (backup / "001_old.py").write_text(
        "def upgrade():\n    pass\n",
        encoding="utf-8",
    )

    engine = InvestigationEngine(tmp_path)

    result = await engine.investigate(
        {
            "type": "migration_issue",
            "target": "versions_backup",
        }
    )

    assert result.classification != "CONFIRMED_BUG"


@pytest.mark.asyncio
async def test_active_migration_is_not_bug(tmp_path):
    migrations = tmp_path / "alembic" / "versions"
    migrations.mkdir(parents=True)

    (migrations / "001_initial.py").write_text(
        "def upgrade():\n    pass\n",
        encoding="utf-8",
    )

    engine = InvestigationEngine(tmp_path)

    result = await engine.investigate(
        {
            "type": "migration_issue",
            "target": "alembic/versions",
        }
    )

    assert result.classification == "NO_CONFIRMED_PROBLEM"
    assert result.confidence >= 0.80