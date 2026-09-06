from __future__ import annotations

from pathlib import Path

from app.ai.planning.planner import EngineeringPlanner


def test_planner_collects_code_issue(tmp_path: Path):
    planner = EngineeringPlanner(tmp_path)

    context = {
        "issues": [
            {
                "type": "todo",
                "file": "app/main.py",
                "message": "TODO: improve error handling",
            }
        ],
        "entry_points": [
            "app/main.py",
        ],
        "files": [
            {
                "path": "app/main.py",
            }
        ],
    }

    result = planner.plan(
        context,
        objective="Analyze project",
    )

    assert result["success"] is True
    assert len(result["findings"]) == 1

    finding = result["findings"][0]

    assert finding["type"] == "todo"
    assert finding["file"] == "app/main.py"

    step = result["plan"]["steps"][0]

    assert step["action"] == "inspect_source"


def test_planner_collects_code_hotspot(tmp_path: Path):
    planner = EngineeringPlanner(tmp_path)

    context = {
        "hotspots": [
            {
                "file": "app/large.py",
                "severity": "medium",
                "score": 8,
                "reasons": [
                    "very_large_file",
                    "function_dense",
                ],
            }
        ],
        "entry_points": [
            "app/main.py",
        ],
        "files": [
            {
                "path": "app/main.py",
            },
            {
                "path": "app/large.py",
            },
        ],
    }

    result = planner.plan(
        context,
        objective="Analyze project",
    )

    assert result["success"] is True

    findings = result["findings"]

    assert len(findings) == 1
    assert findings[0]["type"] == "code_hotspot"
    assert findings[0]["file"] == "app/large.py"

    step = result["plan"]["steps"][0]

    assert step["action"] == "review_structure"


def test_planner_detects_migration_files(tmp_path: Path):
    planner = EngineeringPlanner(tmp_path)

    context = {
        "files": [
            {
                "path": "alembic/versions/001_initial.py",
            },
        ],
        "entry_points": [
            "app/main.py",
        ],
    }

    result = planner.plan(
        context,
        objective="Analyze project",
    )

    assert result["success"] is True

    findings = result["findings"]

    migration_findings = [
        finding
        for finding in findings
        if finding["type"] == "migration_issue"
    ]

    assert len(migration_findings) == 1

    finding = migration_findings[0]

    assert finding["severity"] == "medium"
    assert (
        "alembic/versions/001_initial.py"
        in finding["migration_files"]
    )

    migration_steps = [
        step
        for step in result["plan"]["steps"]
        if step["action"] == "inspect_migration"
    ]

    assert len(migration_steps) == 1


def test_planner_detects_multiple_migration_files(
    tmp_path: Path,
):
    planner = EngineeringPlanner(tmp_path)

    context = {
        "files": [
            {
                "path": "alembic/versions/001_initial.py",
            },
            {
                "path": "alembic/versions/002_users.py",
            },
            {
                "path": "alembic/versions/003_messages.py",
            },
        ],
        "entry_points": [
            "app/main.py",
        ],
    }

    result = planner.plan(
        context,
        objective="Analyze project",
    )

    migration_findings = [
        finding
        for finding in result["findings"]
        if finding["type"] == "migration_issue"
    ]

    assert len(migration_findings) == 1

    finding = migration_findings[0]

    assert len(finding["migration_files"]) == 3

    step = next(
        step
        for step in result["plan"]["steps"]
        if step["action"] == "inspect_migration"
    )

    assert step["target"] == (
        "alembic/versions/001_initial.py"
    )


def test_planner_does_not_detect_non_migration_files(
    tmp_path: Path,
):
    planner = EngineeringPlanner(tmp_path)

    context = {
        "files": [
            {
                "path": "app/main.py",
            },
            {
                "path": "app/services/user.py",
            },
            {
                "path": "tests/test_user.py",
            },
        ],
        "entry_points": [
            "app/main.py",
        ],
    }

    result = planner.plan(
        context,
        objective="Analyze project",
    )

    migration_findings = [
        finding
        for finding in result["findings"]
        if finding["type"] == "migration_issue"
    ]

    assert migration_findings == []


def test_planner_builds_warnings(tmp_path: Path):
    planner = EngineeringPlanner(tmp_path)

    context = {
        "files": [],
        "entry_points": [],
    }

    result = planner.plan(
        context,
        objective="Analyze project",
    )

    warnings = result["plan"]["warnings"]

    assert (
        "No project entry point was detected."
        in warnings
    )

    assert (
        "No source-file details were returned."
        in warnings
    )

    assert (
        "The plan is read-only and does not modify "
        "project files."
        in warnings
    )

    assert (
        "Execution requires explicit user approval."
        in warnings
    )


def test_planner_priority_uses_highest_severity(
    tmp_path: Path,
):
    planner = EngineeringPlanner(tmp_path)

    context = {
        "issues": [
            {
                "type": "todo",
                "file": "app/main.py",
                "message": "TODO",
            }
        ],
        "architectural_signals": [
            {
                "type": "function_dense",
                "severity": "medium",
                "file": "app/service.py",
                "message": "Function is too dense",
            }
        ],
        "files": [
            {
                "path": "app/main.py",
            },
            {
                "path": "app/service.py",
            },
        ],
        "entry_points": [
            "app/main.py",
        ],
    }

    result = planner.plan(
        context,
        objective="Analyze project",
    )

    assert result["plan"]["priority"] == "high"