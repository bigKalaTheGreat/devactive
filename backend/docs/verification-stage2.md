# DevActive Verification — Stage 2 Evidence-Linked Check Runner

Stage 2 evaluates a task's checklist against the observable state of
a project directory and persists attributable evidence per check.
It produces **per-check outcomes only** — no scores, no task-level
decisions (Stage 3).

## What Stage 2 provides

- `verification_runs` — one row per evaluation pass (the
  execution/attempt identifier): task, owner, project root,
  timestamps. Reruns insert new rows; history is never overwritten.
- `check_results` — one row per check per run: status, message, and a
  structured JSON `evidence` record (ids, method, evidence type,
  tool, path/line references, short excerpts, validator output,
  explanation, timestamp).
- `verification_checks.target_ref` — optional project-relative file
  target whose meaning depends on the method. Absolute paths and
  `..` escapes are rejected at write time (service) and at
  evaluation time (runner, defense in depth).

## Supported methods (read-only)

- `file_presence` — target file existence plus a short leading
  excerpt. Missing file → `fail`. This establishes **presence
  only**: it does not prove the file changed or satisfies any
  expected result. (Persisted pre-rename `file_diff` checks keep
  evaluating through a transitional alias and are reported under
  the canonical name.)
- `static_analysis` — syntax validation of the target file via the
  existing `SyntaxValidatorTool`. Valid → `pass`; diagnostics →
  `fail`; unsupported language or missing compiler → `blocked`.

## Project authorization

Directory existence is not authorization. A run's project root must
resolve inside a server-registered root
(`VERIFICATION_PROJECT_ROOTS`, comma-separated absolute
directories); anything else is rejected with HTTP 403 before any
file is read, as is the default server working directory unless it
is registered. An empty allowlist authorizes nothing. Register each
project checkout the runner should verify; never point the
allowlist at server configuration directories. See
`backend/.env.example`.

## Honestly reported, never silently passing

- `test`, `build`, `runtime_check`, `api_check`, `db_check` →
  `blocked` (execution is withheld from the read-only runner).
- `human_judgment`, `manual`, `documentation_check` →
  `needs_human_review`.
- Unknown methods, missing/unusable targets, unavailable tools →
  `blocked` with an explicit reason.

## Read-only guarantees

The runner only calls `project_read`, `project_search` (via
containment-enforcing tools) and `syntax_validator`. It never writes
files, executes project code or shell commands, runs migrations,
installs dependencies, commits, or calls any AI provider —
evaluation is fully deterministic. Compilers invoked by syntax
validation emit only into isolated temp dirs (`javac`/`kotlinc`
already did; `rustc --emit=metadata -o <tmp>` and
`go tool compile -o <tmp>` now do too), so neither the project nor
the server working directory is polluted.

Evidence excerpts are capped (50 lines / 4000 chars) and every
persisted string — excerpts, diagnostics, tool errors, structured
validator output, messages — passes through a best-effort secret
redactor covering assignments, embedded URL credentials, bearer
tokens, JWTs, AWS-style keys, and PEM blocks. Absolute validator
`file` paths are dropped (the relative `target_ref` identifies the
file). Redaction is defense in depth, not a guarantee: unusual
secret formats can still pass through, and absolute server paths
may appear in tool-error text visible only to the task owner.

## API

- `POST /verification/tasks/{id}/runs` → `201` run detail (evaluates
  synchronously). Body: `{project_root?}` (must be an existing
  directory; defaults to server cwd).
- `GET /verification/tasks/{id}/runs` → run summaries with
  per-status counts (informational tallies, not scores).
- `GET /verification/tasks/{id}/runs/{run_id}` → run detail with
  results and evidence.

All endpoints enforce the existing per-user ownership checks.

## Deliberately deferred

Scoring, thresholds, mandatory-gate aggregation (Stage 3);
correction/retry loops (Stage 4); memos (Stage 5); human review
(Stage 6); Console UI. Run summaries carry counts only — no verdict
on the task as a whole.
