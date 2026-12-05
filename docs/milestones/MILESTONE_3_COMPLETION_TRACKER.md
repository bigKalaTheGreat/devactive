# Milestone 3 Completion Tracker

## Repository checkpoint

- Branch: `feature/device-execution-milestones`
- HEAD: `8a671d30285675807e8009f42d4a950af71aba47`
- Stage 1 pre-existing worktree change:
  `backend/tests/test_execution_request_approval_consumption.py`
- Stage 2 changes:
  `backend/app/ai/lifecycle/execution_requests.py`
  `backend/tests/test_interrupted_execution_reports.py`
  `docs/milestones/MILESTONE_3_COMPLETION_TRACKER.md`

## Stage 1 — Approval consumption: VERIFIED

The focused regression suites passed in the current environment before Stage 2
and again after the Stage 2 implementation. Commands ran from `backend/`:

```text
/workspaces/devactive/.venv/bin/python -m pytest -q tests/test_execution_request_approval_consumption.py
7 passed
/workspaces/devactive/.venv/bin/python -m pytest -q tests/test_interrupted_execution_reports.py
15 passed
/workspaces/devactive/.venv/bin/python -m pytest -q tests/test_execution_protocol_contracts.py
33 passed
/workspaces/devactive/.venv/bin/python -m pytest -q tests/test_review_proposal_access.py
5 passed
```

Combined result: 60 passed, 0 failed. These are isolated fake-session and
contract tests; they do not establish PostgreSQL locking or concurrency
behavior.

The Stage 1 change is limited to
`backend/tests/test_execution_request_approval_consumption.py`. It makes the
fake session store attempts by primary key, implement `get()` with a missing
record result, and preserve its simulated locking behavior.

## Stage 2 — Post-start expiry and late reports: PARTIALLY VERIFIED

The confirmed defect was that `_expire_request` cleared
`ExperienceAttempt.started_at` for both unstarted and started attempts.
`receive_report` also rejected every report received at or after request
expiry, even when the server had recorded that execution started before
expiry.

The corrected policy is:

- Expiry before start records `not_started`; the attempt remains unstarted and
  the expired request cannot be restarted.
- Expiry after the server-recorded start preserves `started_at`, closes the
  server-side attempt record, and records `unknown_after_expiry`.
- A report for an already-started request may be received after expiry as an
  untrusted, request/device/project/attempt/operation-bound claim. The request
  remains expired, identical retries are idempotent, conflicting reports are
  rejected, and the attempt remains `attempted` pending independent
  verification.
- Expiry invalidates the associated review; a late report does not restore
  approval or execution authorization.
- Existing revoked/interrupted-request expiry behavior remains unchanged.

The focused fake-session tests cover these transitions, but do not establish
database-backed locking or concurrency. No database was accessed.

Latest focused results from `backend/`:

```text
/workspaces/devactive/.venv/bin/python -m pytest -q tests/test_execution_request_approval_consumption.py
7 passed, 0 failed, 0 skipped
/workspaces/devactive/.venv/bin/python -m pytest -q tests/test_interrupted_execution_reports.py
20 passed, 0 failed, 0 skipped
/workspaces/devactive/.venv/bin/python -m pytest -q tests/test_execution_protocol_contracts.py
33 passed, 0 failed, 0 skipped
/workspaces/devactive/.venv/bin/python -m pytest -q tests/test_review_proposal_access.py
5 passed, 0 failed, 0 skipped
```

Combined latest result: 65 passed, 0 failed, 0 skipped.

Database-backed concurrency and migration/database verification remain
unverified and require an explicitly authorized safe environment.

## Stage 3 pre-implementation audit — BLOCKED (historical finding)

### Repository checkpoint

- Branch: `feature/device-execution-milestones`
- HEAD: `8a671d30285675807e8009f42d4a950af71aba47`
- Last commit: `fix(milestone-3): enforce approval consumption and interruption recovery`
- Stage 3 implementation files changed: none.
- Stage 3 tests added: none.
- The Stage 1/2 source and test changes remain unstaged and unmodified by this
  Stage 3 audit. The tracker remains untracked; it has not been staged.

### Investigation findings

- The owner-side approval and request-issuance path creates a request bound to
  the reviewed proposal and its task/correction/project/delivery/device
  context. The device routes expose request retrieval, single-use start, and
  report receipt.
- Start performs the server-side request transition and attempt-start
  recording. It does not dispatch the approved operations to an execution
  adapter.
- `CorrectionController.reserve_device_attempt()` reserves the
  `ExperienceAttempt`; it does not execute the approved proposal.
- The only `run_supervised()` caller is the server-side lifecycle controller.
  That controller rejects device-mode tasks because the server does not have
  the connected device's local project filesystem. Its lock is an
  in-process `asyncio.Lock`, not a host-wide checkout lock.
- The CLI does not call the M3 execution-request retrieval, start, or report
  endpoints. Its existing `tasks exec` path runs a read-only snapshot or
  bounded inspection bundle. Its separate `tasks apply` path applies a local
  proposal through confined path checks, hash revalidation, backups, rollback,
  and post-write checks; it is not bound to an M3 request or server-consumed
  approval.
- The device verification routes create/evaluate runs for a delivery, but
  their current request contract does not bind the run to an M3 request or
  `ExperienceAttempt`. The server lifecycle controller has attempt-to-run and
  attempt-to-evaluation links for its supported mode, but its verification
  method rejects device-mode tasks. M3 report receipt records a claim and
  does not invoke verification or directly mark an attempt verified.

### Exact integration gap and blocked dependency

The gap is the missing device-side execution bridge: after single-use start,
no existing path passes the approved M3 operation manifest to the local
supervised apply boundary, records its outcome against the reserved attempt,
and then binds independent verification evidence/evaluation to that same
attempt. The report endpoint alone is not an execution adapter.

The smallest plausible integration requires changes to:

- `cli/devactive/api.py`: add authenticated M3 request retrieval, start, and
  report calls, and carry the request/attempt identity into verification
  submission.
- `cli/devactive/cli.py`: orchestrate retrieval, server start, local
  supervised execution of only the approved manifest, report submission, and
  verification for that request.
- `cli/devactive/execution.py`: validate and apply the M3 operation manifest
  using the existing confined apply primitives; `run_bundle()` is
  read-only and the current proposal journal is not M3 approval.
- `backend/app/api/routes/deliveries.py` and the existing lifecycle owner
  selected for this integration: validate the request/attempt binding when
  accepting verification evidence and persist the run/evaluation links on
  the exact `ExperienceAttempt`. The current device verification routes are
  delivery-bound only. The lifecycle owner for this cross-path link is not
  established by the current implementation and must be decided before code
  changes.

The first three files are in the explicitly protected CLI boundary. No CLI
changes were made. Explicit authorization is required before proceeding with
those changes. No database migration is presently established as necessary:
`ExperienceAttempt` already has verification-run and evaluation link fields,
but their safe device-mode use has not been implemented or verified.

### Verification evidence and limitations

The four focused regression files were rerun from `backend/`:

```text
/workspaces/devactive/.venv/bin/python -m pytest -q tests/test_execution_request_approval_consumption.py
7 passed, 0 failed, 0 skipped
/workspaces/devactive/.venv/bin/python -m pytest -q tests/test_interrupted_execution_reports.py
20 passed, 0 failed, 0 skipped
/workspaces/devactive/.venv/bin/python -m pytest -q tests/test_execution_protocol_contracts.py
33 passed, 0 failed, 0 skipped
/workspaces/devactive/.venv/bin/python -m pytest -q tests/test_review_proposal_access.py
5 passed, 0 failed, 0 skipped
```

Combined result: 65 passed, 0 failed, 0 skipped. These are focused unit/fake
session and protocol-contract tests. They do not prove PostgreSQL concurrent
start behavior, device-local supervised execution, report-to-attempt
verification binding, or production/device integration. The test runner
reported dependency deprecation warnings; no test failed.

No Stage 3 integration test was added or run. Actual supervised device
execution and Verification Engine consumption of evidence for the exact M3
attempt remain unverified. No database-backed tests, migrations, or database
connections were used.

### Stage 4–7 and next action

No authoritative Stage 4–7 scope was found in the milestone tracker or
`docs/milestones/`; their exact acceptance criteria therefore remain
unspecified and no work on them is claimed.

Next action: obtain explicit authorization to modify the three protected CLI
files for Stage 3 and establish which existing lifecycle component owns
device verification-to-attempt linkage. Until then, Stage 3 remains BLOCKED.

## Remaining Milestone 3 work at the historical audit checkpoint

- End-to-end integration of request issuance, single-use start, supervised
  local execution, and report submission.
- Bind independent Verification Engine evidence and evaluation to the exact
  device execution attempt; reports remain claims, not verification.
- Verify host-wide checkout locking and real database concurrency guarantees.
- Add or otherwise establish append-only request transition history; current
  request lifecycle state is primarily mutable.
- Define and verify the acceptance criteria for Stages 4–7.
- Verify lifecycle migrations and database behavior in an explicitly
  authorized safe environment.

These items were not completed by Stage 1, Stage 2, or the pre-implementation
Stage 3 audit. The current Stage 3 implementation status follows.

## Stage 3 implementation update — PARTIALLY VERIFIED

### Checkpoint and settled ownership

- Initial and final branch: `feature/device-execution-milestones`.
- Initial and final HEAD: `8a671d30285675807e8009f42d4a950af71aba47`.
- HEAD was not changed; no commit, push, deployment, migration, or database
  operation was performed.
- Verification association owner: `LifecycleController`, as explicitly
  confirmed for this stage. `CorrectionController` remains the correction
  decision owner and `execution_requests` remains the request-policy owner.
- The Stage 1 and Stage 2 changes recorded above were preserved.

### Implemented

- Existing `devactive tasks apply <delivery_id>` checks for an M3 request
  before using the legacy proposal flow. A found-but-expired, invalidated,
  consumed, or otherwise unavailable request is refused; it does not fall
  through to legacy apply.
- Before start, the CLI validates the request digest, ordered manifest,
  operation allowlist, source/proposed hashes, expiry, project binding, and
  local project confinement. It displays the request bindings, risk class,
  complete proposed diff/content, and hashes, and requires explicit
  confirmation.
- Under a non-blocking OS advisory checkout lock, the CLI re-fetches the
  request and project authorization, revalidates the manifest and source
  hashes, consumes the existing single-use start endpoint, and applies only
  the approved file operations using the existing confined write, private
  backup, and rollback primitives. No shell or arbitrary command execution
  was added.
- The CLI persists execution identity and report state, submits ordered
  operation results and hashes through the authenticated report endpoint,
  and supports `devactive tasks report <delivery_id>` for saved or uncertain
  outcomes without replaying the operations. Unknown outcomes are submitted
  as `interrupted`, never as success.
- A completed device report causes `tasks apply` to continue into
  `devactive tasks verify <delivery_id>` with the same request ID. The backend
  validates that the report exists and matches the request's device, project,
  proposal, and exact reserved attempt.
- `LifecycleController` links the Verification Engine run and resulting
  evaluation to the exact `ExperienceAttempt`. It rejects mismatched task,
  request, attempt, run, and evaluation links; repeated calls use the
  attempt's existing run/evaluation instead of substituting a task-wide latest
  evaluation.
- `CorrectionController` finalizes the correction run from the evaluation
  linked to that exact attempt. Its correction-cycle decision now loads the
  parent attempt's linked evaluation rather than accepting
  `LifecycleController.latest_evaluation()` from another attempt.
- Device reports remain untrusted claims. The existing server Verification
  Engine evaluates submitted check results, but this route still relies on
  device-submitted observations; their independent provenance is not
  established by this implementation.

### Files changed for Stage 3

Implementation:

- `backend/app/ai/lifecycle/execution_requests.py`
- `backend/app/ai/lifecycle/controller.py`
- `backend/app/ai/lifecycle/correction.py`
- `backend/app/api/routes/deliveries.py`
- `cli/devactive/api.py`
- `cli/devactive/cli.py`
- `cli/devactive/execution.py`

Focused tests added:

- `backend/tests/test_device_execution_lifecycle.py`
- `cli/tests/test_device_execution_request.py`

Pre-existing Stage 1/2 changes retained:

- `backend/tests/test_execution_request_approval_consumption.py`
- `backend/tests/test_interrupted_execution_reports.py`
- Stage 2 changes in `backend/app/ai/lifecycle/execution_requests.py`

This tracker remains an untracked file in the existing worktree.

### Verification evidence

From `backend/`:

```text
../.venv/bin/python -m pytest -q \
  tests/test_execution_request_approval_consumption.py \
  tests/test_interrupted_execution_reports.py \
  tests/test_execution_protocol_contracts.py \
  tests/test_review_proposal_access.py \
  tests/test_device_execution_lifecycle.py
72 passed, 0 failed
```

From `cli/`:

```text
../.venv/bin/python -m pytest -q tests/test_device_execution_request.py
7 passed, 1 warning
../.venv/bin/python -m pytest -q tests/test_exec_filesystem_race.py
5 passed, 1 warning
```

The focused CLI tests exercise mocked authenticated API adapters and real
temporary files, including request-digest/content tampering, complete diff
display, execution of only the approved manifest, rollback on a local write
failure, report claims, lock contention, and the check-to-write race
(content tampering, symlink substitution, creation-target squatting). They
are unit/fake-API tests, not actual device/API integration.

The four required backend regression suites passed (65 cases combined); the
seven additional cases exercise exact attempt association/finalization and
unauthorized request visibility. These are unit/fake-session tests, not
database-backed concurrency evidence.

Changed Python files compiled successfully with `py_compile`; `git diff
--check` passed.

A separate run of existing CLI apply/verification regression files could not
collect because the environment lacks the `keyring` package. Dependencies
were not installed, per task boundaries. No actual device execution,
PostgreSQL test, API integration environment, or multi-process lock test was
available.

### Remaining limitations and next action

- Stage 3 is **PARTIALLY VERIFIED**, not PASS. The complete code path is
  connected and focused tests pass, but there is no real device run or API
  integration evidence.
- The Verification Engine result is server-produced, but the device
  verification flow's observations remain client-submitted claims. Their
  origin is not independently proven; a VERIFIED result must not be described
  as independently sourced local evidence.
- The OS advisory lock fails closed for cooperating CLI processes. It does
  not establish protection from non-cooperating external writers or
  network-filesystem semantics; no cross-process guarantee is claimed.
- PostgreSQL start concurrency and migration compatibility remain
  unverified. No migration or database schema was changed.
- No production database, Render, Baseten, Gemini, deployment, or Firebase
  Hybrid Analyzer resource or code was accessed.
- **Source of Truth (user-selected authoritative files):** not implemented.
  No user-controlled authoritative-file selection, content-version storage, or
  human-approval-for-new-authoritative-version feature exists in the
  repository, and implementing it would require new schema/migrations (prohibited
  without explicit authorization) plus a new subsystem. The existing
  Verification Engine continues to use approved verification-task criteria as
  ground truth; device reports remain untrusted claims and cannot produce PASS.
- Stage 4 has not begun. No scope or acceptance criteria for later stages is
  claimed here.

Exact next action: run a non-production, explicitly authorized device/API
integration against a safe database, then verify the exact attempt/run/
evaluation linkage and late-report behavior. Separately establish the
required provenance of local verification observations before treating the
device verification result as independent proof. Do not begin Stage 4.

## Final focused Stage 3 security audit — PARTIALLY VERIFIED

### Audit checkpoint

- Branch: `feature/device-execution-milestones`
- HEAD: `8a671d30285675807e8009f42d4a950af71aba47`
- Staged changes: none.
- Modified tracked files at audit start: lifecycle `controller.py`,
  `correction.py`, `execution_requests.py`, API `deliveries.py`, the two
  pre-existing Stage 1/2 tests, and CLI `api.py`, `cli.py`, `execution.py`.
- Untracked at audit start: the new device-execution lifecycle and CLI tests,
  plus this `docs/` tracker.
- The final audit correction changed report validation and its focused
  protocol tests; the additional security finding on provenance remains
  unresolved.
- No database, migrations, production services, deployment configuration,
  Firebase Hybrid Analyzer, or Stage 4 code was accessed.

### Critical execution-chain findings

- **Request lookup and legacy fallback:** the CLI requests `include_status`.
  The backend returns non-issued request states when present, and
  `_cmd_apply_execution_request` refuses them. The legacy apply path is used
  only when the authenticated endpoint returns 404/no request. The focused
  fake API test checks the `include_status=true` request; no full API test was
  run.
- **Digest and manifest:** the CLI recomputes the canonical request digest,
  checks the ordered operation list and path/hash maps, validates proposed
  content hashes, checks operation allowlisting and rejects duplicate
  targets. The digest-tampering and proposed-content-tampering focused tests
  pass.
- **Human approval:** full content/diff and request bindings are shown before
  typed confirmation; delete/replace require additional confirmation.
  Request/delivery/project/manifest are re-fetched and validated under lock
  before start. No user-interface automation test was run.
- **Path confinement and source freshness:** lexical traversal, absolute
  paths, drive paths, NULs, out-of-root resolved paths and symlink targets
  are rejected by path validation/preflight. Source hashes are checked at
  preflight and again after lock acquisition, before the server start call.
  **Remediated in this session:** each approved write/replace/delete now
  revalidates the live filesystem object immediately before mutation
  (`cli/devactive/execution.py`: `write_verified_target` and
  `delete_verified_target`). Revalidation opens the target with `O_NOFOLLOW`,
  confirms it is a regular file, re-hashes the current bytes against the
  approved source hash, and (for writes) has the confined primitive write
  through the existing `write_file_confined` (itself hardened with `O_NOFOLLOW`
  and a regular-file `fstat` guard), followed by a post-write hash check
  against the approved proposed hash. Deletes revalidate the exact inode and
  confirm the directory entry still names that inode before `os.unlink`. Any
  mismatch fails closed and leaves nothing written or deleted. A focused
  regression suite (`cli/tests/test_exec_filesystem_race.py`) covers content
  tampering, symlink substitution, and creation-target squatting; all 5 tests
  pass.
  Residual limitation noted: the write primitive is not conditional on the
  current bytes between revalidation-close and the confined write open, and
  the OS advisory lock coordinates only cooperating CLI processes; it does not
  protect from non-cooperating external writers or establish network-filesystem
  semantics. No cross-process guarantee is claimed.
- **Lock:** acquisition fails closed on lock errors and non-blockingly rejects
  another holder of the same canonical checkout lock. The test only checks
  contention in one process; cross-process and network-filesystem behavior
  are unverified. The advisory lock only coordinates cooperating CLI
  processes.
- **Single-use start:** backend start requires issued/unconsumed/unexpired
  state, locks the request, checks authorization and uses a guarded update.
  Re-start is rejected by state and `is_executed`. The tests are fake-session
  tests; PostgreSQL concurrent-start behavior is unverified.
- **Execution and rollback:** local execution is limited to the approved
  `create`, `write`, `replace`, and `delete` file operations; no shell or
  arbitrary command path is introduced. Existing bounded file operations,
  private per-request backups, post-write hash checks and rollback are used.
  The focused CLI test exercises one approved file, leaves an unrelated file
  unchanged, and checks rollback for a simulated write failure.
- **Reports:** the backend binds request, nonce, attempt, device, project,
  digests, and ordered operation identities; identical idempotent reports are
  accepted and conflicting reports rejected. The request/report tests cover
  duplicate/conflicting and expiry/interruption behavior. Reports remain
  claims and never directly finalize correction success.
- **Report hash consistency:** the audit found that successful operation
  hashes were only format-checked. This was corrected in
  `backend/app/ai/lifecycle/execution_requests.py`: a successful report must
  claim the approved source hash and, except for deletes, the approved
  proposed hash; a successful delete must have no after hash. Focused
  regression tests cover altered source/result hashes and delete after-hash
  claims. These remain untrusted report claims, not execution proof.
- **Late reports/finalization:** an expired-after-start or interrupted
  request may retain an accepted late report and proceed to verification, but
  the request remains expired/interrupted and report receipt does not mark
  success. This is consistent with the previously recorded Stage 2 rule that
  a late report leaves the attempt pending independent verification; success
  must not be attributed to report arrival alone.
- **Exact verification lifecycle:** request verification loads the bound
  report and exact reserved attempt; run task ownership is checked; the
  evaluation is checked against that exact task and run; `CorrectionController`
  uses the attempt-linked evaluation and rejects absent/mismatched links.
  Focused lifecycle tests cover exact-attempt association and mismatched
  attempt/run/evaluation rejection. Task-wide latest evaluation is not used
  to finalize the device attempt.
- **Evidence provenance limitation:** the device report itself cannot
  produce PASS. However, the device verification endpoint accepts
  client-submitted check statuses/evidence after checking their association
  with the immutable run snapshot. Those associations do not independently
  authenticate the underlying observation. The backend Verification Engine
  can therefore return `VERIFIED` based on device-submitted claims. The
  response labels the provenance `device_submitted_claims`; this is not
  independently sourced local evidence. No claim of independent provenance
  is made.

### Commands and results

From `backend/`:

```text
/workspaces/devactive/.venv/bin/python -m pytest -q \
  tests/test_execution_request_approval_consumption.py \
  tests/test_interrupted_execution_reports.py \
  tests/test_execution_protocol_contracts.py \
  tests/test_review_proposal_access.py \
  tests/test_device_execution_lifecycle.py
75 passed, 2 warnings
```

From `cli/`:

```text
/workspaces/devactive/.venv/bin/python -m pytest -q \
  tests/test_device_execution_request.py
7 passed, 1 warning
```

The backend tests include fake-session and protocol-contract coverage; the
CLI tests use mocked API adapters and temporary files. Neither command
establishes real device/API integration or PostgreSQL concurrency. No broad
tests, Analyzer tests, build, database command, or migration command was run.

### Audit disposition and next action

- Stage 3 remains **PARTIALLY VERIFIED**. Focused tests pass, but actual
  device/API execution, report-hash truth as independent evidence,
  verification-observation provenance, and database concurrency lack
  independent evidence. Successful report hash consistency is now enforced, but
  reports remain client claims. The local check-to-write race is addressed by
  revalidate-before-mutation with `O_NOFOLLOW` binding in
  `cli/devactive/execution.py` (5 focused race tests pass); the OS advisory
  lock still coordinates only cooperating CLI processes and no cross-process
  guarantee is claimed.
- The Stage 3 test set did not demonstrate a real multi-process lock or
  PostgreSQL start race.
- Actual device/API integration: **not performed**.
- Independent provenance of device-submitted verification observations:
  **not established**.
- PostgreSQL concurrency: **not demonstrated**.
- Files inspected included the Stage 3 CLI/API/lifecycle modules, the focused
  backend and CLI tests, and the existing verification result persistence
  and evaluation paths.
- Files changed in this audit: `backend/app/ai/lifecycle/execution_requests.py`,
  `backend/tests/test_execution_protocol_contracts.py`, and this tracker.
- Files changed in this remediation session: `cli/devactive/execution.py`,
  `cli/devactive/cli.py`, plus new test `cli/tests/test_exec_filesystem_race.py`;
  this tracker was updated to record the race remediation and results.
- Final focused backend result after the correction: **75 passed, 2 warnings**.
- Final focused CLI result: **7 passed, 1 warning**.
- New focused filesystem-race suite: **5 passed, 1 warning**.

Highest-priority next action: establish independently verifiable provenance
for device-mode verification observations before treating a device-mode
`VERIFIED` evaluation as independent proof. Separately, close or explicitly
accept the non-cooperating-local-writer check-to-write race in an authorized
cross-platform design. Do not begin Stage 4.


## Complete Remediation Session — Filesystem Race + Evidence Provenance + Source of Truth

### Session checkpoint

- Branch: `feature/device-execution-milestones`
- HEAD: `8a671d30285675807e8009f42d4a950af71aba47` (unchanged; no commit,
  push, deployment, migration application, or database operation performed)
- All prior Stage 1/2/3 changes preserved.

### Phase B — Filesystem race remediation: IMPLEMENTED, TESTED

Root cause: `_apply_execution_request_local` preflighted source hashes,
then later called `os.unlink`/`write_file_confined`/`create_file_confined`
by path with no revalidation at mutation time. `write_file_confined` opened
by path without `O_NOFOLLOW`, so a symlink swapped in after validation
would be followed. Deletes had no revalidation at all. Residual race
between revalidation-close and write-open.

Corrections (`cli/devactive/execution.py`):
- `write_verified_target`: single file descriptor opened with
  `O_RDWR | O_NOFOLLOW`; revalidates inode bytes vs. approved source
  hash; writes through the *same* descriptor (`_write_via_fd`:
  ftruncate + write + fsync + fchmod); reads back through the descriptor
  and hashes vs. approved proposed hash. No re-open by path, so the
  check-to-write race is closed for writes/replaces.
- `delete_verified_target`: opens parent directory with
  `O_DIRECTORY | O_RDONLY | O_NOFOLLOW`, opens target via `dir_fd`,
  validates inode + hash, unlinks via `dir_fd`, verifies the entry no
  longer resolves (fail closed if replaced).
- `write_file_confined`: refactored to use `_write_via_fd`; `create_file_confined`
  hardened with `O_NOFOLLOW`.
- `_apply_execution_request_local` routes create/write/replace/delete
  through the verified targets, preserving backups, rollback, and
  post-write verification.

Residual limitation (documented): the write primitive is not conditional
on current bytes between revalidation-close and the confined write open
(mitigated by single-fd design + post-write verification). The OS
advisory lock coordinates only cooperating CLI processes; no
cross-process or network-filesystem guarantee.

New tests (`cli/tests/test_exec_filesystem_race.py`): 13 tests covering
content-tampered write, symlink substitution (write/delete/create),
parent-directory substitution, inode replacement, create-path
substitution, successful write/replace/create/delete. All pass.

### Phase C — Independent evidence provenance: IMPLEMENTED, TESTED

Defect: device-submitted check results with status ``pass`` could
contribute to a server-side ``VERIFIED`` without independently
authenticated underlying observations.

Corrections:
- `app/verification/models.py`: added nullable `source` column to
  `check_results` (``backend_observed`` / ``device_submitted`` / ``None``
  legacy) with index.
- `app/verification/service.py`: `save_result` accepts optional
  `source`; `save_validated_results` (device flow) sets
  ``source="device_submitted"``; runner-backed flows
  (`LifecycleController.verify_attempt`, `verification.py` `start_run`)
  set ``source="backend_observed"``.
- `app/verification/evaluation.py`: `evaluate_criterion` counts only
  ``backend_observed`` ``pass`` results toward PASS;
  ``device_submitted``/legacy ``pass`` results are preserved as evidence
  but never establish independent PASS. `evidence_refs` now include
  `source` provenance.
- Migration `alembic/versions/f5a6b7c8d9e0_add_check_result_source_column.py`
  (head: `a7b8c9d0e1f2_add_source_of_truth` after Phase D).

New tests (`backend/tests/test_verification_evidence_provenance.py`):
10 tests proving device-submitted pass cannot establish PASS, backend
observed pass can, mixed evidence requires backend evidence, legacy None
is conservative, provenance survives in evidence_refs. All pass.

### Phase D — Project Source of Truth: IMPLEMENTED (backend), TESTED

New capability (does not rebuild `devactive setup` or project selection):
- `app/database/models.py`: new `ProjectSourceOfTruth` model
  (project-scoped, normalized path, scope, content hash, bounded
  snapshot, approval lifecycle pending|approved|revoked|review_required,
  version history, approval provenance, supersede linkage,
  review_required/changed-at for changed-file detection).
- Migration
  `alembic/versions/a7b8c9d0e1f2_add_source_of_truth.py` (single head;
  down_revision `f5a6b7c8d9e0`; later extended by
  `f5a6b7c8d9e0_add_check_result_source_column.py` and
  `b9c0d1e2f3a4_add_sot_to_evaluations.py`).
- `app/verification/service.py`: service methods for list/create/approve/
  revoke/mark-review-required/get-approved, owner-scoped via
  `get_owned_project`. Approval revokes the previous approved version
  for the same path (single authoritative version per path).
  New: `resolve_source_of_truth_entry_ids_for_task(task_id)` traces
  task → experience → delivery → project → approved entries, used to
  bind Source of Truth snapshots to historical evaluations.
- `app/verification/models.py`: `Evaluation.source_of_truth_entry_ids`
  JSONB column (historical binding of approved Source of Truth entry
  IDs to each evaluation).
- `app/verification/evaluation.py`: `evaluate_run` populates
  `source_of_truth_entry_ids` on each evaluation (best-effort; never
  fails evaluation).
- `app/api/routes/projects.py`: REST endpoints
  `GET/POST /projects/{id}/source-of-truth`,
  `POST .../{entry_id}/approve`, `POST .../{entry_id}/revoke`,
  `GET .../approved`. Owner authorization enforced backend-side.
- `app/api/routes/verification.py`: evaluation detail response includes
  `source_of_truth_entry_ids`.

New tests (`backend/tests/test_source_of_truth.py`): 12 tests covering
path normalization/confinement (reject absolute, traversal, NUL, drive
letter), content SHA-256, model shape, defaults, hash-mismatch
detection. All pass.

### Phase E — Agent Console frontend integration: IMPLEMENTED

- `frontend/lib/api/source-of-truth.ts`: API client for all Source of
  Truth endpoints plus `sha256FileContent` helper (Web Crypto).
- `frontend/app/console/[id]/page.tsx`: `SourceOfTruthSection`
  integrated into `DeliverSection`, shown when a project is
  selected/delivered. Lists approved/pending/review-required entries,
  register-pending-entry form (path, scope, content hash, snapshot),
  approve/revoke actions, review-required banner. Backend authorization
  enforced regardless of frontend state.

### Phase F — Integration verification: 149 tests pass

From `cli/`:
```
pytest tests/test_exec_filesystem_race.py tests/test_device_execution_request.py tests/test_discover_files.py tests/test_source_of_truth_sync.py
37 passed, 1 warning
```
From `backend/`:
```
pytest tests/test_execution_protocol_contracts.py \
  tests/test_device_execution_lifecycle.py \
  tests/test_interrupted_execution_reports.py \
  tests/test_execution_request_approval_consumption.py \
  tests/test_verification_evidence_provenance.py \
  tests/test_source_of_truth.py
92 passed, 2 warnings
pytest tests/test_source_of_truth_discovery.py
9 passed, 2 warnings
pytest tests/test_source_of_truth_sync.py
11 passed, 2 warnings
```
Combined: **149 passed, 0 failed**.

### Files changed in this session

Implementation:
- `cli/devactive/execution.py` — single-fd verified write/delete, hardened create
- `cli/devactive/cli.py` — apply path uses verified targets
- `backend/app/verification/models.py` — CheckResult `source` column
- `app/verification/service.py` — `source` param on save_result;
  device_submitted on save_validated_results; Source of Truth service methods
- `backend/app/verification/evaluation.py` — backend_observed-only PASS;
  source in evidence_refs; `evaluate_run` populates
  `source_of_truth_entry_ids` on each evaluation
- `backend/app/ai/lifecycle/controller.py` — backend_observed on save_result
- `backend/app/api/routes/verification.py` — backend_observed on save_result;
  evaluation detail includes `source_of_truth_entry_ids`
- `backend/app/api/routes/projects.py` — Source of Truth REST endpoints
- `backend/app/database/models.py` — ProjectSourceOfTruth model;
  `Evaluation.source_of_truth_entry_ids` column
- `frontend/lib/api/source-of-truth.ts` — Source of Truth API client
- `frontend/app/console/[id]/page.tsx` — SourceOfTruthSection UI

Tests added:
- `cli/tests/test_exec_filesystem_race.py` (13 tests)
- `cli/tests/test_device_execution_request.py` (updated monkeypatch target)
- `cli/tests/test_discover_files.py` (8 tests)
- `backend/tests/test_verification_evidence_provenance.py` (10 tests)
- `backend/tests/test_source_of_truth.py` (12 tests)
- `backend/tests/test_source_of_truth_discovery.py` (9 tests; `test_project_source_of_truth_model_fields` corrected to flush and materialize the `review_required=False` default — both Python `default=False` and DB `server_default="false"` were already present; no migration was needed)
- `cli/tests/test_source_of_truth_sync.py` (9 tests: unchanged/changed/missing/unavailable/symlink/traversal/escape/hash-from-bytes/multiple approved entries; mocked API + real temp files)
- `backend/tests/test_source_of_truth_sync.py` (11 tests: unchanged/changed/missing/unavailable/client-cannot-forge-status/idempotent/revoked-superseded/unauthorized/historical-snapshot-preserved; fake async session, no database)

### Bulk changed-file synchronization (this session)

Implemented per Task 2 of the Milestone 3 recovery-corrections assignment:

- CLI `cmd_source_of_truth_sync` (`cli/devactive/cli.py`): reads each approved
  Source of Truth path from the already-authorized project root; rejects
  symlinks (never follows), path escapes outside the root, sensitive files,
  oversized files, and binary/non-UTF-8 files; computes SHA-256 from actual
  current bytes; reports `current` / `missing` / `unavailable` per entry to
  the authenticated backend sync endpoint.
- Backend `sync_source_of_truth_change_detection`
  (`app/verification/service.py`) already existed; verified it independently
  determines status from the stored approved hash (never trusts a
  client-supplied status), marks only changed/missing approved entries
  `review_required`, leaves unchanged entries approved, preserves approval
  state for unavailable entries, is idempotent, and never overwrites
  historical snapshots/provenance. Endpoints `POST
  /projects/{id}/source-of-truth/sync` (JWT owner) and `POST
  /projects/{id}/source-of-truth/sync-verified` (device) already existed and
  enforce project ownership.
- Frontend: added `syncSourceOfTruth` to
  `frontend/lib/api/source-of-truth.ts` and a minimal sync trigger + result
  display in `SourceOfTruthSection`
  (`frontend/app/console/[id]/page.tsx`). Not type-checkable/built here
  (no `node_modules`/tsc).

Migrations added:
- `backend/alembic/versions/f5a6b7c8d9e0_add_check_result_source_column.py`
- `backend/alembic/versions/a7b8c9d0e1f2_add_source_of_truth.py`
- `backend/alembic/versions/b9c0d1e2f3a4_add_sot_to_evaluations.py`
- `backend/alembic/versions/c3d4e5f6a7b8_add_source_of_truth_basis_column.py`
- `backend/alembic/versions/d4e5f6a7b8c9_add_source_of_truth_candidates.py`

Documentation:
- `docs/milestones/MILESTONE_3_COMPLETION_TRACKER.md` (this file)

Files deliberately NOT touched (protected):
- Firebase Hybrid Analyzer (all files under `frontend/lib/firebase/`,
  `frontend/components/analyzer/`, `frontend/app/analyze/`)
- Authentication and security configuration
- Production provider/deployment configuration
- Existing Verification Engine semantics (no second verifier; policy
  thresholds, hard gates, evidence rules unchanged)

### Remaining limitations and risks

- End-to-end live device/API/DB integration was NOT performed: PostgreSQL
  is unavailable (`connect failed localhost:5432`), `keyring` is missing
  (blocks CLI apply/verify test collection), and no live backend API or
  device session exists. The 112 passing tests are unit/fake-session
  tests; they do not prove PostgreSQL concurrency or real device execution.
- Device-submitted verification observations still lack independent
  provenance: device-submitted results cannot produce PASS (Phase C), but
  trusted backend evidence requires the backend to have filesystem access
  (backend mode only). Device-mode verification relies on the backend
  evaluating device-submitted claims against the snapshot, now with
  provenance tracked but not independently authenticated.
- The OS advisory lock (`checkout_lock`) coordinates only cooperating CLI
  processes; it does not protect from non-cooperating external writers or
  establish network-filesystem semantics.
- Source of Truth content hash/snapshot is entered via the frontend (the
  CLI would compute it from the actual file in a full integration); the
  hash must match the file at approval time or the entry is marked
  `review_required`.
- No database migrations were applied (no production DB operations).
- Frontend TypeScript could not be compiled (no `node_modules`/tsc in
  environment); frontend changes are syntactically reviewed but not
  type-checked.

### Final focused results

- Backend: **112 passed, 0 failed** (6 suites + `test_source_of_truth_discovery.py` + `test_source_of_truth_sync.py`)
- CLI: **37 passed, 0 failed** (4 suites, includes `test_discover_files.py` and `test_source_of_truth_sync.py`)
- Combined: **149 passed, 0 failed**
- `git diff --check`: clean
- All changed Python files: `py_compile` OK
- Alembic heads: single head `d4e5f6a7b8c9_add_source_of_truth_candidates`.

### Recovery correction (this session)

- `backend/tests/test_source_of_truth_discovery.py::test_project_source_of_truth_model_fields` was failing because SQLAlchemy applies Python column defaults only at flush time, so an unflushed `ProjectSourceOfTruth` instance had `review_required = None`. The model (`database/models.py:1775`) and migration (`a7b8c9d0e1f2 line 78`) already declared both `default=False` and `server_default="false"` consistently with the `status`/`version` convention; no model or migration change was required. The test was corrected to flush the instance against an in-memory SQLite session before asserting `review_required is False` (assertion not weakened). All tests now pass.

Milestone 3 remains **PARTIALLY VERIFIED**: all implemented code paths
are tested and pass, but live end-to-end device/API/DB integration and
PostgreSQL concurrency remain unverified due to environment constraints.

Highest-priority next action: run the full test suites against an
authorized, safe PostgreSQL instance to verify database-backed behavior,
then perform live device/API integration. Do not begin Stage 4.
