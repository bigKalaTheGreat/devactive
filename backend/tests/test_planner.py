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
def test_planner_collects_dependency_issue(
    tmp_path: Path,
):
    planner = EngineeringPlanner(tmp_path)

    context = {
        "dependency_summary": {
            "success": False,
            "summary": "Dependency audit found issues.",
            "projects": [
                {
                    "ecosystem": "go",
                    "status": "ISSUES_FOUND",
                    "success": False,
                    "problems": [
                        {
                            "type": "undeclared_dependency",
                            "module": "github.com/google/uuid",
                            "message": (
                                "Go module 'github.com/google/uuid' is not declared."
                            ),
                        }
                    ],
                }
            ],
        },
        "entry_points": [
            "main.go",
        ],
        "files": [
            {
                "path": "main.go",
            }
        ],
    }

    result = planner.plan(
        context,
        objective="Analyze project",
    )

    dependency_findings = [
        finding
        for finding in result["findings"]
        if finding["type"] == "dependency_issue"
    ]

    assert len(dependency_findings) == 1

    finding = dependency_findings[0]

    assert finding["dependency"] == (
        "github.com/google/uuid"
    )

    assert finding["ecosystem"] == "go"

    assert finding["problem"]["type"] == (
        "undeclared_dependency"
    )

    step = next(
        step
        for step in result["plan"]["steps"]
        if step["action"] == "inspect_dependency"
    )

    assert step["target"] == ""
    assert step["priority"] == "high"


def test_planner_does_not_collect_clean_dependency_audit(
    tmp_path: Path,
):
    planner = EngineeringPlanner(tmp_path)

    context = {
        "dependency_summary": {
            "success": True,
            "summary": (
                "Dependency audit completed successfully "
                "for: python."
            ),
            "projects": [],
        },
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

    dependency_findings = [
        finding
        for finding in result["findings"]
        if finding["type"] == "dependency_issue"
    ]

    assert dependency_findings == []


def test_planner_preserves_mixed_project_dependency_isolation(
    tmp_path: Path,
):
    planner = EngineeringPlanner(tmp_path)

    context = {
        "dependency_summary": {
            "success": False,
            "summary": "Dependency audit found issues.",
            "projects": [
                {
                    "ecosystem": "python",
                    "status": "PASS",
                    "success": True,
                    "problems": [],
                },
                {
                    "ecosystem": "node",
                    "status": "PASS",
                    "success": True,
                    "problems": [],
                },
                {
                    "ecosystem": "go",
                    "status": "ISSUES_FOUND",
                    "success": False,
                    "problems": [
                        {
                            "type": "undeclared_dependency",
                            "module": "github.com/google/uuid",
                            "message": (
                                "Go module is not declared."
                            ),
                        }
                    ],
                },
                {
                    "ecosystem": "rust",
                    "status": "PASS",
                    "success": True,
                    "problems": [],
                },
            ],
        },
        "entry_points": [
            "go-service/main.go",
        ],
        "files": [
            {
                "path": "go-service/main.go",
            }
        ],
    }

    result = planner.plan(
        context,
        objective="Analyze project",
    )

    dependency_findings = [
        finding
        for finding in result["findings"]
        if finding["type"] == "dependency_issue"
    ]

    assert len(dependency_findings) == 1

    finding = dependency_findings[0]

    assert finding["ecosystem"] == "go"
    assert finding["dependency"] == (
        "github.com/google/uuid"
    )


def test_planner_handles_malformed_dependency_summary(
    tmp_path: Path,
):
    planner = EngineeringPlanner(tmp_path)

    contexts = [
        {
            "dependency_summary": None,
        },
        {
            "dependency_summary": {},
        },
        {
            "dependency_summary": {
                "projects": "invalid",
                "results": "invalid",
                "problems": "invalid",
            },
        },
        {
            "dependency_summary": {
                "projects": [
                    "invalid-project",
                    None,
                    123,
                ],
            },
        },
    ]

    for context in contexts:
        context["entry_points"] = []
        context["files"] = []

        result = planner.plan(
            context,
            objective="Analyze project",
        )

        assert result["success"] is True

        dependency_findings = [
            finding
            for finding in result["findings"]
            if finding["type"] == "dependency_issue"
        ]

        assert dependency_findings == []


def test_planner_normalizes_ecosystem_dependency_identifiers(
    tmp_path: Path,
):
    planner = EngineeringPlanner(tmp_path)

    problems = [
        (
            "go",
            {"module": "github.com/google/uuid"},
            "github.com/google/uuid",
        ),
        (
            "node",
            {"package": "axios"},
            "axios",
        ),
        (
            "rust",
            {"crate": "uuid"},
            "uuid",
        ),
        (
            "dotnet",
            {"namespace": "Newtonsoft.Json"},
            "Newtonsoft.Json",
        ),
        (
            "php",
            {"namespace": "GuzzleHttp\\Client"},
            "GuzzleHttp\\Client",
        ),
        (
            "ruby",
            {"require": "sinatra"},
            "sinatra",
        ),
        (
            "swift",
            {"import": "Alamofire"},
            "Alamofire",
        ),
        (
            "cpp",
            {"include": "curl/curl.h"},
            "curl/curl.h",
        ),
    ]

    for ecosystem, problem, expected in problems:
        context = {
            "dependency_summary": {
                "projects": [
                    {
                        "ecosystem": ecosystem,
                        "status": "ISSUES_FOUND",
                        "success": False,
                        "problems": [
                            {
                                "type": "undeclared_dependency",
                                **problem,
                            }
                        ],
                    }
                ]
            },
            "entry_points": [],
            "files": [
                {
                    "path": "src/main",
                }
            ],
        }

        result = planner.plan(
            context,
            objective="Analyze project",
        )

        dependency_findings = [
            finding
            for finding in result["findings"]
            if finding["type"] == "dependency_issue"
        ]

        assert len(dependency_findings) == 1
        assert dependency_findings[0]["dependency"] == expected
        assert dependency_findings[0]["ecosystem"] == ecosystem
def test_planner_collects_syntax_findings(
    tmp_path: Path,
):
    planner = EngineeringPlanner(tmp_path)

    context = {
        "files": [
            {
                "file": "app/main.py",
                "language": "python",
                "is_test": False,
            },
            {
                "file": "frontend/src/App.tsx",
                "language": "typescript",
                "is_test": False,
            },
            {
                "file": "service/main.go",
                "language": "go",
                "is_test": False,
            },
            {
                "file": "src/lib.rs",
                "language": "rust",
                "is_test": False,
            },
            {
                "file": "src/App.java",
                "language": "java",
                "is_test": False,
            },
            {
                "file": "src/Main.kt",
                "language": "kotlin",
                "is_test": False,
            },
            {
                "file": "src/app.js",
                "language": "javascript",
                "is_test": False,
            },
        ],
        "entry_points": [],
    }

    result = planner.plan(
        context,
        objective="Analyze project",
    )

    syntax_findings = [
        finding
        for finding in result["findings"]
        if finding["type"] == "syntax_issue"
    ]

    assert len(syntax_findings) == 7

    languages = {
        finding["language"]
        for finding in syntax_findings
    }

    assert languages == {
        "python",
        "javascript",
        "typescript",
        "go",
        "rust",
        "java",
        "kotlin",
    }
def test_planner_excludes_test_files_from_syntax_findings(
    tmp_path: Path,
):
    planner = EngineeringPlanner(tmp_path)

    context = {
        "files": [
            {
                "file": "app/main.py",
                "language": "python",
                "is_test": False,
            },
            {
                "file": "tests/test_main.py",
                "language": "python",
                "is_test": True,
            },
            {
                "file": "service/main.go",
                "language": "go",
                "is_test": False,
            },
            {
                "file": "service/main_test.go",
                "language": "go",
                "is_test": True,
            },
        ],
        "entry_points": [],
    }

    result = planner.plan(
        context,
        objective="Analyze project",
    )

    syntax_findings = [
        finding
        for finding in result["findings"]
        if finding["type"] == "syntax_issue"
    ]

    assert len(syntax_findings) == 2

    files = {
        finding["file"]
        for finding in syntax_findings
    }

    assert files == {
        "app/main.py",
        "service/main.go",
    }
def test_planner_ignores_unsupported_syntax_languages(
    tmp_path: Path,
):
    planner = EngineeringPlanner(tmp_path)

    context = {
        "files": [
            {
                "file": "src/main.py",
                "language": "python",
                "is_test": False,
            },
            {
                "file": "src/Program.cs",
                "language": "csharp",
                "is_test": False,
            },
            {
                "file": "src/index.php",
                "language": "php",
                "is_test": False,
            },
            {
                "file": "src/main.rb",
                "language": "ruby",
                "is_test": False,
            },
        ],
        "entry_points": [],
    }

    result = planner.plan(
        context,
        objective="Analyze project",
    )

    syntax_findings = [
        finding
        for finding in result["findings"]
        if finding["type"] == "syntax_issue"
    ]

    assert len(syntax_findings) == 1

    assert syntax_findings[0]["file"] == (
        "src/main.py"
    )
def test_planner_ignores_files_without_language(
    tmp_path: Path,
):
    planner = EngineeringPlanner(tmp_path)

    context = {
        "files": [
            {
                "file": "app/main.py",
            },
            {
                "file": "frontend/App.tsx",
                "language": None,
            },
            {
                "file": "service/main.go",
                "language": "go",
                "is_test": False,
            },
        ],
        "entry_points": [],
    }

    result = planner.plan(
        context,
        objective="Analyze project",
    )

    syntax_findings = [
        finding
        for finding in result["findings"]
        if finding["type"] == "syntax_issue"
    ]

    assert len(syntax_findings) == 1

    assert syntax_findings[0]["file"] == (
        "service/main.go"
    )
def test_planner_collects_syntax_finding_from_path_field(
    tmp_path: Path,
):
    planner = EngineeringPlanner(tmp_path)

    context = {
        "files": [
            {
                "path": "app/main.py",
                "language": "python",
                "is_test": False,
            },
        ],
        "entry_points": [],
    }

    result = planner.plan(
        context,
        objective="Analyze project",
    )

    syntax_findings = [
        finding
        for finding in result["findings"]
        if finding["type"] == "syntax_issue"
    ]

    assert len(syntax_findings) == 1

    finding = syntax_findings[0]

    assert finding["file"] == "app/main.py"
    assert finding["language"] == "python"
    assert finding["severity"] == "high"