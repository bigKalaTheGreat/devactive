# DevActive Milestone 3 — Integrity Audit Addendum

**File path:** `docs/milestones/MILESTONE_3_INTEGRITY_AUDIT_ADDENDUM.md`
**Repository:** `/workspaces/devactive`
**Branch:** `feature/device-execution-milestones`
**HEAD:** `8a671d30285675807e8009f42d4a950af71aba47`

This addendum records verified changes made **after** the historical audit captured in
`docs/milestones/MILESTONE_3_FINAL_INTEGRITY_AUDIT.md`. That audit report is preserved
as-is as a historical record of the state at the time of the audit; it is **not**
rewritten here. Where the addendum supersedes an audit finding, the addendum reflects
the current working-tree state, confirmed by direct source inspection and executed
tests.

---

## 1. Relationship to the historical audit

`MILESTONE_3_FINAL_INTEGRITY_AUDIT.md` described several capabilities as missing or
non-functional based on an earlier state of the working tree. The implementation has
since progressed. This addendum documents the later verified changes and clearly
separates:

- what is now implemented and tested,
- what remains incomplete,
- what remains blocked by environment constraints.

---

## 2. Later verified changes

### 2.1 Source of Truth is loaded before the verification decision (VERIFIED)

The historical audit claimed Source of Truth entry IDs were stored on evaluations only
**after** `decide_overall()` and never influenced the decision. That no longer matches
the working tree.

`backend/app/verification/evaluation.py` (`evaluate_run`, ~line 659) now:

- Loads the applicable approved Source of Truth entries **before** the verification
  decision is calculated, via
  `verification_service.get_source_of_truth_basis_for_task(db, task_id=task.id)`
  (evaluation.py ~lines 748-760).
- Applies each Source of Truth requirement per criterion through
  `_apply_source_of_truth_requirement(criterion, decided, sot_by_id, sot_by_path)`
  (evaluation.py ~line 799), which escalates to `needs_human_review` when the
  referenced authority is unavailable, not current (`review_required` or not
  `approved`), or has a content hash conflict.
- Preserves a demonstrated `fail` (it is not masked by a missing document).

The Verification Engine remains the sole decision authority; Source of Truth acts as
ground-truth eligibility that can escalate a criterion to human review.

### 2.2 Approved Source of Truth snapshots are recorded in evaluation history (VERIFIED)

`evaluate_run` now persists a full `source_of_truth_basis` snapshot on each
`Evaluation` (evaluation.py ~lines 828-871), including for each entry:

- `id`, `project_id`, `normalized_path`, `file_path`, `scope`
- `content_hash`, `content_snapshot` (bounded redacted excerpt)
- `status`, `version`, `review_required`
- `approved_by_user_id`, `approved_by_username`, `approved_at`, `approval_basis`
- `superseded_by_id`, `created_at`

Plus `source_of_truth_entry_ids` (the list of approved entry IDs). Historical rows are
never overwritten; later revocation or superseding of a Source of Truth entry does not
alter historical evaluation evidence. The evaluation detail API response includes
`source_of_truth_entry_ids` (`backend/app/api/routes/verification.py`).

### 2.3 Parent-directory symlink gap in `write_verified_target` addressed (VERIFIED)

The historical audit flagged a residual gap: `write_verified_target` opened the target
by path string, so a parent-directory symlink substitution between lexical validation
and `os.open` could redirect the write.

The working tree closes this gap. `backend/cli/devactive/execution.py`:

- `write_verified_target` (~line 1581) opens the **parent directory** with
  `O_DIRECTORY | O_RDONLY | O_NOFOLLOW` and the target **relative to that validated
  parent descriptor** via `_open_regular_nosymlink_via_parent` (~line 1494), binding
  the fd to the exact inode named at open time. There is no re-open by path.
- It revalidates the live inode bytes against the approved `original_sha256`, writes
  through the same descriptor via `_write_via_fd` (~line 1563), and performs a
  post-write read-back hash check against `proposed_sha256`. Fail closed on any
  mismatch.
- `delete_verified_target` (~line 1624) uses the same parent-dir + `dir_fd` pattern.
- `create_file_confined` (~line 1417) uses `O_CREAT | O_EXCL | O_NOFOLLOW`.
- `write_file_confined` (~line 1439) uses `O_WRONLY | O_TRUNC | O_NOFOLLOW` plus a
  regular-file `fstat` guard.

Rollback (`restore_from_backup`, `remove_created_file`) remains path-based, but it is
a recovery operation, not primary mutation.

Covered by `cli/tests/test_exec_filesystem_race.py` (13 tests, all pass).

### 2.4 CLI file discovery implemented (VERIFIED)

`backend/cli/devactive/discovery.py` (`discover_project_files`, ~line 177) performs a
bounded, deterministic walk of an already-authorized project root and returns per-file
metadata including:

- relative normalized path, size, type (extension), mtime
- content **SHA-256** computed from actual file bytes (`hash_content`)
- `binary`, `oversized` (above `MAX_DISCOVER_FILE_BYTES`), `sensitive` (env files,
  keys, credentials), `path_sha256`, `discovery_timestamp`
- Symlinks are reported but **never followed**; escaping paths are rejected fail
  closed via `_within_root`; excluded dirs (`.git`, `node_modules`, `.venv`,
  `build`, `dist`, etc.) are skipped.

Used by the CLI at `cli/devactive/cli.py:1542` to report candidate files to the
backend. The existing `devactive setup` / project authorization workflow is preserved
and unchanged.

Covered by `cli/tests/test_discover_files.py` (8 tests, all pass).

---

## 3. What remains incomplete

### 3.1 Bulk changed-file synchronization (INCOMPLETE)

Criterion-level hash-conflict detection works via `_apply_source_of_truth_requirement`
(escalates to `needs_human_review` on unavailable / not-current / content-conflict).
However, **bulk automatic changed-file detection does not run**:
`mark_source_of_truth_review_required`
(`backend/app/verification/service.py:~1098`) marks **all** currently approved entries
as `review_required` without comparing the live file hash to the approved
`content_hash`. Its docstring states the caller performs the hash comparison, but no
caller reads the live file from the project root. A changed file therefore remains
`approved` until manually intervened. This is a known gap; no bulk sync implementation
is in scope for this session.

### 3.2 Source of Truth content hash not server-verified at approval

By design (AGENTS.md Section 13), the cloud backend cannot access arbitrary local
filesystem paths, so `approve_source_of_truth_entry` trusts the client-submitted
`content_hash`/`content_snapshot`. A full integration would have the CLI compute the
hash from the actual file at approval time. Not implemented here.

---

## 4. What remains blocked (environment constraints)

- **Live PostgreSQL / database-backed verification:** `alembic current` and all
  DB-backed backend suites fail with `OSError: connect failed localhost:5432`.
  PostgreSQL is not running locally. Migrations are created (linear chain, single head
  `d4e5f6a7b8c9_add_source_of_truth_candidates`) but **not applied** to any database.
  No production database was accessed.
- **End-to-end device/API/verification integration:** no live backend API server or
  authenticated device session; `keyring` missing blocks CLI apply/verify test
  collection. Not exercised.
- **Frontend type-check/build:** `frontend/node_modules` and `tsc` are absent;
  dependency installation is not authorized. Frontend changes
  (`frontend/app/console/[id]/page.tsx`, `frontend/lib/api/source-of-truth.ts`) are
  syntactically reviewed but not type-checked or built.

---

## 5. Current test evidence (independently reproduced, this session)

| Suite | Command | Result |
|---|---|---|
| Backend (6 suites) | `test_execution_protocol_contracts, test_device_execution_lifecycle, test_interrupted_execution_reports, test_execution_request_approval_consumption, test_verification_evidence_provenance, test_source_of_truth` | **92 passed, 2 warnings** |
| Backend discovery | `test_source_of_truth_discovery.py` | **9 passed, 2 warnings** |
| CLI (3 suites) | `test_exec_filesystem_race, test_device_execution_request, test_discover_files` | **28 passed, 1 warning** |
| **Combined** | | **120 passed, 0 failed** |

Warnings are deprecations only (anyio `CallSpec2` rename; `google.genai`
`_UnionGenericAlias`; pytest-asyncio loop scope) — not defects.

The previously reported "22 passed, 2 warnings" figure is reproduced exactly by
`test_source_of_truth.py` (12) + `test_verification_evidence_provenance.py` (10).

---

## 6. Milestone 3 status

**PARTIALLY VERIFIED** — not VERIFIED.

Implemented and tested: filesystem race remediation (parent-symlink gap closed),
evidence provenance (device-submitted claims cannot establish PASS), Source of Truth
→ Verification Engine integration (loaded before decision, full snapshot basis
recorded), CLI file discovery, approval/revoke/versioning with ownership enforcement.

Not verified: live end-to-end device/API/DB integration, PostgreSQL-backed
concurrency and migrations, frontend type-check/build.

Incomplete: bulk changed-file synchronization.

**Do not begin Stage 4.** No commits, pushes, migrations, or deployments have been
performed.
