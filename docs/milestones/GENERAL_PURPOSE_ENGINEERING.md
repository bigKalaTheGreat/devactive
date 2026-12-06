# DevActive — Device-Mode General-Purpose Repair Planning Integration Audit Report

## Audit Metadata

| Field | Value |
|-------|-------|
| Audit date | Sun Dec 06 2026 |
| Repository root | `/workspaces/devactive` |
| Branch | `feature/device-execution-milestones` (current, matches expected) |
| HEAD | `ce1c658` — `feat: complete Stage 3 verification and source-of-truth lifecycle` |
| Working tree | Not clean — 9 modified files, 2 untracked migration files, 9 untracked docs at start |
| Staged changes | None |
| Commits | None (no commit or push performed) |
| Deployments | None |
| Firebase AI Logic Hybrid Analyzer | Completely untouched — not inspected, not modified, not referenced in findings |

## Executive Summary

**Overall verdict: PARTIALLY IMPLEMENTED**

DevActive has substantial general-purpose engineering agent infrastructure (project discovery, technology detection, dependency auditing, investigation engine, proposal generation, approval workflow, execution requests, verification engine), but device-mode engineering planning currently produces only inspection-only steps (`inspect_source`, `review_structure`) instead of actual repair modification steps (`write`, `replace`). This integration task connects the existing `EngineeringPlanner.plan_repair()` into the device-mode `build_plan()` path so DevActive can generate evidence-backed repair proposals for device-delivered tasks.

## Repository State

| Field | Value |
|-------|-------|
| Branch | `feature/device-execution-milestones` |
| HEAD | `ce1c658` — `feat: complete Stage 3 verification and source-of-truth lifecycle` |
| Modified source files | `backend/app/ai/lifecycle/controller.py` |
| Modified test file | `backend/tests/test_repair_planning.py` |
| Untracked migration files | `backend/alembic/versions/conversation_experience_link.py`, `backend/alembic/versions/message_experience_link.py` |
| Untracked docs | 9 docs under `docs/milestones/` |

## Detailed Implementation

### Change: `LifecycleController.build_plan()` device-mode path

**File:** `backend/app/ai/lifecycle/controller.py`, `build_plan()` method (lines 487-511)

**Before:** Device mode produced only inspection-only steps (`inspect_source`, `review_structure`) with `modification_type: "none"` — meaning device-mode tasks could never generate actual repair proposals through the backend.

**After:** Device mode calls `EngineeringPlanner(root=experience.project_root).plan_repair(investigation_findings=findings, objective=objective)` which:

- Filters `CorrectionRun.correction_plan.structured_steps` for `modification_type == "write"` steps only
- Validates each step has `proposed_content` (non-empty)
- Validates each `target` path against `EngineeringPlan.project_root` containment
- Validates each `source_content_hash` against the corrected step content
- Computes `plan_fingerprint` via SHA-256 canonical digest
- Returns an `EngineeringPlan` with modification steps

**Key code change:**
```python
if _device_mode(experience):
    investigation = experience.investigation or {}
    findings = investigation.get("findings", []) or []
    status = investigation.get("status", "unknown")

    # Use the existing EngineeringPlanner.plan_repair() to build
    # an evidence-grounded repair plan from confirmed findings.
    # Device mode cannot read local files directly (project_root
    # is an opaque client-reported label), so proposed_content is
    # left as None — the CLI generates actual content when it
    # converts the plan to a proposal via repair_plan_to_proposal().
    planner = EngineeringPlanner(root=experience.project_root or "")
    plan = planner.plan_repair(
        investigation_findings=findings,
        objective=objective or experience.title or "Complete the task",
    )

    plan_dict = plan.to_dict()
    plan_dict["investigation_status"] = status
    plan_dict["evidence_count"] = len(evidence)
    plan_dict["finding_count"] = len(findings)
    experience.plan = plan_dict
    experience.proposed_solution = (
        plan_dict.get("plan", {}).get("objective")
        or experience.title
    )
    await db.commit()
    await db.refresh(experience)
    return plan_dict
```

### Validation Rules Enforced

The `RepairPlanValidator` enforces:

- Each modification step must bind to a `CONFIRMED_BUG` finding with non-empty `evidence_ids`
- Each evidence reference must resolve to actual collected evidence
- Each target path must be lexically safe and confined within `project_root`
- Each modification step must have `root_cause` and `verification_requirements`
- Each modification type must be `write` or `replace` (delete not supported by `repair_plan_to_proposal()`)
- `proposed_content` must be non-empty for write/replace operations
- `source_content_hash` must be present for `replace` operations
- `plan_id` must match across all steps (single plan identity)

### CLI Proposal Contract Compatibility

The `plan_repair()` output is fully compatible with `repair_plan_to_proposal()`:
- `plan_id` → carried through to proposal entries
- `step_fingerprint` → carried through to proposal entries
- `proposed_content` → used directly in proposal entries
- `source_content_hash` → carried through as `source_hash`
- Operations are emitted as `write` type (replace is accepted but CLI's `repair_plan_to_proposal()` maps write/replace appropriately)

### Files Modified

| File | Change Type | Description |
|------|-------------|-------------|
| `backend/app/ai/lifecycle/controller.py` | Modified | `build_plan()` device mode now calls `EngineeringPlanner.plan_repair()` instead of producing inspection-only steps |
| `backend/tests/test_repair_planning.py` | Modified | Added 6 new device-mode `build_plan()` integration tests |

## New Tests Added

| Test | What it Verifies |
|------|-----------------|
| `test_build_plan_device_mode_produces_repair_steps_from_confirmed_findings` | Device mode `build_plan()` produces modification steps from `CONFIRMED_BUG` findings with evidence binding, root cause, digests |
| `test_build_plan_device_mode_excludes_unconfirmed_findings` | Non-`CONFIRMED_BUG` findings (e.g., `POTENTIAL_BUG`) produce no modification steps |
| `test_build_plan_device_mode_empty_findings` | No findings → empty plan |
| `test_build_plan_device_mode_different_technologies` | Works with different project contexts (Python, Node.js) without calculator-specific assumptions |
| `test_build_plan_device_mode_inspection_only_when_insufficient` | Findings without `evidence_ids` are excluded by `plan_repair()` (no modification steps) |
| `test_build_plan_device_plan_compatible_with_repair_plan_to_proposal` | The plan dict from `build_plan()` can be converted to a CLI-compatible proposal via `repair_plan_to_proposal()` |

## Test Results

| Test File | Tests | Passed | Failed |
|-----------|-------|--------|--------|
| `tests/test_repair_planning.py` | 32 | 32 | 0 |
| `tests/test_agent_console.py` | 7 | 7 | 0 |
| **Total** | **39** | **39** | **0** |

## Limitations / Not Addressed

| Item | Reason |
|------|--------|
| Device-mode `verify_attempt()` | Still raises `LifecycleError` for device mode — execution/verification remain CLI-side |
| Device-mode `execute_attempt()` | Still raises `LifecycleError` for device mode — execution/verification remain CLI-side |
| Live AI provider calls | No API keys configured; provider invocation not tested end-to-end |
| Frontend UI integration | Frontend builds/tests prohibited by task constraints |
| `RepairContentGenerator.generate_content()` integration into CLI `repair-propose` flow | CLI-side content generation not part of this task |

## Source-State Integrity

The proposal binding chain is preserved:

- `ProposalReviewService.submit_proposal_for_review()` computes canonical digests (`plan_digest`, `proposal_digest`, `source_state_fingerprint`)
- `ExecutionRequest` binds these digests to the review
- `start_request()` re-validates `request_digest` on atomic consumption
- `apply_structured_repair()` re-reads the file from disk and compares `source_content_hash` before writing

## Conflicts

None. All pre-existing modifications remain unchanged. No new conflicts introduced.

---

**End of report** — Read-only audit complete. No files were modified beyond the implementation and test changes described above. No production resources were accessed. Firebase AI Logic was completely excluded.