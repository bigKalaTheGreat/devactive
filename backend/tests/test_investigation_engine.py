from pathlib import Path
from unittest import result

import pytest

from app.ai.investigation.engine import InvestigationEngine
from app.tools.loader import load_tools
from app.tools.registry import tool_registry


@pytest.fixture(autouse=True)
def registered_tools():
    # Snapshot the shared registry: clearing without restoring would
    # leak an empty registry into later test modules.
    saved = dict(tool_registry._tools)
    tool_registry._tools.clear()

    load_tools()

    yield

    tool_registry._tools.clear()
    tool_registry._tools.update(saved)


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
        '''
        revision = "abc123"
        down_revision = None

        def upgrade():
            pass
        ''',
        encoding="utf-8",
    )

    (migrations_b / "001_initial.py").write_text(
        '''
        revision = "abc123"
        down_revision = None

        def upgrade():
            pass
        ''',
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
    assert result.confidence >= 0.95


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
@pytest.mark.asyncio
async def test_investigate_duplicate_migration_revision(tmp_path):
    versions = tmp_path / "alembic" / "versions"
    versions.mkdir(parents=True)

    migration_one = versions / "001_first.py"
    migration_two = versions / "002_second.py"

    migration_one.write_text(
        '''
revision = "abc123"
down_revision = None
''',
        encoding="utf-8",
    )

    migration_two.write_text(
        '''
revision = "abc123"
down_revision = "xyz789"
''',
        encoding="utf-8",
    )

    engine = InvestigationEngine(tmp_path)

    finding = {
        "type": "duplicate_migration",
        "target": "",
        "message": "Duplicate migration revision detected.",
    }

    result = await engine.investigate(finding)

    assert result.classification == "CONFIRMED_BUG"
    assert result.confidence >= 0.95


@pytest.mark.asyncio
async def test_investigate_unique_migration_revisions(tmp_path):
    versions = tmp_path / "alembic" / "versions"
    versions.mkdir(parents=True)

    migration_one = versions / "001_first.py"
    migration_two = versions / "002_second.py"

    migration_one.write_text(
        '''
revision = "abc123"
down_revision = None
''',
        encoding="utf-8",
    )

    migration_two.write_text(
        '''
revision = "def456"
down_revision = "abc123"
''',
        encoding="utf-8",
    )

    engine = InvestigationEngine(tmp_path)

    finding = {
        "type": "duplicate_migration",
        "target": "",
        "message": "Check migration revisions.",
    }

    result = await engine.investigate(finding)

    assert result.classification == "NO_CONFIRMED_PROBLEM"
    assert result.confidence >= 0.90


@pytest.mark.asyncio
async def test_investigate_malformed_migration_metadata(tmp_path):
    versions = tmp_path / "alembic" / "versions"
    versions.mkdir(parents=True)

    migration = versions / "001_broken.py"

    migration.write_text(
        '''
def upgrade():
    pass
''',
        encoding="utf-8",
    )

    engine = InvestigationEngine(tmp_path)

    finding = {
        "type": "duplicate_migration",
        "target": "",
        "message": "Check migration revisions.",
    }

    result = await engine.investigate(finding)

    assert result.classification == "NO_CONFIRMED_PROBLEM"
@pytest.mark.asyncio
async def test_investigate_migration_graph_with_single_head(
    tmp_path,
):
    versions = tmp_path / "alembic" / "versions"
    versions.mkdir(parents=True)

    (versions / "001_initial.py").write_text(
        '''
        revision = "abc123"
        down_revision = None

        def upgrade():
            pass
        ''',
        encoding="utf-8",
    )

    (versions / "002_second.py").write_text(
        '''
        revision = "def456"
        down_revision = "abc123"

        def upgrade():
            pass
        ''',
        encoding="utf-8",
    )

    engine = InvestigationEngine(tmp_path)

    result = await engine.investigate(
        {
            "type": "migration_graph",
            "message": "Check migration graph.",
        }
    )

    assert result.classification == "NO_CONFIRMED_PROBLEM"
    assert result.confidence >= 0.90


@pytest.mark.asyncio
async def test_investigate_migration_graph_with_multiple_heads(
    tmp_path,
):
    versions = tmp_path / "alembic" / "versions"
    versions.mkdir(parents=True)

    (versions / "001_initial.py").write_text(
        '''
        revision = "abc123"
        down_revision = None

        def upgrade():
            pass
        ''',
        encoding="utf-8",
    )

    (versions / "002_feature_a.py").write_text(
        '''
        revision = "def456"
        down_revision = "abc123"

        def upgrade():
            pass
        ''',
        encoding="utf-8",
    )

    (versions / "003_feature_b.py").write_text(
        '''
        revision = "ghi789"
        down_revision = "abc123"

        def upgrade():
            pass
        ''',
        encoding="utf-8",
    )

    engine = InvestigationEngine(tmp_path)

    result = await engine.investigate(
        {
            "type": "migration_graph",
            "message": "Check migration graph.",
        }
    )

    assert result.classification == "ARCHITECTURAL_RISK"
    assert result.confidence >= 0.80
@pytest.mark.asyncio
async def test_investigate_migration_graph_with_missing_parent(
    tmp_path,
):
    versions = tmp_path / "alembic" / "versions"
    versions.mkdir(parents=True)

    (versions / "001_broken.py").write_text(
        '''
revision = "def456"
down_revision = "missing123"

def upgrade():
    pass
''',
        encoding="utf-8",
    )

    engine = InvestigationEngine(tmp_path)

    result = await engine.investigate(
        {
            "type": "migration_graph",
            "message": "Check migration graph.",
        }
    )

    assert result.classification == "CONFIRMED_BUG"
    assert result.confidence >= 0.95
@pytest.mark.asyncio
async def test_migration_graph_reports_missing_parent(
    tmp_path,
):
    versions = tmp_path / "alembic" / "versions"
    versions.mkdir(parents=True)

    (versions / "001_broken.py").write_text(
        '''
revision = "def456"
down_revision = "missing123"

def upgrade():
    pass
''',
        encoding="utf-8",
    )

    engine = InvestigationEngine(tmp_path)

    result = await engine.investigate(
        {
            "type": "migration_graph",
            "message": "Check migration graph.",
        }
    )

    assert result.classification == "CONFIRMED_BUG"

    filesystem_evidence = next(
        item
        for item in result.evidence
        if item.tool == "filesystem"
    )

    graph = filesystem_evidence.data["graph"]

    assert graph["missing_parents"] == {
        "def456": "missing123"
    }
@pytest.mark.asyncio
async def test_investigate_valid_python_syntax(
    tmp_path: Path,
):
    source = tmp_path / "example.py"

    source.write_text(
        "def hello():\n"
        "    return 'hello'\n",
        encoding="utf-8",
    )

    engine = InvestigationEngine(tmp_path)

    finding = {
        "type": "syntax_issue",
        "file": "example.py",
        "language": "python",
        "severity": "high",
        "message": "Validate Python syntax.",
    }

    result = await engine.investigate(finding)

    assert result.classification == (
        "NO_CONFIRMED_PROBLEM"
    )

    assert result.confidence == 0.98

    assert len(result.evidence) == 1

    assert result.evidence[0].tool == (
        "syntax_validator"
    )

    assert result.evidence[0].success is True

    assert result.evidence[0].data["valid"] is True


@pytest.mark.asyncio
async def test_investigate_invalid_python_syntax(
    tmp_path: Path,
):
    source = tmp_path / "broken.py"

    source.write_text(
        "def hello(\n"
        "    return 'hello'\n",
        encoding="utf-8",
    )

    engine = InvestigationEngine(tmp_path)

    finding = {
        "type": "syntax_issue",
        "file": "broken.py",
        "language": "python",
        "severity": "high",
        "message": "Validate Python syntax.",
    }

    result = await engine.investigate(finding)

    assert result.classification == (
        "CONFIRMED_BUG"
    )

    assert result.confidence == 0.98

    assert len(result.evidence) == 1

    assert result.evidence[0].tool == (
        "syntax_validator"
    )

    # IMPORTANT:
    # The validator executed successfully.
    # The code itself was invalid.
    assert result.evidence[0].success is True

    assert result.evidence[0].data["valid"] is False


@pytest.mark.asyncio
async def test_investigate_syntax_missing_file(
    tmp_path: Path,
):
    engine = InvestigationEngine(tmp_path)

    finding = {
        "type": "syntax_issue",
        "file": "missing.py",
        "language": "python",
        "severity": "high",
        "message": "Validate Python syntax.",
    }

    result = await engine.investigate(finding)

    assert result.classification == (
        "INSUFFICIENT_EVIDENCE"
    )

    assert result.evidence

    assert result.evidence[0].tool == (
        "syntax_validator"
    )

    assert result.evidence[0].success is False


@pytest.mark.asyncio
async def test_investigate_unsupported_syntax_language(
    tmp_path: Path,
):
    source = tmp_path / "example.xyz"

    source.write_text(
        "some content\n",
        encoding="utf-8",
    )

    engine = InvestigationEngine(tmp_path)

    finding = {
        "type": "syntax_issue",
        "file": "example.xyz",
        "language": "xyz",
        "severity": "high",
        "message": "Validate syntax.",
    }

    result = await engine.investigate(finding)

    assert result.classification == (
        "INSUFFICIENT_EVIDENCE"
    )

    assert result.evidence

    assert result.evidence[0].tool == (
        "syntax_validator"
    )

    assert result.evidence[0].success is False
@pytest.mark.asyncio
async def test_planned_syntax_finding_can_be_investigated(
    tmp_path: Path,
):
    source = tmp_path / "example.py"

    source.write_text(
        "def hello():\n"
        "    return 'hello'\n",
        encoding="utf-8",
    )

    # First create the same syntax candidate
    # that EngineeringPlanner produces.
    from app.ai.planning.planner import EngineeringPlanner

    planner = EngineeringPlanner(tmp_path)

    context = {
        "files": [
            {
                "file": "example.py",
                "language": "python",
                "is_test": False,
            },
        ],
        "entry_points": [],
    }

    plan_result = planner.plan(
        context,
        objective="Analyze project",
    )

    syntax_findings = [
        finding
        for finding in plan_result["findings"]
        if finding["type"] == "syntax_issue"
    ]

    assert len(syntax_findings) == 1

    # Now pass the planner's actual finding
    # into the investigation engine.
    engine = InvestigationEngine(tmp_path)

    investigation_result = await engine.investigate(
        syntax_findings[0]
    )

    assert investigation_result.classification == (
        "NO_CONFIRMED_PROBLEM"
    )

    assert investigation_result.confidence == 0.98

    assert len(investigation_result.evidence) == 1

    evidence = investigation_result.evidence[0]

    assert evidence.tool == "syntax_validator"
    assert evidence.success is True
    assert evidence.data["valid"] is True