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


def cmd_investigate(objective: str) -> int:
    """Investigate an engineering objective against the local project.

    Resolves the project root from CWD, validates scan-root confinement,
    finds the matching owner-authorized managed project, collects initial
    read-only evidence, and iterates with the backend reasoning interface
    until findings are sufficient or evidence is insufficient.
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
    collected_ids = {str(e["id"]) for e in evidence if e.get("status") == "success"}
    all_ids = {str(e["id"]) for e in evidence}

    # 6. Iterative reasoning loop with backend.
    iteration = 0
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
                resolved_root,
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

            ev, err = execute_inspection_request(inspection, resolved_root)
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

    # 7. Display results.
    print(f"Investigation: {objective}")
    print(f"Project: {root}")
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
        run_info = request_verification_run(
            api_url, device_uuid, secret, delivery_id
        )
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    run_id = int(run_info.get("run_id", 0))
    if run_id <= 0:
        print("error: backend did not return a valid run id.",
              file=sys.stderr)
        return 1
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
            api_url, device_uuid, secret, delivery_id, run_id, results
        )
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    # Trigger the existing evaluation engine.
    try:
        eval_report = evaluate_verification_run(
            api_url, device_uuid, secret, delivery_id, run_id
        )
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    # Persist verification linkage in the journal.
    record = exec_mod.load_record(delivery_id) or exec_mod._blank_record(
        delivery_id, project_id
    )
    exec_mod.store_verification_result(
        delivery_id,
        project_id,
        run_id,
        eval_report.get("evaluation_id"),
        eval_report.get("decision"),
    )

    # Display the decision.
    decision = eval_report.get("decision")
    reason = eval_report.get("decision_reason")
    score = eval_report.get("score")
    coverage = eval_report.get("coverage")
    print(f"Verification run #{run_id} for delivery #{delivery_id}:")
    print(f"  decision: {decision}")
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
        return cmd_investigate(args.objective)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
