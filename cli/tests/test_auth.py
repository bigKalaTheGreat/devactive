"""Stage 3.2 CLI login/logout tests (fully mocked).

Network is faked at ``devactive.api._request``; the OS keyring is
faked with an in-memory dict. No external services involved.
"""

import pytest

from devactive import api as api_module
from devactive import cli as cli_module
from devactive import config as config_module
from devactive.api import ApiError
from devactive.credentials import CredentialStorageError


@pytest.fixture()
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    import sys

    monkeypatch.setattr(sys, "platform", "linux")
    store = {}

    def fake_set(service, account, secret):
        store[(service, account)] = secret

    def fake_get(service, account):
        return store.get((service, account))

    def fake_delete(service, account):
        store.pop((service, account), None)

    import keyring

    monkeypatch.setattr(keyring, "set_password", fake_set)
    monkeypatch.setattr(keyring, "get_password", fake_get)
    monkeypatch.setattr(keyring, "delete_password", fake_delete)
    return store


def fake_responses(monkeypatch, mapping):
    def fake_request(method, url, **kwargs):
        for key, value in mapping.items():
            if url.endswith(key):
                if isinstance(value, Exception):
                    raise value
                return value
        raise AssertionError(f"unexpected API call: {method} {url}")

    monkeypatch.setattr(api_module, "_request", fake_request)


def login_inputs(monkeypatch, username="user@test.com", password="pw"):
    monkeypatch.setattr("builtins.input", lambda *a: username)
    import getpass

    monkeypatch.setattr(getpass, "getpass", lambda *a: password)


def test_login_registers_device_and_stores_secret(
    isolated, monkeypatch, capsys
):
    login_inputs(monkeypatch)
    fake_responses(
        monkeypatch,
        {
            "/auth/login": {"access_token": "jwt", "token_type": "bearer"},
            "/devices": {
                "device_uuid": "uuid-1",
                "device_secret": "secret-1",
            },
        },
    )
    assert cli_module.main(["login"]) == 0
    out = capsys.readouterr().out
    assert "jwt" not in out
    assert "secret-1" not in out
    import json

    data = json.loads(
        config_module.config_path().read_text(encoding="utf-8")
    )
    assert data["device"]["device_uuid"] == "uuid-1"
    assert "device_secret" not in str(data)
    assert isolated[("devactive", "uuid-1")] == "secret-1"


def test_login_rejects_bad_credentials(isolated, monkeypatch, capsys):
    login_inputs(monkeypatch)
    fake_responses(
        monkeypatch, {"/auth/login": ApiError("server returned 401.")}
    )
    assert cli_module.main(["login"]) == 1
    assert "secret" not in str(isolated)
    assert config_module.config_path().is_file() is False


def test_login_handles_network_errors(isolated, monkeypatch, capsys):
    login_inputs(monkeypatch)
    fake_responses(
        monkeypatch, {"/auth/login": ApiError("cannot reach x.")}
    )
    assert cli_module.main(["login"]) == 1
    assert "cannot reach" in capsys.readouterr().err


def test_status_and_logout_cycle(isolated, monkeypatch, capsys):
    login_inputs(monkeypatch)
    fake_responses(
        monkeypatch,
        {
            "/auth/login": {"access_token": "jwt", "token_type": "bearer"},
            "/devices": {
                "device_uuid": "uuid-9",
                "device_secret": "secret-9",
            },
            "/devices/me/revoke": {"status": "revoked"},
        },
    )
    assert cli_module.main(["login"]) == 0
    assert cli_module.main(["status"]) == 0
    status_out = capsys.readouterr().out
    assert "uuid-9" in status_out
    assert "secret-9" not in status_out
    assert "jwt" not in status_out

    assert cli_module.main(["logout"]) == 0
    logout_out = capsys.readouterr().out
    assert "revoked on server" in logout_out
    assert ("devactive", "uuid-9") not in isolated
    import json

    data = json.loads(
        config_module.config_path().read_text(encoding="utf-8")
    )
    assert data["device"] is None
    assert cli_module.main(["status"]) == 1


def test_logout_without_server_still_cleans_up(
    isolated, monkeypatch, capsys
):
    login_inputs(monkeypatch)
    fake_responses(
        monkeypatch,
        {
            "/auth/login": {"access_token": "jwt", "token_type": "bearer"},
            "/devices": {"device_uuid": "u", "device_secret": "s"},
            "/devices/me/revoke": ApiError("cannot reach x."),
        },
    )
    assert cli_module.main(["login"]) == 0
    assert cli_module.main(["logout"]) == 0
    out = capsys.readouterr().out
    assert "could not be confirmed" in out
    assert ("devactive", "u") not in isolated


def test_login_fails_without_credential_backend(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    import sys

    monkeypatch.setattr(sys, "platform", "linux")
    login_inputs(monkeypatch)
    fake_responses(
        monkeypatch,
        {
            "/auth/login": {"access_token": "jwt", "token_type": "bearer"},
            "/devices": {"device_uuid": "u2", "device_secret": "s2"},
        },
    )
    import keyring.errors

    def no_backend(*args, **kwargs):
        raise keyring.errors.NoKeyringError("no backend")

    import keyring

    monkeypatch.setattr(keyring, "set_password", no_backend)
    assert cli_module.main(["login"]) == 1
    assert "plaintext" in capsys.readouterr().err
    import json

    path = config_module.config_path()
    if path.is_file():
        assert "s2" not in path.read_text(encoding="utf-8")
