"""OS credential storage for CLI secrets (keyring, fail-safe).

Secrets live in the OS keyring — Secret Service on Linux,
Keychain on macOS, Credential Manager on Windows — never in the
config file. If no secure backend is available this module raises
instead of falling back to plaintext.
"""

from __future__ import annotations

SERVICE_NAME = "devactive"


class CredentialStorageError(Exception):
    """Secure storage is unavailable; explains how to resolve it."""


def _keyring():
    try:
        import keyring
        import keyring.errors
    except ImportError as exc:
        raise CredentialStorageError(
            "No credential storage library is installed. Install the "
            "CLI with its dependencies (`pip install -e ./cli`) and "
            "ensure a keyring backend exists for your OS."
        ) from exc
    return keyring


def store_secret(device_uuid: str, secret: str) -> None:
    keyring = _keyring()
    try:
        keyring.set_password(SERVICE_NAME, device_uuid, secret)
    except keyring.errors.KeyringError as exc:
        raise CredentialStorageError(
            "No secure credential storage is available on this "
            "machine (no keyring backend). On Linux install a Secret "
            "Service provider such as gnome-keyring and log in; on "
            "macOS and Windows the system keychain is used "
            "automatically. Refusing to store the secret in "
            "plaintext."
        ) from exc


def get_secret(device_uuid: str) -> str | None:
    keyring = _keyring()
    try:
        return keyring.get_password(SERVICE_NAME, device_uuid)
    except keyring.errors.KeyringError as exc:
        raise CredentialStorageError(
            "Credential storage is unavailable; cannot read the "
            "stored device secret."
        ) from exc


def delete_secret(device_uuid: str) -> None:
    keyring = _keyring()
    try:
        keyring.delete_password(SERVICE_NAME, device_uuid)
    except keyring.errors.PasswordDeleteError:
        pass  # Already gone: the desired end state.
    except keyring.errors.KeyringError as exc:
        raise CredentialStorageError(
            "Credential storage is unavailable; the local secret "
            "may still exist in your keyring — remove the "
            f"'{SERVICE_NAME}' entry for this device manually."
        ) from exc
