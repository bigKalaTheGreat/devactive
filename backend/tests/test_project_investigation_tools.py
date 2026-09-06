from pathlib import Path

import pytest

from app.tools.project_read import ProjectReadTool
from app.tools.project_search import ProjectSearchTool
from app.tools.project_compare import ProjectCompareTool


@pytest.mark.asyncio
async def test_project_read_reads_file(tmp_path: Path):
    file = tmp_path / "example.py"

    file.write_text(
        "print('hello')\n"
        "print('world')\n",
        encoding="utf-8",
    )

    tool = ProjectReadTool()

    result = await tool.execute(
        path="example.py",
        root=str(tmp_path),
    )

    assert result.success is True
    assert result.data["total_lines"] == 2
    assert result.data["lines"][0]["line"] == 1
    assert result.data["lines"][0]["content"] == "print('hello')"


@pytest.mark.asyncio
async def test_project_read_rejects_outside_file(tmp_path: Path):
    outside = tmp_path.parent / "outside.py"

    outside.write_text(
        "print('outside')",
        encoding="utf-8",
    )

    tool = ProjectReadTool()

    result = await tool.execute(
        path=str(outside),
        root=str(tmp_path),
    )

    assert result.success is False
    assert "outside the project root" in result.error


@pytest.mark.asyncio
async def test_project_search_finds_text(tmp_path: Path):
    file = tmp_path / "example.py"

    file.write_text(
        "from fastapi import APIRouter\n"
        "router = APIRouter()\n",
        encoding="utf-8",
    )

    tool = ProjectSearchTool()

    result = await tool.execute(
        query="APIRouter",
        root=str(tmp_path),
    )

    assert result.success is True
    assert result.data["result_count"] == 1

    matches = result.data["results"][0]["matches"]

    assert len(matches) == 2
    assert matches[0]["line"] == 1
    assert matches[1]["line"] == 2


@pytest.mark.asyncio
async def test_project_search_finds_filename(tmp_path: Path):
    file = tmp_path / "users.py"

    file.write_text(
        "users = []",
        encoding="utf-8",
    )

    tool = ProjectSearchTool()

    result = await tool.execute(
        query="users.py",
        root=str(tmp_path),
        search_content=False,
    )

    assert result.success is True
    assert result.data["result_count"] == 1
    assert result.data["results"][0]["filename_match"] is True


@pytest.mark.asyncio
async def test_project_compare_identical_files(tmp_path: Path):
    first = tmp_path / "first.py"
    second = tmp_path / "second.py"

    content = "print('hello')\n"

    first.write_text(
        content,
        encoding="utf-8",
    )

    second.write_text(
        content,
        encoding="utf-8",
    )

    tool = ProjectCompareTool()

    result = await tool.execute(
        path_a="first.py",
        path_b="second.py",
        root=str(tmp_path),
    )

    assert result.success is True
    assert result.data["identical"] is True
    assert result.data["hash_a"] == result.data["hash_b"]


@pytest.mark.asyncio
async def test_project_compare_detects_differences(tmp_path: Path):
    first = tmp_path / "first.py"
    second = tmp_path / "second.py"

    first.write_text(
        "print('hello')\n",
        encoding="utf-8",
    )

    second.write_text(
        "print('world')\n",
        encoding="utf-8",
    )

    tool = ProjectCompareTool()

    result = await tool.execute(
        path_a="first.py",
        path_b="second.py",
        root=str(tmp_path),
    )

    assert result.success is True
    assert result.data["identical"] is False
    assert result.data["hash_a"] != result.data["hash_b"]