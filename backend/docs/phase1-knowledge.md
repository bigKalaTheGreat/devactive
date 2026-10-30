# DevActive Phase 1 — Persistent Engineering Knowledge

Phase 1 transforms DevActive from a stateless assistant that relies on conversation context into an engineering agent with **permanent, evidence-based memory**.

## 1. Concepts

### Engineering Experience — task-specific, ephemeral-to-curated

A single engineering task: its project context, problem, investigation, attempts, evidence, and outcome.

**Captured fields:**
- Project/repo context: `project_name`, `repository_url`, `branch`, `commit_hash`, `project_root`
- Task: `task_type`, `title`, `description`, `technologies`/`languages`/`frameworks`
- Investigation: `investigation_summary`, `root_cause`, `proposed_solution`, `implementation_details`
- Artefacts: `files_affected`, `commands_executed`, `tests_results`, `validation_results`, `evidence` (JSON)
- Lifecycle: `status` + `attempts_count` + `verified_at`

Each experience owns **attempts**: `experience_attempts` rows with `attempt_number`, `outcome` (`attempted`/`failed`/`validated`), `details`, `files_changed`, `commands`, `evidence`.

### Reusable Knowledge — curated, cross-project

A verified lesson that can be reused: bug fix, pattern, error cause, framework solution, best practice.

**Fields:** `title`, `category` (`bug_fix`, `pattern`, `error_cause`, `framework_solution`, `best_practice`, `debugging`, `lesson`, `other`), `summary`, `problem_pattern`, `solution_pattern`, `technologies`, `code_example`, `evidence`, `source_experience_id` (provenance), `verification_criteria`, `tags`, `usage_count`, `is_active`.

**Key distinction:** Experiences are *what happened*; knowledge is *what was learned and verified*. A knowledge entry must cite evidence; it is never auto-created from AI output.

## 2. Lifecycle

Valid statuses (AGENTS.md §3):

```
proposed → attempted → validated → verified
   ↓          ↓           ↓          ↓
 failed   failed      failed    rejected
   ↓          ↓           ↓
rejected   rejected    rejected
```

- **Proposed** — initial record, no validation yet.
- **Attempted** — at least one attempt recorded.
- **Validated** — validation passed (tests/builds), but not yet curated.
- **Verified** — requires non-empty `evidence` (tests, builds, validation). Checked in service (`_require_evidence_for_verified`).
- **Failed** — attempt failed; can retry (`failed → attempted`).
- **Rejected** — superseded or incorrect; can be re-proposed.

**Rules:**
- No automatic promotion to `verified`; explicit `evidence` required.
- `experience → knowledge` promotion requires `experience.status` ∈ {`validated`, `verified`} and evidence.
- Invalid transitions raise `ValueError` → API 400.

## 3. Storage

**PostgreSQL, async SQLAlchemy, Alembic.** No pgvector in Phase 1 (not needed for retrieval yet).

**Tables:**
- `engineering_experiences` (indexes: `user_id`, `conversation_id`, `status`, `project_name`, `created_at`)
- `experience_attempts` (FK `engineering_experiences.id` CASCADE, indexes: `experience_id`, `created_at`)
- `reusable_knowledge` (FKs `source_experience_id` SET NULL, `created_by_user_id` SET NULL; indexes: `status`, `category`, `created_at`)

JSONB for `technologies`, `languages`, `frameworks`, `evidence`, `tests_results`, `validation_results`.

**Migration:** `e7ade611699f_phase1_engineering_knowledge.py` (depends on `fd900ba7badc`). Alembic head `e7ade611699f` verified; records survive restarts.

**Async conventions:** All service methods `async`, use `AsyncSession`, `select`, `await db.commit()`.

## 4. Evidence & Verification

- **Evidence** is a JSON dict: test results, build logs, validation summaries, investigation artefacts.
- Service enforces: `verified` requires `evidence` truthy; otherwise 400.
- Example: `{"tests": "passed 12/12", "build": "ok", "validation_summary": "all checks passed"}`.
- Future Phase 2 will add retrieval filtering by evidence quality; Phase 3 will add autonomous promotion.

## 5. API

All under auth (`get_current_user` via JWT). Prefixes:

**Experiences `/experiences`:**
- `POST /` — create (proposed)
- `GET /` — list (filters: `status`, `project_name`, `limit`/`offset`)
- `GET /{id}` — get (owner check)
- `PATCH /{id}` — update mutable fields (not status)
- `POST /{id}/status` — transition status (evidence required for verified)
- `POST /{id}/attempts` — record attempt (auto-increments, auto-transitions `proposed→attempted`)
- `GET /{id}/attempts` — list attempts

**Knowledge `/knowledge`:**
- `POST /` — create (proposed, category validated)
- `GET /` — list (filters: `status`, `category`)
- `GET /{id}`, `PATCH /{id}` — get/update
- `POST /{id}/status` — transition (verified requires evidence)
- `POST /from-experience/{experience_id}` — promote validated experience to knowledge (copies tech, links source)

All follow FastAPI conventions: Pydantic `ExperienceCreate`/`KnowledgeCreate` etc., `response_model`, 400 on invalid status/category/transition, 403 on owner mismatch, 404 on not found.

## 6. Agent Integration

- **Executor opt-in:** `AgentExecutor.execute(intent, message, *, user_id=None, db=None)` — when `user_id`+`db` supplied for `PROJECT_ANALYSIS`/`PROJECT_FIX`, it records an experience after completion. No disruption: existing calls without `db` still work (tests prove).
- **Analysis path:** After AI synthesis, creates `investigation` experience with `project_intelligence`, `planning_result`, `investigation_count`, `status=proposed` (read-only, never auto-verified).
- **Fix path:** After validation, creates `fix` experience:
  - `validated` if validation passed (with `validation_results`, `diff_summary`, `publish_result`)
  - `failed` if validation failed + rollback (with `validation_details`, `rollback` flag)
  - Does *not* auto-verify; operator must transition with evidence.

Other components (Router, AIService, ToolExecutor, ProjectIntelligence, Planner, InvestigationEngine) untouched.

## 7. Future

- **Phase 2** — retrieval (`search` by tech/category/project), RAG integration.
- **Phase 3** — autonomous learning loop (detect patterns, suggest promotions).
- **No CLI / fine-tuning / pgvector** in Phase 1.

## 8. Testing

`backend/tests/test_phase1_knowledge.py` (12 tests): experience CRUD, status transitions, attempts, knowledge creation/promotion, evidence validation, API auth, agent integration. Full suite 216 passed, 4 skipped.
