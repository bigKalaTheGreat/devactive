"""Stage 3.5 CLI task commands (mocked HTTP + keyring)."""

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
    import keyring

    monkeypatch.setattr(
        keyring, "get_password", lambda s, a: "secret-1"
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


def test_tasks_lists_pending_and_recent(logged_in, monkeypatch, capsys):
    def fake_request(method, url, **kwargs):
        assert url.endswith("/devices/me/deliveries")
        return [
            {
                "id": 1,
                "status": "pending",
                "title": "Fix bug",
                "managed_project_id": 3,
            },
            {
                "id": 2,
                "status": "delivered",
                "title": "Old task",
                "managed_project_id": 3,
            },
        ]

    monkeypatch.setattr(api_module, "_request", fake_request)
    assert cli_module.main(["tasks"]) == 0
    out = capsys.readouterr().out
    assert "#1 [pending] Fix bug (project #3)" in out
    assert "#2 [delivered] Old task (project #3)" in out


def test_tasks_poll_claims_and_shows_instructions(
    logged_in, monkeypatch, capsys
):
    calls = []

    def fake_request(method, url, **kwargs):
        if url.endswith("/devices/me/deliveries"):
            return [
                {
                    "id": 5,
                    "status": "pending",
                    "title": "Add feature",
                    "managed_project_id": 3,
                },
                {
                    "id": 6,
                    "status": "claimed",
                    "title": "Taken",
                    "managed_project_id": 3,
                },
            ]
        if url.endswith("/devices/me/deliveries/5/claim"):
            calls.append(url)
            return {
                "id": 5,
                "status": "claimed",
                "title": "Add feature",
                "description": "Implement X without running anything.",
                "managed_project_id": 3,
            }
        if url.endswith("/devices/me/deliveries/5/delivered"):
            calls.append(url)
            return {
                "id": 5,
                "status": "delivered",
                "title": "Add feature",
                "description": "Implement X without running anything.",
                "managed_project_id": 3,
            }
        if url.endswith("/devices/me/deliveries/6"):
            assert method == "GET"
            return {
                "id": 6,
                "status": "claimed",
                "title": "Taken",
                "description": "Finish the taken task.",
                "managed_project_id": 3,
            }
        if url.endswith("/devices/me/deliveries/6/delivered"):
            calls.append(url)
            return {
                "id": 6,
                "status": "delivered",
                "title": "Taken",
                "description": "Finish the taken task.",
                "managed_project_id": 3,
            }
        raise AssertionError(f"unexpected {method} {url}")

    monkeypatch.setattr(api_module, "_request", fake_request)
    assert cli_module.main(["tasks", "poll"]) == 0
    out = capsys.readouterr().out
    assert "claimed 1 task(s)" in out
    assert "acknowledged 2 task(s)" in out
    assert "Implement X without running anything." in out
    assert "Finish the taken task." in out
    assert len(calls) == 3


def test_tasks_poll_tolerates_claim_conflict(
    logged_in, monkeypatch, capsys
):
    def fake_request(method, url, **kwargs):
        if url.endswith("/devices/me/deliveries"):
            return [{"id": 5, "status": "pending"}]
        raise ApiError("server returned 409.", status_code=409)

    monkeypatch.setattr(api_module, "_request", fake_request)
    assert cli_module.main(["tasks", "poll"]) == 0
    assert "claimed 0 task(s)" in capsys.readouterr().out


def test_tasks_status_shows_details(logged_in, monkeypatch, capsys):
    def fake_request(method, url, **kwargs):
        assert url.endswith("/devices/me/deliveries/5")
        return {
            "id": 5,
            "status": "claimed",
            "title": "Add feature",
            "description": "Steps to take.",
            "managed_project_id": 3,
            "expires_at": "2030-01-01T00:00:00+00:00",
        }

    monkeypatch.setattr(api_module, "_request", fake_request)
    assert cli_module.main(["tasks", "status", "5"]) == 0
    out = capsys.readouterr().out
    assert "Steps to take." in out
    assert "2030-01-01" in out
    assert cli_module.main(["tasks", "status", "abc"]) == 2
