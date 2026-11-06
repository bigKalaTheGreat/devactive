# DevActive Agent Console + Autonomous Correction Loop

The Agent Console gives users a traceable lifecycle around the
existing agent systems: submit a task, investigate, plan, execute,
memo, verify independently, correct within bounds, and request
human review. A thin lifecycle controller coordinates; it never
reimplements execution, evaluation, or authorization.

## Architecture

- `backend/app/ai/lifecycle/execution.py` — supervised adapter
  around `AgentExecutor.execute()`. Serializes executions under a
  global lock, adopts the authorized project root as the working
  directory (restored afterwards), enforces a wall-clock timeout,
  disables Git publishing unless `agent_publish_enabled` is set,
  and redacts secrets from persisted output.
- `backend/app/ai/lifecycle/controller.py` — task lifecycle:
  submit (creates `EngineeringExperience` + verification ground
  truth with owner-recorded approval), investigate (directory scan
  + `InvestigationEngine`), plan (`EngineeringPlanner` adapter),
  execute (attempt persistence), memo (fact-built, LLM narrative
  only), verify (existing engine), status aggregation.
- `backend/app/ai/lifecycle/correction.py` — one bounded
  correction cycle per call: inspect latest evaluation, stop or
  correct once, persist a `CorrectionRun` with a terminal stop
  reason. No loop construct exists, so infinite retry is
  structurally impossible.
- `backend/app/ai/lifecycle/reviews.py` — append-only human
  review; reviewer must differ from requester (backend-enforced).
- `backend/app/api/routes/agent_tasks.py`, `reviews.py` —
  owner-scoped endpoints mirroring verification conventions.

## Lifecycle

Submit → Investigate → Plan → Execute (attempt) → Memo →
Verify (run + evaluation) → Correct (bounded cycles) →
Re-verify → Human review when needed → Final result.

Verification uses the unchanged Stage 3D path: runs, snapshots,
evaluations, and overall decisions (VERIFIED / PARTIALLY
VERIFIED / UNVERIFIED / FAILED). The lifecycle records links
(`verification_run_id`, `evaluation_id`) and snapshots the
decision into memos; it never writes criteria, thresholds,
policy, or evaluations directly.

## Retry limits (configurable, conservative defaults)

- `agent_max_correction_attempts` (default 3): max correction
  cycles per task. Exceeding stops with `retry_limit_reached`.
- `agent_correction_budget_seconds` (default 1800): wall-clock
  budget summed over attempt durations. Exceeded stops with
  `budget_exhausted`.
- `agent_execution_timeout_seconds` (default 300): per-execution
  timeout; expiry marks the attempt failed with a timeout error.
- Stop reasons: `verified`, `retry_limit_reached`,
  `budget_exhausted`, `human_review_required`, `cannot_proceed`,
  `execution_failed`, `completed_unresolved`.

A cycle stops immediately when VERIFIED is reached, a mandatory
`needs_human_review` outcome exists (a review is auto-requested),
authorization fails, or correction is judged unsafe.

## Verification integration

Task submission creates a `VerificationTask` titled
`[console] …` whose criteria come from the user's approved
requirements; each non-agent criterion is approved through the
explicit approval operation with basis "Approved by task owner
at submission" (accurate self-approval provenance).
Agent-sourced criteria stay proposed and are excluded from
evaluation. Verification runs resolve the task's authorized
project root and evaluate with the existing runner; results and
evaluations are linked back to the attempt.

## Human review

Reviews reference an evaluation without modifying it. The
pending queue (`GET /reviews/pending`) exposes only task title,
decision/score/coverage, and the request comment to non-owners —
full evidence stays owner-scoped. The decide endpoint is global
but rejects the requester and re-decisions (403).

## Execution security

- Project roots must resolve inside `VERIFICATION_PROJECT_ROOTS`
  (existing mechanism); re-authorized on every execution.
- Publishing (commit/push/PR) is disabled by default via a
  method-shadow adapter; nothing in the executor was modified.
- Executions are serialized; secrets are redacted from persisted
  and returned text; timeouts applied per attempt.
- No new tool permissions; no unrestricted shell execution beyond
  what the reused executor already performs under supervision.

## Known limitations

- The executor operates on the process working directory, so
  supervised executions are serialized globally; concurrent tasks
  queue behind the lock.
- `tool_operations_count` records 0: the executor returns text,
  not structured tool traces. Budget enforcement uses attempts
  and wall-clock time.
- Reviewers see the evaluation summary, not full evidence,
  unless they own the task (v1 tradeoff; documented in code).
- Attempt numbering is unique per task via a DB constraint with
  retry-on-conflict allocation.
- The correction controller imports no approval, supersede,
  threshold, or policy symbols (enforced by an import test).
