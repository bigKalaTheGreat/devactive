"""DevActive command-line interface.

Device task flows include authenticated delivery, explicitly approved
local execution requests, and evidence submission through the existing
Verification Engine lifecycle.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import stat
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
from devactive.discovery import (
    MAX_DISCOVER_FILE_BYTES,
    SENSITIVE_FILE_PATTERNS,
    discover_projects,
    discover_project_files,
    _is_sensitive_path,
)
from devactive import execution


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
        "setup", help="Guide through connecting a local project to DevActive."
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
    tasks_exec = tasks_sub.add_parser(
        "exec", help="Approve and run a supervised local snapshot."
    )
    tasks_exec.add_argument("task_id", help="Delivery ID.")
    tasks_report = tasks_sub.add_parser(
        "report", help="Submit a stored execution result."
    )
    tasks_report.add_argument("task_id", help="Delivery ID.")
    tasks_propose = tasks_sub.add_parser(
        "propose", help="Request a preview-only fix proposal."
    )
    tasks_propose.add_argument("task_id", help="Delivery ID.")
    tasks_apply = tasks_sub.add_parser(
        "apply", help="Apply an accepted proposal after re-verification."
    )
    tasks_apply.add_argument("task_id", help="Delivery ID.")
    tasks_repair_propose = tasks_sub.add_parser(
        "repair-propose",
        help="Convert a validated repair plan to a supervised proposal.",
    )
    tasks_repair_propose.add_argument("task_id", help="Delivery ID.")
    tasks_repair_propose.add_argument(
        "--plan-file",
        help="JSON file containing the serialized EngineeringPlan.",
    )
    tasks_repair_propose.add_argument(
        "--findings-file",
        help="JSON file containing investigation findings (optional).",
    )
    tasks_repair_propose.add_argument(
        "--evidence-file",
        help="JSON file containing evidence items (optional).",
    )
    tasks_verify = tasks_sub.add_parser(
        "verify",
        help="Verify a repaired project against approved criteria.",
    )
    tasks_verify.add_argument("task_id", help="Delivery ID.")
    investigate_parser = subparsers.add_parser(
        "investigate",
        help="Investigate an engineering objective against the local project.",
    )
    investigate_parser.add_argument(
        "objective",
        help="Engineering objective to investigate (for example "
        '"Identify all programming languages used in this project").',
    )
    investigate_parser.add_argument(
        "--continue",
        action="store_true",
        default=False,
        help="Continue a previous investigation (requires --investigation-id).",
    )
    investigate_parser.add_argument(
        "--investigation-id",
        default=None,
        help="Investigation identifier for continuation or resumption.",
    )
    investigate_parser.add_argument(
        "--follow-up",
        default=None,
        help="Additional requirements or context for a continued investigation.",
    )
    investigate_parser.add_argument(
        "--task-id",
        default=None,
        help="Backend task/experience ID to persist investigation results to "
        "(enables Agent Console to see CLI investigation results).",
    )
    sot_parser = subparsers.add_parser(
        "source-of-truth",
        help="Manage Source of Truth candidates for an authorized project.",
    )
    sot_sub = sot_parser.add_subparsers(dest="source_of_truth_command")
    sot_discover = sot_sub.add_parser(
        "discover",
        help="Discover candidate Source of Truth files in a project.",
    )
    sot_discover.add_argument("project_id", help="Project ID.")
    sot_discover.add_argument(
        "--root",
        default=None,
        help="Local project root (defaults to the project's local_path).",
    )
    sot_submit = sot_sub.add_parser(
        "submit",
        help="Submit a discovered file for Source of Truth approval.",
    )
    sot_submit.add_argument("project_id", help="Project ID.")
    sot_submit.add_argument("path", help="Relative file path to submit.")
    sot_submit.add_argument(
        "--scope",
        default="requirements",
        help="Authority scope (requirements, architecture, api_contract, "
        "security_policy, other).",
    )
    sot_sync = sot_sub.add_parser(
        "sync",
        help="Synchronize approved Source of Truth file hashes.",
    )
    sot_sync.add_argument("project_id", help="Project ID.")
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
        "token": token,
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


def _prompt_line(message: str, default: str | None = None) -> str | None:
    """Read one line from stdin.

    Returns the stripped input, or ``default`` when the input is empty and a
    default is supplied. Returns ``None`` on cancel/EOF or when the input is
    empty and no default is supplied.
    """
    try:
        prompt = f"{message} [{default}]: " if default else f"{message}: "
        value = input(prompt)
    except (EOFError, KeyboardInterrupt):
        print("\nsetup cancelled.")
        return None
    value = (value or "").strip()
    if not value:
        return default
    return value


def _device_credentials(config: dict):
    """Return (device_uuid, secret) if an existing registered device is
    usable, else (None, None). Never creates a device."""
    device = config.get("device") or {}
    device_uuid = device.get("device_uuid")
    if not device_uuid:
        return None, None
    try:
        secret = get_secret(device_uuid)
    except CredentialStorageError:
        return None, None
    return device_uuid, secret


def _login_and_register(config: dict, api_url: str):
    """Run the interactive login + device registration flow.

    Reuses the existing login/device-registration API calls. Returns
    (device_uuid, secret) or (None, None) on failure or cancel. Never
    registers a duplicate device: callers must only invoke this when no
    usable device already exists.
    """
    import getpass
    import socket

    import platform as platform_module

    print("You need to log in to connect a project to DevActive.")
    try:
        username = _prompt_line("Email or username")
        if username is None or not username:
            if username is not None:
                print("error: username must not be empty.", file=sys.stderr)
            return None, None
        password = getpass.getpass("Password: ")
        if not password:
            print("error: password must not be empty.", file=sys.stderr)
            return None, None
    except (EOFError, KeyboardInterrupt):
        print("\nsetup cancelled.")
        return None, None

    try:
        token = api_login(api_url, username, password)
    except ApiError as exc:
        print(f"login failed: {exc}", file=sys.stderr)
        return None, None

    try:
        device = api_register_device(
            api_url,
            token,
            platform=platform_module.system() or "unknown",
            hostname_label=socket.gethostname() or "unknown",
        )
    except ApiError as exc:
        print(f"device registration failed: {exc}", file=sys.stderr)
        return None, None

    device_uuid = str(device.get("device_uuid") or "")
    device_secret = str(device.get("device_secret") or "")
    if not device_uuid or not device_secret:
        print(
            "device registration failed: invalid server response.",
            file=sys.stderr,
        )
        return None, None
    try:
        store_secret(device_uuid, device_secret)
    except CredentialStorageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return None, None
    config["device"] = {
        "device_uuid": device_uuid,
        "username": username,
        "token": token,
    }
    save_config(config)
    print(f"Logged in as {username}; device {device_uuid} registered.")
    return device_uuid, device_secret


def _is_within_excluded_dir(path: str) -> bool:
    """Return True if any component of ``path`` is an excluded directory.

    Checking only the candidate's basename is insufficient: a directory
    nested anywhere inside ``node_modules``, ``.venv``, ``.next``, etc. must
    be skipped so generated/vendor/build output is never selected as a
    project root.
    """
    import os
    from devactive.discovery import EXCLUDED_DIRS

    parts = []
    current = path
    while True:
        head, tail = os.path.split(current)
        if tail:
            parts.append(tail)
        if head == current:
            if head:
                parts.append(head)
            break
        current = head
    return any(part in EXCLUDED_DIRS for part in parts)


def _detect_project_root(start: str) -> str | None:
    """Return the nearest ancestor (including ``start``) that holds a
    discovery marker, walking up safely to the filesystem root.

    Directories nested inside an excluded directory (``EXCLUDED_DIRS``) are
    skipped so generated/vendor/build output is never selected as a project
    root. The walk examines the starting directory and at most
    ``MAX_DEPTH`` directories above it; an unrelated marker beyond that
    range is ignored. Only directory listings are consulted; no file is
    opened and no symlink that escapes the starting tree is followed.
    """
    import os
    from devactive.discovery import (
        EXCLUDED_DIRS,
        MARKER_TECHNOLOGIES,
        MAX_DEPTH,
        PRESENCE_MARKERS,
    )

    current = os.path.realpath(start)
    markers = set(MARKER_TECHNOLOGIES) | set(PRESENCE_MARKERS)
    seen: set[str] = set()
    depth = 0
    while current not in seen and depth <= MAX_DEPTH:
        seen.add(current)
        if not _is_within_excluded_dir(current):
            try:
                entries = set(os.listdir(current))
            except OSError:
                entries = set()
            if entries & markers:
                return current
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
        depth += 1
    return None


def _project_entry(root: str) -> dict | None:
    """Return the discovery entry for ``root`` if it is itself a project.

    Reuses the existing discovery routine.
    """
    from devactive import discovery as discovery_module

    for project in discovery_module.discover_projects([root]):
        if project.get("local_path") == root:
            return project
    return None


def _prompt_project_selection(projects: list[dict]) -> list[dict] | None:
    """Display a numbered list of candidate projects and let the user select.

    Supports comma-separated numbers (``1,3``), the keyword ``all`` to
    select every project, and a blank answer to cancel. Returns the
    selected projects, or ``None`` if the user cancels or enters an
    invalid selection.
    """
    print("\nDiscovered projects:")
    for index, project in enumerate(projects, start=1):
        techs = ", ".join(project.get("technologies") or [])
        markers = ", ".join(project.get("markers") or [])
        print(f"  {index}. {project.get('name')}")
        print(f"     path: {project.get('local_path')}")
        if techs:
            print(f"     technologies: {techs}")
        if markers:
            print(f"     markers: {markers}")
    print()
    print("Selection options:")
    print("  - comma-separated numbers (for example 1,3)")
    print("  - all          (select every project)")
    print("  - <blank>      (cancel, synchronize nothing)")
    answer = _prompt_line("Select projects to synchronize")
    if answer is None:
        return None
    answer = answer.strip()
    if not answer:
        return None
    if answer.lower() == "all":
        return list(projects)
    selected: list[dict] = []
    for token in answer.split(","):
        token = token.strip()
        if not token:
            continue
        try:
            number = int(token)
        except ValueError:
            print(f"error: invalid selection '{token}'.", file=sys.stderr)
            return None
        if number < 1 or number > len(projects):
            print(
                f"error: selection {number} is out of range "
                f"(1-{len(projects)}).",
                file=sys.stderr,
            )
            return None
        selected.append(projects[number - 1])
    return selected


def _sync_selected_projects(
    api_url: str,
    device_uuid: str,
    secret: str,
    projects: list[dict],
) -> list[dict]:
    """Synchronize only the selected projects.

    Returns a list of result dictionaries, each with keys ``project``,
    ``status`` (one of ``synchronized``, ``already_registered``,
    ``failed``) and ``message``.
    """
    from devactive.api import sync_project as api_sync_project

    results: list[dict] = []
    for project in projects:
        try:
            api_sync_project(api_url, device_uuid, secret, project)
            results.append(
                {
                    "project": project,
                    "status": "synchronized",
                    "message": "synchronized",
                }
            )
        except ApiError as exc:
            if exc.status_code == 409:
                results.append(
                    {
                        "project": project,
                        "status": "already_registered",
                        "message": "already registered",
                    }
                )
            else:
                results.append(
                    {
                        "project": project,
                        "status": "failed",
                        "message": str(exc),
                    }
                )
    return results


def cmd_setup() -> int:
    """Guide the user through connecting local project(s) to DevActive.

    Stage 2 scope: log in (or reuse an existing registered device), register
    a scan root, discover candidate projects across configured scan roots,
    let the user select which to synchronize, synchronize only those, and
    report per-project results.

    Deliberately out of scope: no automatic project authorization.
    """
    import os

    config = load_config()
    api_url = config.get("api_url", "")

    # ------------------------------------------------------------------
    # 1. Log in or reuse an existing registered device.
    # ------------------------------------------------------------------
    device_uuid, secret = _device_credentials(config)
    if device_uuid is None:
        device_uuid, secret = _login_and_register(config, api_url)
        if device_uuid is None:
            return 1
        config = load_config()

    if not secret:
        print(
            "error: device credentials are unavailable "
            "(run `devactive login`).",
            file=sys.stderr,
        )
        return 1

    # ------------------------------------------------------------------
    # 2. Detect the project root from the current working directory and
    #    register it as a scan root.
    # ------------------------------------------------------------------
    cwd = os.path.realpath(os.getcwd())
    detected = _detect_project_root(cwd)

    roots = [str(r) for r in (config.get("scan_roots") or [])]

    selected_root: str | None = None
    if detected:
        entry = _project_entry(detected)
        techs = entry.get("technologies") or [] if entry else []
        print(f"Detected project root: {detected}")
        if techs:
            print(f"Detected technologies: {', '.join(techs)}")
        if detected in roots:
            print("This directory is already a configured scan root.")
            selected_root = detected
        else:
            answer = _prompt_line(
                "Use this directory as the project root", detected
            )
            if answer is None:
                return 1
            if answer in ("y", "yes"):
                selected_root = detected
            else:
                selected_root = answer
    else:
        print(
            "No project markers were found in the current directory or "
            "its parent directories."
        )
        answer = _prompt_line("Enter the project directory")
        if answer is None:
            return 1
        selected_root = answer

    if selected_root is None:
        return 1

    try:
        resolved = _resolve_scan_root(selected_root)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if resolved in roots:
        print(f"Already a configured scan directory: {resolved}")
    else:
        roots.append(resolved)
        config["scan_roots"] = sorted(roots)
        save_config(config)
        print(f"Added scan directory: {resolved}")

    # ------------------------------------------------------------------
    # 3. Discover candidate projects across all configured scan roots.
    # ------------------------------------------------------------------
    projects = discover_projects(roots)
    if not projects:
        print(
            "\nNo projects were discovered in the configured scan "
            "directories."
        )
        print(
            "Add a scan directory (`devactive scan-root add <dir>`) and "
            "re-run `devactive setup` to synchronize a project."
        )
        print("Project discovery does not synchronize or authorize anything.")
        return 0

    # ------------------------------------------------------------------
    # 4. Let the user select which projects to synchronize.
    # ------------------------------------------------------------------
    chosen = _prompt_project_selection(projects)
    if chosen is None:
        print("Synchronization cancelled; no projects were synchronized.")
        print("Project discovery does not synchronize or authorize anything.")
        return 0

    # ------------------------------------------------------------------
    # 5. Synchronize ONLY the selected projects.
    # ------------------------------------------------------------------
    results = _sync_selected_projects(api_url, device_uuid, secret, chosen)

    print("\nSynchronization results:")
    synchronized = 0
    already_registered = 0
    failed = 0
    for result in results:
        project = result["project"]
        status = result["status"]
        if status == "synchronized":
            synchronized += 1
            print(
                f"  [synchronized] {project.get('name')} "
                f"({project.get('local_path')})"
            )
        elif status == "already_registered":
            already_registered += 1
            print(
                f"  [already registered] {project.get('name')} "
                f"({project.get('local_path')})"
            )
        else:
            failed += 1
            print(
                f"  [failed] {project.get('name')} "
                f"({project.get('local_path')}): {result['message']}"
            )
    print(
        f"\nSummary: {synchronized} synchronized, "
        f"{already_registered} already registered, {failed} failed."
    )

    # ------------------------------------------------------------------
    # 6. Retrieve and display synchronized projects with authorization
    #    status (device-authenticated call).
    # ------------------------------------------------------------------
    device_projects: list[dict] = []
    try:
        from devactive.api import (
            list_device_projects as api_list_device_projects,
        )

        device_projects = api_list_device_projects(
            api_url, device_uuid, secret
        )
    except Exception as exc:
        print(
            f"warning: could not retrieve synchronized projects: {exc}",
            file=sys.stderr,
        )

    if device_projects:
        print("\nSynchronized projects:")
        for project in device_projects:
            status = project.get("status", "unknown")
            marker = " (authorized)" if status == "authorized" else ""
            print(
                f"  #{project.get('id')} {project.get('name')} "
                f"[{status}] {project.get('local_path')}{marker}"
            )

    # ------------------------------------------------------------------
    # 7. Authorize selected unauthorized projects (owner-authenticated,
    #    never automatic).
    # ------------------------------------------------------------------
    unauthorized_projects = [
        p for p in device_projects
        if p.get("status") != "authorized"
    ]
    authorized_projects = [
        p for p in device_projects
        if p.get("status") == "authorized"
    ]

    print("\nAuthorization:")
    print("Authorizing a project permits the registered device to receive")
    print("tasks for that project and execute them locally, within its")
    print("configured scan-root confinement. Authorization requires")
    print("owner authentication (your account password).")

    if unauthorized_projects:
        print()
        print("Unauthorized projects:")
        for index, project in enumerate(unauthorized_projects, start=1):
            print(
                f"  {index}. {project.get('name')} "
                f"({project.get('local_path')})"
            )
        print()
        print("Selection options:")
        print("  - comma-separated numbers (for example 1,3)")
        print("  - all          (authorize every unauthorized project)")
        print("  - <blank>      (cancel, authorize nothing)")
        answer = _prompt_line("Select projects to authorize")
        if answer is None:
            print("Authorization cancelled; no projects were authorized.")
        else:
                answer = answer.strip()
                if answer:
                    selection_invalid = False
                    if answer.lower() == "all":
                        to_authorize = list(unauthorized_projects)
                    else:
                        to_authorize = []
                        selection_invalid = False
                        for token in answer.split(","):
                            token = token.strip()
                            if not token:
                                continue
                            try:
                                number = int(token)
                            except ValueError:
                                print(
                                    f"error: invalid selection '{token}'.",
                                    file=sys.stderr,
                                )
                                selection_invalid = True
                                break
                            if number < 1 or number > len(
                                unauthorized_projects
                            ):
                                print(
                                    f"error: selection {number} is out of "
                                    f"range (1-{len(unauthorized_projects)}).",
                                    file=sys.stderr,
                                )
                                selection_invalid = True
                                break
                            to_authorize.append(
                                unauthorized_projects[number - 1]
                            )
                if not selection_invalid and to_authorize:
                    print()
                    names = ", ".join(
                        p.get("name", str(p.get("id")))
                        for p in to_authorize
                    )
                    confirm = _prompt_line(
                        f"Authorize {len(to_authorize)} project(s) "
                        f"({names})? This requires owner authentication.",
                        "no",
                    )
                    if confirm is None:
                        print("Authorization cancelled.")
                    elif confirm in ("y", "yes"):
                        token = _owner_token(config)
                        if token is None:
                            print(
                                "error: owner authentication required "
                                "to authorize projects.",
                                file=sys.stderr,
                            )
                        else:
                            from devactive.api import (
                                authorize_project as api_authorize_project,
                            )

                        if token is not None:
                            auth_results: list[dict] = []
                            for project in to_authorize:
                                try:
                                    api_authorize_project(
                                        api_url, token, int(project["id"])
                                    )
                                    auth_results.append(
                                        {
                                            "project": project,
                                            "status": "authorized",
                                            "message": "authorized",
                                        }
                                    )
                                except ApiError as exc:
                                    auth_results.append(
                                        {
                                            "project": project,
                                            "status": "failed",
                                            "message": str(exc),
                                        }
                                    )
                            print("\nAuthorization results:")
                            auth_ok = 0
                            auth_failed = 0
                            for result in auth_results:
                                project = result["project"]
                                status = result["status"]
                                if status == "authorized":
                                    auth_ok += 1
                                    print(
                                        f"  [authorized] {project.get('name')} "
                                        f"({project.get('local_path')})"
                                    )
                                else:
                                    auth_failed += 1
                                    print(
                                        f"  [failed] {project.get('name')} "
                                        f"({project.get('local_path')}): "
                                        f"{result['message']}"
                                    )
                            print(
                                f"\nAuthorization summary: "
                                f"{auth_ok} authorized, "
                                f"{auth_failed} failed."
                            )
                            authorized_projects.extend(
                                r["project"]
                                for r in auth_results
                                if r["status"] == "authorized"
                            )
                            unauthorized_projects = [
                                r["project"]
                                for r in auth_results
                                if r["status"] == "failed"
                            ]
                    else:
                        print("Authorization cancelled.")
            # if selection_invalid, fall through without authorizing
    else:
        print()
        print("No projects available to authorize.")
        print("To authorize a synchronized project later, run:")
        print("  devactive projects authorize <project-id>")
        print("Discovery and synchronization do not authorize anything.")

    # ------------------------------------------------------------------
    # 8. Final setup summary.
    # ------------------------------------------------------------------
    print("\n" + "=" * 50)
    print("Setup summary")
    print("=" * 50)
    device = config.get("device") or {}
    print(f"Device: {device.get('device_uuid', 'not registered')}")
    print(f"User: {device.get('username', 'not logged in')}")
    roots = config.get("scan_roots") or []
    print(f"Scan roots ({len(roots)}):")
    for root in roots:
        print(f"  - {root}")
    print(f"Discovered projects ({len(projects)}):")
    for project in projects:
        print(
            f"  - {project.get('name')} ({project.get('local_path')})"
        )
    print(f"Synchronized projects ({len(device_projects)}):")
    for project in device_projects:
        status = project.get("status", "unknown")
        marker = ""
        if status == "authorized":
            marker = " (authorized)"
        elif status in unauthorized_projects:
            marker = " (authorization failed)"
        print(f"  - {project.get('name')} [{status}]{marker}")
    print(f"Authorized projects ({len(authorized_projects)}):")
    for project in authorized_projects:
        print(f"  - {project.get('name')} ({project.get('local_path')})")
    still_awaiting = [
        p for p in unauthorized_projects
    ]
    print(f"Projects awaiting authorization ({len(still_awaiting)}):")
    for project in still_awaiting:
        print(f"  - {project.get('name')} ({project.get('local_path')})")
    print("=" * 50)

    return 1 if failed else 0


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


def cmd_investigate(
    objective: str,
    continue_investigate: bool = False,
    investigation_id: str | None = None,
    follow_up: str | None = None,
    task_id: str | None = None,
) -> int:
    """Investigate an engineering objective against the local project.

    Resolves the project root from CWD, validates scan-root confinement,
    finds the matching owner-authorized managed project, collects initial
    read-only evidence, and iterates with the backend reasoning interface
    until findings are sufficient or evidence is insufficient.

    When ``continue_investigate`` is True, loads a previous investigation
    state (identified by ``investigation_id``), adds ``follow_up`` as new
    evidence/context, and continues the reasoning loop from where it left
    off.
    """
    import json
    import os
    from datetime import datetime, timezone

    from devactive import discovery as discovery_module
    from devactive.api import (
        investigate_reason as api_investigate_reason,
        list_device_projects as api_list_projects,
    )
    from devactive.execution import (
        INVESTIGATION_MAX_ITERATIONS,
        INVESTIGATION_MAX_PROVIDER_CALLS,
        collect_initial_evidence,
        execute_inspection_request,
        validate_inspection_request,
    )
    from devactive.config import config_dir

    config = load_config()
    api_url = config.get("api_url", "")
    scan_roots = [str(r) for r in (config.get("scan_roots") or [])]
    if not scan_roots:
        print(
            "error: no scan directories configured "
            "(run `devactive scan-root add <dir>`).",
            file=sys.stderr,
        )
        return 1

    device_uuid, secret = _logged_in_device(config)
    if not device_uuid or not secret:
        print("error: not logged in (run `devactive login`).",
              file=sys.stderr)
        return 1

    # Investigation state persistence.
    inv_dir = os.path.join(config_dir(), "investigations")
    os.makedirs(inv_dir, mode=0o700, exist_ok=True)

    def inv_path(inv_id: str) -> str:
        return os.path.join(inv_dir, f"{inv_id}.json")

    def load_inv(inv_id: str) -> dict | None:
        try:
            with open(inv_path(inv_id), "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    def save_inv(inv_id: str, state: dict) -> None:
        state["updated_at"] = datetime.now(timezone.utc).isoformat()
        tmp = inv_path(inv_id) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2, sort_keys=True)
        os.replace(tmp, inv_path(inv_id))

    # Determine investigation ID and whether we are continuing.
    if continue_investigate:
        if not investigation_id:
            print(
                "error: --investigation-id is required with --continue.",
                file=sys.stderr,
            )
            return 1
        prev = load_inv(investigation_id)
        if prev is None:
            print(
                f"error: investigation {investigation_id} not found.",
                file=sys.stderr,
            )
            return 1
        objective = prev.get("objective", objective)
        evidence = prev.get("evidence", [])
        iteration = prev.get("iteration", 0)
        managed_project_id = prev.get("managed_project_id")
        root = prev.get("root", "")
        collected_ids = {
            str(e["id"]) for e in evidence if e.get("status") == "success"
        }
        all_ids = {str(e["id"]) for e in evidence}
        # Add follow-up as new evidence context.
        if follow_up:
            follow_id = str(len(evidence) + 1)
            evidence.append(
                {
                    "id": follow_id,
                    "action": "follow_up",
                    "path": ".",
                    "method": "user_follow_up",
                    "excerpt": follow_up,
                    "collected_at": datetime.now(timezone.utc).isoformat(),
                    "truncated": False,
                    "redacted": False,
                    "status": "success",
                }
            )
            collected_ids.add(follow_id)
            all_ids.add(follow_id)
    else:
        # 1. Resolve project root from CWD.
        cwd = os.path.realpath(os.getcwd())
        root = _detect_project_root(cwd)
        if root is None:
            print(
                f"error: no project detected at or above {cwd}.",
                file=sys.stderr,
            )
            return 1

        # 2. Validate scan-root confinement.
        try:
            resolved_root = execution.resolve_project_root(
                registered_local_path=root, scan_roots=scan_roots
            )
        except execution.ExecutionError as exc:
            print(
                f"error: project root is not within configured scan roots: {exc}",
                file=sys.stderr,
            )
            return 1

        # 3. Discover project markers (metadata only).
        project_entry = _project_entry(root)
        if project_entry is None:
            print(
                f"error: {root} is not a recognized project.",
                file=sys.stderr,
            )
            return 1

        # 4. Find matching owner-authorized managed project.
        try:
            device_projects = api_list_projects(api_url, device_uuid, secret)
        except ApiError as exc:
            print(f"error: cannot list device projects: {exc}", file=sys.stderr)
            return 1

        authorized_project = None
        for project in device_projects:
            if project.get("status") == "authorized":
                project_local = str(project.get("local_path") or "")
                if project_local == root or project_local == resolved_root:
                    authorized_project = project
                    break

        if authorized_project is None:
            print(
                "error: no owner-authorized managed project matches this "
                "local project. Run `devactive projects authorize <id>`.",
                file=sys.stderr,
            )
            return 1

        managed_project_id = int(authorized_project["id"])

        # 5. Collect initial evidence.
        evidence = collect_initial_evidence(root)
        collected_ids = {
            str(e["id"]) for e in evidence if e.get("status") == "success"
        }
        all_ids = {str(e["id"]) for e in evidence}
        iteration = 0

    # Generate investigation ID if not continuing.
    if not investigation_id:
        investigation_id = (
            f"inv-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
        )

    # 6. Iterative reasoning loop with backend.
    findings = []
    status = "collecting"
    remaining_budget = 120.0  # BUNDLE_TIMEOUT_S

    while (
        status in ("collecting", "continue")
        and iteration < INVESTIGATION_MAX_ITERATIONS
    ):
        iteration += 1

        try:
            resp = api_investigate_reason(
                api_url,
                device_uuid,
                secret,
                managed_project_id,
                objective,
                evidence,
                iteration,
            )
        except ApiError as exc:
            print(f"error: backend reasoning failed: {exc}", file=sys.stderr)
            return 1

        if not isinstance(resp, dict):
            print("error: backend returned an invalid response.",
                  file=sys.stderr)
            return 1

        status = str(resp.get("status", "collecting"))
        backend_findings = resp.get("findings", [])
        if isinstance(backend_findings, list):
            findings.extend(backend_findings)

        if status in ("sufficient", "insufficient", "blocked", "failed"):
            break

        next_inspections = resp.get("next_inspections", [])
        if not isinstance(next_inspections, list):
            print("error: backend returned invalid inspections.",
                  file=sys.stderr)
            return 1

        if not next_inspections and status == "collecting":
            status = "insufficient"
            break

        # Execute requested inspections locally (validated first).
        for inspection in next_inspections:
            if not isinstance(inspection, dict):
                continue
            permitted, reason = validate_inspection_request(
                inspection,
                collected_ids,
                root,
                scan_roots,
                remaining_budget,
            )
            if not permitted:
                # Record as failed evidence, not a finding.
                evidence.append(
                    {
                        "id": str(len(evidence) + 1),
                        "action": inspection.get("kind", "unknown"),
                        "path": inspection.get("path") or ".",
                        "method": "rejected_inspection",
                        "excerpt": "",
                        "collected_at": datetime.now(timezone.utc).isoformat(),
                        "truncated": False,
                        "redacted": False,
                        "status": "failed",
                        "failure_reason": reason or "rejected by validation",
                    }
                )
                all_ids.add(str(len(evidence)))
                continue

            ev, err = execute_inspection_request(inspection, root)
            new_id = str(len(evidence) + 1)
            if ev is not None:
                ev["id"] = new_id
                evidence.append(ev)
                collected_ids.add(new_id)
                all_ids.add(new_id)
                # Consume budget
                cost = inspection.get("cost", {})
                remaining_budget -= float(cost.get("time_s", 5))
            else:
                evidence.append(
                    {
                        "id": new_id,
                        "action": inspection.get("kind", "unknown"),
                        "path": inspection.get("path") or ".",
                        "method": "failed_inspection",
                        "excerpt": "",
                        "collected_at": datetime.now(timezone.utc).isoformat(),
                        "truncated": False,
                        "redacted": False,
                        "status": "failed",
                        "failure_reason": err or "unknown error",
                    }
                )
                all_ids.add(new_id)

        if iteration >= INVESTIGATION_MAX_ITERATIONS:
            status = "insufficient"

    # If still collecting or continuing after the loop, evidence is insufficient.
    if status in ("collecting", "continue"):
        status = "insufficient"

    # Save investigation state.
    save_inv(
        investigation_id,
        {
            "investigation_id": investigation_id,
            "objective": objective,
            "evidence": evidence,
            "findings": findings,
            "iteration": iteration,
            "status": status,
            "managed_project_id": managed_project_id,
            "root": root,
            "device_uuid": device_uuid,
        },
    )

    # Persist investigation results to the backend so Agent Console
    # can see CLI investigation results (cross-interface continuity).
    if task_id:
        device = config.get("device") or {}
        token = device.get("token")
        if token:
            try:
                from devactive.api import _request as api_request
                api_request(
                    "POST",
                    f"{api_url}/agent-tasks/{task_id}/investigate",
                    body={
                        "investigation_results": {
                            "investigation_id": investigation_id,
                            "objective": objective,
                            "evidence": evidence,
                            "findings": findings,
                            "iteration": iteration,
                            "status": status,
                            "managed_project_id": managed_project_id,
                            "root": root,
                            "device_uuid": device_uuid,
                        }
                    },
                    headers={"Authorization": f"Bearer {token}"},
                )
            except Exception as exc:
                print(
                    f"warning: could not persist investigation to "
                    f"backend: {exc}",
                    file=sys.stderr,
                )
        else:
            print(
                "warning: no auth token available; investigation "
                "results not persisted to backend. Run `devactive "
                "login` to enable cross-interface continuity.",
                file=sys.stderr,
            )

    # 7. Display results.
    print(f"Investigation: {objective}")
    print(f"Project: {root}")
    print(f"Investigation ID: {investigation_id}")
    print(f"Status: {status}")
    print()

    if findings:
        print("Findings:")
        for finding in findings:
            if not isinstance(finding, dict):
                continue
            print(f"  [{finding.get('classification', '?')}] "
                  f"{finding.get('message', 'no message')}")
            path = finding.get("path")
            if path:
                print(f"    file: {path}")
            ev_ids = finding.get("evidence_ids", [])
            if ev_ids:
                print(f"    evidence: {', '.join(str(i) for i in ev_ids)}")
            conf = finding.get("confidence")
            if conf is not None:
                print(f"    confidence: {conf} (advisory only)")
        print()

    if evidence:
        print("Evidence collected:")
        for ev in evidence:
            if not isinstance(ev, dict):
                continue
            ev_status = ev.get("status", "unknown")
            marker = "OK" if ev_status == "success" else "FAIL"
            print(f"  [{marker}] {ev.get('action', '?')} "
                  f"{ev.get('path', '.')} ({ev.get('method', '?')})")
            excerpt = ev.get("excerpt", "")
            if excerpt:
                print(f"    {excerpt[:200]}")
        print()

    if status == "insufficient":
        print("Insufficient evidence to reach a conclusion.",
              file=sys.stderr)
        return 1
    if status == "blocked":
        print("Investigation blocked: no permitted inspections remain.",
              file=sys.stderr)
        return 1
    if status == "failed":
        print("Investigation failed.", file=sys.stderr)
        return 1

    return 0


def _sot_device_credentials(config: dict):
    """Return (device_uuid, secret) for device-authenticated SOT calls."""
    device = config.get("device") or {}
    device_uuid = device.get("device_uuid")
    if not device_uuid:
        return None, None
    try:
        secret = get_secret(device_uuid)
    except CredentialStorageError:
        return device_uuid, None
    return device_uuid, secret


def _sot_find_authorized_project(api_url, device_uuid, secret, project_id):
    """Find an authorized device project matching ``project_id``.

    Returns the project dict or None. Uses device auth (the CLI's
    connection model); the backend enforces project ownership.
    """
    from devactive.api import list_device_projects as api_list_projects

    try:
        projects = api_list_projects(api_url, device_uuid, secret)
    except ApiError as exc:
        print(f"error: cannot list device projects: {exc}", file=sys.stderr)
        return None
    for project in projects:
        if (
            str(project.get("id")) == str(project_id)
            and project.get("status") == "authorized"
        ):
            return project
    print(
        f"error: no owner-authorized managed project #{project_id} found "
        "for this device. Run `devactive projects authorize <id>`.",
        file=sys.stderr,
    )
    return None


def _sot_resolve_root(config, project, explicit_root):
    """Resolve the local project root for discovery/submission."""
    if explicit_root:
        return os.path.abspath(explicit_root)
    local_path = project.get("local_path") or ""
    if not local_path:
        print(
            "error: project has no local_path recorded. Use --root to "
            "specify the local project directory.",
            file=sys.stderr,
        )
        return None
    root = os.path.abspath(local_path)
    if not os.path.isdir(root):
        print(
            f"error: project root does not exist on this machine: {root}",
            file=sys.stderr,
        )
        return None
    return root


def cmd_source_of_truth_discover(project_id: str, root: str | None) -> int:
    """Discover candidate Source of Truth files in an authorized project.

    Discovers files from the local project filesystem (metadata only,
    no content upload) and reports them to the backend as short-lived,
    non-authoritative candidates.
    """
    from devactive import discovery as discovery_module
    from devactive.api import (
        report_discovered_candidates as api_report_discovered_candidates,
    )

    config = load_config()
    api_url = config.get("api_url", "")
    device_uuid, secret = _sot_device_credentials(config)
    if not device_uuid or not secret:
        print("error: not logged in (run `devactive login`).", file=sys.stderr)
        return 1

    project = _sot_find_authorized_project(
        api_url, device_uuid, secret, project_id
    )
    if project is None:
        return 1

    resolved_root = _sot_resolve_root(config, project, root)
    if resolved_root is None:
        return 1

    try:
        candidates = discover_project_files(resolved_root)
    except (OSError, ValueError) as exc:
        print(f"error: discovery failed: {exc}", file=sys.stderr)
        return 1

    if not candidates:
        print("no discoverable files found in the project root.")
        return 0

    try:
        reported = api_report_discovered_candidates(
            api_url, device_uuid, secret, int(project_id), candidates
        )
    except ApiError as exc:
        print(f"error: cannot report candidates: {exc}", file=sys.stderr)
        return 1

    print(
        f"discovered {len(candidates)} candidate file(s) in "
        f"{resolved_root}; reported {len(reported)} to the backend."
    )
    for c in candidates:
        markers = []
        if c.get("sensitive"):
            markers.append("SENSITIVE")
        if c.get("binary"):
            markers.append("BINARY")
        if c.get("oversized"):
            markers.append("OVERSIZED")
        tag = (" [" + ",".join(markers) + "]") if markers else ""
        print(
            f"  {c['path']}  ({c['size']} bytes, {c.get('type') or '-'} "
            f"sha256={c.get('content_sha256') or '-'}){tag}"
        )
    return 0


def cmd_source_of_truth_submit(
    project_id: str, path: str, scope: str
) -> int:
    """Submit a file's content for Source of Truth approval.

    Reads the file from the local project root, computes its SHA-256,
    and submits it through the verified submission endpoint. The backend
    rejects the submission if the recomputed hash does not match or the
    file is sensitive. The entry is not authoritative until approved.
    """
    from devactive.api import (
        submit_source_of_truth_verified as api_submit_source_of_truth,
    )

    config = load_config()
    api_url = config.get("api_url", "")
    device_uuid, secret = _sot_device_credentials(config)
    if not device_uuid or not secret:
        print("error: not logged in (run `devactive login`).", file=sys.stderr)
        return 1

    project = _sot_find_authorized_project(
        api_url, device_uuid, secret, project_id
    )
    if project is None:
        return 1

    resolved_root = _sot_resolve_root(config, project, None)
    if resolved_root is None:
        return 1

    target = os.path.join(resolved_root, path)
    # Confinement: the resolved target must remain inside the project root.
    try:
        target_real = os.path.realpath(target)
        root_real = os.path.realpath(resolved_root)
    except OSError as exc:
        print(f"error: cannot resolve path: {exc}", file=sys.stderr)
        return 1
    if target_real != root_real and not target_real.startswith(
        root_real + os.sep
    ):
        print(
            f"error: path {path!r} escapes the project root.",
            file=sys.stderr,
        )
        return 1
    if not os.path.isfile(target):
        print(f"error: file not found: {path}", file=sys.stderr)
        return 1

    try:
        with open(target, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        print(f"error: cannot read {path}: {exc}", file=sys.stderr)
        return 1
    if len(data) == 0:
        print(f"error: {path} is empty; refusing submission.", file=sys.stderr)
        return 1

    content_hash = hashlib.sha256(data).hexdigest()
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        print(
            f"error: {path} is not valid UTF-8 and cannot be stored as "
            "authority.",
            file=sys.stderr,
        )
        return 1
    snapshot = data.decode("utf-8")
    if len(snapshot) > 10_000:
        snapshot = snapshot[:10_000] + "\n…(truncated)"
    content_b64 = base64.b64encode(data).decode("ascii")
    normalized_path = path.replace(os.sep, "/")

    try:
        entry = api_submit_source_of_truth(
            api_url,
            device_uuid,
            secret,
            int(project_id),
            path,
            normalized_path,
            scope,
            content_hash,
            snapshot,
            content_b64,
        )
    except ApiError as exc:
        print(f"error: submission rejected: {exc}", file=sys.stderr)
        return 1

    print(
        f"submitted {path} for Source of Truth approval (entry "
        f"#{entry.get('id')}, status={entry.get('status')})."
    )
    print("It is not authoritative until explicitly approved by the owner.")
    return 0


def cmd_source_of_truth_sync(project_id: str) -> int:
    """Synchronize approved Source of Truth file hashes.

    Computes the current hash of each approved Source of Truth path from
    the local project and reports it to the backend for change detection.
    Files whose hash changed are marked review_required; missing files are
    recorded distinctly; unavailable files produce an unknown result.
    """
    from devactive.api import (
        get_approved_source_of_truth as api_get_approved_source_of_truth,
        sync_source_of_truth_verified as api_sync_source_of_truth,
    )

    config = load_config()
    api_url = config.get("api_url", "")
    device_uuid, secret = _sot_device_credentials(config)
    if not device_uuid or not secret:
        print("error: not logged in (run `devactive login`).", file=sys.stderr)
        return 1

    project = _sot_find_authorized_project(
        api_url, device_uuid, secret, project_id
    )
    if project is None:
        return 1

    resolved_root = _sot_resolve_root(config, project, None)
    if resolved_root is None:
        return 1

    try:
        entries = api_get_approved_source_of_truth(
            api_url, device_uuid, secret, int(project_id)
        )
    except ApiError as exc:
        print(f"error: cannot list approved entries: {exc}", file=sys.stderr)
        return 1

    items = []
    for entry in entries:
        normalized_path = entry.get("normalized_path")
        if not normalized_path:
            continue
        target = os.path.join(resolved_root, normalized_path)

        # Never follow a symlink when hashing an approved Source of Truth
        # file: a substituted symlink must not be read as the file's content.
        if os.path.islink(target):
            items.append(
                {
                    "normalized_path": normalized_path,
                    "current_hash": None,
                    "status": "unavailable",
                }
            )
            continue

        # Confinement: the resolved target must remain inside the project root.
        try:
            target_real = os.path.realpath(target)
            root_real = os.path.realpath(resolved_root)
            in_root = (
                target_real == root_real
                or target_real.startswith(root_real + os.sep)
            )
        except OSError:
            in_root = False
        if not in_root:
            items.append(
                {
                    "normalized_path": normalized_path,
                    "current_hash": None,
                    "status": "unavailable",
                }
            )
            continue

        # Sensitive files must not be hashed or trusted as authority.
        if _is_sensitive_path(normalized_path):
            items.append(
                {
                    "normalized_path": normalized_path,
                    "current_hash": None,
                    "status": "unavailable",
                }
            )
            continue

        # Read the actual current bytes through a descriptor opened with
        # O_NOFOLLOW so a symlink substituted at the target is refused at
        # open time (closing the islink()->open() time-of-check race).
        # Confirm the opened object is a regular file via fstat before
        # reading, then read a bounded number of bytes from the fd.
        data = b""
        fd = None
        try:
            try:
                fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW)
            except FileNotFoundError:
                items.append(
                    {
                        "normalized_path": normalized_path,
                        "current_hash": None,
                        "status": "missing",
                    }
                )
                continue
            except OSError:
                # Covers symlinks (ELOOP), permission errors, and any
                # other open failure: treat as unavailable rather than
                # reading an unexpected inode.
                items.append(
                    {
                        "normalized_path": normalized_path,
                        "current_hash": None,
                        "status": "unavailable",
                    }
                )
                continue
            try:
                st = os.fstat(fd)
            except OSError:
                items.append(
                    {
                        "normalized_path": normalized_path,
                        "current_hash": None,
                        "status": "unavailable",
                    }
                )
                continue
            if not stat.S_ISREG(st.st_mode):
                items.append(
                    {
                        "normalized_path": normalized_path,
                        "current_hash": None,
                        "status": "unavailable",
                    }
                )
                continue
            remaining = MAX_DISCOVER_FILE_BYTES + 1
            while remaining > 0:
                chunk = os.read(fd, remaining)
                if not chunk:
                    break
                data += chunk
                remaining -= len(chunk)
        finally:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass

        if len(data) > MAX_DISCOVER_FILE_BYTES:
            items.append(
                {
                    "normalized_path": normalized_path,
                    "current_hash": None,
                    "status": "unavailable",
                }
            )
            continue

        # Refuse to treat non-text (binary / NUL-containing) files as
        # reviewable authority; hash-based comparison alone is not enough.
        if b"\x00" in data[:8192]:
            items.append(
                {
                    "normalized_path": normalized_path,
                    "current_hash": None,
                    "status": "unavailable",
                }
            )
            continue
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            items.append(
                {
                    "normalized_path": normalized_path,
                    "current_hash": None,
                    "status": "unavailable",
                }
            )
            continue

        current_hash = hashlib.sha256(data).hexdigest()
        items.append(
            {
                "normalized_path": normalized_path,
                "current_hash": current_hash,
                "status": "current",
            }
        )

    try:
        summary = api_sync_source_of_truth(
            api_url, device_uuid, secret, int(project_id), items
        )
    except ApiError as exc:
        print(f"error: synchronization rejected: {exc}", file=sys.stderr)
        return 1

    print(
        f"synchronized {summary.get('approved_current', 0)} current, "
        f"{summary.get('review_required', 0)} review-required, "
        f"{summary.get('missing', 0)} missing, "
        f"{summary.get('unavailable', 0)} unavailable."
    )
    for e in summary.get("entries", []):
        reason = e.get("reason") or ""
        print(
            f"  {e['normalized_path']}: {e.get('previous_status')} -> "
            f"{e.get('new_status')} ({reason})"
        )
    return 0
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


def _report_outcome(
    api_url: str,
    device_uuid: str,
    secret: str,
    delivery_id: int,
    record: dict,
    result: dict,
    summary: str | None = None,
) -> bool:
    """Submit one terminal outcome; never re-executes anything."""
    import uuid as uuid_module

    from devactive import execution as exec_mod
    from devactive.api import submit_execution as api_submit

    if not record.get("report_key"):
        record["report_key"] = uuid_module.uuid4().hex
    record["result"] = result
    record["reported"] = False
    record["report_id"] = None
    exec_mod.save_record(record)
    payload = {
        "status": result["status"],
        "idempotency_key": record["report_key"],
        "exit_code": result.get("exit_code"),
        "duration_s": result.get("duration_s"),
        "summary": summary or f"supervised snapshot for delivery #{delivery_id}",
        "changed_files": result.get("changed_files") or [],
        "output_excerpt": result.get("output"),
        "failure_reason": result.get("reason"),
    }
    try:
        body = api_submit(
            api_url, device_uuid, secret, delivery_id, payload
        )
    except ApiError as exc:
        print(
            f"reporting pending ({exc}); result kept locally — "
            f"retry with `devactive tasks report {delivery_id}`."
        )
        return False
    record["reported"] = True
    record["report_id"] = body.get("id")
    exec_mod.save_record(record)
    print(f"reported execution #{body.get('id')}.")
    return True


PROPOSE_FILE_KINDS = (
    "inspect_source",
    "inspect_dependency",
    "inspect_migration",
)
PROPOSE_MAX_FILE_CHARS = 10_000


def cmd_tasks_propose(task_id: str) -> int:
    """Request a preview-only fix proposal; acceptance never applies it."""
    import os

    from devactive import execution as exec_mod
    from devactive.api import (
        get_delivery as api_get_delivery,
        request_proposal as api_request_proposal,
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
    if item.get("status") not in ("claimed", "delivered"):
        print(
            f"error: #{delivery_id} is {item.get('status')}; only a "
            "claimed task can be proposed for (run `devactive tasks "
            "poll` first).",
            file=sys.stderr,
        )
        return 1
    try:
        bundle = exec_mod.validate_bundle(
            item.get("instructions"),
            delivery_id=delivery_id,
            experience_id=item.get("experience_id"),
        )
    except exec_mod.ExecutionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    try:
        project = exec_mod.fetch_authorized_project(
            api_url, device_uuid, secret, int(item.get("managed_project_id"))
        )
        root = exec_mod.resolve_project_root(
            registered_local_path=str(project.get("local_path") or ""),
            scan_roots=[str(r) for r in (config.get("scan_roots") or [])],
        )
    except exec_mod.ExecutionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    wanted: list[str] = []
    for step in bundle["steps"]:
        if step.get("kind") in PROPOSE_FILE_KINDS and step.get("path"):
            if step["path"] not in wanted:
                wanted.append(step["path"])
    if not wanted:
        print("error: no file targets in the instruction bundle.",
              file=sys.stderr)
        return 1
    if len(wanted) > 30:
        print("error: bundle selects more than 30 files; refusing.",
              file=sys.stderr)
        return 1
    files: list[dict] = []
    for rel in wanted:
        try:
            target = exec_mod._resolve_step_target(root, rel)
        except exec_mod.ExecutionError as exc:
            print(f"warning: skipping {rel}: {exc}")
            continue
        if not os.path.isfile(target) or os.path.isdir(target):
            print(f"warning: skipping {rel}: not a regular file")
            continue
        if os.path.getsize(target) > PROPOSE_MAX_FILE_CHARS:
            print(f"warning: skipping {rel}: exceeds 10 KB")
            continue
        with open(target, "rb") as fh:
            raw = fh.read(PROPOSE_MAX_FILE_CHARS + 1)
        if len(raw) > PROPOSE_MAX_FILE_CHARS or b"\x00" in raw[:8192]:
            print(f"warning: skipping {rel}: not plain text")
            continue
        files.append(
            {"path": rel, "content": raw.decode("utf-8", errors="replace")}
        )
    if not files:
        print("error: no readable files selected.", file=sys.stderr)
        return 1
    print(f"proposing from {len(files)} file(s):")
    for entry in files:
        print(f"  {entry['path']} ({len(entry['content'])} chars)")
    print("Only a preview will be generated. No files will be modified.")
    try:
        answer = input(f"Type PROPOSE {delivery_id} to request: ")
    except (EOFError, KeyboardInterrupt):
        print("\nnot requested.")
        return 1
    if answer.strip() != f"PROPOSE {delivery_id}":
        print("not requested; nothing was sent.")
        return 1
    try:
        proposal = api_request_proposal(
            api_url, device_uuid, secret, delivery_id, files
        )
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"proposal: {proposal.get('summary') or '(no summary)'}")
    for entry in proposal.get("files", []):
        op = entry.get("op") or (
            "create" if entry.get("create") else "write"
        )
        mark = {"create": "+", "write": "~", "delete": "-",
                "replace": "="}.get(op, "?")
        print(f"  {mark} {op}: {entry.get('path')}")
    for entry in proposal.get("files", []):
        print(f"--- {entry.get('path')} "
              f"(sha {str(entry.get('original_sha256'))[:12]} -> "
              f"{str(entry.get('proposed_sha256'))[:12]})")
        diff = exec_mod.redact_secrets(str(entry.get("diff") or ""))
        print(diff[:6000])
        if entry.get("truncated"):
            print("(diff truncated)")
        proposed = exec_mod.redact_secrets(
            str(entry.get("proposed_content") or "")
        )
        if proposed:
            print(f"--- proposed {entry.get('path')} ---")
            print(proposed[:6000])
            if len(proposed) > 6000:
                print("(proposed content truncated)")
    try:
        verdict = input(
            f"Type ACCEPT {delivery_id} to approve for a future apply "
            "stage (no files modified now): "
        )
    except (EOFError, KeyboardInterrupt):
        print("\ndeclined; nothing was modified.")
        return 1
    accepted = verdict.strip() == f"ACCEPT {delivery_id}"
    record = exec_mod.load_record(delivery_id) or exec_mod._blank_record(
        delivery_id, int(item.get("managed_project_id"))
    )
    sent_by_path = {f["path"]: f["content"] for f in files}
    record["proposal"] = {
        "summary": proposal.get("summary"),
        "files": [
            {
                "path": e.get("path"),
                "op": e.get("op")
                or ("create" if e.get("create") else "write"),
                "create": bool(e.get("create")),
                "original_sha256": e.get("original_sha256"),
                "proposed_sha256": e.get("proposed_sha256"),
                "original_content": sent_by_path.get(e.get("path"), ""),
                "proposed_content": e.get("proposed_content"),
            }
            for e in proposal.get("files", [])
        ],
        "accepted": accepted,
    }
    exec_mod.save_record(record)
    print("accepted for a future apply stage; no files were modified."
          if accepted else "declined; nothing was modified.")
    return 0


def _reconcile_interrupted_apply(
    record: dict, entries: list, verified: list[dict]
) -> str:
    """Classify an interrupted apply as done, clean, or conflicted.

    Returns "applied" (all files already match proposed content),
    "clean" (all files still match original content — safe to retry),
    or raises :class:`ExecutionError` (mixed state: manual inspection
    required, never silently replayed).
    """
    import os

    from devactive import execution as exec_mod

    by_path = {e["path"]: e for e in entries}
    states = []
    for target in verified:
        stored = by_path[target["path"]]
        op = exec_mod.entry_op(stored)
        if op == "create":
            # Created files: present+matching means applied; a clean
            # retry requires the name to be absent again.
            if not os.path.exists(target["target"]):
                states.append("clean")
                continue
            with open(target["target"], "rb") as fh:
                current = fh.read(exec_mod.APPLY_MAX_FILE_BYTES + 1)
            if exec_mod.hash_bytes(current) == stored["proposed_sha256"]:
                states.append("applied")
            else:
                raise exec_mod.ExecutionError(
                    f"Apply target {target['path']!r} matches neither the "
                    "absent nor the proposed state; manual inspection "
                    "is required."
                )
            continue
        if op == "delete":
            # Deleted files: absent means applied; present+matching
            # the original means clean. Anything else is uncertain.
            if not os.path.lexists(target["target"]):
                states.append("applied")
                continue
            with open(target["target"], "rb") as fh:
                current = fh.read(exec_mod.APPLY_MAX_FILE_BYTES + 1)
            if exec_mod.hash_bytes(current) == stored["original_sha256"]:
                states.append("clean")
            else:
                raise exec_mod.ExecutionError(
                    f"Apply target {target['path']!r} matches neither the "
                    "removed nor the original state; manual inspection "
                    "is required."
                )
            continue
        with open(target["target"], "rb") as fh:
            current = fh.read(exec_mod.APPLY_MAX_FILE_BYTES + 1)
        current_hash = exec_mod.hash_bytes(current)
        if current_hash == stored["proposed_sha256"]:
            states.append("applied")
        elif current_hash == stored["original_sha256"]:
            states.append("clean")
        else:
            raise exec_mod.ExecutionError(
                f"Apply target {target['path']!r} matches neither the "
                "original nor the proposed content; manual inspection "
                "is required."
            )
    if all(s == "applied" for s in states):
        return "applied"
    if all(s == "clean" for s in states):
        return "clean"
    raise exec_mod.ExecutionError(
        "Interrupted apply left files in a mixed state; manual "
        "inspection is required."
    )


def _verify_all_targets(exec_mod, root: str, entries: list) -> list:
    """Run the per-entry filesystem verifiers without writing anything.

    Dispatches on the canonical operation (create/delete/write/replace)
    so the pre-confirmation check and the post-approval preflight use
    exactly the same verification. Raises
    :class:`ExecutionError` on the first failure.
    """
    targets = []
    for entry in entries:
        op = exec_mod.entry_op(entry)
        if op == "create":
            target = exec_mod.verify_create_target(root, dict(entry))
            target["op"] = "create"
        elif op == "delete":
            target = exec_mod.verify_delete_target(root, dict(entry))
            target["op"] = "delete"
        else:
            target = exec_mod.verify_apply_target(root, dict(entry))
            target["op"] = op
        targets.append(target)
    return targets


def _execution_request_entries(exec_mod, root: str, request: dict) -> tuple[list, list]:
    """Validate a canonical request and preflight its exact file manifest."""
    import hashlib
    import os
    import re

    if request.get("state") != "issued":
        raise exec_mod.ExecutionError(
            f"Execution request is {request.get('state')}; a fresh review is "
            "required."
        )
    if request.get("publish_disabled") is not True:
        raise exec_mod.ExecutionError(
            "Request does not disable publishing; refusing execution."
        )
    if not re.fullmatch(r"[a-f0-9]{48}", str(request.get("request_id") or "")):
        raise exec_mod.ExecutionError("Request id is malformed.")
    if not re.fullmatch(r"[a-f0-9]{48}", str(request.get("nonce") or "")):
        raise exec_mod.ExecutionError("Request identity is incomplete.")
    if request.get("execution_attempt_id") is None:
        raise exec_mod.ExecutionError("Request has no reserved attempt.")
    for field in (
        "correction_run_id",
        "execution_attempt_id",
        "user_id",
        "device_id",
        "managed_project_id",
        "delivery_id",
        "review_id",
        "reviewer_user_id",
    ):
        value = request.get(field)
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise exec_mod.ExecutionError(
                f"Request binding {field!r} is invalid."
            )
    if exec_mod.execution_request_digest(request) != request.get(
        "request_digest"
    ):
        raise exec_mod.ExecutionError(
            "Execution request digest does not match its manifest."
        )
    operations = request.get("operations")
    if not isinstance(operations, list) or not 1 <= len(operations) <= 200:
        raise exec_mod.ExecutionError("Request operation count is invalid.")
    allowed = request.get("allowed_operation_types")
    source_hashes = request.get("source_hashes")
    proposed_hashes = request.get("proposed_hashes")
    if (
        not isinstance(allowed, list)
        or not all(isinstance(item, str) for item in allowed)
        or not isinstance(source_hashes, dict)
        or not isinstance(proposed_hashes, dict)
    ):
        raise exec_mod.ExecutionError("Request operation allowlist is invalid.")
    ordered = sorted(operations, key=lambda operation: operation.get("order", -1))
    expected_paths = [operation.get("target") for operation in ordered]
    if request.get("target_paths") != expected_paths:
        raise exec_mod.ExecutionError(
            "Request target list does not match the ordered operations."
        )
    entries = []
    seen_targets = set()
    total_bytes = 0
    for operation in ordered:
        if not isinstance(operation, dict):
            raise exec_mod.ExecutionError("Request operation is malformed.")
        op = operation.get("op")
        path = operation.get("target")
        order = operation.get("order")
        if (
            op not in ("write", "create", "replace", "delete")
            or op not in allowed
            or not isinstance(path, str)
            or isinstance(order, bool)
            or not isinstance(order, int)
            or order < 0
            or path in seen_targets
        ):
            raise exec_mod.ExecutionError(
                "Request contains an unsupported or duplicate operation."
            )
        seen_targets.add(path)
        content = operation.get("proposed_content")
        if op == "delete" and content is None:
            content = ""
        if not isinstance(content, str):
            raise exec_mod.ExecutionError(
                f"Approved content for {path!r} is missing."
            )
        proposed = content.encode("utf-8")
        total_bytes += len(proposed)
        if (
            len(proposed) > exec_mod.APPLY_MAX_FILE_BYTES
            or total_bytes > exec_mod.APPLY_MAX_TOTAL_BYTES
        ):
            raise exec_mod.ExecutionError(
                "Approved operation content exceeds local limits."
            )
        proposed_hash = hashlib.sha256(proposed).hexdigest()
        if proposed_hash != operation.get("proposed_hash"):
            raise exec_mod.ExecutionError(
                f"Approved content hash mismatch for {path!r}."
            )
        if proposed_hashes.get(path) != proposed_hash:
            raise exec_mod.ExecutionError(
                f"Request proposed hash map mismatch for {path!r}."
            )
        source_hash = operation.get("source_hash")
        if source_hashes.get(path) != source_hash:
            raise exec_mod.ExecutionError(
                f"Request source hash map mismatch for {path!r}."
            )
        mode = operation.get("mode", 0o644)
        if isinstance(mode, bool) or not isinstance(mode, int) or mode & ~0o777:
            raise exec_mod.ExecutionError(
                f"Approved file mode is invalid for {path!r}."
            )
        if op == "create":
            original_content = ""
            original_hash = exec_mod.hash_bytes(b"")
            if source_hash != original_hash:
                raise exec_mod.ExecutionError(
                    f"Create source hash mismatch for {path!r}."
                )
        else:
            located = exec_mod.locate_apply_target(root, path)
            if os.path.islink(located["target"]):
                raise exec_mod.ExecutionError(
                    f"Refusing symlink target {path!r}."
                )
            try:
                with open(located["target"], "rb") as source:
                    original_bytes = source.read(
                        exec_mod.APPLY_MAX_FILE_BYTES + 1
                    )
            except OSError as exc:
                raise exec_mod.ExecutionError(
                    f"Cannot read approved source {path!r}: {exc}"
                ) from exc
            if len(original_bytes) > exec_mod.APPLY_MAX_FILE_BYTES:
                raise exec_mod.ExecutionError(
                    f"Source file {path!r} exceeds local size limits."
                )
            try:
                original_content = original_bytes.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise exec_mod.ExecutionError(
                    f"Source file {path!r} is not valid UTF-8."
                ) from exc
            original_hash = hashlib.sha256(original_bytes).hexdigest()
            if original_hash != source_hash:
                raise exec_mod.ExecutionError(
                    f"Source hash mismatch for {path!r}."
                )
        entries.append(
            {
                "path": path,
                "op": op,
                "original_content": original_content,
                "original_sha256": original_hash,
                "proposed_content": content,
                "proposed_sha256": proposed_hash,
                "mode": mode,
                "order": order,
            }
        )
    if set(allowed) != {entry["op"] for entry in entries}:
        raise exec_mod.ExecutionError(
            "Request operation allowlist does not match the manifest."
        )
    if set(source_hashes) != seen_targets:
        raise exec_mod.ExecutionError("Request source manifest is inconsistent.")
    if set(proposed_hashes) != seen_targets:
        raise exec_mod.ExecutionError("Request proposal manifest is inconsistent.")
    return entries, _verify_all_targets(exec_mod, root, entries)


def _render_full_execution_diff(path: str, original: bytes, proposed: bytes) -> str:
    import difflib

    old_lines = original.decode("utf-8", errors="replace").splitlines()
    new_lines = proposed.decode("utf-8", errors="replace").splitlines()
    return "\n".join(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
            lineterm="",
        )
    )


def _execution_report(
    request: dict,
    *,
    state: str,
    results: list,
    before_hashes: dict,
    after_hashes: dict,
    backup_reference: str | None,
    backup_hash: str | None,
    rollback_state: str,
    error: str | None,
    started_at: str,
    completed_at: str,
) -> dict:
    import secrets

    return {
        "nonce": request["nonce"],
        "execution_attempt_id": request["execution_attempt_id"],
        "managed_project_id": request["managed_project_id"],
        "plan_digest": request["plan_digest"],
        "proposal_digest": request["proposal_digest"],
        "idempotency_key": secrets.token_hex(24),
        "operation_results": results,
        "before_hashes": before_hashes,
        "after_hashes": after_hashes,
        "backup_reference": backup_reference,
        "backup_hash": backup_hash,
        "rollback_state": rollback_state,
        "redacted_error": error,
        "started_at": started_at,
        "completed_at": completed_at,
        "state": state,
    }


def _interrupted_execution_report(
    request: dict, started_at: str | None
) -> dict:
    from datetime import datetime, timezone
    import secrets

    operations = sorted(
        request.get("operations") or [],
        key=lambda operation: operation.get("order", -1),
    )
    now = datetime.now(timezone.utc).isoformat()
    return {
        "nonce": request.get("nonce"),
        "execution_attempt_id": request.get("execution_attempt_id"),
        "managed_project_id": request.get("managed_project_id"),
        "plan_digest": request.get("plan_digest"),
        "proposal_digest": request.get("proposal_digest"),
        "idempotency_key": secrets.token_hex(24),
        "operation_results": [
            {
                "order": operation.get("order"),
                "op": operation.get("op"),
                "target": operation.get("target"),
                "ok": False,
                "before_hash": operation.get("source_hash"),
                "after_hash": None,
                "error": (
                    "Process ended before the operation outcome was recorded."
                ),
            }
            for operation in operations
        ],
        "before_hashes": request.get("source_hashes") or {},
        "after_hashes": {},
        "backup_reference": None,
        "backup_hash": None,
        "rollback_state": "partial",
        "redacted_error": (
            "Local process ended unexpectedly; execution outcome is unknown."
        ),
        "started_at": started_at or now,
        "completed_at": now,
        "state": "interrupted",
    }


def _apply_execution_request_local(
    exec_mod, root: str, delivery_id: int, request: dict, entries: list,
    verified: list, record: dict,
) -> dict:
    """Apply the already-approved manifest using confined apply primitives."""
    import os

    from datetime import datetime, timezone

    started_at = datetime.now(timezone.utc).isoformat()
    request_id = request["request_id"]
    quarantine = exec_mod.request_quarantine_dir(delivery_id, request_id)
    backups: dict[str, str] = {}
    backup_bytes: dict[str, bytes] = {}
    written: list[dict] = []
    before_hashes = {
        entry["path"]: entry["original_sha256"] for entry in entries
    }
    results_by_path = {
        entry["path"]: {
            "order": entry["order"],
            "op": entry["op"],
            "target": entry["path"],
            "ok": False,
            "before_hash": entry["original_sha256"],
            "after_hash": None,
            "error": "Operation was not completed.",
        }
        for entry in entries
    }
    try:
        for index, target in enumerate(verified):
            if target["op"] == "create":
                continue
            backup = exec_mod.backup_to_quarantine(
                quarantine, index, target["original"]
            )
            backups[target["path"]] = backup
            backup_bytes[target["path"]] = target["original"]
        record["execution_request"].update(
            {
                "status": "executing",
                "backups": backups,
                "started_at": started_at,
            }
        )
        record["apply"] = {
            "state": "applying",
            "at": started_at,
            "files": [target["path"] for target in verified],
            "backups": backups,
        }
        exec_mod.save_record(record)
        for target in verified:
            entry = next(item for item in entries if item["path"] == target["path"])
            written.append(target)
            if target["op"] == "create":
                exec_mod.create_file_confined(
                    target["target"],
                    target["proposed"],
                    target["mode"],
                )
                after_hash = entry["proposed_sha256"]
            elif target["op"] == "delete":
                # Revalidate the exact inode immediately before mutation,
                # then unlink it. Fail closed on substitution.
                exec_mod.delete_verified_target(
                    target["target"], entry["original_sha256"]
                )
                after_hash = None
            else:
                # Revalidate the exact inode and write through the same
                # fd, closing the check-to-write race; post-verify the
                # resulting bytes against the approved proposed hash.
                exec_mod.write_verified_target(target["target"], entry)
                after_hash = entry["proposed_sha256"]
            results_by_path[target["path"]] = {
                "order": entry["order"],
                "op": entry["op"],
                "target": entry["path"],
                "ok": True,
                "before_hash": entry["original_sha256"],
                "after_hash": after_hash,
                "error": None,
            }
            record["execution_request"]["completed_operations"] = [
                results_by_path[path]
                for path in (item["path"] for item in entries)
                if results_by_path[path]["ok"]
            ]
            exec_mod.save_record(record)
    except (OSError, exec_mod.ExecutionError) as exc:
        rollback_ok = True
        for target in reversed(written):
            try:
                if target["op"] == "create":
                    if os.path.lexists(target["target"]):
                        exec_mod.remove_created_file(
                            target["target"], target["proposed"]
                        )
                else:
                    exec_mod.restore_from_backup(
                        target["target"],
                        backups[target["path"]],
                        target["mode"],
                        target["original"],
                    )
            except (OSError, exec_mod.ExecutionError, KeyError):
                rollback_ok = False
        rollback_state = "rolled_back" if rollback_ok else "partial"
        for entry in entries:
            item = results_by_path[entry["path"]]
            item["ok"] = False
            item["error"] = "Execution failed; outcome is not verified."
            path = os.path.join(root, entry["path"])
            if os.path.isfile(path) and not os.path.islink(path):
                try:
                    with open(path, "rb") as current:
                        item["after_hash"] = exec_mod.hash_bytes(
                            current.read(exec_mod.APPLY_MAX_FILE_BYTES + 1)
                        )
                except OSError:
                    item["after_hash"] = None
        completed_at = datetime.now(timezone.utc).isoformat()
        report = _execution_report(
            request,
            state="failed",
            results=[results_by_path[e["path"]] for e in entries],
            before_hashes=before_hashes,
            after_hashes={
                path: item["after_hash"]
                for path, item in results_by_path.items()
                if item["after_hash"] is not None
            },
            backup_reference=f"local-quarantine:{request_id}",
            backup_hash=exec_mod.hash_bytes(
                b"".join(backup_bytes[path] for path in sorted(backup_bytes))
            ) if backup_bytes else None,
            rollback_state=rollback_state,
            error=exec_mod.redact_secrets(str(exc))[:2000],
            started_at=started_at,
            completed_at=completed_at,
        )
        record["apply"] = {
            "state": "rolled-back" if rollback_ok else "rollback-incomplete",
            "reason": exec_mod.redact_secrets(str(exc))[:2000],
            "at": completed_at,
            "backups": backups,
        }
        record["execution_request"].update(
            {"status": "report_pending", "report": report}
        )
        exec_mod.save_record(record)
        return report

    completed_at = datetime.now(timezone.utc).isoformat()
    after_hashes = {
        path: item["after_hash"]
        for path, item in results_by_path.items()
        if item["after_hash"] is not None
    }
    report = _execution_report(
        request,
        state="completed",
        results=[results_by_path[e["path"]] for e in entries],
        before_hashes=before_hashes,
        after_hashes=after_hashes,
        backup_reference=f"local-quarantine:{request_id}",
        backup_hash=exec_mod.hash_bytes(
            b"".join(backup_bytes[path] for path in sorted(backup_bytes))
        ) if backup_bytes else None,
        rollback_state="none",
        error=None,
        started_at=started_at,
        completed_at=completed_at,
    )
    record["apply"] = {
        "state": "applied",
        "at": completed_at,
        "files": [target["path"] for target in verified],
        "backups": backups,
    }
    record["execution_request"].update(
        {"status": "report_pending", "report": report}
    )
    exec_mod.save_record(record)
    return report


def _cmd_apply_execution_request(
    delivery_id: int,
    config: dict,
    device_uuid: str,
    secret: str,
    record: dict | None,
) -> int | None:
    """Run the M3 request lifecycle; None means no M3 request exists."""
    import os
    from datetime import datetime, timezone

    from devactive import execution as exec_mod
    from devactive.api import (
        ApiError,
        get_delivery as api_get_delivery,
        get_execution_request,
        start_execution_request,
        submit_execution_request_report,
    )

    api_url = config.get("api_url", "")
    try:
        request = get_execution_request(
            api_url, device_uuid, secret, delivery_id
        )
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if request is None:
        return None
    if request.get("state") != "issued":
        print(
            f"error: execution request is {request.get('state')}; "
            "a fresh review is required.",
            file=sys.stderr,
        )
        return 1
    if record is None:
        record = exec_mod._blank_record(
            delivery_id, int(request.get("managed_project_id", 0))
        )
    elif int(record.get("project_id", -1)) != int(
        request.get("managed_project_id", -2)
    ):
        print(
            "error: journal project does not match the authorized request.",
            file=sys.stderr,
        )
        return 1
    prior = record.get("execution_request")
    if isinstance(prior, dict) and prior.get("request_id") == request.get(
        "request_id"
    ):
        if prior.get("report") is not None:
            print(
                "error: this request already has a stored report; "
                "use `devactive tasks report` or `devactive tasks verify`.",
                file=sys.stderr,
            )
            return 1
        if prior.get("status") in ("executing", "report_pending"):
            print(
                "error: this request was already started; refusing replay. "
                "Reconcile its stored outcome before proceeding.",
                file=sys.stderr,
            )
            return 1
    if request.get("delivery_id") != delivery_id:
        print("error: request is bound to another delivery.", file=sys.stderr)
        return 1
    try:
        item = api_get_delivery(api_url, device_uuid, secret, delivery_id)
        if item.get("status") not in ("claimed", "delivered"):
            raise exec_mod.ExecutionError(
                f"Delivery is {item.get('status')}; refusing execution."
            )
        if int(item.get("managed_project_id", -1)) != int(
            request.get("managed_project_id", -2)
        ):
            raise exec_mod.ExecutionError(
                "Delivery does not match the execution request project."
            )
        project = exec_mod.fetch_authorized_project(
            api_url,
            device_uuid,
            secret,
            int(request["managed_project_id"]),
        )
        root = exec_mod.resolve_project_root(
            registered_local_path=str(project.get("local_path") or ""),
            scan_roots=[str(value) for value in (config.get("scan_roots") or [])],
        )
        entries, verified = _execution_request_entries(
            exec_mod, root, request
        )
    except (ApiError, KeyError, TypeError, ValueError,
            exec_mod.ExecutionError) as exc:
        print(f"error: refusing execution request: {exc}", file=sys.stderr)
        return 1
    expiry = request.get("expires_at")
    try:
        expires_at = datetime.fromisoformat(str(expiry))
        if expires_at.tzinfo is None or expires_at <= datetime.now(timezone.utc):
            raise ValueError("expired")
    except ValueError:
        print("error: execution request is expired or has invalid expiry.",
              file=sys.stderr)
        return 1

    print(
        f"Authorized execution request {request['request_id']} for "
        f"project #{request['managed_project_id']} under {root}"
    )
    operation_types = sorted({entry["op"] for entry in entries})
    risk = (
        "destructive (delete/replace)"
        if {"delete", "replace"} & set(operation_types)
        else "file modification"
    )
    print(
        f"  task/delivery: #{delivery_id}; user: {request['user_id']}; "
        f"device: {request['device_id']}"
    )
    print(
        f"  correction run: {request['correction_run_id']}; attempt: "
        f"{request['execution_attempt_id']}"
    )
    print(
        f"  review: {request.get('review_id')} by "
        f"{request.get('reviewer_user_id')}; plan digest: "
        f"{request['plan_digest']}"
    )
    print(
        f"  proposal digest: {request['proposal_digest']}; "
        f"source fingerprint: {request['source_state_fingerprint']}"
    )
    print(
        f"  operations: {len(entries)} ({', '.join(operation_types)}); "
        f"risk: {risk}; expires: {expiry}"
    )
    print("Approved operations and complete proposed changes:")
    for target in verified:
        entry = next(value for value in entries if value["path"] == target["path"])
        print(f"--- {entry['op']} {entry['path']}")
        print(
            f"source sha256: {entry['original_sha256']}; "
            f"proposed sha256: {entry['proposed_sha256']}"
        )
        if entry["op"] == "delete":
            print(exec_mod.redact_secrets(
                entry["original_content"]
            ))
        else:
            print(exec_mod.redact_secrets(
                _render_full_execution_diff(
                    entry["path"],
                    target["original"],
                    target["proposed"],
                )
            ))
    try:
        answer = input(
            f"Type APPLY {delivery_id} {request['proposal_digest']} "
            "to execute exactly this request: "
        )
    except (EOFError, KeyboardInterrupt):
        print("\nnot applied; request remains unstarted.")
        return 1
    if answer.strip() != f"APPLY {delivery_id} {request['proposal_digest']}":
        print("not applied; request remains unstarted.")
        return 1
    for entry in entries:
        if entry["op"] in ("delete", "replace"):
            verb = "DELETE" if entry["op"] == "delete" else "REPLACE"
            try:
                specific = input(
                    f"Type {verb} {delivery_id} {entry['path']} to confirm: "
                )
            except (EOFError, KeyboardInterrupt):
                print("\nnot applied; request remains unstarted.")
                return 1
            if specific.strip() != f"{verb} {delivery_id} {entry['path']}":
                print("not applied; request remains unstarted.")
                return 1

    record["project_id"] = int(request["managed_project_id"])
    record["execution_request"] = {
        "request_id": request["request_id"],
        "request": request,
        "status": "approved_locally",
        "report": None,
    }
    exec_mod.save_record(record)
    try:
        with exec_mod.checkout_lock(root):
            fresh = get_execution_request(
                api_url, device_uuid, secret, delivery_id
            )
            if (
                fresh is None
                or fresh.get("state") != "issued"
                or fresh.get("request_digest") != request.get("request_digest")
                or exec_mod.execution_request_digest(fresh)
                != request.get("request_digest")
            ):
                raise exec_mod.ExecutionError(
                    "Request changed, expired, or was invalidated after approval."
                )
            fresh_item = api_get_delivery(
                api_url, device_uuid, secret, delivery_id
            )
            fresh_project = exec_mod.fetch_authorized_project(
                api_url,
                device_uuid,
                secret,
                int(request["managed_project_id"]),
            )
            fresh_root = exec_mod.resolve_project_root(
                registered_local_path=str(
                    fresh_project.get("local_path") or ""
                ),
                scan_roots=[
                    str(value) for value in (config.get("scan_roots") or [])
                ],
            )
            if (
                int(fresh_item.get("managed_project_id", -1))
                != int(request["managed_project_id"])
                or fresh.get("delivery_id") != delivery_id
                or fresh.get("execution_attempt_id")
                != request.get("execution_attempt_id")
                or fresh.get("device_id") != request.get("device_id")
                or fresh.get("user_id") != request.get("user_id")
            ):
                raise exec_mod.ExecutionError(
                    "Refreshed request bindings changed after approval."
                )
            if (
                fresh_item.get("status") not in ("claimed", "delivered")
                or int(fresh_item.get("managed_project_id", -1))
                != int(request["managed_project_id"])
                or fresh_root != root
            ):
                raise exec_mod.ExecutionError(
                    "Delivery or project authorization changed after approval."
                )
            fresh_entries, fresh_targets = _execution_request_entries(
                exec_mod, fresh_root, fresh
            )
            if fresh_entries != entries:
                raise exec_mod.ExecutionError(
                    "Operation manifest changed after approval."
                )
            record["execution_request"]["status"] = "start_pending"
            exec_mod.save_record(record)
            start = start_execution_request(
                api_url, device_uuid, secret, request["request_id"]
            )
            if (
                start.get("duplicate") is True
                or start.get("state") != "executing"
                or start.get("request_id") != request.get("request_id")
                or start.get("execution_attempt_id")
                != request.get("execution_attempt_id")
                or start.get("managed_project_id")
                != request.get("managed_project_id")
                or start.get("delivery_id") != delivery_id
                or start.get("proposal_digest")
                != request.get("proposal_digest")
            ):
                raise exec_mod.ExecutionError(
                    "Backend did not grant a new start for this attempt."
                )
            record["execution_request"].update(
                {"status": "executing", "started_at": exec_mod._utcnow()}
            )
            exec_mod.save_record(record)
            report = _apply_execution_request_local(
                exec_mod,
                root,
                delivery_id,
                request,
                fresh_entries,
                fresh_targets,
                record,
            )
    except (ApiError, exec_mod.ExecutionError) as exc:
        current = record.get("execution_request") or {}
        if current.get("status") == "start_pending":
            current["status"] = "start_uncertain"
            exec_mod.save_record(record)
            print(
                f"error: request start could not be confirmed: {exc}; "
                "do not retry execution. Use `devactive tasks report "
                f"{delivery_id}` to reconcile.",
                file=sys.stderr,
            )
            return 1
        if current.get("status") != "executing":
            print(f"error: request was not executed: {exc}", file=sys.stderr)
            return 1
        print(
            f"error: execution outcome is uncertain; do not retry: {exc}",
            file=sys.stderr,
        )
        return 1

    try:
        report_result = submit_execution_request_report(
            api_url,
            device_uuid,
            secret,
            request["request_id"],
            report,
        )
    except ApiError as exc:
        print(
            f"error: local report is saved but not acknowledged: {exc}; "
            "retry with `devactive tasks report "
            f"{delivery_id}`.",
            file=sys.stderr,
        )
        return 1
    if report_result.get("request_id") != request.get("request_id"):
        print(
            "error: backend report acknowledgement is for another request.",
            file=sys.stderr,
        )
        return 1
    record["execution_request"].update(
        {
            "status": "reported",
            "report_ack": report_result,
            "report": report,
        }
    )
    exec_mod.save_record(record)
    if report.get("state") != "completed":
        print(
            f"execution request reported as {report.get('state')}; "
            "independent verification was not run.",
            file=sys.stderr,
        )
        return 1
    print(
        f"reported execution request {request['request_id']} "
        f"(attempt {request['execution_attempt_id']}); device report is "
        "a claim, not verification."
    )
    return cmd_tasks_verify(str(delivery_id))


def cmd_tasks_apply(task_id: str) -> int:
    """Apply an accepted proposal after re-verification and approval."""
    import hashlib as hashlib_module
    import os

    from devactive import execution as exec_mod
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
    api_url = config.get("api_url", "")
    record = exec_mod.load_record(delivery_id)
    m3_result = _cmd_apply_execution_request(
        delivery_id, config, device_uuid, secret, record
    )
    if m3_result is not None:
        return m3_result
    proposal = (record or {}).get("proposal")
    if (
        record is None
        or not isinstance(proposal, dict)
        or proposal.get("accepted") is not True
    ):
        print(
            f"error: no accepted proposal for #{task_id} "
            "(run `devactive tasks propose` and accept first).",
            file=sys.stderr,
        )
        return 1
    entries = proposal.get("files") or []
    if not entries:
        print("error: accepted proposal has no files.", file=sys.stderr)
        return 1
    try:
        item = api_get_delivery(api_url, device_uuid, secret, delivery_id)
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if item.get("status") not in ("claimed", "delivered"):
        print(
            f"error: #{delivery_id} is {item.get('status')}; apply "
            "requires a claimed delivery.",
            file=sys.stderr,
        )
        return 1
    if int(item.get("managed_project_id")) != record.get("project_id"):
        print(
            f"error: delivery #{delivery_id} is not for the recorded "
            "project; refusing.",
            file=sys.stderr,
        )
        return 1
    try:
        project = exec_mod.fetch_authorized_project(
            api_url, device_uuid, secret, record["project_id"]
        )
        root = exec_mod.resolve_project_root(
            registered_local_path=str(project.get("local_path") or ""),
            scan_roots=[str(r) for r in (config.get("scan_roots") or [])],
        )
    except exec_mod.ExecutionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if isinstance(record.get("apply"), dict) and record["apply"].get(
        "state"
    ) == "applied":
        print(
            f"error: #{delivery_id} was already applied; refusing a "
            "duplicate.",
            file=sys.stderr,
        )
        return 1
    seen_paths: set[str] = set()
    for entry in entries:
        # Explicitly unknown operations are rejected here. Entries
        # without an op predate operation tracking and fall back to
        # the legacy create flag inside entry_op().
        raw_op = entry.get("op")
        if raw_op is not None and raw_op not in (
            "write", "create", "delete", "replace"
        ):
            print(
                f"error: unknown operation {raw_op!r} for "
                f"{entry.get('path')!r}; request a fresh proposal.",
                file=sys.stderr,
            )
            return 1
        if entry.get("path") in seen_paths:
            print(
                f"error: duplicate proposal entry for "
                f"{entry.get('path')!r}; refusing.",
                file=sys.stderr,
            )
            return 1
        seen_paths.add(entry.get("path"))
    for entry in entries:
        op = exec_mod.entry_op(entry)
        for key in ("path", "original_sha256", "proposed_sha256"):
            if not isinstance(entry.get(key), str) or not entry[key]:
                print(
                    "error: accepted proposal is missing appliable "
                    "content; request a fresh proposal.",
                    file=sys.stderr,
                )
                return 1
        if not isinstance(entry.get("proposed_content"), str) or (
            not entry["proposed_content"] and op != "delete"
        ):
            print(
                "error: accepted proposal is missing appliable "
                "content; request a fresh proposal.",
                file=sys.stderr,
            )
            return 1
        if not isinstance(entry.get("original_content"), str):
            print(
                "error: accepted proposal is missing appliable "
                "content; request a fresh proposal.",
                file=sys.stderr,
            )
            return 1
        if hashlib_module.sha256(
            entry["original_content"].encode("utf-8")
        ).hexdigest() != entry["original_sha256"]:
            print(
                "error: stored original content does not match its "
                "hash; request a fresh proposal.",
                file=sys.stderr,
            )
            return 1
        if hashlib_module.sha256(
            entry["proposed_content"].encode("utf-8")
        ).hexdigest() != entry["proposed_sha256"]:
            print(
                "error: stored proposed content does not match its "
                "hash; request a fresh proposal.",
                file=sys.stderr,
            )
            return 1
    if isinstance(record.get("apply"), dict) and record["apply"].get(
        "state"
    ) == "applying":
        try:
            resolved = [
                exec_mod.locate_apply_target(root, entry.get("path"))
                for entry in entries
            ]
        except exec_mod.ExecutionError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        try:
            outcome = _reconcile_interrupted_apply(
                record, entries, resolved
            )
        except exec_mod.ExecutionError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if outcome == "applied":
            record["apply"] = {
                "state": "applied",
                "reason": "reconciled after interruption",
                "at": exec_mod._utcnow(),
                "files": [t["path"] for t in resolved],
            }
            exec_mod.save_record(record)
            print("previous apply already completed; nothing rewritten.")
            _report_outcome(
                api_url, device_uuid, secret, delivery_id, record,
                {"status": "completed",
                 "changed_files": [t["path"] for t in resolved]},
                summary=f"supervised apply for delivery #{delivery_id}",
            )
            return 0
        record["apply"] = None
        exec_mod.save_record(record)
        print("previous interrupted apply left no changes; re-verified.")
    try:
        verified = _verify_all_targets(exec_mod, root, entries)
    except exec_mod.ExecutionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        record["apply"] = {
            "state": "failed",
            "reason": str(exc),
            "at": exec_mod._utcnow(),
        }
        exec_mod.save_record(record)
        _report_outcome(
            api_url, device_uuid, secret, delivery_id, record,
            {"status": "failed", "reason": str(exc), "changed_files": []},
            summary=f"supervised apply for delivery #{delivery_id}",
        )
        return 1
    digest = exec_mod.proposal_digest(entries)
    by_op: dict[str, list] = {}
    for target in verified:
        by_op.setdefault(target["op"], []).append(target)
    print(f"applying {len(verified)} file(s) under {root} "
          f"(proposal {digest}):")
    for label, key, mark in (
        ("new files (will be created)", "create", "+"),
        ("modified files", "write", "~"),
        ("replaced files", "replace", "="),
        ("deleted files", "delete", "-"),
    ):
        if by_op.get(key):
            print(f"{label}:")
            for target in by_op[key]:
                print(f"  {mark} {target['path']}")
    for target in verified:
        if target["op"] == "delete":
            preview = exec_mod.redact_secrets(
                target["original"][:6000].decode("utf-8", errors="replace")
            )
            print(f"--- {target['path']} (deleted; current content:)")
            print(preview)
            continue
        diff = exec_mod.redact_secrets(
            exec_mod.render_apply_diff(
                target["path"], target["original"], target["proposed"]
            )
        )
        print(f"--- {target['path']}")
        print(diff)
    try:
        answer = input(
            f"Type APPLY {delivery_id} {digest} to write these files: "
        )
    except (EOFError, KeyboardInterrupt):
        print("\nnot applied; nothing was written.")
        return 1
    if answer.strip() != f"APPLY {delivery_id} {digest}":
        print("not applied; nothing was written.")
        return 1
    for target in verified:
        if target["op"] not in ("delete", "replace"):
            continue
        verb = "DELETE" if target["op"] == "delete" else "REPLACE"
        try:
            specific = input(
                f"Type {verb} {delivery_id} {target['path']} to confirm: "
            )
        except (EOFError, KeyboardInterrupt):
            print("\nnot applied; nothing was written.")
            return 1
        if specific.strip() != f"{verb} {delivery_id} {target['path']}":
            print("not applied; nothing was written.")
            return 1
    # Post-approval preflight (Stage 3.6K): anything may have changed
    # while the confirmation prompts were displayed — file contents,
    # symlinks, creation targets, device/project authorization, the
    # delivery itself, or the stored proposal. Revalidate everything
    # from freshly loaded state before the first filesystem mutation.
    # Any failure refuses the whole proposal with nothing written.
    try:
        fresh_record = exec_mod.load_record(delivery_id)
        fresh_proposal = (fresh_record or {}).get("proposal")
        fresh_entries = (
            fresh_proposal.get("files")
            if isinstance(fresh_proposal, dict)
            else None
        )
        if (
            fresh_record is None
            or not isinstance(fresh_proposal, dict)
            or fresh_proposal.get("accepted") is not True
            or not isinstance(fresh_entries, list)
            or not fresh_entries
        ):
            raise exec_mod.ExecutionError(
                "stored proposal changed after approval; refusing."
            )
        # Approval is bound to the exact confirmed digest, and the
        # stored entries must additionally be byte-identical to what
        # was displayed: same operations, paths, hashes and contents.
        if exec_mod.proposal_digest(fresh_entries) != digest:
            raise exec_mod.ExecutionError(
                "proposal changed after approval; refusing."
            )
        if fresh_entries != entries:
            raise exec_mod.ExecutionError(
                "proposal changed after approval; refusing."
            )
        for fresh in fresh_entries:
            op = exec_mod.entry_op(fresh)
            if not isinstance(fresh.get("proposed_content"), str) or (
                not fresh["proposed_content"] and op != "delete"
            ):
                raise exec_mod.ExecutionError(
                    "stored proposal content changed after approval; "
                    "refusing."
                )
            if not isinstance(fresh.get("original_content"), str):
                raise exec_mod.ExecutionError(
                    "stored proposal content changed after approval; "
                    "refusing."
                )
            if hashlib_module.sha256(
                fresh["original_content"].encode("utf-8")
            ).hexdigest() != fresh.get("original_sha256"):
                raise exec_mod.ExecutionError(
                    "stored original content changed after approval; "
                    "refusing."
                )
            if hashlib_module.sha256(
                fresh["proposed_content"].encode("utf-8")
            ).hexdigest() != fresh.get("proposed_sha256"):
                raise exec_mod.ExecutionError(
                    "stored proposed content changed after approval; "
                    "refusing."
                )
        # Device, delivery and project authorization are rechecked
        # against the backend: revocation during approval must refuse.
        fresh_item = api_get_delivery(
            api_url, device_uuid, secret, delivery_id
        )
        if fresh_item.get("status") not in ("claimed", "delivered"):
            raise exec_mod.ExecutionError(
                f"delivery #{delivery_id} is now "
                f"{fresh_item.get('status')}; refusing."
            )
        if (
            int(fresh_item.get("managed_project_id"))
            != fresh_record.get("project_id")
        ):
            raise exec_mod.ExecutionError(
                f"delivery #{delivery_id} is no longer bound to the "
                "approved project; refusing."
            )
        fresh_project = exec_mod.fetch_authorized_project(
            api_url, device_uuid, secret, fresh_record["project_id"]
        )
        fresh_root = exec_mod.resolve_project_root(
            registered_local_path=str(fresh_project.get("local_path") or ""),
            scan_roots=[str(r) for r in (config.get("scan_roots") or [])],
        )
        if fresh_root != root:
            raise exec_mod.ExecutionError(
                "project root changed after approval; refusing."
            )
        verified = _verify_all_targets(exec_mod, fresh_root, fresh_entries)
        entries = fresh_entries
    except (ApiError, exec_mod.ExecutionError) as exc:
        reason = (
            f"post-approval revalidation failed ({exc}); nothing was "
            "written"
        )
        print(f"error: {reason}", file=sys.stderr)
        record["apply"] = {
            "state": "failed",
            "reason": reason,
            "at": exec_mod._utcnow(),
        }
        exec_mod.save_record(record)
        _report_outcome(
            api_url, device_uuid, secret, delivery_id, record,
            {"status": "failed", "reason": reason, "changed_files": []},
            summary=f"supervised apply for delivery #{delivery_id}",
        )
        return 1
    try:
        quarantine = exec_mod.quarantine_dir(delivery_id)
        backups: dict[str, str] = {}
        index = 0
        for target in verified:
            if target["op"] not in ("delete", "replace"):
                continue
            backups[target["path"]] = exec_mod.backup_to_quarantine(
                quarantine, index, target["original"]
            )
            index += 1
    except (OSError, exec_mod.ExecutionError) as exc:
        print(f"error: backup failed, nothing was written: {exc}",
              file=sys.stderr)
        record["apply"] = {
            "state": "failed",
            "reason": f"backup failed ({exc}); nothing was written",
            "at": exec_mod._utcnow(),
        }
        exec_mod.save_record(record)
        _report_outcome(
            api_url, device_uuid, secret, delivery_id, record,
            {"status": "failed",
             "reason": record["apply"]["reason"],
             "changed_files": []},
            summary=f"supervised apply for delivery #{delivery_id}",
        )
        return 1
    record["apply"] = {
        "state": "applying",
        "at": exec_mod._utcnow(),
        "files": [t["path"] for t in verified],
        "backups": backups,
    }
    exec_mod.save_record(record)
    written: list[dict] = []
    try:
        for target in verified:
            op = target["op"]
            if op == "create":
                exec_mod.create_file_confined(
                    target["target"], target["proposed"], target["mode"]
                )
            elif op == "delete":
                os.unlink(target["target"])
                if os.path.lexists(target["target"]):
                    raise OSError(
                        f"deletion of {target['path']} could not be verified"
                    )
            else:
                exec_mod.write_file_confined(
                    target["target"], target["proposed"], target["mode"]
                )
            written.append(target)
            record["apply"] = {
                "state": "applying",
                "at": exec_mod._utcnow(),
                "files": [t["path"] for t in written],
                "backups": backups,
            }
            exec_mod.save_record(record)
        for target in verified:
            if target["op"] == "delete":
                if os.path.lexists(target["target"]):
                    raise OSError(
                        f"post-delete mismatch for {target['path']}"
                    )
                continue
            with open(target["target"], "rb") as fh:
                current = fh.read(exec_mod.APPLY_MAX_FILE_BYTES + 1)
            if exec_mod.hash_bytes(current) != next(
                e["proposed_sha256"]
                for e in entries
                if e["path"] == target["path"]
            ):
                raise OSError(f"post-write mismatch for {target['path']}")
    except (OSError, exec_mod.ExecutionError) as exc:
        restored_ok = True
        restored: list[str] = []
        removed: list[str] = []
        for target in reversed(written):
            try:
                if target["op"] == "create":
                    exec_mod.remove_created_file(
                        target["target"], target["proposed"]
                    )
                    removed.append(target["path"])
                elif target["op"] in ("delete", "replace"):
                    exec_mod.restore_from_backup(
                        target["target"],
                        backups[target["path"]],
                        target["mode"],
                        target["original"],
                    )
                    restored.append(target["path"])
                else:
                    exec_mod.write_file_confined(
                        target["target"], target["original"], target["mode"]
                    )
                    with open(target["target"], "rb") as fh:
                        check = fh.read(exec_mod.APPLY_MAX_FILE_BYTES + 1)
                    if exec_mod.hash_bytes(check) != next(
                        e["original_sha256"]
                        for e in entries
                        if e["path"] == target["path"]
                    ):
                        restored_ok = False
                    else:
                        restored.append(target["path"])
            except (OSError, exec_mod.ExecutionError):
                restored_ok = False
        record["apply"] = {
            "state": "rolled-back",
            "reason": f"write failed ({exc}); "
            + (
                f"restored {', '.join(restored)}"
                + (
                    f"; removed created {', '.join(removed)}"
                    if removed
                    else ""
                )
                if restored_ok
                else "RESTORE INCOMPLETE — manual check required"
            ),
            "at": exec_mod._utcnow(),
            "backups": backups,
        }
        exec_mod.save_record(record)
        print(f"error: apply failed and was rolled back: {exc}",
              file=sys.stderr)
        _report_outcome(
            api_url, device_uuid, secret, delivery_id, record,
            {"status": "failed",
             "reason": record["apply"]["reason"],
             "changed_files": []},
            summary=f"supervised apply for delivery #{delivery_id}",
        )
        return 1
    record["apply"] = {
        "state": "applied",
        "at": exec_mod._utcnow(),
        "files": [t["path"] for t in verified],
        "backups": backups,
    }
    exec_mod.save_record(record)
    changed = [t["path"] for t in verified]
    deleted = sorted(t["path"] for t in verified if t["op"] == "delete")
    replaced = sorted(t["path"] for t in verified if t["op"] == "replace")
    print(f"applied {len(changed)} file(s); no commit, push, or publish ran.")
    _report_outcome(
        api_url, device_uuid, secret, delivery_id, record,
        {"status": "completed",
         "changed_files": changed,
         "output": (
             f"applied: {', '.join(changed)}"
             + (f"; deleted: {', '.join(deleted)}" if deleted else "")
             + (f"; replaced: {', '.join(replaced)}" if replaced else "")
         )},
        summary=f"supervised apply for delivery #{delivery_id}",
    )
    return 0


def cmd_tasks_repair_propose(args) -> int:
    """Convert a validated repair plan to a supervised proposal and
    store it in the journal as accepted.

    Calls the backend ``repair-proposal`` endpoint to convert the plan
    via ``repair_plan_to_proposal``. The returned proposal is stored in
    the CLI execution journal with ``accepted=True`` so that
    ``devactive tasks apply`` can process it through the existing
    supervised apply flow. No files are written here.
    """
    import json as _json

    from devactive import execution as exec_mod
    from devactive.api import (
        get_delivery as api_get_delivery,
        request_repair_proposal as api_request_repair_proposal,
    )

    try:
        delivery_id = int(args.task_id)
    except ValueError:
        print(f"error: invalid task ID: {args.task_id}", file=sys.stderr)
        return 2
    config = load_config()
    creds = _require_device(config)
    if creds is None:
        return 1
    device_uuid, secret = creds
    api_url = config.get("api_url", "")

    # Read plan from file.
    plan_path = getattr(args, "plan_file", None)
    if not plan_path:
        print(
            "error: --plan-file is required for repair-propose.",
            file=sys.stderr,
        )
        return 2
    try:
        with open(plan_path, "r", encoding="utf-8") as fh:
            plan = _json.load(fh)
    except (OSError, ValueError) as exc:
        print(f"error: cannot read plan file {plan_path!r}: {exc}",
              file=sys.stderr)
        return 2

    # Read optional findings and evidence.
    findings = []
    evidence = []
    findings_path = getattr(args, "findings_file", None)
    if findings_path:
        try:
            with open(findings_path, "r", encoding="utf-8") as fh:
                findings = _json.load(fh)
        except (OSError, ValueError) as exc:
            print(f"error: cannot read findings file {findings_path!r}: "
                  f"{exc}", file=sys.stderr)
            return 2
    evidence_path = getattr(args, "evidence_file", None)
    if evidence_path:
        try:
            with open(evidence_path, "r", encoding="utf-8") as fh:
                evidence = _json.load(fh)
        except (OSError, ValueError) as exc:
            print(f"error: cannot read evidence file {evidence_path!r}: "
                  f"{exc}", file=sys.stderr)
            return 2

    # Fetch delivery to verify authorization and get project ID.
    try:
        item = api_get_delivery(api_url, device_uuid, secret, delivery_id)
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if item.get("status") not in ("claimed", "delivered"):
        print(
            f"error: #{delivery_id} is {item.get('status')}; repair "
            "proposal requires a claimed delivery.",
            file=sys.stderr,
        )
        return 1
    project_id = int(item.get("managed_project_id"))

    # Call backend to convert plan to supervised proposal.
    try:
        proposal = api_request_repair_proposal(
            api_url, device_uuid, secret, delivery_id,
            plan=plan,
            investigation_findings=findings,
            evidence_items=evidence,
        )
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    # Store in journal as accepted.
    record = exec_mod.store_repair_proposal(
        delivery_id, project_id, proposal
    )
    print(
        f"repair proposal for #{delivery_id} accepted for a future "
        "apply stage; no files were modified."
    )
    print(f"  summary: {proposal.get('summary') or '(no summary)'}")
    for entry in proposal.get("files", []):
        op = entry.get("op") or (
            "create" if entry.get("create") else "write"
        )
        mark = {"create": "+", "write": "~", "delete": "-",
                "replace": "="}.get(op, "?")
        print(f"  {mark} {op}: {entry.get('path')}")
    print(f"  run: devactive tasks apply {delivery_id}")

    # Persist proposal to backend for Agent Console visibility
    # (cross-interface continuity).
    device = config.get("device") or {}
    token = device.get("token")
    if token:
        experience_id = item.get("experience_id")
        if experience_id:
            try:
                from devactive.api import _request as api_request
                api_request(
                    "POST",
                    f"{api_url}/agent-tasks/{experience_id}/propose",
                    body={"proposal": proposal},
                    headers={"Authorization": f"Bearer {token}"},
                )
            except Exception as exc:
                print(
                    f"warning: could not persist proposal to backend: "
                    f"{exc}",
                    file=sys.stderr,
                )
    return 0


def cmd_tasks_verify(task_id: str) -> int:
    """Verify a repaired project against approved criteria.

    Collects read-only evidence from the local project for each
    approved check, submits results to the backend, triggers the
    existing evaluation engine, and displays the decision.
    """
    import ast
    import json
    import os

    from devactive import execution as exec_mod
    from devactive.api import (
        ApiError,
        evaluate_verification_run,
        get_delivery as api_get_delivery,
        request_verification_run,
        submit_check_results,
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
    scan_roots = [str(r) for r in (config.get("scan_roots") or [])]
    if not scan_roots:
        print(
            "error: no scan directories configured "
            "(run `devactive scan-root add <dir>`).",
            file=sys.stderr,
        )
        return 1

    # Fetch the delivery and confirm it is claimable.
    try:
        item = api_get_delivery(api_url, device_uuid, secret, delivery_id)
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if item.get("status") not in ("claimed", "delivered"):
        print(
            f"error: #{delivery_id} is {item.get('status')}; verification "
            "requires a claimed delivery.",
            file=sys.stderr,
        )
        return 1

    project_id = int(item.get("managed_project_id"))
    record = exec_mod.load_record(delivery_id) or exec_mod._blank_record(
        delivery_id, project_id
    )
    m3 = record.get("execution_request")
    request_id = None
    attempt_id = None
    if isinstance(m3, dict):
        stored_request = m3.get("request")
        if (
            m3.get("status") != "reported"
            or not isinstance(m3.get("report"), dict)
            or m3["report"].get("state") != "completed"
            or not isinstance(stored_request, dict)
        ):
            print(
                "error: exact-attempt verification requires a completed "
                "execution report.",
                file=sys.stderr,
            )
            return 1
        request_id = str(m3.get("request_id") or "")
        attempt_id = stored_request.get("execution_attempt_id")
        if not request_id or attempt_id is None:
            print(
                "error: stored execution request binding is incomplete.",
                file=sys.stderr,
            )
            return 1

    # Reauthorize project and resolve the local root using CLI-side
    # scan-root validation. Never trust a backend-returned path to
    # authorize filesystem access.
    try:
        project = exec_mod.fetch_authorized_project(
            api_url, device_uuid, secret, project_id
        )
        root = exec_mod.resolve_project_root(
            registered_local_path=str(project.get("local_path") or ""),
            scan_roots=scan_roots,
        )
    except exec_mod.ExecutionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    # Create the backend verification run and immutable snapshot.
    try:
        run_info = m3.get("verification_run_info") if request_id else None
        if not isinstance(run_info, dict):
            run_info = request_verification_run(
                api_url,
                device_uuid,
                secret,
                delivery_id,
                request_id=request_id,
            )
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    run_id = int(run_info.get("run_id", 0))
    if run_id <= 0:
        print("error: backend did not return a valid run id.",
              file=sys.stderr)
        return 1
    if request_id and (
        run_info.get("request_id") != request_id
        or run_info.get("execution_attempt_id") != attempt_id
    ):
        print(
            "error: verification run is not bound to the exact execution "
            "attempt.",
            file=sys.stderr,
        )
        return 1
    if request_id:
        m3["verification_run_info"] = run_info
        m3["verification_run_id"] = run_id
        exec_mod.save_record(record)
    criteria = run_info.get("criteria") or []

    # Collect read-only evidence for every check in the snapshot.
    results = []
    for criterion in criteria:
        for check in criterion.get("checks") or []:
            check_id = int(check["id"])
            method = check.get("method")
            target_ref = check.get("target_ref")
            criterion_id = int(check.get("criterion_id", 0))

            # Human-review checks: never evaluated by machine.
            if method in ("human_judgment", "manual", "documentation_check"):
                results.append({
                    "check_id": check_id,
                    "status": "needs_human_review",
                    "message": (
                        f"Method '{method}' requires human judgment "
                        "and cannot be evaluated automatically."
                    ),
                    "evidence": {
                        "run_id": run_id,
                        "task_id": int(criterion.get("task_id", 0)),
                        "criterion_id": criterion_id,
                        "check_id": check_id,
                        "method": method,
                        "evidence_type": "requires_human",
                        "target_ref": target_ref,
                        "evaluated_at": _utcnow_cli(),
                        "delivery_id": delivery_id,
                    },
                })
                continue

            # Execution-based checks are withheld in this stage.
            if method in ("test", "build", "runtime_check",
                          "api_check", "db_check"):
                results.append({
                    "check_id": check_id,
                    "status": "blocked",
                    "message": (
                        f"Method '{method}' requires executing project "
                        "code or external systems, which this stage "
                        "does not perform."
                    ),
                    "evidence": {
                        "run_id": run_id,
                        "task_id": int(criterion.get("task_id", 0)),
                        "criterion_id": criterion_id,
                        "check_id": check_id,
                        "method": method,
                        "evidence_type": "execution_withheld",
                        "target_ref": target_ref,
                        "evaluated_at": _utcnow_cli(),
                        "delivery_id": delivery_id,
                    },
                })
                continue

            # file_presence / file_diff / static_analysis: inspect
            # the actual local file read-only.
            if target_ref is None:
                results.append({
                    "check_id": check_id,
                    "status": "blocked",
                    "message": "No target specified for this check.",
                    "evidence": {
                        "run_id": run_id,
                        "task_id": int(criterion.get("task_id", 0)),
                        "criterion_id": criterion_id,
                        "check_id": check_id,
                        "method": method,
                        "evidence_type": "invalid_target",
                        "target_ref": None,
                        "evaluated_at": _utcnow_cli(),
                        "delivery_id": delivery_id,
                    },
                })
                continue

            # Validate the path lexically without requiring existence:
            # file_presence must be able to report a missing file as
            # fail rather than blocked.
            try:
                exec_mod._validate_bundle_path(target_ref)
            except exec_mod.ExecutionError as exc:
                results.append({
                    "check_id": check_id,
                    "status": "blocked",
                    "message": f"Cannot evaluate target: {exc}",
                    "evidence": {
                        "run_id": run_id,
                        "task_id": int(criterion.get("task_id", 0)),
                        "criterion_id": criterion_id,
                        "check_id": check_id,
                        "method": method,
                        "evidence_type": "invalid_target",
                        "target_ref": target_ref,
                        "evaluated_at": _utcnow_cli(),
                        "delivery_id": delivery_id,
                    },
                })
                continue

            if method == "static_analysis":
                # static_analysis requires the file to exist and be
                # readable; _resolve_step_target enforces confinement
                # and existence.
                try:
                    target = exec_mod._resolve_step_target(root, target_ref)
                except exec_mod.ExecutionError as exc:
                    results.append({
                        "check_id": check_id,
                        "status": "fail",
                        "message": f"Target file is missing: {target_ref}.",
                        "evidence": {
                            "run_id": run_id,
                            "task_id": int(criterion.get("task_id", 0)),
                            "criterion_id": criterion_id,
                            "check_id": check_id,
                            "method": method,
                            "evidence_type": "file_missing",
                            "tool": "syntax_validator",
                            "path": target_ref,
                            "explanation": (
                                "Syntax validation could not run because "
                                "the target file does not exist under "
                                "the project root."
                            ),
                        },
                    })
                    continue
                outcome = _collect_static_analysis(target, target_ref)
            else:
                # file_presence / file_diff: check existence directly
                # without requiring the file to exist.
                target = os.path.join(root, target_ref)
                outcome = _collect_file_presence(target, target_ref)

            results.append({
                "check_id": check_id,
                "status": outcome["status"],
                "message": outcome["message"],
                "evidence": {
                    "run_id": run_id,
                    "task_id": int(criterion.get("task_id", 0)),
                    "criterion_id": criterion_id,
                    "check_id": check_id,
                    "method": method,
                    "target_ref": target_ref,
                    "evaluated_at": _utcnow_cli(),
                    "delivery_id": delivery_id,
                    **outcome.get("evidence", {}),
                },
            })

    # Submit check results to the backend.
    try:
        submit_check_results(
            api_url,
            device_uuid,
            secret,
            delivery_id,
            run_id,
            results,
            request_id=request_id,
        )
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    # Trigger the existing evaluation engine.
    try:
        eval_report = evaluate_verification_run(
            api_url,
            device_uuid,
            secret,
            delivery_id,
            run_id,
            request_id=request_id,
        )
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if request_id and (
        eval_report.get("request_id") != request_id
        or eval_report.get("execution_attempt_id") != attempt_id
    ):
        print(
            "error: Verification Engine result is not linked to the exact "
            "execution attempt.",
            file=sys.stderr,
        )
        return 1

    # Persist verification linkage in the journal.
    exec_mod.store_verification_result(
        delivery_id,
        project_id,
        run_id,
        eval_report.get("evaluation_id"),
        eval_report.get("decision"),
    )
    if request_id:
        record = exec_mod.load_record(delivery_id) or record
        m3 = record.get("execution_request") or m3
        m3.update(
            {
                "verification_run_id": run_id,
                "evaluation_id": eval_report.get("evaluation_id"),
                "verification_decision": eval_report.get("decision"),
                "verification_exact_attempt": True,
            }
        )
        exec_mod.save_record(record)

    # Display the decision.
    decision = eval_report.get("decision")
    reason = eval_report.get("decision_reason")
    score = eval_report.get("score")
    coverage = eval_report.get("coverage")
    print(f"Verification run #{run_id} for delivery #{delivery_id}:")
    print(f"  decision: {decision}")
    if request_id:
        print(f"  execution attempt: {attempt_id} (exact request bound)")
        print(
            "  evidence provenance: device-submitted claims evaluated by "
            "the backend Verification Engine"
        )
    print(f"  reason: {reason}")
    if score is not None:
        print(f"  score: {score}")
    if coverage is not None:
        print(f"  coverage: {coverage}")

    for ce in eval_report.get("criterion_evaluations") or []:
        print(
            f"  criterion {ce.get('criterion_id')}: "
            f"{ce.get('outcome')} — {ce.get('reason')}"
        )

    return 0


def _utcnow_cli() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def _collect_file_presence(target: str, target_ref: str) -> dict:
    """Collect read-only file_presence evidence."""
    import os

    from devactive import execution as exec_mod

    if not os.path.exists(target):
        return {
            "status": "fail",
            "message": f"Target file is missing: {target_ref}.",
            "evidence": {
                "evidence_type": "file_missing",
                "tool": "project_read",
                "path": target_ref,
                "explanation": (
                    "The project was read and the target file does "
                    "not exist under the project root."
                ),
            },
        }
    try:
        body, _binary = exec_mod._read_text_file(target)
    except exec_mod.ExecutionError as exc:
        return {
            "status": "blocked",
            "message": f"Target file could not be read: {target_ref}.",
            "evidence": {
                "evidence_type": "read_error",
                "tool": "project_read",
                "target_ref": target_ref,
                "tool_error": str(exc),
                "explanation": (
                    "The check could not be evaluated because the "
                    "target could not be read."
                ),
            },
        }
    lines = body.splitlines()
    excerpt = "\n".join(lines[:50])[:4000]
    return {
        "status": "pass",
        "message": f"Target file exists: {target_ref}.",
        "evidence": {
            "evidence_type": "file_excerpt",
            "tool": "project_read",
            "path": target_ref,
            "start_line": 1,
            "end_line": min(len(lines), 50),
            "total_lines": len(lines),
            "excerpt": excerpt,
            "explanation": (
                "The project was read and the target file exists; "
                "the excerpt shows its observed leading content. "
                "This establishes presence only — not that the file "
                "changed or satisfies any expected result."
            ),
        },
    }


def _collect_static_analysis(target: str, target_ref: str) -> dict:
    """Collect read-only static_analysis evidence.

    Only Python source files are parsed with ast; other readable
    text files pass on readability alone. No project code is executed.
    """
    import ast
    import os

    from devactive import execution as exec_mod

    if not os.path.exists(target) or not os.path.isfile(target):
        return {
            "status": "fail",
            "message": f"Target file is missing: {target_ref}.",
            "evidence": {
                "evidence_type": "file_missing",
                "tool": "syntax_validator",
                "path": target_ref,
                "explanation": (
                    "Syntax validation could not run because the "
                    "target file does not exist under the project "
                    "root."
                ),
            },
        }
    try:
        body, _binary = exec_mod._read_text_file(target)
    except exec_mod.ExecutionError as exc:
        return {
            "status": "blocked",
            "message": f"Syntax validation unavailable: {target_ref}.",
            "evidence": {
                "evidence_type": "validator_unavailable",
                "tool": "syntax_validator",
                "target_ref": target_ref,
                "tool_error": str(exc),
                "explanation": (
                    "The validator cannot evaluate this target "
                    "(unsupported language or missing compiler), so "
                    "the check is blocked rather than passing."
                ),
            },
        }
    if target_ref.endswith(".py"):
        try:
            ast.parse(body)
            valid = True
            diagnostics = []
        except SyntaxError as exc:
            valid = False
            diagnostics = [str(exc)]
    else:
        valid = True
        diagnostics = []
    if valid and not diagnostics:
        return {
            "status": "pass",
            "message": f"Syntax is valid: {target_ref}.",
            "evidence": {
                "evidence_type": "syntax_valid",
                "tool": "syntax_validator",
                "validator_result": {"valid": True, "error": []},
                "explanation": (
                    "The syntax validator inspected the target file "
                    "and reported no errors."
                ),
            },
        }
    detail = "\n".join(diagnostics)[:6000]
    return {
        "status": "fail",
        "message": f"Syntax errors found in: {target_ref}.",
        "evidence": {
            "evidence_type": "syntax_errors",
            "tool": "syntax_validator",
            "validator_result": {"valid": False, "error": diagnostics},
            "diagnostics_excerpt": detail,
            "explanation": (
                "The syntax validator inspected the target file and "
                "reported errors, so the check is not satisfied."
            ),
        },
    }


def cmd_tasks_report(task_id: str) -> int:
    """Retry submitting a stored terminal outcome (no re-execution)."""
    from devactive import execution as exec_mod
    from devactive.api import (
        ApiError,
        submit_execution_request_report,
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
    record = exec_mod.load_record(delivery_id)
    m3 = (record or {}).get("execution_request")
    if isinstance(m3, dict) and isinstance(m3.get("request"), dict):
        if m3.get("status") == "reported":
            print(f"execution request for #{delivery_id} already reported.")
            return 0
        report = m3.get("report")
        if (
            not isinstance(report, dict)
            and m3.get("status")
            in ("executing", "start_pending", "start_uncertain")
        ):
            from devactive.api import get_execution_request

            try:
                status = get_execution_request(
                    config.get("api_url", ""),
                    device_uuid,
                    secret,
                    delivery_id,
                )
            except ApiError as exc:
                print(f"error: cannot reconcile request start: {exc}",
                      file=sys.stderr)
                return 1
            if status is not None and status.get("state") == "report_received":
                print(
                    "error: backend has a report but the local journal does "
                    "not; refusing to synthesize a replacement.",
                    file=sys.stderr,
                )
                return 1
            if not status or status.get("is_executed") is not True:
                print(
                    "error: backend does not confirm that this request "
                    "started; no report was submitted.",
                    file=sys.stderr,
                )
                return 1
            report = _interrupted_execution_report(
                m3["request"], m3.get("started_at")
            )
            m3["report"] = report
            m3["status"] = "report_pending"
            exec_mod.save_record(record)
        if not isinstance(report, dict):
            print(
                f"error: no stored execution report for #{delivery_id}.",
                file=sys.stderr,
            )
            return 1
        try:
            ack = submit_execution_request_report(
                config.get("api_url", ""),
                device_uuid,
                secret,
                str(m3.get("request_id")),
                report,
            )
        except ApiError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        m3["report_ack"] = ack
        m3["status"] = "reported"
        exec_mod.save_record(record)
        print(
            f"execution request for #{delivery_id} reported as "
            f"{report.get('state')} (device claim only)."
        )
        return 0
    if record is None or record.get("result") is None:
        print(
            f"error: no stored execution result for #{task_id} "
            "(run `devactive tasks exec` first).",
            file=sys.stderr,
        )
        return 1
    if record["state"] not in exec_mod.TERMINAL:
        print(
            f"error: #{delivery_id} is {record['state']}; only a "
            "terminal outcome can be reported.",
            file=sys.stderr,
        )
        return 1
    if record.get("reported"):
        print(f"#{delivery_id} already reported.")
        return 0
    ok = _report_outcome(
        config.get("api_url", ""),
        device_uuid,
        secret,
        delivery_id,
        record,
        record["result"],
    )
    return 0 if ok else 1


def cmd_tasks_exec(task_id: str) -> int:
    from devactive import execution as exec_mod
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
    api_url = config.get("api_url", "")
    try:
        item = api_get_delivery(api_url, device_uuid, secret, delivery_id)
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    status = item.get("status")
    if status not in ("claimed", "delivered"):
        print(
            f"error: #{delivery_id} is {status}; only a claimed task "
            "can be executed (run `devactive tasks poll` first).",
            file=sys.stderr,
        )
        return 1
    project_id = int(item.get("managed_project_id"))
    bundle = None
    envelope = item.get("instructions")
    if isinstance(envelope, dict) and envelope.get("status") == "ready":
        try:
            bundle = exec_mod.validate_bundle(
                envelope,
                delivery_id=delivery_id,
                experience_id=item.get("experience_id"),
            )
        except exec_mod.ExecutionError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    prior = exec_mod.load_record(delivery_id)
    history: list = []
    if prior is not None:
        if prior["state"] == "executing":
            prior = exec_mod.transition(
                prior, "interrupted",
                reason="CLI ended while executing; fresh approval required.",
            )
            exec_mod.save_record(prior)
            print(
                f"warning: previous run of #{delivery_id} was "
                "interrupted. A fresh approval is required; nothing "
                "will be replayed."
            )
            history = prior["history"]
        elif prior["state"] in ("approved",):
            print(
                f"error: #{delivery_id} already has an active "
                f"{prior['state']} execution record; refusing a "
                "duplicate.",
                file=sys.stderr,
            )
            return 1
        else:
            history = prior.get("history", [])
    try:
        project = exec_mod.fetch_authorized_project(
            api_url, device_uuid, secret, project_id
        )
        root = exec_mod.resolve_project_root(
            registered_local_path=str(project.get("local_path") or ""),
            scan_roots=[str(r) for r in (config.get("scan_roots") or [])],
        )
    except exec_mod.ExecutionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    record = exec_mod._blank_record(delivery_id, project_id)
    record["history"] = history
    exec_mod.save_record(record)
    record = exec_mod.transition(record, "awaiting_approval")
    exec_mod.save_record(record)
    _show_delivery(item)
    print(f"project root: {root}")
    if bundle is not None:
        print(
            f"Instruction bundle v1: {len(bundle['steps'])} read-only "
            "step(s). File contents are inspected, never modified, "
            "executed, or installed."
        )
    else:
        print(
            "Only a read-only change snapshot will run. Free-form task "
            "instructions are never executed as commands."
        )
    try:
        answer = input(f"Type APPROVE {delivery_id} to proceed: ")
    except (EOFError, KeyboardInterrupt):
        print("\nnot approved.")
        record = exec_mod.transition(record, "cancelled", reason="no approval")
        exec_mod.save_record(record)
        return 1
    if answer.strip() != f"APPROVE {delivery_id}":
        print("not approved; nothing was executed.")
        record = exec_mod.transition(record, "cancelled", reason="approval declined")
        exec_mod.save_record(record)
        return 1
    record = exec_mod.transition(record, "approved")
    exec_mod.save_record(record)
    try:
        exec_mod.fetch_authorized_project(
            api_url, device_uuid, secret, project_id
        )
    except exec_mod.ExecutionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        record = exec_mod.transition(record, "cancelled", reason=str(exc))
        exec_mod.save_record(record)
        return 1
    record = exec_mod.transition(record, "executing")
    exec_mod.save_record(record)
    if bundle is not None:
        try:
            outcome = exec_mod.run_bundle(
                root=root, bundle=bundle, record=record
            )
        except KeyboardInterrupt:
            record = exec_mod.transition(
                record, "cancelled", reason="interrupted by user"
            )
            exec_mod.save_record(record)
            print("\ncancelled.")
            _report_outcome(
                api_url, device_uuid, secret, delivery_id, record,
                {"status": "cancelled", "reason": "interrupted by user",
                 "changed_files": []},
            )
            return 1
        if outcome["status"] != "completed":
            record = exec_mod.transition(
                record, "failed", reason=outcome.get("reason")
            )
            exec_mod.save_record(record)
            print(f"error: {outcome.get('reason')}", file=sys.stderr)
            _report_outcome(
                api_url, device_uuid, secret, delivery_id, record,
                {"status": "failed", "reason": outcome.get("reason"),
                 "output": outcome.get("output"),
                 "changed_files": []},
            )
            return 1
        record = exec_mod.transition(record, "completed")
        exec_mod.save_record(record)
        done = len(
            [s for s in record.get("steps", []) if s.get("state") == "completed"]
        )
        print(f"bundle done: {done} step(s) completed.")
        if outcome.get("output"):
            print(outcome["output"])
        _report_outcome(
            api_url, device_uuid, secret, delivery_id, record,
            {"status": "completed",
             "output": outcome.get("output"),
             "changed_files": []},
        )
        return 0
    try:
        run_result = exec_mod.run_confined_step(root=root, step="git-status")
    except exec_mod.ExecutionCancelled as exc:
        record = exec_mod.transition(record, "cancelled", reason=str(exc))
        exec_mod.save_record(record)
        print(f"cancelled: {exc}")
        _report_outcome(
            api_url, device_uuid, secret, delivery_id, record,
            {"status": "cancelled", "reason": str(exc),
             "changed_files": []},
        )
        return 1
    except exec_mod.ExecutionError as exc:
        record = exec_mod.transition(record, "failed", reason=str(exc))
        exec_mod.save_record(record)
        print(f"error: {exc}", file=sys.stderr)
        _report_outcome(
            api_url, device_uuid, secret, delivery_id, record,
            {"status": "failed", "reason": str(exc),
             "changed_files": []},
        )
        return 1
    except KeyboardInterrupt:
        record = exec_mod.transition(record, "cancelled", reason="interrupted by user")
        exec_mod.save_record(record)
        print("\ncancelled.")
        _report_outcome(
            api_url, device_uuid, secret, delivery_id, record,
            {"status": "cancelled", "reason": "interrupted by user",
             "changed_files": []},
        )
        return 1
    record = exec_mod.transition(record, "completed")
    exec_mod.save_record(record)
    print(f"snapshot done in {run_result['duration_s']:.1f}s "
          f"(exit {run_result['returncode']}).")
    if run_result["output"]:
        print(run_result["output"])
    if run_result["truncated"]:
        print("(output truncated)")
    _report_outcome(
        api_url, device_uuid, secret, delivery_id, record,
        {"status": "completed",
         "exit_code": run_result["returncode"],
         "duration_s": run_result["duration_s"],
         "output": run_result["output"],
         "changed_files": []},
    )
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
    if args.command == "setup":
        return cmd_setup()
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
        if args.tasks_command == "exec":
            return cmd_tasks_exec(args.task_id)
        if args.tasks_command == "report":
            return cmd_tasks_report(args.task_id)
        if args.tasks_command == "propose":
            return cmd_tasks_propose(args.task_id)
        if args.tasks_command == "apply":
            return cmd_tasks_apply(args.task_id)
        if args.tasks_command == "repair-propose":
            return cmd_tasks_repair_propose(args)
        if args.tasks_command == "verify":
            return cmd_tasks_verify(args.task_id)
        parser.parse_args(["tasks", "--help"])
        return 2
    if args.command == "investigate":
        return cmd_investigate(
            args.objective,
            continue_investigate=args.continue_,
            investigation_id=args.investigation_id,
            follow_up=args.follow_up,
            task_id=args.task_id,
        )
    if args.command == "source-of-truth":
        if args.source_of_truth_command == "discover":
            return cmd_source_of_truth_discover(
                args.project_id, args.root
            )
        if args.source_of_truth_command == "submit":
            return cmd_source_of_truth_submit(
                args.project_id, args.path, args.scope
            )
        if args.source_of_truth_command == "sync":
            return cmd_source_of_truth_sync(args.project_id)
        parser.parse_args(["source-of-truth", "--help"])
        return 2
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
