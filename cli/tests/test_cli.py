"""Stage 3.1 CLI tests: commands, config, validation, paths.

Isolated: every test redirects the config location to a temporary
directory. No network, no external services, no AI providers.
"""

import json
import os
import stat
import sys

import pytest

from devactive import __version__
from devactive import cli as cli_module
from devactive import config as config_module


@pytest.fixture()
def isolated_config(tmp_path, monkeypatch):
    """Point all config locations at a temporary directory."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "name", "posix")
    return tmp_path


def test_version_flag(capsys):
    assert cli_module.main(["--version"]) == 0
    out = capsys.readouterr().out
    assert __version__ in out


def test_help_lists_config(capsys):
    assert cli_module.main(["--help"]) == 0
    out = capsys.readouterr().out
    assert "config" in out


def test_no_args_prints_help(capsys):
    assert cli_module.main([]) == 0
    out = capsys.readouterr().out
    assert "usage" in out.lower()


def test_config_init_creates_file(isolated_config, capsys):
    assert cli_module.main(["config", "init"]) == 0
    path = config_module.config_path()
    assert path.is_file()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["api_url"] == config_module.DEFAULT_API_URL
    assert data["device"] is None
    assert "wrote" in capsys.readouterr().out


def test_config_init_accepts_api_url(isolated_config):
    assert (
        cli_module.main(
            ["config", "init", "--api-url", "https://api.example.com"]
        )
        == 0
    )
    data = json.loads(
        config_module.config_path().read_text(encoding="utf-8")
    )
    assert data["api_url"] == "https://api.example.com"


def test_config_set_api_url_persists(isolated_config):
    assert cli_module.main(["config", "init"]) == 0
    assert (
        cli_module.main(
            ["config", "set", "api-url", "https://cloud.example.com/"]
        )
        == 0
    )
    data = json.loads(
        config_module.config_path().read_text(encoding="utf-8")
    )
    assert data["api_url"] == "https://cloud.example.com/"


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "not-a-url",
        "ftp://files.example.com",
        "http://",
        "://missing-scheme.com",
    ],
)
def test_config_rejects_bad_api_urls(isolated_config, bad, capsys):
    assert cli_module.main(["config", "set", "api-url", bad]) == 2
    assert "error" in capsys.readouterr().err.lower()
    assert not config_module.config_path().is_file()


def test_config_show_missing_reports_defaults(isolated_config, capsys):
    assert cli_module.main(["config", "show"]) == 0
    out = capsys.readouterr().out
    assert "no config file yet" in out
    assert config_module.DEFAULT_API_URL in out


def test_config_show_masks_secrets(isolated_config, capsys):
    config_module.save_config(
        {
            "api_url": config_module.DEFAULT_API_URL,
            "device": {
                "device_uuid": "abc123",
                "device_secret": "super-secret-value",
            },
        }
    )
    assert cli_module.main(["config", "show"]) == 0
    out = capsys.readouterr().out
    assert "super-secret-value" not in out
    assert "***" in out
    assert "abc123" in out


def test_posix_permissions_restricted(isolated_config):
    if os.name != "posix":
        pytest.skip("POSIX-only permission check")
    cli_module.main(["config", "init"])
    mode = stat.S_IMODE(
        config_module.config_path().stat().st_mode
    )
    assert mode == 0o600
    dir_mode = stat.S_IMODE(
        config_module.config_dir().stat().st_mode
    )
    assert dir_mode == 0o700


def test_linux_config_path_uses_xdg(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "custom"))
    assert (
        config_module.config_dir()
        == tmp_path / "custom" / "devactive"
    )


def test_macos_config_path(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert (
        config_module.config_dir()
        == tmp_path
        / "Library"
        / "Application Support"
        / "devactive"
    )


def test_windows_config_path(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    assert (
        config_module.config_dir() == tmp_path / "appdata" / "devactive"
    )
