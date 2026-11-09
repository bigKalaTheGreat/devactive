"""Stage 3.3 discovery and sync tests (isolated, mocked HTTP)."""

import json
import os

import pytest

from devactive import api as api_module
from devactive import cli as cli_module
from devactive import config as config_module
from devactive import discovery as discovery_module
from devactive.api import ApiError


@pytest.fixture()
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    import sys

    monkeypatch.setattr(sys, "platform", "linux")
    return tmp_path


def make_tree(base, spec):
    """Create dirs/files from {relpath: content|None-for-dir}."""
    for rel, content in spec.items():
        path = base / rel
        if content is None:
            path.mkdir(parents=True, exist_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")


def test_scan_root_add_list_remove(isolated, tmp_path, capsys):
    root = tmp_path / "code"
    root.mkdir()
    assert cli_module.main(["scan-root", "add", str(root)]) == 0
    assert cli_module.main(["scan-root", "add", str(root)]) == 1
    assert "already" in capsys.readouterr().err
    assert cli_module.main(["scan-root", "list"]) == 0
    assert str(root) in capsys.readouterr().out
    assert cli_module.main(["scan-root", "remove", str(root)]) == 0
    assert cli_module.main(["scan-root", "remove", str(root)]) == 1


def test_scan_root_rejects_invalid(isolated, tmp_path):
    assert (
        cli_module.main(["scan-root", "add", str(tmp_path / "nope")])
        == 2
    )
    f = tmp_path / "file.txt"
    f.write_text("x", encoding="utf-8")
    assert cli_module.main(["scan-root", "add", str(f)]) == 2
    assert cli_module.main(["scan-root", "add", ""]) == 2


def test_discover_python_node_go_and_nested(isolated, tmp_path):
    make_tree(
        tmp_path,
        {
            "py/pyproject.toml": "[project]\n",
            "js/package.json": "{}\n",
            "go/go.mod": "module x\n",
            "outer/pyproject.toml": "",
            "outer/inner/package.json": "{}\n",
        },
    )
    projects = discovery_module.discover_projects([str(tmp_path)])
    by_path = {p["local_path"]: p for p in projects}
    assert by_path[str(tmp_path / "py")]["technologies"] == ["python"]
    assert by_path[str(tmp_path / "js")]["technologies"] == ["node"]
    assert by_path[str(tmp_path / "go")]["technologies"] == ["go"]
    assert str(tmp_path / "outer") in by_path
    assert str(tmp_path / "outer" / "inner") in by_path
    for project in projects:
        assert set(project) == {
            "name",
            "local_path",
            "technologies",
            "markers",
            "discovered_at",
        }


def test_discover_skips_excluded_dirs(isolated, tmp_path):
    make_tree(
        tmp_path,
        {
            "real/pyproject.toml": "",
            "real/node_modules/pkg/package.json": "{}\n",
            "real/.venv/lib/package.json": "{}\n",
            "real/build/out/package.json": "{}\n",
            "real/.git/HEAD": "ref\n",
        },
    )
    projects = discovery_module.discover_projects([str(tmp_path)])
    paths = [p["local_path"] for p in projects]
    assert str(tmp_path / "real") in paths
    assert not any("node_modules" in p for p in paths)
    assert not any(".venv" in p for p in paths)
    assert not any("build" in p for p in paths)


def test_discover_ignores_symlink_escape(isolated, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "go.mod").write_text("module x\n", encoding="utf-8")
    root = tmp_path / "root"
    root.mkdir()
    (root / "pyproject.toml").write_text("", encoding="utf-8")
    os.symlink(str(outside), str(root / "link-out"))
    projects = discovery_module.discover_projects([str(root)])
    paths = [p["local_path"] for p in projects]
    assert str(root) in paths
    assert str(outside) not in paths
    assert not any("link-out" in p for p in paths)


def test_discover_limits_and_dedupes(isolated, tmp_path, monkeypatch):
    for i in range(5):
        d = tmp_path / f"p{i}"
        d.mkdir()
        (d / "package.json").write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(discovery_module, "MAX_PROJECTS", 2)
    projects = discovery_module.discover_projects(
        [str(tmp_path), str(tmp_path)]
    )
    assert len(projects) <= 2
    assert len({p["local_path"] for p in projects}) == len(projects)
    deep = tmp_path
    for i in range(10):
        deep = deep / f"level{i}"
    deep.mkdir(parents=True)
    (deep / "go.mod").write_text("module x\n", encoding="utf-8")
    projects = discovery_module.discover_projects([str(tmp_path)])
    assert all(
        "level9" not in p["local_path"] for p in projects
    )


def _login_state(monkeypatch, tmp_path):
    import sys

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg2"))
    monkeypatch.setattr(sys, "platform", "linux")
    store = {}
    import keyring

    monkeypatch.setattr(
        keyring, "get_password", lambda s, a: store.get((s, a))
    )
    store[("devactive", "uuid-1")] = "secret-1"
    config_module.save_config(
        {
            "api_url": "http://localhost:8000",
            "device": {
                "device_uuid": "uuid-1",
                "username": "u",
            },
            "scan_roots": [],
        }
    )
    return store


def test_sync_posts_metadata_only_and_handles_dupes(
    isolated, tmp_path, monkeypatch, capsys
):
    _login_state(monkeypatch, tmp_path)
    proj = tmp_path / "myapp"
    proj.mkdir()
    (proj / "pyproject.toml").write_text(
        'SECRET = "should-never-upload"\n', encoding="utf-8"
    )
    cli_module.main(["scan-root", "add", str(tmp_path)])
    calls = []

    def fake_request(method, url, **kwargs):
        assert url.endswith("/projects/sync")
        assert kwargs["headers"]["X-Device-UUID"] == "uuid-1"
        assert kwargs["headers"]["X-Device-Secret"] == "secret-1"
        calls.append(kwargs.get("body") or {})
        raise ApiError("server returned 409.", status_code=409)

    monkeypatch.setattr(api_module, "_request", fake_request)
    assert cli_module.main(["sync"]) == 0
    assert "already known" in capsys.readouterr().out
    assert len(calls) == 1
    assert set(calls[0]) == {
        "name",
        "local_path",
        "technologies",
        "markers",
    }
    assert "should-never-upload" not in json.dumps(calls)


def test_sync_requires_login(isolated, tmp_path, monkeypatch, capsys):
    root = tmp_path / "code"
    root.mkdir()
    cli_module.main(["scan-root", "add", str(root)])
    assert cli_module.main(["sync"]) == 1
    assert "not logged in" in capsys.readouterr().err
