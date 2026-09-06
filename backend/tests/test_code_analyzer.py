from pathlib import Path

from app.ai.tools.code_analyzer.analyzer import CodeAnalyzer
from app.ai.tools.code_analyzer.scanner import ProjectScanner


def test_scanner_detects_python_files(tmp_path: Path):
    (tmp_path / "main.py").write_text(
        "print('hello')\n",
        encoding="utf-8",
    )

    scanner = ProjectScanner(tmp_path)

    files = scanner.scan()

    assert len(files) == 1
    assert files[0].language == "Python"
    assert files[0].lines == 1


def test_scanner_detects_test_files(tmp_path: Path):
    (tmp_path / "test_main.py").write_text(
        "def test_example():\n    pass\n",
        encoding="utf-8",
    )

    scanner = ProjectScanner(tmp_path)

    files = scanner.scan()

    assert len(files) == 1
    assert files[0].is_test is True


def test_scanner_detects_entry_point(tmp_path: Path):
    (tmp_path / "main.py").write_text(
        "print('hello')\n",
        encoding="utf-8",
    )

    scanner = ProjectScanner(tmp_path)

    entry_points = scanner.entry_points()

    assert entry_points == [
        tmp_path / "main.py"
    ]


def test_analyzer_detects_todo_and_fixme(tmp_path: Path):
    (tmp_path / "main.py").write_text(
        "# TODO: implement this\n"
        "# FIXME: broken logic\n",
        encoding="utf-8",
    )

    analyzer = CodeAnalyzer(tmp_path)

    result = analyzer.analyze()

    assert result["summary"]["issues"] == 2

    issue_types = {
        issue["type"]
        for issue in result["issues"]
    }

    assert issue_types == {
        "todo",
        "fixme",
    }


def test_analyzer_ignores_marker_definitions(tmp_path: Path):
    (tmp_path / "rules.py").write_text(
        'CODE_MARKERS = {"TODO": "unfinished work"}\n',
        encoding="utf-8",
    )

    analyzer = CodeAnalyzer(tmp_path)

    result = analyzer.analyze()

    assert result["summary"]["issues"] == 0


def test_analyzer_detects_large_files(tmp_path: Path):
    content = "\n".join(
        ["print('hello')"] * 500
    )

    (tmp_path / "large.py").write_text(
        content,
        encoding="utf-8",
    )

    analyzer = CodeAnalyzer(tmp_path)

    result = analyzer.analyze()

    assert result["summary"]["large_files"] == 1
    assert result["large_files"][0]["file"] == "large.py"
    assert result["large_files"][0]["lines"] == 500
def test_analyzer_extracts_python_structure(tmp_path: Path):
    (tmp_path / "main.py").write_text(
        """
import os
from pathlib import Path


class UserService:
    pass


def create_user():
    pass


def delete_user():
    pass
""".strip(),
        encoding="utf-8",
    )

    analyzer = CodeAnalyzer(tmp_path)

    result = analyzer.analyze()

    file_info = result["files"][0]

    assert file_info["language"] == "Python"

    assert "os" in file_info["imports"]
    assert "pathlib" in file_info["imports"]

    assert "UserService" in file_info["classes"]

    assert "create_user" in file_info["functions"]
    assert "delete_user" in file_info["functions"]


def test_analyzer_extracts_multiple_source_files(tmp_path: Path):
    (tmp_path / "main.py").write_text(
        """
def main():
    pass
""".strip(),
        encoding="utf-8",
    )

    (tmp_path / "service.py").write_text(
        """
class Service:
    pass


def execute():
    pass
""".strip(),
        encoding="utf-8",
    )

    analyzer = CodeAnalyzer(tmp_path)

    result = analyzer.analyze()

    assert result["summary"]["source_files"] == 2

    files = {
        file["file"]: file
        for file in result["files"]
    }

    assert "main.py" in files
    assert "service.py" in files

    assert "main" in files["main.py"]["functions"]
    assert "Service" in files["service.py"]["classes"]
    assert "execute" in files["service.py"]["functions"]
def test_analyzer_detects_architectural_signals(tmp_path: Path):
    large_file = tmp_path / "large.py"

    large_file.write_text(
        "\n".join(
            f"def function_{index}():\n    pass"
            for index in range(25)
        ),
        encoding="utf-8",
    )

    analyzer = CodeAnalyzer(tmp_path)

    result = analyzer.analyze()

    signals = result["architectural_signals"]

    signal_types = {
        signal["type"]
        for signal in signals
    }

    assert "function_dense" in signal_types


def test_analyzer_detects_large_file_signal(tmp_path: Path):
    large_file = tmp_path / "large.py"

    large_file.write_text(
        "\n".join(
            "x = 1"
            for _ in range(600)
        ),
        encoding="utf-8",
    )

    analyzer = CodeAnalyzer(tmp_path)

    result = analyzer.analyze()

    signals = result["architectural_signals"]

    assert any(
        signal["type"] == "large_file"
        for signal in signals
    )