"""Stage 3.5.1 CLI acknowledgement recovery (mocked HTTP + keyring)."""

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


def test_tasks_ack_after_claim(logged_in, monkeypatch, capsys):
    calls = []

    def fake_request(method, url, **kwargs):
        if url.endswith("/devices/me/deliveries/5") and method == "GET":
            return {
                "id": 5,
                "status": "claimed",
                "title": "Add feature",
                "description": "Do X.",
                "managed_project_id": 3,
            }
        if url.endswith("/devices/me/deliveries/5/delivered"):
            calls.append(url)
            return {"id": 5, "status": "delivered"}
        raise AssertionError(f"unexpected {method} {url}")

    monkeypatch.setattr(api_module, "_request", fake_request)
    assert cli_module.main(["tasks", "ack", "5"]) == 0
    out = capsys.readouterr().out
    assert "Do X." in out
    assert "acknowledged #5." in out
    assert len(calls) == 1


def test_tasks_ack_already_delivered_is_safe(
    logged_in, monkeypatch, capsys
):
    def fake_request(method, url, **kwargs):
        assert url.endswith("/devices/me/deliveries/5")
        return {"id": 5, "status": "delivered", "description": "Do X."}

    monkeypatch.setattr(api_module, "_request", fake_request)
    assert cli_module.main(["tasks", "ack", "5"]) == 0
    assert "already acknowledged" in capsys.readouterr().out


def test_tasks_ack_refuses_cancelled(logged_in, monkeypatch, capsys):
    def fake_request(method, url, **kwargs):
        assert url.endswith("/devices/me/deliveries/7")
        return {
            "id": 7,
            "status": "cancelled",
            "cancel_reason": "no longer needed",
            "description": "Do Y.",
        }

    monkeypatch.setattr(api_module, "_request", fake_request)
    assert cli_module.main(["tasks", "ack", "7"]) == 1
    err = capsys.readouterr().err
    assert "cancelled" in err
    assert cli_module.main(["tasks", "ack", "abc"]) == 2


def test_tasks_poll_preserves_claim_when_ack_fails(
    logged_in, monkeypatch, capsys
):
    def fake_request(method, url, **kwargs):
        if url.endswith("/devices/me/deliveries"):
            return [{"id": 9, "status": "pending"}]
        if url.endswith("/devices/me/deliveries/9/claim"):
            return {
                "id": 9,
                "status": "claimed",
                "description": "Read me first.",
            }
        if url.endswith("/devices/me/deliveries/9/delivered"):
            raise ApiError("server returned 400: expired.", status_code=400)
        raise AssertionError(f"unexpected {method} {url}")

    monkeypatch.setattr(api_module, "_request", fake_request)
    assert cli_module.main(["tasks", "poll"]) == 1
    out = capsys.readouterr().out
    # Instructions were still presented before the failed ack.
    assert "Read me first." in out
    assert "claim is preserved" in out
    assert "claimed 1 task(s)" in out
