"""Stage 3.4 CLI project commands (mocked HTTP + keyring)."""

import pytest

from devactive import api as api_module
from devactive import cli as cli_module
from devactive import config as config_module
from devactive.api import ApiError


@pytest.fixture()
def logged_in(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    import sys

    monkeypatch.setattr(sys, "platform", "linux")
    store = {("devactive", "uuid-1"): "secret-1"}
    import keyring

    monkeypatch.setattr(
        keyring, "get_password", lambda s, a: store.get((s, a))
    )
    config_module.save_config(
        {
            "api_url": "http://localhost:8000",
            "device": {
                "device_uuid": "uuid-1",
                "username": "owner@test.com",
            },
            "scan_roots": [],
        }
    )
    return store


def test_projects_list_shows_status(logged_in, monkeypatch, capsys):
    def fake_request(method, url, **kwargs):
        assert url.endswith("/devices/me/projects")
        assert kwargs["headers"]["X-Device-UUID"] == "uuid-1"
        assert "Authorization" not in kwargs["headers"]
        return [
            {
                "id": 7,
                "name": "myapp",
                "device_uuid": "uuid-1",
                "local_path": "/home/u/myapp",
                "status": "discovered",
            }
        ]

    monkeypatch.setattr(api_module, "_request", fake_request)
    assert cli_module.main(["projects"]) == 0
    out = capsys.readouterr().out
    assert "#7 myapp [discovered] (device uuid-1)" in out


def test_projects_list_explicit_subcommand(logged_in, monkeypatch, capsys):
    def fake_request(method, url, **kwargs):
        return []

    monkeypatch.setattr(api_module, "_request", fake_request)
    assert cli_module.main(["projects", "list"]) == 0
    assert "no synchronized projects" in capsys.readouterr().out


def test_authorize_uses_owner_jwt_not_device_secret(
    logged_in, monkeypatch, capsys
):
    import getpass

    monkeypatch.setattr(getpass, "getpass", lambda *a: "pw")
    seen = {}

    def fake_request(method, url, **kwargs):
        seen.update(kwargs.get("headers", {}))
        if url.endswith("/auth/login"):
            return {"access_token": "owner-jwt", "token_type": "bearer"}
        assert url.endswith("/projects/7/authorize")
        assert kwargs["headers"]["Authorization"] == "Bearer owner-jwt"
        assert "X-Device-Secret" not in kwargs["headers"]
        return {"id": 7, "status": "authorized"}

    monkeypatch.setattr(api_module, "_request", fake_request)
    assert cli_module.main(["projects", "authorize", "7"]) == 0
    out = capsys.readouterr().out
    assert "project #7 authorized (status: authorized)" in out
    assert "owner-jwt" not in out
    import json

    saved = json.loads(
        config_module.config_path().read_text(encoding="utf-8")
    )
    assert saved["device"]["device_uuid"] == "uuid-1"
    assert "owner-jwt" not in json.dumps(saved)


def test_revoke_and_bad_id(logged_in, monkeypatch, capsys):
    import getpass

    monkeypatch.setattr(getpass, "getpass", lambda *a: "pw")

    def fake_request(method, url, **kwargs):
        if url.endswith("/auth/login"):
            return {"access_token": "jwt", "token_type": "bearer"}
        assert url.endswith("/projects/9/revoke")
        return {"id": 9, "status": "revoked"}

    monkeypatch.setattr(api_module, "_request", fake_request)
    assert cli_module.main(["projects", "revoke", "9"]) == 0
    assert "project #9 revoked" in capsys.readouterr().out
    assert cli_module.main(["projects", "authorize", "abc"]) == 2


def test_projects_requires_login(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg2"))
    import sys

    monkeypatch.setattr(sys, "platform", "linux")
    assert cli_module.main(["projects"]) == 1
    assert "not logged in" in capsys.readouterr().err
