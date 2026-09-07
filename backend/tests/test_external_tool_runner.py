from pathlib import Path

import pytest

from app.tools.syntax_validator.runner import (
    ExternalToolRunner,
)


def test_find_existing_executable():
    executable = ExternalToolRunner.find("python")

    assert executable is not None


def test_find_missing_executable():
    executable = ExternalToolRunner.find(
        "devactive-command-that-does-not-exist"
    )

    assert executable is None


def test_run_external_tool():
    executable = ExternalToolRunner.find("python")

    assert executable is not None

    result = ExternalToolRunner.run(
        executable,
        [
            "-c",
            "print('hello')",
        ],
    )

    assert result.returncode == 0
    assert result.stdout.strip() == "hello"
    assert result.stderr == ""


def test_run_external_tool_without_shell():
    executable = ExternalToolRunner.find("python")

    assert executable is not None

    result = ExternalToolRunner.run(
        executable,
        [
            "-c",
            "print('safe')",
        ],
    )

    assert result.returncode == 0
    assert result.stdout.strip() == "safe"


def test_external_tool_timeout():
    executable = ExternalToolRunner.find("python")

    assert executable is not None

    with pytest.raises(RuntimeError, match="timed out"):
        ExternalToolRunner.run(
            executable,
            [
                "-c",
                "import time; time.sleep(2)",
            ],
            timeout=1,
        )