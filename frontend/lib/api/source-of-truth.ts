/**
 * Project Source of Truth API client.
 *
 * Calls the authenticated, project-scoped Source of Truth endpoints
 * implemented in ``backend/app/api/routes/projects.py``:
 *   GET/POST    /projects/{project_id}/source-of-truth
 *   POST        /projects/{project_id}/source-of-truth/{entry_id}/approve
 *   POST        /projects/{project_id}/source-of-truth/{entry_id}/revoke
 *   GET         /projects/{project_id}/source-of-truth/approved
 *
 * Authorization is enforced by the backend regardless of frontend
 * state; the frontend never treats a local selection as approval.
 */

import { apiClient } from "./client.ts";

export type SourceOfTruthScope =
  | "requirements"
  | "architecture"
  | "api_contract"
  | "security_policy"
  | "other";

export type SourceOfTruthStatus =
  | "pending"
  | "approved"
  | "revoked"
  | "review_required";

export type SourceOfTruthSyncItem = {
  normalized_path: string;
  current_hash: string | null;
  status: "current" | "missing" | "unavailable";
};

export type SourceOfTruthSyncEntry = {
  id: number;
  normalized_path: string;
  previous_status: string;
  new_status: string;
  reason: string | null;
};

export type SourceOfTruthSyncResponse = {
  approved_current: number;
  review_required: number;
  missing: number;
  unavailable: number;
  not_reported: number;
  entries: SourceOfTruthSyncEntry[];
};

export type SourceOfTruthEntry = {
  id: number;
  project_id: number;
  user_id: number;
  file_path: string;
  normalized_path: string;
  scope: string;
  content_hash: string;
  content_snapshot: string | null;
  status: SourceOfTruthStatus;
  version: number;
  approved_by_user_id: number | null;
  approved_by_username: string | null;
  approved_at: string | null;
  approval_basis: string | null;
  superseded_by_id: number | null;
  review_required: boolean;
  changed_at: string | null;
  created_at: string;
  updated_at: string;
};

export type SourceOfTruthEntryRequest = {
  file_path: string;
  normalized_path: string;
  scope: string;
  content_hash: string;
  content_snapshot?: string;
};

export type SourceOfTruthApproveRequest = {
  approval_basis: string;
};

export async function listSourceOfTruth(
  token: string,
  projectId: number,
): Promise<SourceOfTruthEntry[]> {
  return apiClient<SourceOfTruthEntry[]>(
    `/projects/${projectId}/source-of-truth`,
    { token },
  );
}

export async function createSourceOfTruthEntry(
  token: string,
  projectId: number,
  payload: SourceOfTruthEntryRequest,
): Promise<SourceOfTruthEntry> {
  return apiClient<SourceOfTruthEntry>(
    `/projects/${projectId}/source-of-truth`,
    {
      token,
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function approveSourceOfTruthEntry(
  token: string,
  projectId: number,
  entryId: number,
  payload: SourceOfTruthApproveRequest,
): Promise<SourceOfTruthEntry> {
  return apiClient<SourceOfTruthEntry>(
    `/projects/${projectId}/source-of-truth/${entryId}/approve`,
    {
      token,
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export async function revokeSourceOfTruthEntry(
  token: string,
  projectId: number,
  entryId: number,
): Promise<SourceOfTruthEntry> {
  return apiClient<SourceOfTruthEntry>(
    `/projects/${projectId}/source-of-truth/${entryId}/revoke`,
    {
      token,
      method: "POST",
    },
  );
}

export async function getApprovedSourceOfTruth(
  token: string,
  projectId: number,
): Promise<SourceOfTruthEntry[]> {
  return apiClient<SourceOfTruthEntry[]>(
    `/projects/${projectId}/source-of-truth/approved`,
    { token },
  );
}

/**
 * Synchronize current file hashes for Source of Truth change detection.
 *
 * Device/browser-submitted hashes are compared against the stored approved
 * hashes by the backend; the backend independently determines the resulting
 * status and never trusts a client-supplied status. Changed or missing
 * entries are marked review_required; unavailable entries preserve their
 * approval state but are counted separately.
 *
 * Note: the browser cannot read local project files, so real change
 * detection requires the CLI (`devactive source-of-truth sync`), which
 * hashes actual current bytes. This endpoint is the authenticated contract
 * the CLI and frontend submit through.
 */
export async function syncSourceOfTruth(
  token: string,
  projectId: number,
  items: SourceOfTruthSyncItem[],
): Promise<SourceOfTruthSyncResponse> {
  return apiClient<SourceOfTruthSyncResponse>(
    `/projects/${projectId}/source-of-truth/sync`,
    {
      token,
      method: "POST",
      body: JSON.stringify({ items }),
    },
  );
}

/** SHA-256 of a string's UTF-8 bytes. Used to compute content hashes
 * for candidate Source of Truth files before submission. */
export async function sha256FileContent(content: string): Promise<string> {
  const encoder = new TextEncoder();
  const data = encoder.encode(content);
  const digest = await crypto.subtle.digest("SHA-256", data);
  const hashArray = Array.from(new Uint8Array(digest));
  return hashArray
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}
