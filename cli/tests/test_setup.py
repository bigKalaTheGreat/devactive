"""Stage 2 CLI setup tests: discovery, selective sync, authorization notice.

Isolated: every test redirects config to a temp dir and fakes the OS keyring.
Network is faked at ``devactive.api._request``. No external services.
"""

import json
import os
import sys

import pytest

from devactive import cli as cli_module
from devactive import config as config_module
from devactive.api import ApiError


@pytest.fixture()
def isolated(tmp_path, monkeypatch):
    """Point config at a temp dir and fake the OS keyring."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "name", "posix")
    store = {}
    import keyring

    monkeypatch.setattr(
        keyring, "set_password", lambda s, a, v: store.__setitem__((s, a), v)
    )
    monkeypatch.setattr(
        keyring, "get_password", lambda s, a: store.get((s, a))
    )
    monkeypatch.setattr(
        keyring, "delete_password", lambda s, a: store.pop((s, a), None)
    )
    return tmp_path, store


def _register_device(tmp_path, store, username="owner"):
    """Pre-seed config + keyring with a registered device. Returns (uuid, secret)."""
    device_uuid = "uuid-1"
    device_secret = "secret-1"
    store[("devactive", device_uuid)] = device_secret
    config_module.save_config(
        {
            "api_url": "http://localhost:8000",
            "device": {"device_uuid": device_uuid, "username": username},
            "scan_roots": [],
        }
    )
    return device_uuid, device_secret


def _pre_seed_scan_root(tmp_path, store, device_uuid, dirname="myapp"):
    """Create a project dir and pre-seed it as a scan root. Returns its path."""
    root = tmp_path / dirname
    root.mkdir(exist_ok=True)
    (root / "pyproject.toml").write_text("")
    config = json.loads(
        config_module.config_path().read_text(encoding="utf-8")
    )
    config["scan_roots"] = [str(root)]
    config_module.save_config(config)
    return str(root)


def _answers(monkeypatch, responses):
    """Feed ``input()`` the given responses in order."""
    it = iter(responses)

    def _input(prompt=""):
        try:
            return next(it)
        except StopIteration:
            raise EOFError("ran out of scripted answers")

    monkeypatch.setattr("builtins.input", _input)


def _fake_sync(monkeypatch, responses):
    """Fake ``devactive.api._request`` for sync and device-project calls.

    ``responses`` maps a project ``local_path`` to an HTTP status code (int)
    or an :class:`ApiError`. Returns the list of request bodies observed.
    """
    calls = []

    def fake_request(method, url, **kwargs):
        # Device project listing (used by Stage 3) returns an empty list
        # in Stage 2 tests, skipping the authorization section.
        if url.endswith("/devices/me/projects"):
            return []
        calls.append(kwargs.get("body") or {})
        local_path = (kwargs.get("body") or {}).get("local_path")
        response = responses.get(local_path)
        if isinstance(response, ApiError):
            raise response
        if isinstance(response, int):
            if 200 <= response < 300:
                return {"id": len(calls), "status": "discovered"}
            raise ApiError(
                f"server returned {response}.", status_code=response
            )
        raise AssertionError(
            f"unexpected API call: {method} {url}"
        )

    monkeypatch.setattr("devactive.api._request", fake_request)
    return calls


def _mock_discover(monkeypatch, projects):
    """Replace ``cli_module.discover_projects`` with a fixed list."""
    monkeypatch.setattr(cli_module, "discover_projects", lambda roots: projects)


def _mock_detect(monkeypatch, path):
    """Replace ``cli_module._detect_project_root`` with a fixed path."""
    monkeypatch.setattr(
        cli_module, "_detect_project_root", lambda start: path
    )


# ------------------------------------------------------------------
# Stage 1 behaviour preserved within Stage 2: detection + scan root
# ------------------------------------------------------------------


def test_setup_registers_detected_root_as_scan_root(
    isolated, tmp_path, monkeypatch, capsys
):
    """Real detection still registers the detected project as a scan root."""
    tmp_dir, store = isolated
    proj = tmp_path / "myapp"
    proj.mkdir()
    (proj / "pyproject.toml").write_text("")
    device_uuid, _ = _register_device(tmp_dir, store)
    # Pre-seed the detected dir as a scan root so no confirmation prompt.
    _pre_seed_scan_root(tmp_dir, store, device_uuid, dirname="myapp")
    _mock_detect(monkeypatch, str(proj))
    # No discovered projects -> setup exits after scan-root registration.
    _mock_discover(monkeypatch, [])
    _answers(monkeypatch, [])

    assert cli_module.main(["setup"]) == 0
    roots, _ = _config_scan_roots()
    assert str(proj) in roots


def test_setup_existing_device_reused_no_duplicate(
    isolated, tmp_path, monkeypatch, capsys
):
    """An existing device is reused; no duplicate registration occurs."""
    tmp_dir, store = isolated
    proj = tmp_path / "myapp"
    proj.mkdir()
    (proj / "pyproject.toml").write_text("")
    _register_device(tmp_dir, store)
    _pre_seed_scan_root(tmp_dir, store, "uuid-1", dirname="myapp")
    _mock_detect(monkeypatch, str(proj))
    _mock_discover(monkeypatch, [])

    registration_calls = []

    def fake_register(api_url, token, *, platform, hostname_label):
        registration_calls.append(True)
        raise AssertionError("setup must not register a duplicate device")

    monkeypatch.setattr(
        cli_module, "api_register_device", fake_register
    )
    _answers(monkeypatch, [])

    assert cli_module.main(["setup"]) == 0
    assert registration_calls == []


def test_setup_no_device_triggers_login(isolated, tmp_path, monkeypatch):
    """With no device, setup logs in and registers one."""
    tmp_dir, store = isolated
    proj = tmp_path / "myapp"
    proj.mkdir()
    (proj / "pyproject.toml").write_text("")
    config_module.save_config(
        {
            "api_url": "http://localhost:8000",
            "device": None,
            "scan_roots": [],
        }
    )
    _pre_seed_scan_root(tmp_dir, store, "uuid-1", dirname="myapp")
    _mock_detect(monkeypatch, str(proj))
    _mock_discover(monkeypatch, [])

    login_calls = []
    reg_calls = []

    def fake_login(api_url, username, password):
        login_calls.append((username, password))
        return "tok-1"

    def fake_register(api_url, token, *, platform, hostname_label):
        reg_calls.append((platform, hostname_label))
        return {"device_uuid": "uuid-9", "device_secret": "sec-9"}

    import getpass

    monkeypatch.setattr(cli_module, "api_login", fake_login)
    monkeypatch.setattr(cli_module, "api_register_device", fake_register)
    monkeypatch.setattr(getpass, "getpass", lambda prompt: "testpass")
    _answers(monkeypatch, ["bob"])

    assert cli_module.main(["setup"]) == 0
    assert login_calls == [("bob", "testpass")]
    assert len(reg_calls) == 1
    assert store[("devactive", "uuid-9")] == "sec-9"


# ------------------------------------------------------------------
# Stage 2: selective synchronization
# ------------------------------------------------------------------


def _candidate_projects(tmp_path):
    """Create three projects and return their discovery dicts."""
    specs = [
        ("app-a", "python", "pyproject.toml"),
        ("app-b", "node", "package.json"),
        ("app-c", "go", "go.mod"),
    ]
    projects = []
    for name, tech, marker in specs:
        p = tmp_path / name
        p.mkdir()
        (p / marker).write_text("")
        projects.append(
            {
                "name": name,
                "local_path": str(p),
                "technologies": [tech],
                "markers": [marker],
            }
        )
    return projects


def _config_scan_roots():
    data = json.loads(
        config_module.config_path().read_text(encoding="utf-8")
    )
    return data.get("scan_roots", []), data


def test_setup_selects_only_chosen_projects(
    isolated, tmp_path, monkeypatch, capsys
):
    """Selecting projects 1 and 3 synchronizes exactly those two."""
    tmp_dir, store = isolated
    device_uuid, _ = _register_device(tmp_dir, store)
    root = _pre_seed_scan_root(tmp_dir, store, device_uuid, dirname="root")
    projects = _candidate_projects(tmp_dir)
    _mock_detect(monkeypatch, root)
    _mock_discover(monkeypatch, projects)
    calls = _fake_sync(
        monkeypatch,
        {p["local_path"]: 201 for p in projects},
    )
    _answers(monkeypatch, ["1,3"])

    assert cli_module.main(["setup"]) == 0
    out = capsys.readouterr().out
    assert "[synchronized] app-a" in out
    assert "[synchronized] app-c" in out
    # app-b was not selected for sync, so it must not appear as synced
    assert "[synchronized] app-b" not in out
    # Only the two chosen projects were synced.
    synced_paths = {c.get("local_path") for c in calls}
    assert synced_paths == {projects[0]["local_path"], projects[2]["local_path"]}


def test_setup_select_all_synchronizes_all(
    isolated, tmp_path, monkeypatch, capsys
):
    """The ``all`` keyword synchronizes every discovered candidate."""
    tmp_dir, store = isolated
    device_uuid, _ = _register_device(tmp_dir, store)
    root = _pre_seed_scan_root(tmp_dir, store, device_uuid, dirname="root")
    projects = _candidate_projects(tmp_dir)
    _mock_detect(monkeypatch, root)
    _mock_discover(monkeypatch, projects)
    calls = _fake_sync(
        monkeypatch,
        {p["local_path"]: 201 for p in projects},
    )
    _answers(monkeypatch, ["all"])

    assert cli_module.main(["setup"]) == 0
    assert len(calls) == len(projects)
    synced_paths = {c.get("local_path") for c in calls}
    assert synced_paths == {p["local_path"] for p in projects}


def test_setup_cancellation_synchronizes_nothing(
    isolated, tmp_path, monkeypatch, capsys
):
    """A blank selection cancels; no sync calls are made."""
    tmp_dir, store = isolated
    device_uuid, _ = _register_device(tmp_dir, store)
    root = _pre_seed_scan_root(tmp_dir, store, device_uuid, dirname="root")
    projects = _candidate_projects(tmp_dir)
    _mock_detect(monkeypatch, root)
    _mock_discover(monkeypatch, projects)
    calls = _fake_sync(monkeypatch, {})
    _answers(monkeypatch, [""])

    assert cli_module.main(["setup"]) == 0
    out = capsys.readouterr().out
    assert "Synchronization cancelled; no projects were synchronized." in out
    assert calls == []


def test_setup_eof_cancellation_synchronizes_nothing(
    isolated, tmp_path, monkeypatch, capsys
):
    """EOF at the selection prompt cancels; no sync calls are made."""
    tmp_dir, store = isolated
    device_uuid, _ = _register_device(tmp_dir, store)
    root = _pre_seed_scan_root(tmp_dir, store, device_uuid, dirname="root")
    projects = _candidate_projects(tmp_dir)
    _mock_detect(monkeypatch, root)
    _mock_discover(monkeypatch, projects)
    calls = _fake_sync(monkeypatch, {})
    monkeypatch.setattr("builtins.input", lambda *a: (_ for _ in ()).throw(EOFError))

    assert cli_module.main(["setup"]) == 0
    out = capsys.readouterr().out
    assert "Synchronization cancelled; no projects were synchronized." in out
    assert calls == []


def test_setup_empty_discovery_handled(
    isolated, tmp_path, monkeypatch, capsys
):
    """No discovered projects is reported without syncing."""
    tmp_dir, store = isolated
    device_uuid, _ = _register_device(tmp_dir, store)
    root = _pre_seed_scan_root(tmp_dir, store, device_uuid, dirname="root")
    _mock_detect(monkeypatch, root)
    _mock_discover(monkeypatch, [])
    calls = _fake_sync(monkeypatch, {})
    _answers(monkeypatch, [])

    assert cli_module.main(["setup"]) == 0
    out = capsys.readouterr().out
    assert "No projects were discovered" in out
    assert calls == []


def test_setup_already_registered_not_a_failure(
    isolated, tmp_path, monkeypatch, capsys
):
    """A 409 (already registered) is reported, not treated as a failure."""
    tmp_dir, store = isolated
    device_uuid, _ = _register_device(tmp_dir, store)
    root = _pre_seed_scan_root(tmp_dir, store, device_uuid, dirname="root")
    projects = _candidate_projects(tmp_dir)
    _mock_detect(monkeypatch, root)
    _mock_discover(monkeypatch, projects)
    calls = _fake_sync(
        monkeypatch,
        {p["local_path"]: 409 for p in projects},
    )
    _answers(monkeypatch, ["all"])

    assert cli_module.main(["setup"]) == 0
    out = capsys.readouterr().out
    assert "[already registered] app-a" in out
    assert "[already registered] app-b" in out
    assert "[already registered] app-c" in out
    assert "[failed]" not in out


def test_setup_failed_sync_does_not_block_others(
    isolated, tmp_path, monkeypatch, capsys
):
    """One failing project still reports the others; exit code is non-zero."""
    tmp_dir, store = isolated
    device_uuid, _ = _register_device(tmp_dir, store)
    root = _pre_seed_scan_root(tmp_dir, store, device_uuid, dirname="root")
    projects = _candidate_projects(tmp_dir)
    _mock_detect(monkeypatch, root)
    _mock_discover(monkeypatch, projects)
    calls = _fake_sync(
        monkeypatch,
        {
            projects[0]["local_path"]: 201,
            projects[1]["local_path"]: 500,
            projects[2]["local_path"]: 201,
        },
    )
    _answers(monkeypatch, ["all"])

    assert cli_module.main(["setup"]) == 1
    out = capsys.readouterr().out
    assert "[synchronized] app-a" in out
    assert "[failed] app-b" in out
    assert "[synchronized] app-c" in out
    assert "2 synchronized" in out
    assert "1 failed" in out


def test_setup_invalid_selection_cancels(
    isolated, tmp_path, monkeypatch, capsys
):
    """An out-of-range or non-numeric selection cancels without syncing."""
    tmp_dir, store = isolated
    device_uuid, _ = _register_device(tmp_dir, store)
    root = _pre_seed_scan_root(tmp_dir, store, device_uuid, dirname="root")
    projects = _candidate_projects(tmp_dir)
    _mock_detect(monkeypatch, root)
    _mock_discover(monkeypatch, projects)
    calls = _fake_sync(monkeypatch, {})
    _answers(monkeypatch, ["99"])

    assert cli_module.main(["setup"]) == 0
    captured = capsys.readouterr()
    assert "Synchronization cancelled; no projects were synchronized." in captured.out
    assert "out of range" in captured.err
    assert calls == []


def test_setup_non_numeric_selection_cancels(
    isolated, tmp_path, monkeypatch, capsys
):
    """A non-numeric selection cancels without syncing."""
    tmp_dir, store = isolated
    device_uuid, _ = _register_device(tmp_dir, store)
    root = _pre_seed_scan_root(tmp_dir, store, device_uuid, dirname="root")
    projects = _candidate_projects(tmp_dir)
    _mock_detect(monkeypatch, root)
    _mock_discover(monkeypatch, projects)
    calls = _fake_sync(monkeypatch, {})
    _answers(monkeypatch, ["abc"])

    assert cli_module.main(["setup"]) == 0
    assert calls == []


# ------------------------------------------------------------------
# Stage 2: no automatic authorization
# ------------------------------------------------------------------


def test_setup_no_automatic_authorization(
    isolated, tmp_path, monkeypatch, capsys
):
    """Setup never calls the authorize endpoint; it only instructs the user."""
    tmp_dir, store = isolated
    device_uuid, _ = _register_device(tmp_dir, store)
    root = _pre_seed_scan_root(tmp_dir, store, device_uuid, dirname="root")
    projects = _candidate_projects(tmp_dir)
    _mock_detect(monkeypatch, root)
    _mock_discover(monkeypatch, projects)
    authorize_calls = []

    def fake_request(method, url, **kwargs):
        if url.endswith("/projects/sync"):
            return {"id": 1, "status": "discovered"}
        if "/authorize" in url:
            authorize_calls.append(url)
            raise AssertionError("setup must not authorize projects")
        raise AssertionError(f"unexpected API call: {method} {url}")

    monkeypatch.setattr("devactive.api._request", fake_request)
    _answers(monkeypatch, ["all"])

    assert cli_module.main(["setup"]) == 0
    assert authorize_calls == []
    out = capsys.readouterr().out
    assert "Authorization:" in out
    assert "No projects available to authorize." in out
    assert "devactive projects authorize" in out
    assert "Discovery and synchronization do not authorize anything." in out


# ------------------------------------------------------------------
# Existing commands remain functional alongside setup
# ------------------------------------------------------------------


def test_setup_registered_alongside_existing_commands(isolated, capsys):
    """The ``setup`` subcommand coexists with all existing commands."""
    assert cli_module.main(["setup", "--help"]) == 0
    out = capsys.readouterr().out
    assert "setup" in out.lower()
    assert cli_module.main(["scan-root", "list"]) == 0
    assert cli_module.main(["--help"]) == 0


# ------------------------------------------------------------------
# Stage 3: authorization flow
# ------------------------------------------------------------------


def _fake_api_request(monkeypatch, routes):
    """Fake ``devactive.api._request`` for multiple endpoints.

    ``routes`` maps URL substrings to either:
      - an int HTTP status code (2xx returns {"id": n, "status": "discovered"})
      - a dict/list body to return directly
      - an :class:`ApiError` to raise
      - a callable (method, url, **kwargs) -> response
    Returns the list of request kwargs observed.
    """
    calls = []
    counter = [0]

    def fake_request(method, url, **kwargs):
        calls.append({"method": method, "url": url, **kwargs})
        for pattern, response in routes.items():
            if pattern in url:
                if callable(response):
                    return response(method, url, **kwargs)
                if isinstance(response, ApiError):
                    raise response
                if isinstance(response, int):
                    counter[0] += 1
                    if 200 <= response < 300:
                        return {"id": counter[0], "status": "discovered"}
                    raise ApiError(
                        f"server returned {response}.", status_code=response
                    )
                return response
        raise AssertionError(f"unexpected API call: {method} {url}")

    monkeypatch.setattr("devactive.api._request", fake_request)
    return calls


def _authorized_projects(tmp_path):
    """Return discovery dicts with mixed authorization statuses."""
    specs = [
        ("auth-app", "python", "pyproject.toml", "authorized"),
        ("unauth-app", "node", "package.json", "discovered"),
        ("pending-app", "go", "go.mod", "discovered"),
    ]
    projects = []
    for name, tech, marker, status in specs:
        p = tmp_path / name
        p.mkdir()
        (p / marker).write_text("")
        projects.append(
            {
                "id": len(projects) + 1,
                "name": name,
                "local_path": str(p),
                "technologies": [tech],
                "markers": [marker],
                "status": status,
            }
        )
    return projects


def test_setup_authorizes_only_selected_and_confirmed(
    isolated, tmp_path, monkeypatch, capsys
):
    """Authorization happens only after explicit selection + confirmation."""
    tmp_dir, store = isolated
    device_uuid, _ = _register_device(tmp_dir, store)
    root = _pre_seed_scan_root(tmp_dir, store, device_uuid, dirname="root")
    projects = _authorized_projects(tmp_dir)
    _mock_detect(monkeypatch, root)
    _mock_discover(monkeypatch, projects)

    auth_calls = []
    login_calls = []

    def fake_request(method, url, **kwargs):
        if url.endswith("/projects/sync"):
            return {"id": 1, "status": "discovered"}
        if url.endswith("/devices/me/projects"):
            return projects
        if url.endswith("/auth/login"):
            login_calls.append((kwargs.get("form", {}).get("username"),))
            return {"access_token": "owner-jwt", "token_type": "bearer"}
        if "/authorize" in url:
            auth_calls.append(url)
            pid = int(url.rsplit("/", 2)[-2])
            return {"id": pid, "status": "authorized"}
        raise AssertionError(f"unexpected API call: {method} {url}")

    monkeypatch.setattr("devactive.api._request", fake_request)
    import getpass

    monkeypatch.setattr(getpass, "getpass", lambda *a: "testpass")
    # Select all for sync, select all for auth, then confirm with "y"
    _answers(monkeypatch, ["all", "all", "y"])

    assert cli_module.main(["setup"]) == 0
    out = capsys.readouterr().out
    # Only selected projects were authorized
    assert len(auth_calls) == 2  # unauth-app + pending-app
    authorized_paths = {url.split("/")[-2] for url in auth_calls}
    assert "2" in authorized_paths  # unauth-app id=2
    assert "3" in authorized_paths  # pending-app id=3
    # Owner was authenticated
    assert len(login_calls) == 1
    assert "Owner authentication" in out or "owner authentication" in out.lower()


def test_setup_unselected_projects_remain_unauthorized(
    isolated, tmp_path, monkeypatch, capsys
):
    """Projects not selected remain unauthorized."""
    tmp_dir, store = isolated
    device_uuid, _ = _register_device(tmp_dir, store)
    root = _pre_seed_scan_root(tmp_dir, store, device_uuid, dirname="root")
    projects = _authorized_projects(tmp_dir)
    _mock_detect(monkeypatch, root)
    _mock_discover(monkeypatch, projects)

    auth_calls = []

    def fake_request(method, url, **kwargs):
        if url.endswith("/projects/sync"):
            return {"id": 1, "status": "discovered"}
        if url.endswith("/devices/me/projects"):
            return projects
        if url.endswith("/auth/login"):
            return {"access_token": "owner-jwt", "token_type": "bearer"}
        if "/authorize" in url:
            auth_calls.append(url)
            return {"id": 1, "status": "authorized"}
        raise AssertionError(f"unexpected API call: {method} {url}")

    monkeypatch.setattr("devactive.api._request", fake_request)
    import getpass

    monkeypatch.setattr(getpass, "getpass", lambda *a: "testpass")
    # Sync all, select project #1 (unauth-app, id=2) for auth, confirm with "y"
    _answers(monkeypatch, ["all", "1", "y"])

    assert cli_module.main(["setup"]) == 0
    # Only project #1 (unauth-app) was authorized
    assert len(auth_calls) == 1
    assert "/2/authorize" in auth_calls[0]
    # pending-app (id=3) was NOT authorized
    authorize_urls = [c for c in auth_calls if "/3/authorize" in c]
    assert len(authorize_urls) == 0


def test_setup_owner_authentication_required(
    isolated, tmp_path, monkeypatch, capsys
):
    """Owner authentication (JWT) is required; device credentials alone fail."""
    tmp_dir, store = isolated
    device_uuid, _ = _register_device(tmp_dir, store)
    root = _pre_seed_scan_root(tmp_dir, store, device_uuid, dirname="root")
    projects = _authorized_projects(tmp_dir)
    _mock_detect(monkeypatch, root)
    _mock_discover(monkeypatch, projects)

    # Owner login fails
    def fake_request(method, url, **kwargs):
        if url.endswith("/projects/sync"):
            return {"id": 1, "status": "discovered"}
        if url.endswith("/devices/me/projects"):
            return projects
        if url.endswith("/auth/login"):
            raise ApiError("server returned 401: invalid credentials.", status_code=401)
        if "/authorize" in url:
            raise AssertionError("authorize must not be called without owner token")
        raise AssertionError(f"unexpected API call: {method} {url}")

    monkeypatch.setattr("devactive.api._request", fake_request)
    import getpass

    monkeypatch.setattr(getpass, "getpass", lambda *a: "wrongpass")
    _answers(monkeypatch, ["all", "all", "y"])

    assert cli_module.main(["setup"]) == 0
    captured = capsys.readouterr()
    assert "owner authentication required" in captured.err.lower() or "owner authentication required" in captured.out.lower()


def test_setup_already_authorized_not_reauthorized(
    isolated, tmp_path, monkeypatch, capsys
):
    """Already-authorized projects are not sent to the authorize endpoint."""
    tmp_dir, store = isolated
    device_uuid, _ = _register_device(tmp_dir, store)
    root = _pre_seed_scan_root(tmp_dir, store, device_uuid, dirname="root")
    projects = _authorized_projects(tmp_dir)
    _mock_detect(monkeypatch, root)
    _mock_discover(monkeypatch, projects)

    auth_calls = []

    def fake_request(method, url, **kwargs):
        if url.endswith("/projects/sync"):
            return {"id": 1, "status": "discovered"}
        if url.endswith("/devices/me/projects"):
            return projects
        if url.endswith("/auth/login"):
            return {"access_token": "owner-jwt", "token_type": "bearer"}
        if "/authorize" in url:
            auth_calls.append(url)
            return {"id": 1, "status": "authorized"}
        raise AssertionError(f"unexpected API call: {method} {url}")

    monkeypatch.setattr("devactive.api._request", fake_request)
    import getpass

    monkeypatch.setattr(getpass, "getpass", lambda *a: "testpass")
    _answers(monkeypatch, ["all", "1", "y"])

    assert cli_module.main(["setup"]) == 0
    # Only unauth-app (id=2) was authorized, not auth-app (id=1, already authorized)
    assert len(auth_calls) == 1
    assert "/2/authorize" in auth_calls[0]


def test_setup_cancellation_performs_no_authorization(
    isolated, tmp_path, monkeypatch, capsys
):
    """Cancellation at the authorization prompt performs no authorization."""
    tmp_dir, store = isolated
    device_uuid, _ = _register_device(tmp_dir, store)
    root = _pre_seed_scan_root(tmp_dir, store, device_uuid, dirname="root")
    projects = _authorized_projects(tmp_dir)
    _mock_detect(monkeypatch, root)
    _mock_discover(monkeypatch, projects)

    auth_calls = []

    def fake_request(method, url, **kwargs):
        if url.endswith("/projects/sync"):
            return {"id": 1, "status": "discovered"}
        if url.endswith("/devices/me/projects"):
            return projects
        if url.endswith("/auth/login"):
            return {"access_token": "owner-jwt", "token_type": "bearer"}
        if "/authorize" in url:
            auth_calls.append(url)
            return {"id": 1, "status": "authorized"}
        raise AssertionError(f"unexpected API call: {method} {url}")

    monkeypatch.setattr("devactive.api._request", fake_request)
    import getpass

    monkeypatch.setattr(getpass, "getpass", lambda *a: "testpass")
    # Blank answer at authorization selection cancels
    _answers(monkeypatch, ["all", "", "y"])

    assert cli_module.main(["setup"]) == 0
    assert auth_calls == []
    out = capsys.readouterr().out
    assert "Authorization cancelled" in out


def test_setup_api_failure_reported_accurately(
    isolated, tmp_path, monkeypatch, capsys
):
    """Authorization API failures are reported per-project."""
    tmp_dir, store = isolated
    device_uuid, _ = _register_device(tmp_dir, store)
    root = _pre_seed_scan_root(tmp_dir, store, device_uuid, dirname="root")
    projects = _authorized_projects(tmp_dir)
    _mock_detect(monkeypatch, root)
    _mock_discover(monkeypatch, projects)

    auth_calls = []

    def fake_request(method, url, **kwargs):
        if url.endswith("/projects/sync"):
            return {"id": 1, "status": "discovered"}
        if url.endswith("/devices/me/projects"):
            return projects
        if url.endswith("/auth/login"):
            return {"access_token": "owner-jwt", "token_type": "bearer"}
        if "/authorize" in url:
            auth_calls.append(url)
            # unauth-app has id=2, pending-app has id=3
            if "/2/authorize" in url:
                raise ApiError("server returned 403: forbidden.", status_code=403)
            return {"id": 3, "status": "authorized"}
        raise AssertionError(f"unexpected API call: {method} {url}")

    monkeypatch.setattr("devactive.api._request", fake_request)
    import getpass

    monkeypatch.setattr(getpass, "getpass", lambda *a: "testpass")
    _answers(monkeypatch, ["all", "all", "y"])

    assert cli_module.main(["setup"]) == 0
    out = capsys.readouterr().out
    assert "[failed] unauth-app" in out
    assert "[authorized] pending-app" in out


def test_setup_final_summary_reflects_server_status(
    isolated, tmp_path, monkeypatch, capsys
):
    """Final summary reflects actual server-reported status."""
    tmp_dir, store = isolated
    device_uuid, _ = _register_device(tmp_dir, store)
    root = _pre_seed_scan_root(tmp_dir, store, device_uuid, dirname="root")
    projects = _authorized_projects(tmp_dir)
    _mock_detect(monkeypatch, root)
    _mock_discover(monkeypatch, projects)

    def fake_request(method, url, **kwargs):
        if url.endswith("/projects/sync"):
            return {"id": 1, "status": "discovered"}
        if url.endswith("/devices/me/projects"):
            return projects
        if url.endswith("/auth/login"):
            return {"access_token": "owner-jwt", "token_type": "bearer"}
        if "/authorize" in url:
            return {"id": 2, "status": "authorized"}
        raise AssertionError(f"unexpected API call: {method} {url}")

    monkeypatch.setattr("devactive.api._request", fake_request)
    import getpass

    monkeypatch.setattr(getpass, "getpass", lambda *a: "testpass")
    _answers(monkeypatch, ["all", "2", "y"])

    assert cli_module.main(["setup"]) == 0
    out = capsys.readouterr().out
    # Summary section
    assert "Setup summary" in out
    assert "Authorized projects" in out
    assert "Projects awaiting authorization" in out
    # auth-app (id=1) was already authorized on server
    assert "auth-app" in out
    # unauth-app (id=2) was just authorized
    assert "unauth-app" in out
    # pending-app (id=3) still awaiting
    assert "pending-app" in out
