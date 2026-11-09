"""DevActive command-line interface (Stage 3.1 foundation).

Minimal, extensible command surface: top-level flags plus a
``config`` group. Authentication, discovery, tasks, and execution
belong to later stages and are intentionally absent.
"""

from __future__ import annotations

import argparse
import sys

from devactive import __version__
from devactive.api import (
    ApiError,
    login as api_login,
    register_device as api_register_device,
    revoke_self as api_revoke_self,
)
from devactive.config import (
    config_path,
    load_config,
    mask_secrets,
    save_config,
    validate_api_url,
)
from devactive.credentials import (
    CredentialStorageError,
    delete_secret,
    get_secret,
    store_secret,
)
from devactive.discovery import discover_projects


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="devactive",
        description="DevActive cross-platform command-line interface.",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    subparsers = parser.add_subparsers(dest="command")

    config_parser = subparsers.add_parser(
        "config", help="Manage CLI configuration."
    )
    config_sub = config_parser.add_subparsers(dest="config_command")

    init_parser = config_sub.add_parser(
        "init", help="Create the config file with defaults."
    )
    init_parser.add_argument(
        "--api-url", default=None, help="API base URL to store."
    )

    config_sub.add_parser("show", help="Show current configuration.")

    set_parser = config_sub.add_parser(
        "set", help="Set a configuration value."
    )
    set_sub = set_parser.add_subparsers(dest="set_key")
    api_url_parser = set_sub.add_parser(
        "api-url", help="Set the API base URL."
    )
    api_url_parser.add_argument("value", help="API base URL.")

    subparsers.add_parser(
        "login", help="Log in and register this computer."
    )
    subparsers.add_parser(
        "status", help="Show login and device status."
    )
    subparsers.add_parser(
        "logout", help="Revoke this device and clear credentials."
    )
    scan_parser = subparsers.add_parser(
        "scan-root", help="Manage permitted scan directories."
    )
    scan_sub = scan_parser.add_subparsers(dest="scan_command")
    scan_add = scan_sub.add_parser(
        "add", help="Add a permitted scan directory."
    )
    scan_add.add_argument("directory", help="Directory to scan.")
    scan_sub.add_parser("list", help="List scan directories.")
    scan_remove = scan_sub.add_parser(
        "remove", help="Remove a scan directory."
    )
    scan_remove.add_argument("directory", help="Directory to remove.")
    subparsers.add_parser(
        "discover", help="Discover projects in scan directories."
    )
    subparsers.add_parser(
        "sync", help="Discover projects and sync metadata to cloud."
    )
    projects_parser = subparsers.add_parser(
        "projects", help="List and authorize synchronized projects."
    )
    projects_sub = projects_parser.add_subparsers(
        dest="projects_command"
    )
    projects_sub.add_parser("list", help="List synchronized projects.")
    auth_parser = projects_sub.add_parser(
        "authorize", help="Authorize a project as its owner."
    )
    auth_parser.add_argument("project_id", help="Project ID.")
    revoke_parser = projects_sub.add_parser(
        "revoke", help="Revoke a project's authorization."
    )
    revoke_parser.add_argument("project_id", help="Project ID.")
    tasks_parser = subparsers.add_parser(
        "tasks", help="Show tasks assigned to this device."
    )
    tasks_sub = tasks_parser.add_subparsers(dest="tasks_command")
    tasks_sub.add_parser(
        "poll", help="Claim pending tasks assigned to this device."
    )
    tasks_status = tasks_sub.add_parser(
        "status", help="Inspect one assigned task."
    )
    tasks_status.add_argument("task_id", help="Delivery ID.")
    tasks_ack = tasks_sub.add_parser(
        "ack", help="Acknowledge a claimed task after reading it."
    )
    tasks_ack.add_argument("task_id", help="Delivery ID.")
    return parser


def cmd_config_init(api_url: str | None) -> int:
    data = load_config()
    if api_url is not None:
        try:
            data["api_url"] = validate_api_url(api_url)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    path = save_config(data)
    print(f"wrote {path}")
    return 0


def cmd_config_show() -> int:
    try:
        data = load_config()
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if not config_path().is_file():
        print(
            "no config file yet; showing defaults "
            "(run `devactive config init`)."
        )
    import json

    print(json.dumps(mask_secrets(data), indent=2))
    return 0


def cmd_config_set_api_url(value: str) -> int:
    try:
        normalized = validate_api_url(value)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    data = load_config()
    data["api_url"] = normalized
    path = save_config(data)
    print(f"set api-url (stored in {path})")
    return 0


def cmd_login() -> int:
    import getpass
    import platform as platform_module
    import socket

    config = load_config()
    api_url = config.get("api_url", "")
    try:
        username = input("email or username: ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\nlogin cancelled.")
        return 1
    if not username:
        print("error: username must not be empty.", file=sys.stderr)
        return 2
    try:
        password = getpass.getpass("password: ")
    except (EOFError, KeyboardInterrupt):
        print("\nlogin cancelled.")
        return 1
    if not password:
        print("error: password must not be empty.", file=sys.stderr)
        return 2
    try:
        token = api_login(api_url, username, password)
    except ApiError as exc:
        print(f"login failed: {exc}", file=sys.stderr)
        return 1
    try:
        device = api_register_device(
            api_url,
            token,
            platform=platform_module.system() or "unknown",
            hostname_label=socket.gethostname() or "unknown",
        )
    except ApiError as exc:
        print(f"device registration failed: {exc}", file=sys.stderr)
        return 1
    device_uuid = str(device.get("device_uuid") or "")
    device_secret = str(device.get("device_secret") or "")
    if not device_uuid or not device_secret:
        print(
            "device registration failed: invalid server response.",
            file=sys.stderr,
        )
        return 1
    try:
        store_secret(device_uuid, device_secret)
    except CredentialStorageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    config["device"] = {
        "device_uuid": device_uuid,
        "username": username,
    }
    save_config(config)
    print(f"logged in as {username}; device {device_uuid} registered.")
    return 0


def cmd_status() -> int:
    config = load_config()
    device = config.get("device") or {}
    device_uuid = device.get("device_uuid")
    if not device_uuid:
        print("not logged in (run `devactive login`).")
        return 1
    print(f"api: {config.get('api_url')}")
    print(f"user: {device.get('username')}")
    print(f"device: {device_uuid}")
    try:
        stored = get_secret(device_uuid)
    except CredentialStorageError as exc:
        print(f"credential storage unavailable: {exc}")
        return 1
    if not stored:
        print("warning: no device secret stored for this device.")
        return 1
    print("device secret: stored")
    return 0


def cmd_logout() -> int:
    config = load_config()
    device = config.get("device") or {}
    device_uuid = device.get("device_uuid")
    if not device_uuid:
        print("not logged in.")
        return 0
    try:
        secret = get_secret(device_uuid)
    except CredentialStorageError as exc:
        print(f"credential storage unavailable: {exc}")
        secret = None
    if secret:
        try:
            api_revoke_self(
                config.get("api_url", ""), device_uuid, secret
            )
            print("device revoked on server.")
        except ApiError as exc:
            print(
                "warning: remote revocation could not be confirmed "
                f"({exc}). Clearing local credentials anyway.",
            )
    else:
        print("warning: no local device secret; cannot revoke remotely.")
    try:
        delete_secret(device_uuid)
    except CredentialStorageError as exc:
        print(f"warning: {exc}")
    config["device"] = None
    save_config(config)
    print("logged out; local credentials cleared.")
    return 0


def _resolve_scan_root(raw: str) -> str:
    """Validate a user-supplied scan directory, returning its real path."""
    import os

    expanded = os.path.expanduser((raw or "").strip())
    if not expanded:
        raise ValueError("scan directory must not be empty.")
    if not os.path.isdir(expanded):
        raise ValueError(f"not a directory: {raw}")
    if not os.access(expanded, os.R_OK | os.X_OK):
        raise ValueError(f"directory is not accessible: {raw}")
    try:
        return os.path.realpath(expanded)
    except OSError as exc:
        raise ValueError(f"cannot resolve directory: {exc}") from exc


def cmd_scan_root(action: str, directory: str | None) -> int:
    config = load_config()
    roots = [str(r) for r in (config.get("scan_roots") or [])]
    if action == "list":
        if not roots:
            print("no scan directories configured.")
        for root in roots:
            print(root)
        return 0
    assert directory is not None
    try:
        resolved = _resolve_scan_root(directory)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if action == "add":
        if resolved in roots:
            print(f"error: already a scan directory: {resolved}",
                  file=sys.stderr)
            return 1
        roots.append(resolved)
        config["scan_roots"] = sorted(roots)
        save_config(config)
        print(f"added scan directory: {resolved}")
        return 0
    if action == "remove":
        if resolved not in roots:
            print(f"error: not a scan directory: {resolved}",
                  file=sys.stderr)
            return 1
        roots.remove(resolved)
        config["scan_roots"] = sorted(roots)
        save_config(config)
        print(f"removed scan directory: {resolved}")
        return 0
    return 2


def cmd_discover() -> int:
    import json

    config = load_config()
    roots = [str(r) for r in (config.get("scan_roots") or [])]
    if not roots:
        print("no scan directories configured "
              "(run `devactive scan-root add <dir>`).")
        return 1
    projects = discover_projects(roots)
    print(json.dumps(projects, indent=2))
    print(f"discovered {len(projects)} project(s).")
    return 0


def _logged_in_device(config: dict):
    device = config.get("device") or {}
    device_uuid = device.get("device_uuid")
    if not device_uuid:
        return None, None
    try:
        secret = get_secret(device_uuid)
    except CredentialStorageError:
        return device_uuid, None
    return device_uuid, secret


def cmd_sync() -> int:
    from devactive.api import sync_project as api_sync_project

    config = load_config()
    roots = [str(r) for r in (config.get("scan_roots") or [])]
    if not roots:
        print("no scan directories configured "
              "(run `devactive scan-root add <dir>`).")
        return 1
    device_uuid, secret = _logged_in_device(config)
    if not device_uuid or not secret:
        print("error: not logged in (run `devactive login`).",
              file=sys.stderr)
        return 1
    created, skipped, failed = 0, 0, 0
    for project in discover_projects(roots):
        try:
            api_sync_project(
                config.get("api_url", ""),
                device_uuid,
                secret,
                project,
            )
            created += 1
        except ApiError as exc:
            if exc.status_code == 409:
                skipped += 1
            else:
                failed += 1
                print(f"warning: sync failed for "
                      f"{project['local_path']}: {exc}")
    print(f"synced {created} new, {skipped} already known, "
          f"{failed} failed.")
    return 1 if failed else 0


def cmd_projects_list() -> int:
    from devactive.api import (
        list_device_projects as api_list_projects,
    )

    config = load_config()
    device_uuid, secret = _logged_in_device(config)
    if not device_uuid or not secret:
        print("error: not logged in (run `devactive login`).",
              file=sys.stderr)
        return 1
    try:
        projects = api_list_projects(
            config.get("api_url", ""), device_uuid, secret
        )
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if not projects:
        print("no synchronized projects for this device.")
        return 0
    for project in projects:
        print(
            f"#{project.get('id')} {project.get('name')} "
            f"[{project.get('status')}] "
            f"(device {project.get('device_uuid')})"
        )
    return 0


def _owner_token(config: dict) -> str | None:
    """Authenticate the owner for one operation; JWT stays in memory."""
    import getpass

    from devactive.api import login as api_login

    device = config.get("device") or {}
    username = device.get("username") or ""
    if not username:
        print("error: not logged in (run `devactive login`).",
              file=sys.stderr)
        return None
    try:
        password = getpass.getpass(f"password for {username}: ")
    except (EOFError, KeyboardInterrupt):
        print("\ncancelled.")
        return None
    try:
        return api_login(config.get("api_url", ""), username, password)
    except ApiError as exc:
        print(f"error: owner authentication failed: {exc}",
              file=sys.stderr)
        return None


def cmd_projects_authorize(project_id: str, revoke: bool = False) -> int:
    from devactive.api import (
        authorize_project as api_authorize,
        revoke_project as api_revoke,
    )

    try:
        pid = int(project_id)
    except ValueError:
        print(f"error: invalid project ID: {project_id}",
              file=sys.stderr)
        return 2
    config = load_config()
    token = _owner_token(config)
    if token is None:
        return 1
    action = api_revoke if revoke else api_authorize
    try:
        result = action(config.get("api_url", ""), token, pid)
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    verb = "revoked" if revoke else "authorized"
    print(f"project #{result.get('id')} {verb} "
          f"(status: {result.get('status')}).")
    return 0


def _require_device(config: dict):
    device_uuid, secret = _logged_in_device(config)
    if not device_uuid or not secret:
        print("error: not logged in (run `devactive login`).",
              file=sys.stderr)
        return None
    return device_uuid, secret


def _show_delivery(item: dict) -> None:
    print(
        f"#{item.get('id')} [{item.get('status')}] "
        f"{item.get('title') or '(untitled task)'} "
        f"(project #{item.get('managed_project_id')})"
    )


def cmd_tasks_list() -> int:
    from devactive.api import (
        list_my_deliveries as api_list_deliveries,
    )

    config = load_config()
    creds = _require_device(config)
    if creds is None:
        return 1
    device_uuid, secret = creds
    try:
        items = api_list_deliveries(
            config.get("api_url", ""), device_uuid, secret
        )
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    live = [i for i in items if i.get("status") in ("pending", "claimed")]
    recent = [i for i in items if i.get("status") not in ("pending", "claimed")]
    if not items:
        print("no tasks assigned to this device.")
        return 0
    for item in live:
        _show_delivery(item)
    for item in recent[:10]:
        _show_delivery(item)
    return 0


def _present_instructions(item: dict) -> None:
    """Display a delivery only from an already-fetched payload."""
    _show_delivery(item)
    print(f"instructions: {item.get('description') or '(none)'}")


def _try_ack(
    api_url: str, device_uuid: str, secret: str, delivery_id: int
) -> tuple[bool, str | None]:
    """Ack one displayed delivery. Returns (ok, warning)."""
    from devactive.api import ack_delivered as api_ack

    try:
        api_ack(api_url, device_uuid, secret, delivery_id)
    except ApiError as exc:
        if exc.status_code == 409 and "already delivered" in str(exc).lower():
            return True, None
        return False, str(exc)
    return True, None


def cmd_tasks_poll() -> int:
    from devactive.api import (
        claim_delivery as api_claim,
        get_delivery as api_get_delivery,
    )
    from devactive.api import (
        list_my_deliveries as api_list_deliveries,
    )

    config = load_config()
    creds = _require_device(config)
    if creds is None:
        return 1
    device_uuid, secret = creds
    api_url = config.get("api_url", "")
    try:
        items = api_list_deliveries(api_url, device_uuid, secret)
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    claimed = 0
    acked = 0
    ack_failed: list[int] = []
    claimed_ids: set[int] = set()
    for item in items:
        if item.get("status") != "pending":
            continue
        try:
            delivery_id = int(item["id"])
        except (KeyError, TypeError, ValueError):
            continue
        try:
            result = api_claim(api_url, device_uuid, secret, delivery_id)
        except ApiError as exc:
            print(f"warning: claim #{item.get('id')} failed: {exc}")
            continue
        claimed += 1
        claimed_ids.add(delivery_id)
        _present_instructions(result)
        ok, warning = _try_ack(api_url, device_uuid, secret, delivery_id)
        if ok:
            acked += 1
            print(f"acknowledged #{delivery_id}.")
        else:
            ack_failed.append(delivery_id)
            print(
                f"warning: acknowledged receipt of #{delivery_id} "
                f"failed ({warning}). The claim is preserved; retry "
                f"with `devactive tasks ack {delivery_id}`."
            )
    # Crash recovery: re-display deliveries claimed earlier but never
    # acknowledged, then acknowledge them now that instructions show.
    for item in items:
        if item.get("status") != "claimed":
            continue
        try:
            delivery_id = int(item["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if delivery_id in claimed_ids:
            continue
        try:
            fresh = api_get_delivery(
                api_url, device_uuid, secret, delivery_id
            )
        except ApiError as exc:
            print(f"warning: retry #{item.get('id')} failed: {exc}")
            continue
        if fresh.get("status") == "delivered":
            print(f"#{delivery_id} already acknowledged.")
            continue
        if fresh.get("status") != "claimed":
            print(
                f"warning: #{delivery_id} is {fresh.get('status')}; "
                "not acknowledged."
            )
            continue
        _present_instructions(fresh)
        ok, warning = _try_ack(api_url, device_uuid, secret, delivery_id)
        if ok:
            acked += 1
            print(f"acknowledged #{delivery_id}.")
        else:
            ack_failed.append(delivery_id)
            print(
                f"warning: acknowledged receipt of #{delivery_id} "
                f"failed ({warning}). The claim is preserved; retry "
                f"with `devactive tasks ack {delivery_id}`."
            )
    print(f"claimed {claimed} task(s), acknowledged {acked} task(s).")
    if ack_failed:
        ids = ", ".join(f"#{i}" for i in ack_failed)
        print(
            f"warning: {len(ack_failed)} acknowledgement(s) failed "
            f"({ids}); claims preserved, retry after reading."
        )
        return 1
    return 0


def cmd_tasks_ack(task_id: str) -> int:
    from devactive.api import (
        ack_delivered as api_ack,
        get_delivery as api_get_delivery,
    )

    try:
        delivery_id = int(task_id)
    except ValueError:
        print(f"error: invalid task ID: {task_id}", file=sys.stderr)
        return 2
    config = load_config()
    creds = _require_device(config)
    if creds is None:
        return 1
    device_uuid, secret = creds
    api_url = config.get("api_url", "")
    try:
        item = api_get_delivery(api_url, device_uuid, secret, delivery_id)
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    # Instructions are always presented before any acknowledgement.
    _present_instructions(item)
    status = item.get("status")
    if status == "delivered":
        print(f"#{delivery_id} already acknowledged.")
        return 0
    if status == "cancelled":
        reason = item.get("cancel_reason")
        print(
            f"error: #{delivery_id} was cancelled and cannot be "
            f"acknowledged.{(' Reason: ' + str(reason)) if reason else ''}",
            file=sys.stderr,
        )
        return 1
    if status != "claimed":
        print(
            f"error: #{delivery_id} is {status}; only a claimed task "
            "can be acknowledged (run `devactive tasks poll` first).",
            file=sys.stderr,
        )
        return 1
    try:
        api_ack(api_url, device_uuid, secret, delivery_id)
    except ApiError as exc:
        if exc.status_code == 409 and "already delivered" in str(
            exc
        ).lower():
            print(f"#{delivery_id} already acknowledged.")
            return 0
        print(
            f"warning: acknowledgement of #{delivery_id} failed "
            f"({exc}). The claim is preserved; retry after reading.",
        )
        return 1
    print(f"acknowledged #{delivery_id}.")
    return 0


def cmd_tasks_status(task_id: str) -> int:
    from devactive.api import get_delivery as api_get_delivery

    try:
        delivery_id = int(task_id)
    except ValueError:
        print(f"error: invalid task ID: {task_id}", file=sys.stderr)
        return 2
    config = load_config()
    creds = _require_device(config)
    if creds is None:
        return 1
    device_uuid, secret = creds
    try:
        item = api_get_delivery(
            config.get("api_url", ""), device_uuid, secret, delivery_id
        )
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    _show_delivery(item)
    if item.get("status") == "cancelled" and item.get("cancel_reason"):
        print(f"cancel reason: {item.get('cancel_reason')}")
    print(f"instructions: {item.get('description') or '(none)'}")
    print(f"expires: {item.get('expires_at')}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    if args.command == "config":
        if args.config_command == "init":
            return cmd_config_init(args.api_url)
        if args.config_command == "show":
            return cmd_config_show()
        if args.config_command == "set" and args.set_key == "api-url":
            return cmd_config_set_api_url(args.value)
        parser.parse_args(["config", "--help"])
        return 2
    if args.command == "login":
        return cmd_login()
    if args.command == "status":
        return cmd_status()
    if args.command == "logout":
        return cmd_logout()
    if args.command == "scan-root":
        if args.scan_command in ("add", "remove"):
            return cmd_scan_root(args.scan_command, args.directory)
        if args.scan_command == "list":
            return cmd_scan_root("list", None)
        parser.parse_args(["scan-root", "--help"])
        return 2
    if args.command == "discover":
        return cmd_discover()
    if args.command == "sync":
        return cmd_sync()
    if args.command == "projects":
        if args.projects_command in (None, "list"):
            return cmd_projects_list()
        if args.projects_command == "authorize":
            return cmd_projects_authorize(args.project_id)
        if args.projects_command == "revoke":
            return cmd_projects_authorize(args.project_id, revoke=True)
        parser.parse_args(["projects", "--help"])
        return 2
    if args.command == "tasks":
        if args.tasks_command in (None, "poll"):
            if args.tasks_command is None:
                return cmd_tasks_list()
            return cmd_tasks_poll()
        if args.tasks_command == "status":
            return cmd_tasks_status(args.task_id)
        if args.tasks_command == "ack":
            return cmd_tasks_ack(args.task_id)
        parser.parse_args(["tasks", "--help"])
        return 2
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
