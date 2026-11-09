"""Configuration management for the DevActive CLI.

Cross-platform config directory (never inside a project directory):
- Linux:   $XDG_CONFIG_HOME/devactive  (fallback ~/.config/devactive)
- macOS:   ~/Library/Application Support/devactive
- Windows: %APPDATA%/devactive         (fallback ~/.config/devactive)

The config file is created with restrictive permissions on POSIX
(mode 0o600) because later stages will store device credentials
alongside it. ``config show`` always masks secret-shaped values.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

CONFIG_DIR_NAME = "devactive"
CONFIG_FILE_NAME = "config.json"
DEFAULT_API_URL = "http://localhost:8000"

# Keys whose values are never printed in full by ``config show``.
SECRET_KEYS = ("device_secret", "token", "api_key")


def config_dir() -> Path:
    """Return the OS-appropriate config directory (uncreated)."""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        return Path(base) / CONFIG_DIR_NAME
    if sys.platform == "darwin":
        return (
            Path(os.path.expanduser("~"))
            / "Library"
            / "Application Support"
            / CONFIG_DIR_NAME
        )
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config"
    )
    return Path(xdg) / CONFIG_DIR_NAME


def config_path() -> Path:
    return config_dir() / CONFIG_FILE_NAME


def default_config() -> dict:
    """Fresh config with room for future device credentials."""
    return {
        "api_url": DEFAULT_API_URL,
        "device": None,
        "scan_roots": [],
    }


def validate_api_url(raw: str) -> str:
    """Validate an API URL, returning its normalized form."""
    cleaned = (raw or "").strip()
    if not cleaned:
        raise ValueError("API URL must not be empty.")
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(
            "API URL must start with http:// or https://."
        )
    if not parsed.hostname:
        raise ValueError("API URL must include a host name.")
    return cleaned


def load_config() -> dict:
    """Load config from disk, falling back to defaults when absent."""
    path = config_path()
    if not path.is_file():
        return default_config()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(
            f"Configuration at {path} is unreadable: {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise ValueError(f"Configuration at {path} is invalid.")
    merged = default_config()
    merged.update(data)
    return merged


def save_config(data: dict) -> Path:
    """Write config, creating the directory safely (POSIX 0o700/0o600)."""
    directory = config_dir()
    directory.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        try:
            os.chmod(directory, 0o700)
        except OSError:
            pass
    path = config_path()
    path.write_text(
        json.dumps(data, indent=2) + "\n", encoding="utf-8"
    )
    if os.name == "posix":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return path


def mask_secrets(data: dict) -> dict:
    """Copy of config with secret-shaped values masked for display."""
    masked = dict(data)
    for key in SECRET_KEYS:
        if masked.get(key):
            masked[key] = "***"
    device = masked.get("device")
    if isinstance(device, dict):
        device = dict(device)
        for key in SECRET_KEYS:
            if device.get(key):
                device[key] = "***"
        masked["device"] = device
    return masked
