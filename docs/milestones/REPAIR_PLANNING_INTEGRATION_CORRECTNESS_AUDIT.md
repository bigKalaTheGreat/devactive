# DevActive — Repair Planning Integration Correctness Audit

**Repository:** `/workspaces/devactive`
**Branch:** `feature/device-execution-milestones`
**HEAD:** `ce1c658 feat: complete Stage 3 verification and source-of-truth lifecycle`
**Audit type:** Strictly read-only. No files modified, created (except this report), deleted, staged, committed, or reverted. No tests run. No dependencies installed. No production access. Firebase AI Logic Hybrid Analyzer completely excluded.

---

## Git state (before saving this report)

Branch: `feature/device-execution-milestones`
HEAD: `ce1c658` (up to date with `origin/feature/device-execution-milestones`)

Modified (unstaged) files:
- `AGENTS.md`
- `backend/app/ai/lifecycle/controller.py`
- `backend/app/ai/lifecycle/correction.py`
- `backend/app/ai/service.py`
- `backend/app/api/routes/agent_tasks.py`
- `backend/app/api/routes/messages.py`
- `backend/app/database/models.py`
- `backend/app/messages/types.py`
- `backend/tests/test_repair_planning.py`
- `cli/devactive/cli.py`

Deleted files:
- `docs/milestones/MILESTONE_3_INTEGRITY_AUDIT_ADDENDUM.md`
- `docs/milestones/STAGE_3_FINAL_IMPLEMENTATION_AND_E2E_REPORT.md`

Untracked files:
- `backend/alembic/versions/conversation_experience_link.py`
- `backend/alembic/versions/message_experience_link.py`
- `docs/milestones/GENERAL_PURPOSE_ENGINEERING.md`
- `docs/milestones/PROJECT_DISCOVERY_REGRESSION_AUDIT.md`

The working tree is NOT clean: it contains 10 modified files, 2 deleted files, and 4 untracked files. This report does not alter any of them.

---

## Final verdict

**PARTIALLY IMPLEMENTED**

The device-mode planner integration exists and produces an evidence-grounded `EngineeringPlan` (via `LifecycleController.build_plan()` → `EngineeringPlanner.plan_repair()`), with plan/step fingerprints and evidence references preserved. However, the proposal-generation link is incomplete: `proposed_content` is left `None` by `plan_repair()`, `RepairContentGenerator.generate_content()` is never invoked in the device-mode repair-proposal workflow, and `repair_plan_to_proposal()` re-validates through `RepairContentValidator`, which requires non-empty `proposed_content` for write/replace steps. A raw `plan_repair()` output therefore cannot pass proposal conversion. No independent source-state verification occurs because the device `project_root` is an opaque, never-resolved client label. The integration cannot yet reliably produce a usable, validated repair proposal end-to-end.

**The next stage should be BLOCKED pending correction** of the content-generation and source-hash binding gap, because a proposal that cannot carry bound proposed content cannot be meaningfully approved or applied.

---

## Executive summary

The audited flow is:

1. CLI investigation persists findings/evidence to `EngineeringExperience.investigation` (`controller.py:investigate`, device-mode branch).
2. `LifecycleController.build_plan()` (device mode) reads those findings and calls `EngineeringPlanner.plan_repair()`.
3. `plan_repair()` emits `write` steps with `proposed_content=None`, `source_content_hash=None`, plus `plan_id`/`step_fingerprint`.
4. The serialized plan is meant to be handed to the CLI (`--plan-file`), which calls `repair_plan_to_proposal()` via the backend `/repair-proposal` endpoint (`deliveries.py:request_repair_proposal`).
5. `repair_plan_to_proposal()` re-runs `RepairContentValidator.validate()`, which requires non-empty `proposed_content` for write/replace steps — a requirement a raw `plan_repair()` output cannot satisfy.

The implementation report's two claims are mutually contradictory in practice:
- "Device mode cannot read local files, so `proposed_content` is left as `None`." — TRUE for `plan_repair()`.
- "`RepairPlanValidator` requires non-empty `proposed_content` for write/replace operations." — FALSE. `RepairPlanValidator` does not check `proposed_content` at all. It is `RepairContentValidator` (invoked by `repair_plan_to_proposal()`) that requires non-empty generated content.

Because `plan_repair()` never generates content and nothing in the device workflow calls `RepairContentGenerator.generate_content()`, the plan that reaches proposal conversion has `proposed_content=None` and will be rejected by `RepairContentValidator`. The one test that appears to exercise conversion (`test_build_plan_device_plan_compatible_with_repair_plan_to_proposal`) works around this by *simulating* content generation (`proposed_content="print('fixed')"`, simulated `source_content_hash`, omitted `step_fingerprint`), so it does not prove the real workflow.

---

## 1. Actual implementation — file paths, functions, line ranges

### `LifecycleController.build_plan()`
**File:** `backend/app/ai/lifecycle/controller.py`
**Lines:** 475–516 (device-mode branch at 487–516)

Device-mode branch (lines 487–516):
- Reads `experience.investigation` → `findings`, `evidence`, `status` (lines 488–491).
- Constructs `EngineeringPlanner(root=experience.project_root or "")` (line 499). Note: `project_root` is the opaque client-reported `local_path`; per `submit_task()` (lines 210–212) it is never resolved, existence-checked, or validated against `VERIFICATION_PROJECT_ROOTS`.
- Calls `planner.plan_repair(investigation_findings=findings, objective=...)` (lines 500–503).
- Converts via `plan.to_dict()` (line 505), stashes `investigation_status`, `evidence_count`, `finding_count` (lines 506–508), persists to `experience.plan` (line 509), and returns `plan_dict` (line 516).
- **Does not** call `generate_repair_content()` / `RepairContentGenerator.generate_content()`.
- **Does not** compute `source_content_hash` or read any local file.

### `EngineeringPlanner.plan_repair()`
**File:** `backend/app/ai/planning/planner.py`
**Lines:** 890–1026 (mixin method), attached to class at line 1030.

Behavior:
- Keeps only `CONFIRMED_BUG` findings with non-empty `evidence_ids` and a non-empty `path` (lines 908–920).
- For each, builds a `PlanStep` with `action="write"`, `modification_type="write"`, `proposed_content=None` (line 945 in probe, line 971 in appended step), `source_content_hash` unset/`None`, `evidence=evidence_ids`, `root_cause=message`, `verification_requirements`, `plan_id` and `step_fingerprint` (lines 926–984).
- Returns `EngineeringPlan` with `confirmed_problem`, `root_cause`, `verification_requirements`, `plan_id` (lines 986–1026).
- **Never reads files**, **never computes source hashes**, **never generates proposed content**. Read-only.

### `RepairPlanValidator`
**File:** `backend/app/ai/planning/planner.py`
**Lines:** 700–873.

- Builds `confirmed_by_path` from findings with `classification == "CONFIRMED_BUG"` and non-empty `evidence_ids` (lines 730–742).
- For each modification step: checks target safety/confinement (lines 790–809), confirmed-finding linkage (lines 813–820), evidence-reference resolution (lines 824–843), root cause (lines 845–857), verification requirements (lines 858–859).
- **Does NOT check `proposed_content`**. Steps with `proposed_content=None` pass.
- Plan-level checks: `verification_requirements`, `root_cause`, `confirmed_problem` (lines 757–772).

### `repair_plan_to_proposal()`
**File:** `backend/app/devices/proposals.py`
**Lines:** 154–325.

- Re-validates via `RepairContentValidator(str(plan.project_root)).validate(plan, investigation_findings, evidence_items)` (lines 211–217) → raises `RepairContentValidationError` on any error.
- Per step: determines op (`create`/`write`/`replace`/`delete`) (lines 248–275). `replace` requires non-empty `source_hash` (lines 252–258). `write` with no `source_hash` → `create` with `sha256(b"")` (lines 260–267).
- `proposed_content = step.proposed_content or ""` (line 278) — accepts empty/missing content at this point, BUT the prior `RepairContentValidator.validate()` already required non-empty content for write/replace (lines 1268–1273).
- Emits entries binding `plan_id`, `step_fingerprint`, `step_order`, `target`, `evidence`, `root_cause`, `source_content_hash`, `proposed_content`, `proposed_sha256` (lines 295–312).
- Raises if no modification entries (lines 314–317).

### `RepairContentGenerator.generate_content()`
**File:** `backend/app/ai/planning/planner.py`
**Lines:** 1352–1532 (class), `generate_content` at 1372–1532.

- Reads current target file via `_read_target_file()` (lines 1420–1422), which reads from `self.project_root` on the local filesystem (lines 1555–1579).
- For `replace`, requires `read_status == "ok"` (lines 1428–1435); for `write`, rejects `read_status == "error"` (lines 1436–1441).
- Calls AI provider to generate content (lines 1457–1466), rebuilds `PlanStep` with `proposed_content`, `source_content`, `source_content_hash`, recomputed `step_fingerprint` (lines 1468–1503).
- Validates via `RepairContentValidator` (lines 1522–1530); raises `RepairContentValidationError` on failure.
- **`generate_content()` is NOT called anywhere in the device-mode repair-proposal workflow.** `EngineeringPlanner.generate_repair_content()` (the wrapper, lines 1690–1723, attached at 1727) is also never invoked in device mode.

### Device-mode investigation persistence and retrieval
**File:** `backend/app/ai/lifecycle/controller.py`
- Persistence: `investigate()` device branch (lines 353–365) stores `investigation_results` on `experience.investigation` and commits.
- Retrieval: `build_plan()` device branch (lines 488–491) reads `experience.investigation.get("findings")` / `.get("evidence")`.
- CLI-side persistence to backend: `cli/devactive/cli.py:cmd_investigate` POSTs investigation results to `POST /agent-tasks/{task_id}/investigate` (lines 1530–1566).

### CLI `repair-propose` flow
**File:** `cli/devactive/cli.py`
- `cmd_tasks_repair_propose(args)` at lines 4049–4183.
- Reads `--plan-file` (required), optional `--findings-file`, `--evidence-file` (lines 4080–4115).
- Fetches delivery, checks status `claimed`/`delivered` (lines 1418–1429).
- Calls `api_request_repair_proposal(...)` sending `plan`, `investigation_findings`, `evidence_items` (lines 4133–4142).
- Stores result in journal via `exec_mod.store_repair_proposal(delivery_id, project_id, proposal)` with `accepted=True` (`cli/devactive/execution.py:store_repair_proposal`, lines 1769–1802).
- Optionally persists proposal to backend via `POST /agent-tasks/{experience_id}/propose` (lines 4162–4182).

**File:** `cli/devactive/api.py`
- `request_repair_proposal()` at lines 245–277 → POSTs to `/devices/me/deliveries/{delivery_id}/repair-proposal`.

### Backend repair-proposal endpoint
**File:** `backend/app/api/routes/deliveries.py`
- `RepairProposalRequest` model at lines 77–88 (`plan: dict`, `investigation_findings`, `evidence_items`).
- `request_repair_proposal()` at lines 509–561: enforces device active + project authorized, reconstructs plan via `_reconstruct_plan()` (lines 462–502), calls `repair_plan_to_proposal(plan, findings, evidence)` (lines 549–553), returns `delivery_id`, `summary`, `files`.

### Proposal submission and approval path
**File:** `backend/app/ai/lifecycle/review_proposal.py`
- `ProposalReviewService.submit_proposal_for_review()` at lines 104–256: normalizes operations, binds `plan_digest`, `proposal_digest`, `source_state_fingerprint`, stores `evidence_refs`, creates `HumanReview`.
- `compute_proposal_digest` (lines 58–65), `compute_source_state_fingerprint` (lines 68–88), `compute_plan_digest` (lines 91–93).
- Device-mode `LifecycleController.propose()` (controller.py:566–721) delegates to `submit_proposal_for_review` with CLI-supplied `proposal` payload (operations, source hashes, proposed hashes).

---

## 2. Proposed-content contradiction resolution

### Q1. Does `plan_repair()` actually return write/replace steps with usable proposed content?

**No.** `plan_repair()` returns `write`/`replace` steps with `proposed_content=None` (planner.py lines 945 and 971) and `source_content_hash` unset/`None`. The content is explicitly left to be filled later ("To be filled by AI/author", per test comment at line 774). It is not usable as a proposal payload.

### Q2. If not, can those steps pass `RepairPlanValidator`?

**Yes.** `RepairPlanValidator.validate()` (planner.py:714–874) does not inspect `proposed_content` at all. A `plan_repair()` output with `proposed_content=None` passes `RepairPlanValidator` (confirmed by `test_plan_repair_output_passes_validator` at test lines 415–429). The implementation report's claim that "RepairPlanValidator requires non-empty proposed_content for write/replace operations" is incorrect — that requirement belongs to `RepairContentValidator`, not `RepairPlanValidator`.

### Q3. Does `repair_plan_to_proposal()` accept a plan with missing proposed content?

**No.** `repair_plan_to_proposal()` first calls `RepairContentValidator.validate(plan, ...)` (proposals.py lines 211–217). `RepairContentValidator._validate_generated_step()` (planner.py lines 1268–1273) rejects any write/replace step with empty/`None` `proposed_content` ("no generated content for modification of {target}"). It also requires `source_content_hash` for `replace` steps (lines 1327–1334). Therefore a raw `plan_repair()` output (`proposed_content=None`, no source hash) fails `repair_plan_to_proposal()` with `RepairContentValidationError`.

### Q4. Is `RepairContentGenerator.generate_content()` actually called anywhere in the device-mode repair-proposal workflow?

**No.** Tracing the full device path:
- `build_plan()` (controller.py:487–516) → only `plan_repair()`, no content generation.
- CLI `cmd_tasks_repair_propose` (cli.py:4049–4183) → sends serialized plan to backend `/repair-proposal`.
- Backend `request_repair_proposal` (deliveries.py:509–561) → calls `repair_plan_to_proposal()` directly, **not** `generate_repair_content()` / `generate_content()`.
- `EngineeringPlanner.generate_repair_content()` (planner.py:1690–1723, attached line 1727) and `RepairContentGenerator.generate_content()` (planner.py:1372–1532) are never invoked in the device-mode workflow.

### Q5. If content is generated on the CLI, is it bound to the original confirmed finding, evidence, target, and source hash?

Content is **not** generated on the CLI in the current workflow at all. The CLI only reads a `--plan-file` and forwards it. Even if content were generated, `generate_content()` binds content to `plan_id`, `step_fingerprint`, `evidence`, `root_cause`, `target`, `source_content`, and `source_content_hash` (planner.py lines 1468–1503) — but it reads the source file from `self.project_root`, which in device mode is the opaque, unresolved client `local_path` that the backend cannot access. So source-hash binding to the device's actual files cannot be performed server-side.

### Q6. Does the CLI-generated proposal preserve the backend plan identity and fingerprints?

Partially — only if the plan file already carries them. `repair_plan_to_proposal()` emits `plan_id` (`step.plan_id or plan.plan_id`) and `step_fingerprint` in each entry (proposals.py lines 305–306) and re-validates fingerprints via `RepairContentValidator` (lines 211–217, 1166–1188). But `plan_repair()` output has `proposed_content=None`, so fingerprint validation passes only because content is empty in both the fingerprint and the step; once real content is added without recomputing the fingerprint, validation fails. The test `test_build_plan_device_plan_compatible_with_repair_plan_to_proposal` (test line 739) explicitly omits `step_fingerprint` with the comment "would be recomputed by RepairContentGenerator.generate_content()", acknowledging generation is missing.

---

## 3. Authoritative data-flow verification

| Link | Verified? | Evidence |
|------|-----------|----------|
| Device investigation evidence → persisted findings | YES | `investigate()` device branch stores `investigation_results` on `experience.investigation` (controller.py:353–365). CLI POSTs to `/agent-tasks/{task_id}/investigate` (cli.py:1530–1566). |
| `build_plan()` receives persisted findings | YES | Device branch reads `experience.investigation.get("findings")` / `.get("evidence")` (controller.py:488–491). |
| Findings retain evidence IDs and references | PARTIAL | `plan_repair()` preserves `evidence_ids` into `step.evidence` (planner.py:928, 970). But CLI-produced findings must already carry `classification=="CONFIRMED_BUG"` and non-empty `evidence_ids`; `plan_repair()` excludes anything else (lines 912–919). If the CLI/LLM/GEDEM findings lack these fields, `plan_repair()` yields zero steps. |
| Technology/project context reaches planner | PARTIAL | `project_root` (opaque client `local_path`) is passed to `EngineeringPlanner(root=...)` (controller.py:499). Technologies/markers from `ManagedProject` are NOT passed to the planner; `plan_repair()` is findings-driven, not technology-driven. |
| Backend-returned plan == CLI-used plan | YES (by construction) | `build_plan()` returns `plan_dict`; CLI reads it from `--plan-file`; backend `/repair-proposal` reconstructs via `_reconstruct_plan()` (deliveries.py:462–502). No silent replacement in conversion. |
| CLI-side reconstruction bypasses backend plan | NO | The CLI does not reconstruct the plan; it forwards the serialized backend plan to `repair_plan_to_proposal()`. The only "reconstruction" is `_reconstruct_plan()` restoring `PlanStep` dataclasses (deliveries.py:462–502). |

**Missing/unverified links:**
1. The findings must carry `evidence_ids` and `classification == "CONFIRMED_BUG"` for `plan_repair()` to emit steps. The audit did not confirm the CLI investigation pipeline produces findings in exactly that shape (the tests supply synthetic `_confirmed_finding` dicts directly).
2. `project_root` is never existence-checked or resolved server-side (submit_task lines 210–212), so the planner's `self.root = Path(root).resolve()` (planner.py:35) resolves a path the backend may not actually have access to.
3. No link verifies that the device's current files match any claimed source state; `source_content_hash` is `None` from `plan_repair()`.

---

## 4. Source-state integrity

### How the system establishes truth

| Element | How established | Independent device verification? |
|---------|----------------|----------------------------------|
| Target paths | Lexical safety + confinement via `_is_safe_relative_path` / `relative_to(project_root)` (planner.py:862–873, proposals.py:229–245) | NO — confinement is lexical against the opaque `project_root`, never confirmed against the device filesystem. |
| Existing source content | NOT read by backend in device mode | NO — backend never reads device files in device mode. `project_root` is an opaque client label (submit_task lines 210–212). |
| `source_content_hash` | `None` from `plan_repair()` (planner.py:971); simulated in tests (test line 743) | NO — never computed from actual device files. |
| Proposed content | `None` from `plan_repair()`; not generated anywhere in device workflow | N/A — no content is generated. |
| Plan/step fingerprints | Computed over `proposed_content`/`source_content_hash` (both empty/None) (planner.py:1038–1089) | The fingerprint is a digest of supplied data only; it does not prove the supplied source content matches the device's current files. |

### Digest vs independent evidence

- A digest (fingerprint) proves the *supplied* plan data has not changed since fingerprinting — it is an integrity binding, not a source-of-truth proof.
- Independent evidence that supplied source content matches the device's current files would require reading the device file and hashing it. **This does not happen in device mode.** The backend cannot access `project_root` (opaque client label), and `generate_content()` (which would read it) is never called. Therefore `source_content_hash` is never grounded in the device's actual files.

**Conclusion:** No independent source verification is performed. Any `source_hash`/`source_content_hash` in a device proposal is client-supplied or simulated, not server-verified against the device.

---

## 5. Test evaluation (`backend/tests/test_repair_planning.py`)

Six device-mode integration tests (lines 615–824):

| Test | Lines | What it actually tests | Gaps / mocked/synthetic behavior |
|------|-------|----------------------|----------------------------------|
| `test_build_plan_device_mode_produces_repair_steps_from_confirmed_findings` | 615–657 | `build_plan()` device mode emits 2 `write` steps; evidence/root cause preserved; `proposed_content is None`; `plan_id`/`step_fingerprint` set. | Uses in-memory synthetic findings (not real persisted CLI investigation). Asserts `proposed_content is None` — documents the gap rather than closing it. Does not run `RepairPlanValidator` against non-empty content. Does not call `repair_plan_to_proposal()`. |
| `test_build_plan_device_mode_excludes_unconfirmed_findings` | 660–680 | Non-`CONFIRMED_BUG` findings yield zero steps. | Synthetic findings only. |
| `test_build_plan_device_mode_empty_findings` | 683–697 | Empty findings → empty plan. | Synthetic. |
| `test_build_plan_device_plan_compatible_with_repair_plan_to_proposal` | 700–774 | `repair_plan_to_proposal()` accepts a reconstructed plan. | **Simulates content generation:** sets `proposed_content="print('fixed')"`, simulates `source_content_hash` (line 743), **omits `step_fingerprint`** (line 739 comment: "would be recomputed by RepairContentGenerator.generate_content()"). Supplies a hand-built evidence item. This masks the missing generation step; it does not test real `generate_content()`. |
| `test_build_plan_device_mode_different_technologies` | 776–803 | Works with Python/JS findings (project-agnostic). | Synthetic findings; no technology-specific planner input. |
| `test_build_plan_device_mode_inspection_only_when_insufficient` | 806–824 | `CONFIRMED_BUG` without `evidence_ids` → excluded. | Synthetic. |

**Unit tests in the same file** (lines 126–524) cover `RepairPlanValidator` and `plan_repair()` directly but use `EngineeringPlan` objects constructed with `proposed_content="print('fixed')"` (default in `_make_plan`, line 82), so they exercise the validator with content already present — not the `None` content that `plan_repair()` actually produces.

**Identified test shortcomings:**
- Do not test real `plan_repair()` behavior end-to-end with real persisted investigation findings (all synthetic/in-memory).
- Do not test `RepairPlanValidator` against the `None` `proposed_content` that `plan_repair()` returns (they pass `proposed_content` explicitly where relevant).
- Do not test non-empty proposed content generated by the real `RepairContentGenerator`.
- Do not test real `repair_plan_to_proposal()` conversion of a raw `plan_repair()` output (test 4 simulates content).
- Do not test missing/stale source hashes against real conversion (test 4 simulates a source hash).
- Test 6 covers findings with empty `evidence_ids`, but not findings with invalid/malformed evidence references beyond that.
- Project-agnostic (no calculator-specific assumptions) — this is a strength, not a gap.

**Mocked/synthetic behavior that could pass without proving the real workflow:** Test 4 is the key example — it injects `proposed_content` and `source_content_hash` by hand and omits `step_fingerprint`, so it passes even though the real workflow never generates content or recomputes fingerprints.

---

## 6. Contradictions in the implementation report

1. **Claim:** "Device mode cannot read local files, so `proposed_content` is left as `None`." **Claim:** "`RepairPlanValidator` requires non-empty `proposed_content` for write/replace operations."  
   **Resolution:** The first is true for `plan_repair()`. The second is **false**: `RepairPlanValidator` never checks `proposed_content`. The non-empty-content requirement is enforced by `RepairContentValidator` (planner.py:1268–1273), invoked by `repair_plan_to_proposal()` (proposals.py:211–217). So a raw `plan_repair()` output passes `RepairPlanValidator` but **fails** `repair_plan_to_proposal()`.

2. **Claim (implied):** `repair_plan_to_proposal()` can convert a `plan_repair()` plan into a usable proposal.  
   **Resolution:** Only if content has first been generated and fingerprints recomputed. Nothing in the device workflow does this. The test simulates it; the implementation does not.

3. **Claim (implied):** Source state is bound via `source_content_hash`.  
   **Resolution:** `plan_repair()` leaves `source_content_hash` unset/`None`. No device file is ever read server-side, so no hash is grounded in the device's current files.

---

## 7. Smallest remaining implementation task

Wire real content generation into the device-mode path between `plan_repair()` and `repair_plan_to_proposal()`:

1. Invoke `EngineeringPlanner.generate_repair_content()` (or `RepairContentGenerator.generate_content()`) on the `plan_repair()` output, supplying `investigation_findings` and `evidence_items`, so `proposed_content`, `source_content_hash`, and recomputed `step_fingerprint` are populated before conversion.
2. Address the device-mode file-read blocker: `generate_content()` reads target files from `self.project_root`, but the device `project_root` is an opaque, unresolved client label the backend cannot access. Either (a) the CLI must generate/supply content and source hashes and include them in the `--plan-file`, or (b) the backend must receive the device's actual source content/hashes through a separate channel before `repair_plan_to_proposal()` is called.
3. Ensure `repair_plan_to_proposal()` receives a plan whose `proposed_content` is non-empty and whose `step_fingerprint` matches the content, so `RepairContentValidator.validate()` passes.

**Files/functions that would need changes (without changing them now):**
- `backend/app/ai/lifecycle/controller.py` — `LifecycleController.build_plan()` device branch (lines 487–516): invoke content generation or accept CLI-supplied content/hashes.
- `backend/app/ai/planning/planner.py` — `EngineeringPlanner.generate_repair_content()` (lines 1690–1723) / `RepairContentGenerator.generate_content()` (lines 1372–1532): currently reads files from `self.project_root`; needs a device-mode path that does not require backend filesystem access.
- `backend/app/devices/proposals.py` — `repair_plan_to_proposal()` (lines 154–325): already re-validates; callers must supply valid content/fingerprints.
- `cli/devactive/cli.py` — `cmd_tasks_repair_propose` (lines 4049–4183): may need to include generated content/source hashes in the plan file before sending.
- `backend/tests/test_repair_planning.py` — tests should exercise real `generate_content()`/`repair_plan_to_proposal()` with `None`-content `plan_repair()` output rather than simulating content.

---

## 8. Limitations of this audit

- Read-only: no tests were executed, no code was changed, no runtime behavior was observed.
- Did not trace the CLI investigation pipeline's exact finding shape (`classification`/`evidence_ids`) to confirm it matches `plan_repair()`'s requirements.
- Did not inspect `cli/devactive/execution.py` apply path beyond `store_repair_proposal`.
- Firebase AI Logic Hybrid Analyzer and all Analyzer-related files were completely excluded, per constraints.

---

## 9. Git status after saving this report

The report is written to `docs/milestones/REPAIR_PLANNING_INTEGRATION_CORRECTNESS_AUDIT.md` (a new untracked file). No existing files were modified by this operation. The pre-existing 10 modified files, 2 deleted files, and 4 untracked files remain unchanged. No source code, tests, migrations, existing documentation, or Analyzer files were changed.
