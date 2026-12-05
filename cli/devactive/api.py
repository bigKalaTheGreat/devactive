"""HTTP helpers for the DevActive CLI (standard library only).

All failures surface as :class:`ApiError` with a human-readable
message; passwords, JWTs, and device secrets are never logged.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request


class ApiError(Exception):
    """A failed API call with a display-safe message."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def _request(
    method: str,
    url: str,
    *,
    body: dict | None = None,
    form: dict | None = None,
    headers: dict | None = None,
    timeout_s: float = 15.0,
) -> dict | list:
    data: bytes | None = None
    outgoing = dict(headers or {})
    if form is not None:
        data = urllib.parse.urlencode(form).encode("utf-8")
        outgoing["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
        outgoing["Content-Type"] = "application/json"
    req = urllib.request.Request(
        url, data=data, headers=outgoing, method=method
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            payload = resp.read().decode("utf-8") or "{}"
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            parsed = json.loads(exc.read().decode("utf-8") or "{}")
            detail = str(parsed.get("detail") or "")
        except ValueError:
            detail = ""
        raise ApiError(
            f"server returned {exc.code}"
            + (f": {detail}" if detail else "."),
            status_code=exc.code,
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ApiError(
            f"cannot reach {url}: {exc}. "
            "Check the API URL and your network connection."
        ) from exc
    try:
        return json.loads(payload)
    except ValueError as exc:
        raise ApiError("server returned an invalid response.") from exc


def login(api_url: str, username: str, password: str) -> str:
    """Exchange credentials for a JWT. Raises :class:`ApiError`."""
    url = api_url.rstrip("/") + "/auth/login"
    body = _request(
        "POST",
        url,
        form={"username": username, "password": password},
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    token = body.get("access_token")
    if not token:
        raise ApiError("login failed: no token returned.")
    return str(token)


def register_device(
    api_url: str,
    token: str,
    *,
    platform: str,
    hostname_label: str,
) -> dict:
    """Register this computer. Returns device_uuid + device_secret."""
    url = api_url.rstrip("/") + "/devices"
    body = _request(
        "POST",
        url,
        body={"platform": platform, "hostname_label": hostname_label},
        headers={"Authorization": f"Bearer {token}"},
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body


def sync_project(
    api_url: str,
    device_uuid: str,
    secret: str,
    metadata: dict,
) -> dict:
    """Upload one project's discovery metadata (device-authenticated).

    Only metadata fields are sent; file contents are never uploaded.
    """
    url = api_url.rstrip("/") + "/projects/sync"
    body = _request(
        "POST",
        url,
        body={
            "name": metadata["name"],
            "local_path": metadata["local_path"],
            "technologies": metadata.get("technologies") or [],
            "markers": metadata.get("markers") or [],
        },
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body


def list_device_projects(
    api_url: str, device_uuid: str, secret: str
) -> list:
    """List projects reported by the authenticated device."""
    url = api_url.rstrip("/") + "/devices/me/projects"
    body = _request(
        "GET",
        url,
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, list):
        raise ApiError("server returned an invalid response.")
    return body


def authorize_project(
    api_url: str, token: str, project_id: int
) -> dict:
    """Authorize a project as the owner (JWT only)."""
    url = api_url.rstrip("/") + f"/projects/{project_id}/authorize"
    body = _request(
        "POST",
        url,
        body={},
        headers={"Authorization": f"Bearer {token}"},
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body


def list_my_deliveries(
    api_url: str, device_uuid: str, secret: str
) -> list:
    """List deliveries assigned to the authenticated device."""
    body = _request(
        "GET",
        api_url.rstrip("/") + "/devices/me/deliveries",
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, list):
        raise ApiError("server returned an invalid response.")
    return body


def claim_delivery(
    api_url: str, device_uuid: str, secret: str, delivery_id: int
) -> dict:
    """Claim one pending delivery for the authenticated device."""
    body = _request(
        "POST",
        api_url.rstrip("/") + f"/devices/me/deliveries/{delivery_id}/claim",
        body={},
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body


def ack_delivered(
    api_url: str, device_uuid: str, secret: str, delivery_id: int
) -> dict:
    """Acknowledge receipt of a claimed delivery for this device."""
    body = _request(
        "POST",
        api_url.rstrip("/") + f"/devices/me/deliveries/{delivery_id}/delivered",
        body={},
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body


def request_proposal(
    api_url: str,
    device_uuid: str,
    secret: str,
    delivery_id: int,
    files: list,
) -> dict:
    """Request a preview-only fix proposal for one delivery."""
    body = _request(
        "POST",
        api_url.rstrip("/")
        + f"/devices/me/deliveries/{delivery_id}/proposal",
        body={"files": files},
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body


def request_repair_proposal(
    api_url: str,
    device_uuid: str,
    secret: str,
    delivery_id: int,
    plan: dict,
    investigation_findings: list[dict] | None = None,
    evidence_items: list[dict] | None = None,
) -> dict:
    """Request a supervised repair proposal from a validated plan.

    Sends a serialized ``EngineeringPlan`` (plus investigation findings
    and evidence items) to the backend, which converts it via
    ``repair_plan_to_proposal`` into a CLI-compatible supervised
    proposal. No files are written — only proposal generation.
    """
    body = _request(
        "POST",
        api_url.rstrip("/")
        + f"/devices/me/deliveries/{delivery_id}/repair-proposal",
        body={
            "plan": plan,
            "investigation_findings": investigation_findings or [],
            "evidence_items": evidence_items or [],
        },
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body


def request_verification_run(
    api_url: str,
    device_uuid: str,
    secret: str,
    delivery_id: int,
    request_id: str | None = None,
) -> dict:
    """Create a verification run and immutable snapshot for a delivery.

    Device-authenticated. Returns the run id plus approved criteria and
    checks for the CLI to evaluate locally. No local filesystem access
    happens on the backend.
    """
    body = _request(
        "POST",
        api_url.rstrip("/")
        + f"/devices/me/deliveries/{delivery_id}/verify",
        body=({"request_id": request_id} if request_id else {}),
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body


def submit_check_results(
    api_url: str,
    device_uuid: str,
    secret: str,
    delivery_id: int,
    run_id: int,
    results: list[dict],
    request_id: str | None = None,
) -> dict:
    """Submit CLI-collected check results for a verification run.

    Device-authenticated. Results are validated against the run's
    immutable snapshot before persistence.
    """
    body = _request(
        "POST",
        api_url.rstrip("/")
        + f"/devices/me/deliveries/{delivery_id}/verify/results",
        body={
            "run_id": run_id,
            "results": results,
            **({"request_id": request_id} if request_id else {}),
        },
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body


def evaluate_verification_run(
    api_url: str,
    device_uuid: str,
    secret: str,
    delivery_id: int,
    run_id: int,
    request_id: str | None = None,
) -> dict:
    """Trigger the existing evaluation engine for a delivery's run.

    Device-authenticated. Evaluates the run against its immutable
    snapshot using the versioned eval-1 policy.
    """
    body = _request(
        "POST",
        api_url.rstrip("/")
        + f"/devices/me/deliveries/{delivery_id}/verify/evaluate",
        body={
            "run_id": run_id,
            **({"request_id": request_id} if request_id else {}),
        },
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body


def get_execution_request(
    api_url: str,
    device_uuid: str,
    secret: str,
    delivery_id: int,
) -> dict | None:
    """Fetch the authenticated device's execution request, including status."""
    url = (
        api_url.rstrip("/")
        + f"/devices/me/deliveries/{delivery_id}/execution-request"
        + "?include_status=true"
    )
    try:
        body = _request(
            "GET",
            url,
            headers={
                "X-Device-UUID": device_uuid,
                "X-Device-Secret": secret,
            },
        )
    except ApiError as exc:
        if exc.status_code == 404:
            return None
        raise
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body


def start_execution_request(
    api_url: str,
    device_uuid: str,
    secret: str,
    request_id: str,
) -> dict:
    """Atomically consume the single-use authorization for a request."""
    body = _request(
        "POST",
        api_url.rstrip("/")
        + f"/devices/me/execution-requests/{request_id}/start",
        body={},
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body


def submit_execution_request_report(
    api_url: str,
    device_uuid: str,
    secret: str,
    request_id: str,
    report: dict,
) -> dict:
    """Submit local execution observations as an untrusted device claim."""
    body = _request(
        "POST",
        api_url.rstrip("/")
        + f"/devices/me/execution-requests/{request_id}/report",
        body=report,
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body


def submit_execution(
    api_url: str,
    device_uuid: str,
    secret: str,
    delivery_id: int,
    payload: dict,
) -> dict:
    """Submit a redacted local execution outcome for one delivery."""
    body = _request(
        "POST",
        api_url.rstrip("/")
        + f"/devices/me/deliveries/{delivery_id}/executions",
        body=payload,
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body


def get_delivery(
    api_url: str, device_uuid: str, secret: str, delivery_id: int
) -> dict:
    """Inspect one delivery belonging to the authenticated device."""
    body = _request(
        "GET",
        api_url.rstrip("/") + f"/devices/me/deliveries/{delivery_id}",
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body


def revoke_project(api_url: str, token: str, project_id: int) -> dict:
    """Revoke a project's authorization as the owner (JWT only)."""
    url = api_url.rstrip("/") + f"/projects/{project_id}/revoke"
    body = _request(
        "POST",
        url,
        body={},
        headers={"Authorization": f"Bearer {token}"},
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body


def revoke_self(api_url: str, device_uuid: str, secret: str) -> None:
    """Revoke the calling device with its own credential."""
    url = api_url.rstrip("/") + "/devices/me/revoke"
    _request(
        "POST",
        url,
        body={},
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )


def investigate_reason(
    api_url: str,
    device_uuid: str,
    secret: str,
    managed_project_id: int,
    objective: str,
    evidence: list[dict],
    iteration: int,
) -> dict:
    """Send bounded local evidence to the backend for AI reasoning.

    Returns the backend response: either additional inspection requests
    or terminal findings. Never sends file contents beyond bounded,
    redacted excerpts.
    """
    url = api_url.rstrip("/") + "/devices/me/investigate"
    body = _request(
        "POST",
        url,
        body={
            "managed_project_id": managed_project_id,
            "objective": objective,
            "evidence": evidence,
            "iteration": iteration,
        },
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body


def report_discovered_candidates(
    api_url: str,
    device_uuid: str,
    secret: str,
    project_id: int,
    candidates: list[dict],
) -> list:
    """Report candidate files discovered in an authorized local project.

    Device-authenticated. Returns the stored candidate records.
    """
    url = (
        api_url.rstrip("/")
        + f"/projects/{project_id}/source-of-truth/discover-candidates"
    )
    body = _request(
        "POST",
        url,
        body={"candidates": candidates},
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, list):
        raise ApiError("server returned an invalid response.")
    return body


def list_discovered_candidates(
    api_url: str,
    device_uuid: str,
    secret: str,
    project_id: int,
) -> list:
    """List discovered (non-authoritative) candidates for a project."""
    url = (
        api_url.rstrip("/")
        + f"/projects/{project_id}/source-of-truth/discover-candidates"
    )
    body = _request(
        "GET",
        url,
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, list):
        raise ApiError("server returned an invalid response.")
    return body


def get_approved_source_of_truth(
    api_url: str,
    device_uuid: str,
    secret: str,
    project_id: int,
) -> list:
    """List currently approved Source of Truth entries for a project."""
    url = (
        api_url.rstrip("/")
        + f"/projects/{project_id}/source-of-truth/approved"
    )
    body = _request(
        "GET",
        url,
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, list):
        raise ApiError("server returned an invalid response.")
    return body


def submit_source_of_truth_verified(
    api_url: str,
    device_uuid: str,
    secret: str,
    project_id: int,
    file_path: str,
    normalized_path: str,
    scope: str,
    content_hash: str,
    content_snapshot: str | None,
    content_b64: str,
) -> dict:
    """Submit file content for Source of Truth approval with verification.

    Device-authenticated. The backend recomputes SHA-256 and rejects
    hash mismatches or sensitive files.
    """
    url = (
        api_url.rstrip("/")
        + f"/projects/{project_id}/source-of-truth/submit-verified"
    )
    body = _request(
        "POST",
        url,
        body={
            "file_path": file_path,
            "normalized_path": normalized_path,
            "scope": scope,
            "content_hash": content_hash,
            "content_snapshot": content_snapshot,
            "content": content_b64,
        },
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body


def sync_source_of_truth_verified(
    api_url: str,
    device_uuid: str,
    secret: str,
    project_id: int,
    items: list[dict],
) -> dict:
    """Synchronize current file hashes for Source of Truth change detection.

    Device-authenticated. Returns the per-entry sync summary.
    """
    url = (
        api_url.rstrip("/")
        + f"/projects/{project_id}/source-of-truth/sync-verified"
    )
    body = _request(
        "POST",
        url,
        body={"items": items},
        headers={
            "X-Device-UUID": device_uuid,
            "X-Device-Secret": secret,
        },
    )
    if not isinstance(body, dict):
        raise ApiError("server returned an invalid response.")
    return body
