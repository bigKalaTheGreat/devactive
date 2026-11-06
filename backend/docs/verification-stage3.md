# DevActive Verification — Stage 3 Evaluation Engine

Stage 3 evaluates a verification run against its immutable checklist
snapshot and persists a deterministic overall verdict. It is staged
as 3B (criterion outcomes and evidence integrity), 3C (scoring,
coverage, overall decisions), and 3D (owner-scoped evaluation APIs).

The engine never trusts the implementation agent: only approved,
authoritative, classified snapshot criteria count, and only capable
methods can establish pass or fail. Missing evidence is never
success. Full rules live in
`verification-integrity-contract.md`; this document summarizes what
is implemented.

## Stage 3B — criterion evaluation

- `requirement_class` (existence, syntax, behavior, contract,
  persistence, documentation, judgment) is assigned by the approver
  while proposed, validated against the policy taxonomy, frozen at
  approval, and mandatory before approval. Approval without it is
  rejected. Legacy approved rows keep NULL and stay excluded.
- Criterion `weight` (NULL = policy default 1.0, zero allowed,
  negative rejected) is likewise frozen at approval and stored in
  the snapshot.
- `evaluations` — one row per (run, policy version): task, run,
  snapshot, policy version plus the full immutable `policy_snapshot`
  used, decision fields, exclusions, and mandatory summary.
- `criterion_evaluations` — one row per eligible snapshot
  criterion: plain-integer `criterion_id` (no live-row FK), frozen
  `snapshot_definition`, requirement class used, outcome, mandatory
  flag, weight used, independent-review flag, supporting /
  contradictory check ids, evidence references, reason.
- Outcomes: pass (sufficient capable evidence), fail (sufficient
  capable violation), blocked (required evidence explicitly
  unavailable), needs_human_review (documentation / judgment always),
  incomplete (no checks configured). Precedence: fail >
  blocked-required > needs_human_review > pass > incomplete.
- Evidence integrity is fail-closed: wrong run/task, unknown check,
  method mismatch, duplicate or missing results, malformed
  snapshots, and machine verdicts from non-executable methods raise
  `EvidenceIntegrityError`, roll back, and persist nothing.

## Stage 3C — scoring, coverage, decisions

- Policy `eval-1` (code-owned, immutable): verification threshold
  0.95, minimum coverage 1.0, default weight 1.0. Clients may select
  a registered version but can never supply thresholds or weights.
- Score = Σ(weight × outcome_score) / Σ(weight) over decided
  eligible criteria (pass = 1, fail = 0). NULL when nothing is
  decided or decided weight totals zero — never from exclusions.
- Coverage = decided / eligible; excluded rows never enter the
  denominator. Counters (total, decided, passed, failed, blocked,
  needs_human_review, incomplete, excluded) persist per evaluation.
- Overall decisions in fixed precedence: mandatory FAIL → FAILED;
  mandatory BLOCKED / NEEDS_HUMAN_REVIEW / INCOMPLETE →
  UNVERIFIED; no eligible criteria → UNVERIFIED
  (`no_eligible_criteria`); coverage < 100% → UNVERIFIED; NULL
  score → UNVERIFIED (`score_unavailable_zero_total_weight`); score
  < 0.95 → PARTIALLY VERIFIED; otherwise VERIFIED. Zero-weight
  mandatory criteria still gate.

## Stage 3D — evaluation APIs

- `POST /verification/tasks/{id}/runs/{run_id}/evaluations`
  (201) — optional `policy_version` (defaults to `eval-1`);
  unknown versions → 422, missing snapshot → 422, evidence
  violations → safe generic 500 (details server-logged), duplicate
  (run, policy) → 409 with the existing evaluation id. One
  transaction: failure persists nothing.
- `GET .../evaluations` (list) and
  `GET .../evaluations/{evaluation_id}` (detail with criterion
  rows). Every endpoint verifies task ownership and run
  membership; cross-user access → 403/404, cross-task runs → 404.
  No update or delete endpoints exist (405).
