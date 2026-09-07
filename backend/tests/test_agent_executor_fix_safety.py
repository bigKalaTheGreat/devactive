import json
import subprocess

import pytest

from app.ai.agent.executor import AgentExecutor, OriginalFileState
from app.ai.agent import executor as executor_module


@pytest.mark.asyncio
async def test_fix_project_write_failure_rolls_back_all_changes(
    tmp_path,
    monkeypatch,
):
    executor = AgentExecutor()

    first = tmp_path / "app" / "main.py"
    second = tmp_path / "app" / "utils.py"

    first.parent.mkdir()

    first.write_text(
        "print('original main')\n",
        encoding="utf-8",
    )

    second.write_text(
        "print('original utils')\n",
        encoding="utf-8",
    )

    subprocess.run(
        ["git", "init"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )

    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )

    subprocess.run(
        ["git", "config", "user.name", "DevActive Test"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )

    subprocess.run(
        ["git", "add", "."],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )

    subprocess.run(
        ["git", "commit", "-m", "initial test commit"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )

    monkeypatch.setattr(
        executor_module.project_tool,
        "root",
        tmp_path,
    )

    monkeypatch.setattr(
        executor_module.project_tool,
        "collect_project_context",
        lambda **kwargs: (
            "FILE: app/main.py\n"
            "```python\n"
            "print('original main')\n"
            "```\n"
            "\n"
            "FILE: app/utils.py\n"
            "```python\n"
            "print('original utils')\n"
            "```\n"
        ),
    )

    async def fake_generate(prompt):
        return json.dumps(
            {
                "summary": "Update both files",
                "changes": [
                    {
                        "path": "app/main.py",
                        "action": "write",
                        "content": "print('changed main')\n",
                    },
                    {
                        "path": "app/utils.py",
                        "action": "write",
                        "content": "print('changed utils')\n",
                    },
                ],
            }
        )

    monkeypatch.setattr(
        executor_module.ai_service.provider,
        "generate",
        fake_generate,
    )

    monkeypatch.setattr(
        executor,
        "_git_working_tree_clean",
        lambda: True,
    )

    original_write_file = executor_module.project_tool.write_file
    write_count = 0

    def failing_write_file(path, content):
        nonlocal write_count

        write_count += 1

        if write_count == 2:
            raise RuntimeError("simulated write failure")

        return original_write_file(path, content)

    monkeypatch.setattr(
        executor_module.project_tool,
        "write_file",
        failing_write_file,
    )

    result = await executor._fix_project(
        "Fix the project"
    )

    assert "rolled back" in result.lower()

    assert first.read_text(
        encoding="utf-8"
    ) == "print('original main')\n"

    assert second.read_text(
        encoding="utf-8"
    ) == "print('original utils')\n"


@pytest.mark.asyncio
async def test_fix_project_validation_failure_rolls_back_and_does_not_publish(
    tmp_path,
    monkeypatch,
):
    executor = AgentExecutor()

    target = tmp_path / "app" / "main.py"
    target.parent.mkdir()

    target.write_text(
        "print('original')\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        executor_module.project_tool,
        "root",
        tmp_path,
    )

    monkeypatch.setattr(
        executor_module.project_tool,
        "collect_project_context",
        lambda **kwargs: (
            "FILE: app/main.py\n"
            "```python\n"
            "print('original')\n"
            "```\n"
        ),
    )

    async def fake_generate(prompt):
        return """
        {
            "summary": "Fix startup issue",
            "changes": [
                {
                    "path": "app/main.py",
                    "action": "write",
                    "content": "print('broken')\\n"
                }
            ]
        }
        """

    monkeypatch.setattr(
        executor_module.ai_service.provider,
        "generate",
        fake_generate,
    )

    monkeypatch.setattr(
        executor,
        "_git_working_tree_clean",
        lambda: True,
    )

    monkeypatch.setattr(
        executor,
        "_git_status_porcelain",
        lambda: "",
    )

    monkeypatch.setattr(
        executor,
        "_git_diff",
        lambda: "",
    )

    monkeypatch.setattr(
        executor,
        "_validate_project",
        lambda: {
            "critical_failure": True,
            "validated": False,
            "summary": "FAIL: validation failed.",
            "details": "Python syntax validation failed.",
            "results": [],
        },
    )

    publish_called = False

    def fake_publish(**kwargs):
        nonlocal publish_called

        publish_called = True

        return "PUBLISH SHOULD NOT HAVE BEEN CALLED"

    monkeypatch.setattr(
        executor,
        "_publish_changes",
        fake_publish,
    )

    result = await executor._fix_project(
        "Fix the project"
    )

    assert "Status: FAILED" in result
    assert publish_called is False

    assert target.read_text(
        encoding="utf-8"
    ) == "print('original')\n"


@pytest.mark.asyncio
async def test_fix_project_malformed_ai_plan_does_not_modify_files(
    tmp_path,
    monkeypatch,
):
    executor = AgentExecutor()

    target = tmp_path / "app" / "main.py"
    target.parent.mkdir()

    target.write_text(
        "print('original')\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        executor_module.project_tool,
        "root",
        tmp_path,
    )

    monkeypatch.setattr(
        executor_module.project_tool,
        "collect_project_context",
        lambda **kwargs: (
            "FILE: app/main.py\n"
            "```python\n"
            "print('original')\n"
            "```\n"
        ),
    )

    async def fake_generate(prompt):
        return '{"changes": [broken json}'

    monkeypatch.setattr(
        executor_module.ai_service.provider,
        "generate",
        fake_generate,
    )

    monkeypatch.setattr(
        executor,
        "_git_working_tree_clean",
        lambda: True,
    )

    result = await executor._fix_project(
        "Fix the project"
    )

    assert (
        "not valid json" in result.lower()
        or "could not parse" in result.lower()
        or "invalid" in result.lower()
        or "failed" in result.lower()
    )

    assert target.read_text(
        encoding="utf-8"
    ) == "print('original')\n"


@pytest.mark.asyncio
async def test_fix_project_unsafe_change_does_not_modify_files(
    tmp_path,
    monkeypatch,
):
    executor = AgentExecutor()

    target = tmp_path / "app" / "main.py"
    target.parent.mkdir()

    target.write_text(
        "print('original')\n",
        encoding="utf-8",
    )

    outside = tmp_path.parent / "outside.py"

    if outside.exists():
        outside.unlink()

    monkeypatch.setattr(
        executor_module.project_tool,
        "root",
        tmp_path,
    )

    monkeypatch.setattr(
        executor_module.project_tool,
        "collect_project_context",
        lambda **kwargs: (
            "FILE: app/main.py\n"
            "```python\n"
            "print('original')\n"
            "```\n"
        ),
    )

    async def fake_generate(prompt):
        return """
        {
            "summary": "Unsafe change",
            "changes": [
                {
                    "path": "../outside.py",
                    "action": "write",
                    "content": "malicious\\n"
                }
            ]
        }
        """

    monkeypatch.setattr(
        executor_module.ai_service.provider,
        "generate",
        fake_generate,
    )

    monkeypatch.setattr(
        executor,
        "_git_working_tree_clean",
        lambda: True,
    )

    result = await executor._fix_project(
        "Fix the project"
    )

    assert (
        "unsafe" in result.lower()
        or "invalid" in result.lower()
        or "failed" in result.lower()
    )

    assert target.read_text(
        encoding="utf-8"
    ) == "print('original')\n"

    assert not outside.exists()


def test_capture_original_file_states_existing_file(
    tmp_path,
    monkeypatch,
):
    executor = AgentExecutor()

    target = tmp_path / "app" / "main.py"
    target.parent.mkdir()

    target.write_text(
        "original\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        executor_module.project_tool,
        "root",
        tmp_path,
    )

    changes = [
        {
            "path": "app/main.py",
            "action": "write",
            "content": "changed\n",
        }
    ]

    validated = executor._validate_changes(changes)

    states = executor._capture_original_file_states(
        validated
    )

    assert len(states) == 1
    assert states[0].path == "app/main.py"
    assert states[0].existed is True
    assert states[0].content == "original\n"


def test_capture_original_file_states_missing_file(
    tmp_path,
    monkeypatch,
):
    executor = AgentExecutor()

    monkeypatch.setattr(
        executor_module.project_tool,
        "root",
        tmp_path,
    )

    changes = [
        {
            "path": "app/new.py",
            "action": "write",
            "content": "new file\n",
        }
    ]

    validated = executor._validate_changes(changes)

    states = executor._capture_original_file_states(
        validated
    )

    assert len(states) == 1
    assert states[0].path == "app/new.py"
    assert states[0].existed is False
    assert states[0].content is None


def test_restore_original_file_states_restores_modified_file(
    tmp_path,
    monkeypatch,
):
    executor = AgentExecutor()

    target = tmp_path / "app" / "main.py"
    target.parent.mkdir()

    target.write_text(
        "original\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        executor_module.project_tool,
        "root",
        tmp_path,
    )

    state = OriginalFileState(
        path="app/main.py",
        existed=True,
        content="original\n",
    )

    target.write_text(
        "broken change\n",
        encoding="utf-8",
    )

    restored = executor._restore_original_file_states(
        [state]
    )

    assert restored is True

    assert target.read_text(
        encoding="utf-8"
    ) == "original\n"


def test_restore_original_file_states_removes_new_file(
    tmp_path,
    monkeypatch,
):
    executor = AgentExecutor()

    monkeypatch.setattr(
        executor_module.project_tool,
        "root",
        tmp_path,
    )

    target = tmp_path / "app" / "new.py"
    target.parent.mkdir()

    target.write_text(
        "new file\n",
        encoding="utf-8",
    )

    state = OriginalFileState(
        path="app/new.py",
        existed=False,
        content=None,
    )

    restored = executor._restore_original_file_states(
        [state]
    )

    assert restored is True
    assert not target.exists()


def test_restore_original_file_states_handles_multiple_files(
    tmp_path,
    monkeypatch,
):
    executor = AgentExecutor()

    monkeypatch.setattr(
        executor_module.project_tool,
        "root",
        tmp_path,
    )

    app_dir = tmp_path / "app"
    app_dir.mkdir()

    main_file = app_dir / "main.py"
    config_file = app_dir / "config.py"
    new_file = app_dir / "new.py"

    main_file.write_text(
        "changed main\n",
        encoding="utf-8",
    )

    config_file.write_text(
        "changed config\n",
        encoding="utf-8",
    )

    new_file.write_text(
        "new file\n",
        encoding="utf-8",
    )

    states = [
        OriginalFileState(
            path="app/main.py",
            existed=True,
            content="original main\n",
        ),
        OriginalFileState(
            path="app/config.py",
            existed=True,
            content="original config\n",
        ),
        OriginalFileState(
            path="app/new.py",
            existed=False,
            content=None,
        ),
    ]

    restored = executor._restore_original_file_states(
        states
    )

    assert restored is True

    assert main_file.read_text(
        encoding="utf-8"
    ) == "original main\n"

    assert config_file.read_text(
        encoding="utf-8"
    ) == "original config\n"

    assert not new_file.exists()


def make_executor():
    return AgentExecutor()


def test_parse_fix_plan_valid():
    executor = make_executor()

    response = json.dumps(
        {
            "summary": "Fix the application startup issue",
            "changes": [
                {
                    "path": "app/main.py",
                    "action": "write",
                    "content": "print('fixed')\n",
                }
            ],
        }
    )

    plan = executor._parse_fix_plan(response)

    assert plan["summary"] == "Fix the application startup issue"
    assert len(plan["changes"]) == 1
    assert plan["changes"][0]["path"] == "app/main.py"


def test_parse_fix_plan_rejects_malformed_json():
    executor = make_executor()

    with pytest.raises(ValueError):
        executor._parse_fix_plan(
            '{"summary": "broken", "changes": [}'
        )


def test_parse_fix_plan_rejects_missing_changes():
    executor = make_executor()

    with pytest.raises(ValueError):
        executor._parse_fix_plan(
            json.dumps(
                {
                    "summary": "Missing changes"
                }
            )
        )


def test_validate_changes_rejects_absolute_unix_path():
    executor = make_executor()

    with pytest.raises(ValueError):
        executor._validate_changes(
            [
                {
                    "path": "/etc/passwd",
                    "action": "write",
                    "content": "malicious",
                }
            ]
        )


def test_validate_changes_rejects_absolute_windows_path():
    executor = make_executor()

    with pytest.raises(ValueError):
        executor._validate_changes(
            [
                {
                    "path": "C:/Windows/System32/test.txt",
                    "action": "write",
                    "content": "malicious",
                }
            ]
        )


def test_validate_changes_rejects_parent_directory_escape():
    executor = make_executor()

    with pytest.raises(ValueError):
        executor._validate_changes(
            [
                {
                    "path": "../outside.txt",
                    "action": "write",
                    "content": "malicious",
                }
            ]
        )


def test_validate_changes_rejects_duplicate_paths():
    executor = make_executor()

    with pytest.raises(ValueError):
        executor._validate_changes(
            [
                {
                    "path": "app/main.py",
                    "action": "write",
                    "content": "first",
                },
                {
                    "path": "app/main.py",
                    "action": "write",
                    "content": "second",
                },
            ]
        )


def test_validate_changes_rejects_non_write_action():
    executor = make_executor()

    with pytest.raises(ValueError):
        executor._validate_changes(
            [
                {
                    "path": "app/main.py",
                    "action": "delete",
                    "content": "",
                }
            ]
        )


def test_publish_changes_rejects_unexpected_staged_files(
    tmp_path,
    monkeypatch,
):
    executor = AgentExecutor()

    intended = tmp_path / "app" / "main.py"
    unrelated = tmp_path / "README.md"

    intended.parent.mkdir()

    intended.write_text(
        "print('changed')\n",
        encoding="utf-8",
    )

    unrelated.write_text(
        "# unrelated change\n",
        encoding="utf-8",
    )

    subprocess.run(
        ["git", "init"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )

    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )

    subprocess.run(
        ["git", "config", "user.name", "DevActive Test"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )

    subprocess.run(
        ["git", "add", "."],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )

    subprocess.run(
        ["git", "commit", "-m", "initial commit"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )

    intended.write_text(
        "print('intended change')\n",
        encoding="utf-8",
    )

    unrelated.write_text(
        "# unrelated staged change\n",
        encoding="utf-8",
    )

    subprocess.run(
        ["git", "add", "--", "README.md"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )

    monkeypatch.setattr(
        executor_module.project_tool,
        "root",
        tmp_path,
    )

    monkeypatch.setattr(
        executor,
        "_is_git_repository",
        lambda: True,
    )

    monkeypatch.setattr(
        executor,
        "_command_exists",
        lambda command: command == "gh",
    )

    def fake_run_command(command, timeout=30):
        if command[:2] == ["gh", "auth"]:
            return {
                "success": True,
                "output": "Logged in",
            }

        if command[:3] == ["gh", "pr", "create"]:
            return {
                "success": True,
                "output": "https://github.com/test/test/pull/1",
            }

        if command[:2] == ["git", "push"]:
            return {
                "success": True,
                "output": "pushed",
            }

        completed = subprocess.run(
            command,
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=timeout,
            shell=False,
        )

        return {
            "success": completed.returncode == 0,
            "output": (
                completed.stdout
                if completed.returncode == 0
                else completed.stderr
            ).strip(),
        }

    monkeypatch.setattr(
        executor,
        "_run_command",
        fake_run_command,
    )

    result = executor._publish_changes(
        message="Fix the project",
        summary="Fix main.py",
        validation_result="Validation passed.",
        diff="diff",
        applied_files=["app/main.py"],
    )

    assert (
        "unexpected" in result.lower()
        or "staged" in result.lower()
        or "intended" in result.lower()
    )