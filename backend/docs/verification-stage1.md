# DevActive Verification — Stage 1 Foundation

Stage 1 establishes the persistence and API contract for ground-truth
verification: **tasks → acceptance criteria (provenance) → checks**.
It is intentionally not a working verification engine.

## What Stage 1 provides

- `verification_tasks` — title, objective, constraints, original
  request, task type. Owned per user (`user_id`), optionally linked
  to a conversation.
- `acceptance_criteria` — one ground-truth requirement per row:
  description, `source_type`, `source_ref`, `authority`,
  `is_mandatory`, `status` (`proposed` | `approved`).
- `verification_checks` — one evaluable check per row under a
  criterion: description, `method`, `is_mandatory`, `weight`,
  `expected_result`, `evidence_required`.
- Provenance rules (service layer):
  - `agent_suggestion` sources must stay `agent_proposed`; they can
    never be created or approved as `authoritative`.
  - `approved` (frozen) criteria and their checks reject all writes
    (`FrozenCriterionError` → API `409`).
- Checklist upsert (`POST /verification/tasks/{id}/checklist`):
  items with `id` update, items without `id` are created. Nothing is
  deleted by omission.
- Ownership: every endpoint scopes through the parent task's
  `user_id` via the existing JWT `get_current_user()` dependency.

## API

- `POST /verification/tasks` → `201` task detail (accepts nested
  `criteria[].checks[]`).
- `GET /verification/tasks` → caller's tasks.
- `GET /verification/tasks/{id}` → task + criteria + nested checks.
- `POST /verification/tasks/{id}/checklist` → upsert checklist,
  returns the full detail view.

## What is deliberately deferred

Check execution, test/build orchestration, weighted scoring,
PASS/FAIL/BLOCKED/NEEDS_HUMAN_REVIEW decisions, correction loops,
retries/budgets, work memos, human-review workflow, and any Agent
Console UI. The task `status` column stays `draft` until a later
stage defines transitions. Approval (`approved`) here means
*ground truth is frozen for later verification*, not that the work
is verified.

## Authority principle

1. Explicit user requirements / approved acceptance criteria.
2. Existing contracts, specs, repo tests, established behavior.
3. Supporting documentation.
4. Agent suggestions — never authoritative; must be re-sourced
   before approval.
