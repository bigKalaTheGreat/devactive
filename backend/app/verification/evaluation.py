"""Stage 3B criterion-level evaluation engine.

Evaluates each eligible snapshot criterion of a verification run
against that run's CheckResults using the immutable, versioned
evaluation policy (eval-1). Pure helpers here are unit-testable;
``evaluate_run`` performs the atomic persistence.

Integrity rules (fail closed):

* Only the persisted run, its immutable snapshot, that run's
  CheckResults, and the selected policy are consulted. Mutable live
  criteria/checks are never used to reconstruct history.
* Every snapshot check must have exactly one corresponding result.
  Zero results, duplicates, wrong run/task/criterion/check links,
  and method mismatches raise ``EvidenceIntegrityError`` and persist
  nothing — they are never silently disregarded or downgraded to
  BLOCKED.
* Only methods capable of the requirement class can establish PASS
  or FAIL. Non-executable methods can never produce a machine
  verdict. ``documentation``/``judgment`` always need human review.
* A criterion with no configured checks is INCOMPLETE
  (``no_checks_configured``), not a pass.

Stage 3B introduced criterion outcomes; Stage 3C adds deterministic
aggregation (mandatory gates, coverage, weighted score, overall
decision) under the versioned policy. ``evaluate_run`` persists the
complete evaluation atomically.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.verification.models import (
    CheckResult,
    CriterionEvaluation,
    Evaluation,
    RunChecklistSnapshot,
    VerificationRun,
    VerificationTask,
)
from app.database.models import ProjectSourceOfTruth
from app.verification.policy import (
    DEFAULT_CRITERION_WEIGHT,
    EVALUATION_MIN_COVERAGE,
    EVALUATION_POLICY_VERSION,
    EVALUATION_THRESHOLD,
    EXECUTABLE_METHODS,
    METHOD_CAPABILITIES,
    OUTCOME_SCORES,
    REQUIREMENT_CAPABILITY,
    get_evaluation_policy,
)


class EvidenceIntegrityError(ValueError):
    """A result/snapshot association is invalid.

    Raised when evidence cannot be trusted (wrong run/task,
    unknown check, method mismatch, duplicate or missing result,
    malformed snapshot, machine verdict from a non-executable
    method). The whole evaluation transaction rolls back and no
    Evaluation or CriterionEvaluation row is persisted. The future
    API translates this to HTTP 500 with a generic response.
    """


class DuplicateEvaluationError(ValueError):
    """An evaluation already exists for this (run, policy version)."""


class MissingSnapshotError(ValueError):
    """A run has no checklist snapshot and cannot be evaluated."""


class UnknownPolicyError(ValueError):
    """The requested evaluation policy version is not registered."""


def _agent_sources() -> frozenset[str]:
    """Agent-only sources (canonical set lives in service.py)."""
    from app.verification.service import AGENT_SOURCES

    return AGENT_SOURCES


def _independent_sources() -> frozenset[str]:
    """Sources whose machine verdicts independently establish PASS.

    ``backend_observed`` = independently evaluated by the trusted
    Verification Engine runner. ``device_submitted`` and ``None`` are
    untrusted/unprovenanced claims: they can signal a failure but can
    never by themselves establish a PASS.
    """
    return frozenset({"backend_observed"})


def check_eligibility(
    criterion: dict[str, Any],
) -> tuple[bool, str]:
    """Decide whether a snapshot criterion is authoritatively usable.

    Returns ``(eligible, reason)`` where ``reason`` is ``"eligible"``
    or the exclusion category: ``proposed``, ``superseded``,
    ``agent_sourced``, ``non_authoritative``, ``legacy_unprovenanced``,
    or ``unclassified``. Excluded criteria are reported, never scored
    or passed.
    """
    status = criterion.get("status")
    if status != "approved":
        if status == "superseded":
            return False, "superseded"
        return False, "proposed"
    source_type = criterion.get("source_type")
    authority = criterion.get("authority")
    if source_type in _agent_sources() or authority == "agent_proposed":
        return False, "agent_sourced"
    if authority != "authoritative":
        return False, "non_authoritative"
    if (
        criterion.get("approved_by_user_id") is None
        or criterion.get("approved_at") is None
        or criterion.get("approval_basis") is None
    ):
        return False, "legacy_unprovenanced"
    requirement_class = criterion.get("requirement_class")
    if requirement_class not in REQUIREMENT_CAPABILITY:
        return False, "unclassified"
    return True, "eligible"


def _evidence_duplicates_agree(
    evidence: dict[str, Any],
    *,
    run_id: int,
    task_id: int,
    criterion_id: int,
    check_id: int,
    method: str,
) -> str | None:
    """Fail closed on duplicated association fields in evidence.

    Returns an error description, or ``None`` when every duplicated
    field present in the evidence agrees with the snapshot.
    """
    expected = {
        "run_id": run_id,
        "task_id": task_id,
        "criterion_id": criterion_id,
        "check_id": check_id,
        "method": method,
    }
    for key, want in expected.items():
        if key in evidence and evidence[key] != want:
            return (
                f"evidence {key} {evidence[key]!r} disagrees with "
                f"snapshot value {want!r}"
            )
    return None


def evaluate_criterion(
    criterion: dict[str, Any],
    snapshot_checks: list[dict[str, Any]],
    results: list[CheckResult],
    *,
    run_id: int,
    task_id: int,
) -> dict[str, Any]:
    """Compute the outcome of one eligible snapshot criterion.

    Raises ``EvidenceIntegrityError`` for any association violation.
    """
    criterion_id = criterion.get("id")
    requirement_class = criterion.get("requirement_class")
    if requirement_class not in REQUIREMENT_CAPABILITY:
        raise EvidenceIntegrityError(
            f"Criterion {criterion_id!r} has no valid "
            "requirement_class in its snapshot."
        )
    required = REQUIREMENT_CAPABILITY[requirement_class]

    if not snapshot_checks:
        return {
            "outcome": "incomplete",
            "supporting_check_ids": [],
            "contradictory_check_ids": [],
            "evidence_refs": [],
            "reason": "no_checks_configured",
        }

    if requirement_class in ("documentation", "judgment"):
        refs = [
            {
                "result_id": result.id,
                "check_id": result.check_id,
                "method": (
                    result.evidence or {}
                ).get("method"),
                "status": result.status,
            }
            for result in results
        ]
        return {
            "outcome": "needs_human_review",
            "supporting_check_ids": [],
            "contradictory_check_ids": [],
            "evidence_refs": refs,
            "reason": (
                f"requirement_class {requirement_class!r} "
                "requires human judgment in eval-1"
            ),
        }

    check_index: dict[int, dict[str, Any]] = {}
    for check in snapshot_checks:
        if not isinstance(check, dict) or check.get("id") is None:
            raise EvidenceIntegrityError(
                f"Malformed snapshot check for criterion "
                f"{criterion_id!r}."
            )
        if check["id"] in check_index:
            raise EvidenceIntegrityError(
                f"Duplicate snapshot check id {check['id']!r} for "
                f"criterion {criterion_id!r}."
            )
        check_index[check["id"]] = check

    seen: set[int] = set()
    for result in results:
        if result.run_id != run_id:
            raise EvidenceIntegrityError(
                f"Result {result.id} belongs to run {result.run_id}, "
                f"not run {run_id}."
            )
        if result.task_id != task_id:
            raise EvidenceIntegrityError(
                f"Result {result.id} belongs to task "
                f"{result.task_id}, not task {task_id}."
            )
        if result.criterion_id != criterion_id:
            raise EvidenceIntegrityError(
                f"Result {result.id} references criterion "
                f"{result.criterion_id}, not snapshot criterion "
                f"{criterion_id!r}."
            )
        check = check_index.get(result.check_id)
        if check is None:
            raise EvidenceIntegrityError(
                f"Result {result.id} references check "
                f"{result.check_id}, which is absent from the "
                "run snapshot."
            )
        if result.check_id in seen:
            raise EvidenceIntegrityError(
                f"Duplicate result for snapshot check "
                f"{result.check_id}."
            )
        seen.add(result.check_id)
        method = check.get("method")
        if not method:
            raise EvidenceIntegrityError(
                f"Snapshot check {result.check_id} has no method."
            )
        evidence = result.evidence or {}
        if not isinstance(evidence, dict):
            raise EvidenceIntegrityError(
                f"Result {result.id} has malformed evidence."
            )
        disagreement = _evidence_duplicates_agree(
            evidence,
            run_id=run_id,
            task_id=task_id,
            criterion_id=criterion_id,
            check_id=result.check_id,
            method=method,
        )
        if disagreement is not None:
            raise EvidenceIntegrityError(
                f"Result {result.id}: {disagreement}."
            )

    missing = sorted(set(check_index) - seen)
    if missing:
        raise EvidenceIntegrityError(
            f"Snapshot checks {missing} have no corresponding "
            "result; missing results are integrity violations, "
            "never inferred outcomes."
        )

    by_check = {result.check_id: result for result in results}
    fail_ids: list[int] = []
    blocked_required_ids: list[int] = []
    nhr_ids: list[int] = []
    pass_ids: list[int] = []
    notes: list[str] = []
    evidence_refs: list[dict[str, Any]] = []

    for check_id in sorted(check_index):
        check = check_index[check_id]
        method = check["method"]
        result = by_check[check_id]
        status = result.status
        evidence_refs.append(
            {
                "result_id": result.id,
                "check_id": check_id,
                "method": method,
                "status": status,
                "source": getattr(result, "source", None),
            }
        )
        executable = method in EXECUTABLE_METHODS
        capable = required in METHOD_CAPABILITIES.get(
            method, frozenset()
        )
        if status in ("pass", "fail") and not executable:
            raise EvidenceIntegrityError(
                f"Result {result.id}: non-executable method "
                f"{method!r} cannot produce a machine {status}."
            )
        if status == "fail" and capable:
            fail_ids.append(check_id)
        elif status == "blocked" and capable:
            blocked_required_ids.append(check_id)
        elif status == "needs_human_review":
            nhr_ids.append(check_id)
        elif status == "pass" and capable and executable and getattr(result, "source", None) in _independent_sources():
            # A capable executable check that passes from an independent
            # source establishes PASS. Device-submitted or legacy
            # unprovenanced passes are claims, not proof.
            pass_ids.append(check_id)
        elif status not in (
            "pass",
            "fail",
            "blocked",
            "needs_human_review",
        ):
            raise EvidenceIntegrityError(
                f"Result {result.id} has unknown status "
                f"{status!r}."
            )
        else:
            notes.append(
                f"check {check_id} ({method}, {status}) is "
                "supplementary for this requirement class: "
                "recorded, not decisive"
            )

    note_suffix = ("; " + "; ".join(notes)) if notes else ""
    if fail_ids:
        outcome = "fail"
        supporting = fail_ids
        contradictory = pass_ids
        reason = (
            f"capable evidence demonstrates violation "
            f"(checks {sorted(fail_ids)}){note_suffix}"
        )
    elif blocked_required_ids:
        outcome = "blocked"
        supporting = []
        contradictory = []
        reason = (
            "required evidence explicitly unavailable "
            f"(checks {sorted(blocked_required_ids)}){note_suffix}"
        )
    elif nhr_ids:
        outcome = "needs_human_review"
        supporting = []
        contradictory = []
        reason = (
            f"human judgment required "
            f"(checks {sorted(nhr_ids)}){note_suffix}"
        )
    elif pass_ids:
        outcome = "pass"
        supporting = pass_ids
        contradictory = []
        reason = (
            "sufficient capable evidence demonstrates "
            f"satisfaction (checks {sorted(pass_ids)}){note_suffix}"
        )
    else:
        outcome = "blocked"
        supporting = []
        contradictory = []
        reason = (
            "no capable evidence available for this "
            f"requirement class{note_suffix}"
        )
    return {
        "outcome": outcome,
        "supporting_check_ids": supporting,
        "contradictory_check_ids": contradictory,
        "evidence_refs": evidence_refs,
        "reason": reason,
    }


def _validate_snapshot_shape(snapshot: Any) -> tuple[list, list]:
    """Fail closed on malformed snapshot content."""
    if not isinstance(snapshot, dict):
        raise EvidenceIntegrityError("Snapshot content is not a dict.")
    criteria = snapshot.get("criteria")
    checks = snapshot.get("checks")
    if not isinstance(criteria, list) or not isinstance(checks, list):
        raise EvidenceIntegrityError(
            "Snapshot must contain criteria and checks lists."
        )
    for criterion in criteria:
        if not isinstance(criterion, dict) or criterion.get("id") is None:
            raise EvidenceIntegrityError(
                "Snapshot contains a malformed criterion."
            )
    for check in checks:
        if (
            not isinstance(check, dict)
            or check.get("id") is None
            or check.get("criterion_id") is None
        ):
            raise EvidenceIntegrityError(
                "Snapshot contains a malformed check."
            )
    return criteria, checks


def _criterion_weight(criterion: dict[str, Any]) -> float:
    """Resolve the effective scoring weight from the snapshot.

    NULL means the policy default; zero is a real weight. Negative
    weights can never be written through validated paths, so one in
    a snapshot is treated as corruption, not as a discount.
    """
    weight = criterion.get("weight")
    if weight is None:
        return DEFAULT_CRITERION_WEIGHT
    if weight < 0:
        raise EvidenceIntegrityError(
            f"Snapshot criterion {criterion.get('id')!r} carries "
            f"negative weight {weight!r}."
        )
    return weight


def decide_overall(
    criterion_rows: list[dict[str, Any]],
    excluded: list[dict[str, Any]],
    policy_snapshot: dict[str, Any],
) -> dict[str, Any]:
    """Aggregate criterion outcomes into the overall evaluation.

    Rules applied in fixed precedence (see task spec Rules 1-7):
    mandatory FAIL -> FAILED; mandatory unresolved -> UNVERIFIED;
    no eligible criteria -> UNVERIFIED; coverage below minimum ->
    UNVERIFIED; NULL score -> UNVERIFIED; below threshold ->
    PARTIALLY VERIFIED; otherwise VERIFIED. Score covers decided
    eligible criteria only (pass=1, fail=0); coverage covers all
    eligible criteria. Excluded rows never participate.
    """
    threshold = policy_snapshot.get(
        "verification_threshold", EVALUATION_THRESHOLD
    )
    min_coverage = policy_snapshot.get(
        "minimum_coverage", EVALUATION_MIN_COVERAGE
    )

    total_eligible = len(criterion_rows)
    decided = [
        row
        for row in criterion_rows
        if row["decided"]["outcome"] in OUTCOME_SCORES
    ]
    decided_weight = sum(
        _criterion_weight(row["criterion"]) for row in decided
    )
    if not decided:
        score: float | None = None
    elif decided_weight == 0:
        score = None
    else:
        score = (
            sum(
                _criterion_weight(row["criterion"])
                * OUTCOME_SCORES[row["decided"]["outcome"]]
                for row in decided
            )
            / decided_weight
        )
    coverage: float | None = (
        len(decided) / total_eligible if total_eligible else None
    )

    counts = {
        "total_eligible": total_eligible,
        "decided": len(decided),
        "passed": 0,
        "failed": 0,
        "blocked": 0,
        "needs_human_review": 0,
        "incomplete": 0,
        "excluded": len(excluded),
    }
    for row in criterion_rows:
        outcome = row["decided"]["outcome"]
        key = {"pass": "passed", "fail": "failed"}.get(outcome, outcome)
        counts[key] += 1

    mandatory_summary: dict[str, int] = {
        "total_mandatory": 0,
        "pass": 0,
        "fail": 0,
        "blocked": 0,
        "needs_human_review": 0,
        "incomplete": 0,
        "excluded_mandatory": 0,
    }
    for row in criterion_rows:
        if row["criterion"].get("is_mandatory", True):
            mandatory_summary["total_mandatory"] += 1
            mandatory_summary[row["decided"]["outcome"]] += 1
    for entry in excluded:
        if entry.get("mandatory", True):
            mandatory_summary["excluded_mandatory"] += 1

    mandatory_outcomes = [
        row["decided"]["outcome"]
        for row in criterion_rows
        if row["criterion"].get("is_mandatory", True)
    ]
    if "fail" in mandatory_outcomes:
        decision = "FAILED"
        reason = "mandatory_criterion_failed"
    elif any(
        outcome in ("blocked", "needs_human_review", "incomplete")
        for outcome in mandatory_outcomes
    ):
        decision = "UNVERIFIED"
        reason = "mandatory_criterion_unresolved"
    elif total_eligible == 0:
        decision = "UNVERIFIED"
        reason = "no_eligible_criteria"
    elif coverage is not None and coverage < min_coverage:
        decision = "UNVERIFIED"
        reason = "incomplete_coverage"
    elif score is None:
        decision = "UNVERIFIED"
        reason = "score_unavailable_zero_total_weight"
    elif score < threshold:
        decision = "PARTIALLY VERIFIED"
        reason = "below_threshold"
    else:
        decision = "VERIFIED"
        reason = "threshold_satisfied"
    return {
        "decision": decision,
        "decision_reason": reason,
        "score": score,
        "coverage": coverage,
        "coverage_counts": counts,
        "mandatory_summary": mandatory_summary,
    }


def _apply_source_of_truth_requirement(
    criterion: dict[str, Any],
    decided: dict[str, Any],
    sot_by_id: dict[int, ProjectSourceOfTruth],
    sot_by_path: dict[str, ProjectSourceOfTruth],
) -> dict[str, Any] | None:
    """Apply a criterion's declared Source of Truth requirement.

    A snapshot criterion may declare an authoritative document it
    depends on via ``source_of_truth_entry_id`` or
    ``source_of_truth_path`` (optionally with an expected
    ``source_of_truth_content_hash``). If the referenced document is
    not approved and current, the criterion cannot be treated as
    satisfied: it is escalated to ``needs_human_review``. Demonstrated
    violations (fail) are not masked by a missing document.

    Returns a replacement ``decided`` dict when the Source of Truth
    requirement changes the outcome, or ``None`` when the criterion
    has no Source of Truth requirement or the requirement is satisfied.
    """
    entry_id = criterion.get("source_of_truth_entry_id")
    path = criterion.get("source_of_truth_path")
    if entry_id is None and not path:
        return None

    entry: ProjectSourceOfTruth | None = None
    if entry_id is not None:
        entry = sot_by_id.get(int(entry_id))
    elif path:
        entry = sot_by_path.get(path)

    expected_hash = criterion.get("source_of_truth_content_hash")

    if entry is None:
        # Required authority has no approved current entry.
        return {
            "outcome": "needs_human_review",
            "supporting_check_ids": [],
            "contradictory_check_ids": decided.get(
                "contradictory_check_ids", []
            ),
            "evidence_refs": decided.get("evidence_refs", []),
            "reason": "source_of_truth_entry_unavailable",
        }

    if entry.review_required or entry.status != "approved":
        return {
            "outcome": "needs_human_review",
            "supporting_check_ids": [],
            "contradictory_check_ids": decided.get(
                "contradictory_check_ids", []
            ),
            "evidence_refs": decided.get("evidence_refs", []),
            "reason": "source_of_truth_entry_not_current",
        }

    if (
        expected_hash is not None
        and entry.content_hash != expected_hash
    ):
        return {
            "outcome": "needs_human_review",
            "supporting_check_ids": [],
            "contradictory_check_ids": decided.get(
                "contradictory_check_ids", []
            ),
            "evidence_refs": decided.get("evidence_refs", []),
            "reason": "source_of_truth_content_conflict",
        }

    # Authority is satisfied: annotate the decision with the exact
    # version and hash used, without overriding a demonstrated fail.
    decided = dict(decided)
    decided["source_of_truth_entry_id"] = entry.id
    decided["source_of_truth_version"] = entry.version
    decided["source_of_truth_content_hash"] = entry.content_hash
    decided["source_of_truth_path"] = entry.normalized_path
    evidence_refs = list(decided.get("evidence_refs", []))
    evidence_refs.append(
        {
            "kind": "source_of_truth",
            "entry_id": entry.id,
            "normalized_path": entry.normalized_path,
            "scope": entry.scope,
            "content_hash": entry.content_hash,
            "version": entry.version,
            "approved_by_user_id": entry.approved_by_user_id,
            "approved_at": (
                entry.approved_at.isoformat()
                if entry.approved_at
                else None
            ),
        }
    )
    decided["evidence_refs"] = evidence_refs
    return decided


async def evaluate_run(
    db: AsyncSession,
    *,
    task: VerificationTask,
    run_id: int,
    policy_version: str = EVALUATION_POLICY_VERSION,
) -> dict[str, Any]:
    """Evaluate one run's eligible criteria atomically.

    Persists one Evaluation row (overall decision, score, coverage)
    plus one CriterionEvaluation row per eligible snapshot criterion
    in a single transaction. Any integrity violation or error rolls
    back and persists nothing. Raises ``DuplicateEvaluationError``
    when this (run, policy version) was already evaluated,
    ``MissingSnapshotError`` when the run has no snapshot, and
    ``UnknownPolicyError`` for unregistered policy versions.
    """
    try:
        policy_snapshot = get_evaluation_policy(policy_version)
    except ValueError as exc:
        raise UnknownPolicyError(str(exc)) from exc

    run_result = await db.execute(
        select(VerificationRun).where(
            VerificationRun.id == run_id,
            VerificationRun.task_id == task.id,
        )
    )
    run = run_result.scalar_one_or_none()
    if run is None:
        raise ValueError(
            f"Run {run_id} not found for this task."
        )

    existing = await db.execute(
        select(Evaluation).where(
            Evaluation.run_id == run.id,
            Evaluation.policy_version == policy_version,
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise DuplicateEvaluationError(
            f"Run {run_id} was already evaluated under policy "
            f"{policy_version!r}."
        )

    snapshot_result = await db.execute(
        select(RunChecklistSnapshot).where(
            RunChecklistSnapshot.run_id == run.id,
            RunChecklistSnapshot.task_id == task.id,
        )
    )
    snapshot_row = snapshot_result.scalar_one_or_none()
    if snapshot_row is None:
        raise MissingSnapshotError(
            f"Run {run_id} has no checklist snapshot and cannot "
            "be evaluated."
        )
    criteria, checks = _validate_snapshot_shape(snapshot_row.snapshot)

    results_result = await db.execute(
        select(CheckResult).where(CheckResult.run_id == run.id)
    )
    all_results = results_result.scalars().all()

    checks_by_criterion: dict[int, list[dict[str, Any]]] = {}
    for check in checks:
        checks_by_criterion.setdefault(
            check["criterion_id"], []
        ).append(check)
    results_by_criterion: dict[int, list[CheckResult]] = {}
    for result in all_results:
        results_by_criterion.setdefault(
            result.criterion_id, []
        ).append(result)
    known_criterion_ids = {
        criterion["id"] for criterion in criteria
    }
    for result in all_results:
        if result.criterion_id not in known_criterion_ids:
            raise EvidenceIntegrityError(
                f"Result {result.id} references criterion "
                f"{result.criterion_id}, which is absent from the "
                "run snapshot."
            )

    excluded: list[dict[str, Any]] = []
    criterion_rows: list[dict[str, Any]] = []

    # Load applicable approved Source of Truth entries BEFORE the
    # verification decision is calculated, so they can influence the
    # outcome as ground truth rather than being recorded after the fact.
    sot_entries: list[ProjectSourceOfTruth] = []
    sot_project_id: int | None = None
    try:
        from app.verification.service import verification_service

        sot_entries, sot_project_id = (
            await verification_service.get_source_of_truth_basis_for_task(
                db, task_id=task.id
            )
        )
    except Exception:
        # Best-effort: Source of Truth resolution must never fail an
        # evaluation. An unresolved basis is recorded as empty.
        sot_entries = []
        sot_project_id = None

    sot_by_id: dict[int, ProjectSourceOfTruth] = {
        entry.id: entry for entry in sot_entries
    }
    sot_by_path: dict[str, ProjectSourceOfTruth] = {
        entry.normalized_path: entry for entry in sot_entries
    }

    try:
        for criterion in criteria:
            eligible, reason = check_eligibility(criterion)
            if not eligible:
                excluded.append(
                    {
                        "criterion_id": criterion["id"],
                        "reason": reason,
                        "mandatory": bool(
                            criterion.get("is_mandatory", True)
                        ),
                    }
                )
                continue
            decided = evaluate_criterion(
                criterion,
                checks_by_criterion.get(criterion["id"], []),
                results_by_criterion.get(criterion["id"], []),
                run_id=run.id,
                task_id=task.id,
            )
            # Source of Truth integration: a criterion may declare an
            # authoritative document it depends on. If that document is
            # not approved and current, the criterion cannot be treated
            # as satisfied — escalate to human review rather than pass.
            sot_decided = _apply_source_of_truth_requirement(
                criterion,
                decided,
                sot_by_id,
                sot_by_path,
            )
            if sot_decided is not None:
                decided = sot_decided

            approved_by = criterion.get("approved_by_user_id")
            criterion_rows.append(
                {
                    "criterion": criterion,
                    "decided": decided,
                    "independent_review": (
                        approved_by is not None
                        and approved_by != task.user_id
                    ),
                }
            )

        overall = decide_overall(
            criterion_rows, excluded, policy_snapshot
        )

        # Historical binding: record the exact Source of Truth basis
        # (versions, hashes, snapshots, approval provenance) used to
        # decide this evaluation, so it remains interpretable even if
        # the entries are later changed, superseded, or revoked.
        source_of_truth_basis: list[dict[str, Any]] = []
        for entry in sot_entries:
            source_of_truth_basis.append(
                {
                    "id": entry.id,
                    "project_id": entry.project_id,
                    "normalized_path": entry.normalized_path,
                    "file_path": entry.file_path,
                    "scope": entry.scope,
                    "content_hash": entry.content_hash,
                    "content_snapshot": entry.content_snapshot,
                    "status": entry.status,
                    "version": entry.version,
                    "review_required": entry.review_required,
                    "approved_by_user_id": entry.approved_by_user_id,
                    "approved_by_username": entry.approved_by_username,
                    "approved_at": (
                        entry.approved_at.isoformat()
                        if entry.approved_at
                        else None
                    ),
                    "approval_basis": entry.approval_basis,
                    "superseded_by_id": entry.superseded_by_id,
                    "created_at": entry.created_at.isoformat(),
                }
            )
        source_of_truth_entry_ids = [entry.id for entry in sot_entries]

        evaluation = Evaluation(
            task_id=task.id,
            run_id=run.id,
            snapshot_id=snapshot_row.id,
            policy_version=policy_version,
            policy_snapshot=policy_snapshot,
            decision=overall["decision"],
            decision_reason=overall["decision_reason"],
            score=overall["score"],
            coverage=overall["coverage"],
            coverage_counts=overall["coverage_counts"],
            excluded_criteria=excluded,
            mandatory_summary=overall["mandatory_summary"],
            source_of_truth_entry_ids=source_of_truth_entry_ids,
            source_of_truth_basis=source_of_truth_basis,
        )
        db.add(evaluation)
        await db.flush()

        evaluations: list[CriterionEvaluation] = []
        for row in criterion_rows:
            criterion = row["criterion"]
            decided = row["decided"]
            evaluations.append(
                CriterionEvaluation(
                    evaluation_id=evaluation.id,
                    task_id=task.id,
                    criterion_id=criterion["id"],
                    snapshot_definition=criterion,
                    requirement_class_used=criterion[
                        "requirement_class"
                    ],
                    outcome=decided["outcome"],
                    mandatory=bool(
                        criterion.get("is_mandatory", True)
                    ),
                    weight_used=criterion.get("weight"),
                    independent_review=row["independent_review"],
                    supporting_check_ids=decided[
                        "supporting_check_ids"
                    ],
                    contradictory_check_ids=decided[
                        "contradictory_check_ids"
                    ],
                    evidence_refs=decided["evidence_refs"],
                    reason=decided["reason"],
                )
            )
        db.add_all(evaluations)
        await db.flush()
        await db.commit()
        await db.refresh(evaluation)
        for row in evaluations:
            await db.refresh(row)
    except IntegrityError as exc:
        await db.rollback()
        raise DuplicateEvaluationError(
            f"Run {run_id} was already evaluated under policy "
            f"{policy_version!r}."
        ) from exc
    except Exception:
        await db.rollback()
        raise
    return {
        "evaluation": evaluation,
        "criterion_evaluations": evaluations,
        "excluded": excluded,
    }
