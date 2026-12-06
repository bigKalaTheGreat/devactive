"""Agent Console lifecycle controller (thin coordination).

Owns the task lifecycle — submit, investigate, plan, execute,
memo, verify — by coordinating existing systems: InvestigationEngine,
EngineeringPlanner, AgentExecutor (through the supervised adapter),
AIService (memo narrative only), and the Verification Engine
(unchanged). It never reimplements execution, evaluation, or project
authorization, and it never writes approvals, policy, or thresholds.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.lifecycle.execution import run_supervised
from app.core.config import settings
from app.database.models import (
    CorrectionRun,
    Device,
    EngineeringExperience,
    ExperienceAttempt,
    HumanReview,
    ManagedProject,
    WorkMemo,
)
from app.devices.proposals import repair_plan_to_proposal
from app.devices.service import DEVICE_ACTIVE, PROJECT_AUTHORIZED
from app.verification.projects import resolve_authorized_root
from app.verification.runner import evaluate_check, redact_secrets
from app.verification.service import verification_service


class LifecycleError(ValueError):
    """Invalid lifecycle input, state, or upstream failure."""


class LifecycleForbiddenError(PermissionError):
    """The caller may not perform this lifecycle operation."""


_FAILURE_MARKERS = (
    "devactive did not",
    "devactive could not",
    "failed to",
    "was stopped",
    "exceeded the",
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _owned(
    experience: EngineeringExperience | None, owner_id: int
) -> EngineeringExperience | None:
    """Owner-scoped lookup result: NULL-owner rows are invisible."""
    if experience is None:
        return None
    if experience.user_id is None or experience.user_id != owner_id:
        return None
    return experience


def _validate_requirements(
    requirements: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Validate console requirements before any persistence."""
    from app.verification.policy import validate_requirement_class
    from app.verification.service import (
        VALID_AUTHORITIES,
        VALID_SOURCE_TYPES,
        validate_criterion_provenance,
    )

    if not requirements:
        raise LifecycleError(
            "A console task needs at least one acceptance criterion."
        )
    cleaned: list[dict[str, Any]] = []
    for req in requirements:
        description = (req.get("description") or "").strip()
        if not description:
            raise LifecycleError(
                "Every criterion needs a non-empty description."
            )
        source_type = req.get("source_type")
        if source_type not in VALID_SOURCE_TYPES:
            raise LifecycleError(
                f"Unknown source_type {source_type!r}."
            )
        authority = req.get("authority") or "authoritative"
        if authority not in VALID_AUTHORITIES:
            raise LifecycleError(
                f"Unknown authority {authority!r}."
            )
        validate_criterion_provenance(source_type, authority)
        requirement_class = req.get("requirement_class")
        if authority == "authoritative":
            if requirement_class is None:
                raise LifecycleError(
                    "Authoritative criteria need a requirement_class "
                    "before they can be approved."
                )
            validate_requirement_class(requirement_class)
        elif requirement_class is not None:
            validate_requirement_class(requirement_class)
        cleaned.append(
            {
                "description": description,
                "source_type": source_type,
                "source_ref": req.get("source_ref"),
                "authority": authority,
                "is_mandatory": bool(
                    req.get("is_mandatory", True)
                ),
                "requirement_class": requirement_class,
                "weight": req.get("weight"),
                "checks": req.get("checks") or [],
            }
        )
    return cleaned


async def _get_authorized_device_project(
    db: AsyncSession, *, owner_id: int, managed_project_id: int
) -> ManagedProject:
    """Return an owned, authorized managed project on an active device.

    Only explicitly owner-authorized project/device combinations may
    execute. Revoked devices and deauthorized projects are refused.
    """
    from sqlalchemy import select

    result = await db.execute(
        select(ManagedProject).where(ManagedProject.id == managed_project_id)
    )
    project = result.scalar_one_or_none()
    if project is None or project.user_id != owner_id:
        raise LifecycleError("Project not found.")
    if project.status != PROJECT_AUTHORIZED:
        raise LifecycleError("Project is not authorized.")
    result = await db.execute(
        select(Device).where(Device.id == project.device_id)
    )
    device = result.scalar_one_or_none()
    if device is None or device.status != DEVICE_ACTIVE:
        raise LifecycleForbiddenError("The reporting device is not active.")
    return project


def _device_mode(experience: EngineeringExperience) -> bool:
    """True when the task executes on a connected CLI device."""
    evidence = experience.evidence or {}
    return evidence.get("execution_mode") == "device"


class LifecycleController:
    """Coordinates the existing agent systems per owned task."""

    # ----------------------------------------------------------
    # Tasks
    # ----------------------------------------------------------

    async def submit_task(
        self,
        db: AsyncSession,
        *,
        owner_id: int,
        owner_username: str,
        title: str,
        description: str,
        project_root: str,
        requirements: list[dict[str, Any]],
        constraints: str | None = None,
        expected_deliverables: str | None = None,
        managed_project_id: int | None = None,
    ) -> EngineeringExperience:
        """Submit a task: persist experience + verified ground truth.

        Two execution modes:
        * backend (AgentExecutor): ``project_root`` must resolve inside
          ``VERIFICATION_PROJECT_ROOTS``; the cloud executes it.
        * device (connected CLI): ``managed_project_id`` names an
          owner-authorized project on an active device. Its
          ``local_path`` is an opaque client-reported label the cloud
          never resolves, existence-checks, or validates against
          ``VERIFICATION_PROJECT_ROOTS``. Execution is delegated to the
          device through the delivery queue.
        """
        title = (title or "").strip()
        if not title:
            raise LifecycleError("A task needs a title.")
        cleaned = _validate_requirements(requirements)

        execution_mode = "backend"
        project: ManagedProject | None = None
        root = project_root
        if managed_project_id is not None:
            project = await _get_authorized_device_project(
                db, owner_id=owner_id, managed_project_id=managed_project_id
            )
            # Client-reported local_path is opaque: never resolved,
            # never existence-checked, never checked against the
            # server allowlist.
            root = project.local_path
            execution_mode = "device"
        else:
            root = resolve_authorized_root(
                project_root,
                allowlist=settings.verification_project_roots,
            )

        evidence: dict[str, Any] = {"execution_mode": execution_mode}
        if execution_mode == "device" and project is not None:
            evidence["managed_project_id"] = managed_project_id
            evidence["local_path"] = project.local_path
        if constraints or expected_deliverables:
            evidence["constraints"] = constraints
            evidence["expected_deliverables"] = expected_deliverables

        experience = EngineeringExperience(
            user_id=owner_id,
            task_type="agent_console",
            title=title,
            description=description,
            project_root=root,
            status="proposed",
            evidence=evidence,
        )
        db.add(experience)
        await db.flush()

        verification_task = await verification_service.create_task(
            db,
            user_id=owner_id,
            data={
                "title": f"[console] {title}",
                "objective": description,
                "constraints": constraints,
                "original_request": description,
                "task_type": "agent_console",
                "criteria": cleaned,
            },
        )
        criteria = await verification_service.get_criteria(
            db, verification_task.id
        )
        for criterion in criteria:
            if (
                criterion.authority == "agent_proposed"
                or criterion.source_type == "agent_suggestion"
            ):
                continue
            await verification_service.approve_criterion(
                db,
                task=verification_task,
                criterion_id=criterion.id,
                approver_user_id=owner_id,
                approver_username=owner_username,
                basis="Approved by task owner at submission.",
            )

        if execution_mode == "device":
            # Re-fetch criteria to capture their final (approved) status.
            approved_criteria = await verification_service.get_criteria(
                db, verification_task.id
            )
            experience.investigation = {
                "requirements": [
                    {
                        "description": c.description,
                        "status": c.status,
                        "authority": c.authority,
                        "source_type": c.source_type,
                    }
                    for c in approved_criteria
                    if c.authority == "authoritative"
                ],
            }

        experience.verification_task_id = verification_task.id
        experience.status = "attempted"
        await db.commit()
        await db.refresh(experience)
        return experience

    async def get_task(
        self,
        db: AsyncSession,
        *,
        owner_id: int,
        experience_id: int,
    ) -> EngineeringExperience | None:
        result = await db.execute(
            select(EngineeringExperience).where(
                EngineeringExperience.id == experience_id
            )
        )
        return _owned(result.scalar_one_or_none(), owner_id)

    async def list_tasks(
        self,
        db: AsyncSession,
        *,
        owner_id: int,
        limit: int = 50,
        offset: int = 0,
    ) -> list[EngineeringExperience]:
        result = await db.execute(
            select(EngineeringExperience)
            .where(EngineeringExperience.user_id == owner_id)
            .order_by(EngineeringExperience.created_at.desc())
            .limit(min(max(limit, 1), 200))
            .offset(max(offset, 0))
        )
        return list(result.scalars().all())

    # ----------------------------------------------------------
    # Investigation and planning
    # ----------------------------------------------------------

    async def investigate(
        self,
        db: AsyncSession,
        *,
        experience: EngineeringExperience,
        investigation_results: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Task-oriented project investigation, persisted on the task.

        Combines a bounded directory scan with the existing
        InvestigationEngine strategies. Engine failures are
        recorded, never raised: a failed investigation is a fact,
        not a crash.

        For device-mode tasks, accepted investigation results from the
        connected CLI are stored on the experience. When no results are
        supplied, previously stored CLI results are returned so the
        Agent Console and Terminal share the same investigation state.
        """
        from pathlib import Path

        from app.ai.investigation.engine import InvestigationEngine

        if _device_mode(experience):
            # If the CLI supplied investigation results, persist them.
            if investigation_results is not None:
                experience.investigation = investigation_results
                experience.investigation_summary = (
                    f"Local project {experience.project_root}: "
                    f"{len(investigation_results.get('evidence', []))} "
                    f"evidence item(s), {len(investigation_results.get('findings', []))} "
                    f"finding(s), status={investigation_results.get('status', 'unknown')}."
                )
                await db.commit()
                await db.refresh(experience)
                return investigation_results

            # Otherwise, return any previously stored CLI results so the
            # Agent Console and Terminal share the same investigation
            # state instead of an empty bundle.
            stored = experience.investigation or {}
            if stored.get("evidence") or stored.get("findings"):
                return stored
            bundle = {
                "project_root": experience.project_root,
                "entries": [],
                "markers": [],
                "engine_results": [],
                "engine_error": None,
                "device_local": True,
                "requirements": investigation.get("requirements") or [],
            }
            experience.investigation_summary = (
                f"Local project {experience.project_root}: directory "
                "scan delegated to the connected device."
            )
            experience.investigation = bundle
            await db.commit()
            await db.refresh(experience)
            return bundle
        root = resolve_authorized_root(
            experience.project_root or "",
            allowlist=settings.verification_project_roots,
        )
        entries: list[str] = []
        markers: list[str] = []
        try:
            with os.scandir(root) as it:
                for entry in it:
                    entries.append(entry.name)
                    if len(entries) >= 200:
                        break
        except Exception as exc:
            raise LifecycleError(
                f"Cannot inspect project root: {exc}"
            ) from exc
        marker_names = {
            "pyproject.toml",
            "package.json",
            "go.mod",
            "Cargo.toml",
            "pom.xml",
            "requirements.txt",
            "Dockerfile",
            ".git",
        }
        markers = sorted(set(entries) & marker_names)
        findings = [
            {"type": "structure", "path": ".", "entries": entries[:50]}
        ]
        findings.extend(
            {"type": "marker", "path": name} for name in markers
        )
        engine_results: list[dict[str, Any]] = []
        engine_error: str | None = None
        try:
            engine = InvestigationEngine(root=str(root))
            investigated = await engine.investigate_all(
                findings[:20]
            )
            for item in investigated:
                if not hasattr(item, "finding"):
                    engine_results.append({"raw": str(item)[:2000]})
                    continue
                engine_results.append(
                    {
                        "finding": item.finding,
                        "classification": getattr(
                            item, "classification", None
                        ),
                        "confidence": getattr(item, "confidence", None),
                        "evidence": [
                            {
                                "tool": evidence.tool,
                                "success": bool(evidence.success),
                                "error": evidence.error,
                            }
                            for evidence in getattr(
                                item, "evidence", []
                            )
                            or []
                        ],
                    }
                )
        except Exception as exc:
            engine_error = f"{type(exc).__name__}: {exc}"
        bundle = {
            "project_root": str(root),
            "entries": entries,
            "markers": markers,
            "engine_results": engine_results,
            "engine_error": engine_error,
        }
        experience.investigation_summary = (
            f"Root {root} holds {len(entries)} top-level entries; "
            f"markers: {', '.join(markers) or 'none'}. "
            f"Engine strategies evaluated "
            f"{len(engine_results)} findings."
            + (f" Engine error: {engine_error}" if engine_error else "")
        )
        experience.investigation = bundle
        await db.commit()
        await db.refresh(experience)
        return bundle

    async def build_plan(
        self,
        db: AsyncSession,
        *,
        experience: EngineeringExperience,
        objective: str | None = None,
    ) -> dict[str, Any]:
        """Actionable plan via the existing EngineeringPlanner."""
        from pathlib import Path

        from app.ai.planning.planner import EngineeringPlanner

        if _device_mode(experience):
            investigation = experience.investigation or {}
            findings = investigation.get("findings", []) or []
            evidence = investigation.get("evidence", []) or []
            status = investigation.get("status", "unknown")

            # Use the existing EngineeringPlanner.plan_repair() to build
            # an evidence-grounded repair plan from confirmed findings.
            # Device mode cannot read local files directly (project_root
            # is an opaque client-reported label), so proposed_content is
            # left as None -- the CLI generates actual content when it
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
        root = resolve_authorized_root(
            experience.project_root or "",
            allowlist=settings.verification_project_roots,
        )
        investigation = experience.investigation or {}
        issues: list[dict[str, Any]] = []
        for criterion_desc in self._requirement_descriptions(
            experience
        ):
            issues.append(
                {
                    "type": "task_requirement",
                    "severity": "high",
                    "file": "",
                    "message": criterion_desc,
                }
            )
        for name in investigation.get("markers", []):
            issues.append(
                {
                    "type": "project_marker",
                    "severity": "info",
                    "file": name,
                    "message": f"Project marker present: {name}",
                }
            )
        planner = EngineeringPlanner(root=Path(root))
        planned = planner.plan(
            {
                "issues": issues,
                "architectural_signals": [],
            },
            objective=objective
            or experience.title or "Complete the task",
        )
        bundle = {
            "objective": objective or experience.title,
            "plan": planned.get("plan", {}),
            "issue_count": len(issues),
        }
        experience.plan = bundle
        experience.proposed_solution = (
            planned.get("plan", {}).get("objective")
            or experience.title
        )
        await db.commit()
        await db.refresh(experience)
        return bundle

    async def propose(
        self,
        db: AsyncSession,
        *,
        experience: EngineeringExperience,
        requester_id: int,
        proposal: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Generate a repair proposal from the task's investigation
        and plan, then submit it for human review.

        Reads the original file contents from the authorized project
        root (backend mode only) to bind source hashes to the proposal.
        No files are modified; this only creates the review record.

        In device mode, the connected CLI supplies the proposal payload
        (operations, source hashes, proposed hashes) which is validated
        and bound to the review via canonical digests.
        """
        from app.ai.lifecycle.review_proposal import (
            proposal_review_service as _proposal_review_service,
        )

        if _device_mode(experience):
            if proposal is None:
                raise LifecycleError(
                    "Device-mode proposal generation requires a "
                    "proposal payload from the connected CLI. Use "
                    "`devactive tasks propose` and submit the result."
                )
            result = await _proposal_review_service.submit_proposal_for_review(
                db,
                experience=experience,
                requester_id=requester_id,
                proposal=proposal,
            )
            return {
                "review_id": result["review_id"],
                "status": result["status"],
                "plan_digest": result["plan_digest"],
                "proposal_digest": result["proposal_digest"],
                "source_state_fingerprint": result[
                    "source_state_fingerprint"
                ],
            }

        investigation = experience.investigation or {}
        plan = experience.plan or {}
        if not plan:
            raise LifecycleError(
                "No repair plan exists for this task. Run planning first."
            )

        plan_inner = plan.get("plan", {})
        steps = plan_inner.get("steps", [])
        if not steps:
            raise LifecycleError(
                "The repair plan has no steps to propose."
            )

        root = resolve_authorized_root(
            experience.project_root or "",
            allowlist=settings.verification_project_roots,
        )

        operations: list[dict[str, Any]] = []
        source_hashes: dict[str, str] = {}
        proposed_hashes: dict[str, str] = {}

        for step in steps:
            modification_type = step.get("modification_type")
            if modification_type == "none":
                continue
            target = step.get("target") or step.get("path", "")
            if not target:
                continue

            if modification_type == "replace":
                op = "replace"
            elif modification_type == "write":
                op = "write" if step.get("source_content_hash") else "create"
            elif modification_type == "delete":
                op = "delete"
            else:
                continue

            proposed_content = step.get("proposed_content", "")
            source_hash = step.get("source_content_hash", "")
            proposed_hash = (
                step.get("proposed_content_hash")
                or hashlib.sha256(proposed_content.encode("utf-8")).hexdigest()
            )

            # Read original content from disk for source-hash binding.
            original_content = ""
            target_path = os.path.join(root, target)
            if os.path.isfile(target_path):
                try:
                    with open(target_path, "r", encoding="utf-8") as fh:
                        original_content = fh.read()
                except OSError:
                    original_content = ""
                if not source_hash:
                    source_hash = hashlib.sha256(
                        original_content.encode("utf-8")
                    ).hexdigest()

            operations.append(
                {
                    "order": step.get("order", len(operations)),
                    "op": op,
                    "target": target,
                    "source_hash": source_hash,
                    "proposed_hash": proposed_hash,
                    "proposed_content": proposed_content,
                    "original_content": original_content,
                }
            )
            if source_hash:
                source_hashes[target] = source_hash
            proposed_hashes[target] = proposed_hash

        if not operations:
            raise LifecycleError(
                "The repair plan has no applicable modification steps."
            )

        proposal = {
            "operations": operations,
            "source_hashes": source_hashes,
            "proposed_hashes": proposed_hashes,
            "verification_criteria_snapshot": investigation.get(
                "verification_criteria_snapshot"
            ),
        }

        from app.ai.lifecycle.review_proposal import (
            proposal_review_service as _proposal_review_service,
        )

        result = await _proposal_review_service.submit_proposal_for_review(
            db,
            experience=experience,
            requester_id=requester_id,
            proposal=proposal,
        )

        return {
            "review_id": result["review_id"],
            "status": result["status"],
            "plan_digest": result["plan_digest"],
            "proposal_digest": result["proposal_digest"],
            "source_state_fingerprint": result[
                "source_state_fingerprint"
            ],
        }

    @staticmethod
    def _requirement_descriptions(
        experience: EngineeringExperience,
    ) -> list[str]:
        investigation = experience.investigation or {}
        reqs = investigation.get("requirements") or []
        if isinstance(reqs, list):
            out: list[str] = []
            for r in reqs:
                if isinstance(r, dict):
                    desc = r.get("description", "")
                    if desc:
                        out.append(str(desc)[:500])
                elif r:
                    out.append(str(r)[:500])
            return out
        return []

    # ----------------------------------------------------------
    # Execution
    # ----------------------------------------------------------

    async def execute_attempt(
        self,
        db: AsyncSession,
        *,
        experience: EngineeringExperience,
        owner_id: int,
        kind: str = "initial",
        instruction: str | None = None,
        execute_factory=None,
        timeout_s: float | None = None,
        publish: bool | None = None,
        structured_plan: Any = None,
    ) -> ExperienceAttempt:
        """Execute via the supervised AgentExecutor adapter.

        When a structured repair plan is supplied, the exact approved
        modifications are applied through
        ``AgentExecutor.apply_structured_repair`` instead of regenerating
        a fix from natural language. The AI never reinterprets or
        substitutes content after approval.
        """
        from app.ai.agent.router import Intent

        if kind not in ("initial", "correction"):
            raise LifecycleError(
                f"Unknown attempt kind {kind!r}."
            )
        if _device_mode(experience):
            raise LifecycleError(
                "This task executes on a connected CLI device. Use "
                "`devactive tasks poll` and `devactive tasks exec` on "
                "the device; cloud AgentExecutor execution is not "
                "available for local projects."
            )
        root = resolve_authorized_root(
            experience.project_root or "",
            allowlist=settings.verification_project_roots,
        )
        message = "\n".join(
            part
            for part in (
                f"Task: {experience.title}",
                f"Description: {experience.description or ''}",
                (
                    f"Correction instruction: {instruction}"
                    if instruction
                    else None
                ),
            )
            if part
        )
        if execute_factory is None:
            from app.ai.agent.executor import agent_executor

            if structured_plan is not None:

                def execute_factory():  # type: ignore[misc]
                    return agent_executor.apply_structured_repair(
                        structured_plan, project_root=str(root)
                    )

            else:

                def execute_factory():  # type: ignore[misc]
                    return agent_executor.execute(
                        Intent.PROJECT_FIX, message
                    )

        attempt_number = await self._next_attempt_number(
            db, experience.id
        )
        started = _utcnow()
        supervised = await run_supervised(
            execute_coro_factory=execute_factory,
            project_root=str(root),
            timeout_s=timeout_s,
            publish=publish,
        )
        finished = _utcnow()
        outcome = self._classify_outcome(supervised)
        attempt = ExperienceAttempt(
            experience_id=experience.id,
            attempt_number=attempt_number,
            description=(instruction or f"{kind} execution")[:2000],
            outcome=outcome,
            attempt_kind=kind,
            tool_operations_count=0,
            error_summary=supervised["error"],
            started_at=started,
            finished_at=finished,
            files_changed=supervised["changed_files"],
            commands=[],
            evidence={
                "result_text": supervised["result_text"][:12000],
                "duration_s": supervised["duration_s"],
                "timed_out": supervised["timed_out"],
                "publish_enabled": supervised[
                    "publish_enabled"
                ],
            },
        )
        db.add(attempt)
        await db.flush()
        experience.attempts_count = attempt_number
        if outcome == "failed":
            experience.status = "failed"
        await db.commit()
        await db.refresh(attempt)
        return attempt

    @staticmethod
    async def _next_attempt_number(
        db: AsyncSession, experience_id: int, retries: int = 3
    ) -> int:
        """Allocate the next attempt number, retrying on races."""
        from sqlalchemy.exc import IntegrityError

        from app.database.models import ExperienceAttempt

        for _ in range(retries):
            result = await db.execute(
                select(func.max(ExperienceAttempt.attempt_number))
                .where(
                    ExperienceAttempt.experience_id == experience_id
                )
            )
            current = result.scalar() or 0
            probe = ExperienceAttempt(
                experience_id=experience_id,
                attempt_number=current + 1,
                outcome="attempted",
            )
            db.add(probe)
            try:
                await db.flush()
            except IntegrityError:
                await db.rollback()
                continue
            await db.delete(probe)
            await db.flush()
            return current + 1
        raise LifecycleError(
            "Could not allocate an attempt number; please retry."
        )

    @staticmethod
    def _classify_outcome(supervised: dict[str, Any]) -> str:
        if supervised.get("timed_out") or (
            supervised.get("error")
            and not supervised.get("result_text")
        ):
            return "failed"
        text = (supervised.get("result_text") or "").lower()
        if any(m in text for m in _FAILURE_MARKERS):
            return "failed"
        if supervised.get("changed_files"):
            return "success"
        return "attempted"

    # ----------------------------------------------------------
    # Work memos
    # ----------------------------------------------------------

    async def generate_memo(
        self,
        db: AsyncSession,
        *,
        experience: EngineeringExperience,
        attempt: ExperienceAttempt,
        evaluation: Any = None,
    ) -> WorkMemo:
        """Persist an immutable memo built from recorded facts.

        Deterministic fields (files, tests, verdict) always come
        from persisted records. The LLM may only contribute prose
        for narrative fields; any generation failure falls back to
        deterministic rendering and is recorded, never hidden.
        """
        facts = self._memo_facts(experience, attempt, evaluation)
        narrative: dict[str, Any] = {}
        generation_error: str | None = None
        try:
            from app.ai.service import ai_service

            raw = await ai_service.generate_summary(
                "Summarize ONLY these recorded engineering facts "
                "as JSON with keys implementation_performed, "
                "known_limitations, outstanding_issues (list), "
                "recommended_next_actions (list). Invent nothing; "
                "use empty strings/lists when facts are absent. "
                f"Facts: {json.dumps(facts)[:6000]}"
            )
            parsed = json.loads(raw) if raw else {}
            if isinstance(parsed, dict):
                narrative = parsed
        except Exception as exc:
            generation_error = f"{type(exc).__name__}: {exc}"
        memo = WorkMemo(
            attempt_id=attempt.id,
            experience_id=experience.id,
            task_title=experience.title,
            investigation_summary=(
                experience.investigation_summary
            ),
            plan_summary=self._plan_text(experience),
            requirements_addressed=facts["requirements_addressed"],
            implementation_performed=(
                str(narrative.get("implementation_performed") or "")
                or facts["implementation_fallback"]
            )[:8000],
            files_created=facts["files_created"],
            files_modified=facts["files_modified"],
            files_deleted=[],
            tests_executed=facts["tests_executed"],
            test_results=facts["test_results"],
            errors=facts["errors"],
            known_limitations=(
                str(narrative.get("known_limitations") or "")
            )[:4000],
            outstanding_issues=self._as_list(
                narrative.get("outstanding_issues")
            ),
            verification_summary=facts["verification_summary"],
            recommended_next_actions=self._as_list(
                narrative.get("recommended_next_actions")
            ),
            generated_by=(
                "fallback" if generation_error else "llm"
            ),
            memo_generation_error=generation_error,
        )
        db.add(memo)
        await db.commit()
        await db.refresh(memo)
        return memo

    @staticmethod
    def _memo_facts(
        experience: EngineeringExperience,
        attempt: ExperienceAttempt,
        evaluation: Any,
    ) -> dict[str, Any]:
        evidence = attempt.evidence or {}
        verification_summary = None
        if evaluation is not None:
            verification_summary = {
                "decision": evaluation.decision,
                "decision_reason": evaluation.decision_reason,
                "score": evaluation.score,
                "coverage": evaluation.coverage,
            }
        errors: list[str] = []
        if attempt.error_summary:
            errors.append(attempt.error_summary[:2000])
        return {
            "requirements_addressed": [],
            "implementation_fallback": (
                (evidence.get("result_text") or "")[:4000]
                or "Execution produced no recorded output."
            ),
            "files_created": [],
            "files_modified": list(attempt.files_changed or []),
            "tests_executed": [],
            "test_results": {},
            "errors": errors,
            "verification_summary": verification_summary,
        }

    @staticmethod
    def _plan_text(experience: EngineeringExperience) -> str:
        plan = experience.plan or {}
        inner = plan.get("plan", {})
        steps = inner.get("steps", [])
        if isinstance(steps, list) and steps:
            lines = []
            for step in steps[:20]:
                if isinstance(step, dict):
                    action = str(
                        step.get("action")
                        or step.get("description")
                        or ""
                    )
                    target = str(step.get("target") or "")
                    reason = str(step.get("reason") or "")
                    order = step.get("order", "")
                    line = " ".join(
                        part
                        for part in (
                            f"{order} {action}".strip(),
                            f"-> {target}" if target else "",
                            f"({reason})" if reason else "",
                        )
                        if part
                    )
                    lines.append(line[:300] or str(step)[:300])
            if lines:
                return "\n".join(f"- {line}" for line in lines)
        return str(inner.get("objective") or "")[:2000]

    @staticmethod
    def _as_list(value: Any) -> list[str]:
        if isinstance(value, list):
            return [str(v)[:1000] for v in value][:50]
        if value:
            return [str(value)[:1000]]
        return []

    # ----------------------------------------------------------
    # Verification integration (read-only engine, write runs only)
    # ----------------------------------------------------------

    async def verify_attempt(
        self,
        db: AsyncSession,
        *,
        experience: EngineeringExperience,
        attempt: ExperienceAttempt,
    ) -> dict[str, Any]:
        """Run the existing Verification Engine for one attempt.

        Mirrors the verified run-creation flow using the same
        services — never reimplements evaluation. Links the run
        and evaluation back to the attempt.
        """
        if _device_mode(experience):
            raise LifecycleError(
                "Local project verification requires device-local file "
                "access. Run `devactive tasks exec` on the connected "
                "device and submit an execution report; cloud "
                "verification is not available for local projects."
            )
        if experience.verification_task_id is None:
            raise LifecycleError(
                "This task has no verification ground truth."
            )
        task = await verification_service.get_task(
            db, experience.verification_task_id
        )
        if task is None:
            raise LifecycleError(
                "The linked verification task no longer exists."
            )
        root = resolve_authorized_root(
            experience.project_root or "",
            allowlist=settings.verification_project_roots,
        )
        criteria = [
            c
            for c in await verification_service.get_criteria(
                db, task.id
            )
            if c.status != "superseded"
        ]
        checks = await verification_service.get_checks_for_run(
            db, task.id
        )
        run = await verification_service.create_run(
            db, task=task, project_root=str(root)
        )
        await verification_service.save_snapshot(
            db, run=run, criteria=criteria, checks=checks
        )
        for check in checks:
            outcome = await evaluate_check(
                run_id=run.id,
                task_id=task.id,
                criterion_id=check.criterion_id,
                check_id=check.id,
                method=check.method,
                target_ref=check.target_ref,
                project_root=str(root),
            )
            await verification_service.save_result(
                db,
                run_id=run.id,
                task_id=task.id,
                criterion_id=check.criterion_id,
                check_id=check.id,
                status=outcome.status,
                message=outcome.message,
                evidence=outcome.evidence,
                source="backend_observed",
            )
        run = await verification_service.finish_run(db, run)
        report = await verification_service.evaluate_run(
            db, task=task, run_id=run.id
        )
        evaluation = report["evaluation"]
        attempt.verification_run_id = run.id
        attempt.evaluation_id = evaluation.id
        await db.commit()
        await db.refresh(attempt)
        return report

    async def latest_evaluation(
        self,
        db: AsyncSession,
        *,
        experience: EngineeringExperience,
    ):
        """Newest evaluation linked to any attempt of this task."""
        from app.verification.models import Evaluation

        result = await db.execute(
            select(Evaluation)
            .where(
                Evaluation.id.in_(
                    select(ExperienceAttempt.evaluation_id).where(
                        ExperienceAttempt.experience_id
                        == experience.id,
                        ExperienceAttempt.evaluation_id.is_not(None),
                    )
                )
            )
            .order_by(Evaluation.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def associate_device_verification_run(
        self,
        db: AsyncSession,
        *,
        experience: EngineeringExperience,
        attempt: ExperienceAttempt,
        request,
        run_id: int,
    ):
        """Bind a device verification run to its exact reserved attempt."""
        from app.verification.models import VerificationRun

        request_id = getattr(request, "request_id", None)
        if (
            experience.verification_task_id is None
            or attempt.experience_id != experience.id
            or attempt.id != getattr(request, "execution_attempt_id", None)
            or attempt.evidence is None
            or attempt.evidence.get("execution_request_id") != request_id
        ):
            raise LifecycleError(
                "Verification request, experience, and attempt do not match."
            )
        task = await verification_service.get_task(
            db, experience.verification_task_id
        )
        run = (
            await db.execute(
                select(VerificationRun).where(
                    VerificationRun.id == run_id,
                    VerificationRun.task_id
                    == experience.verification_task_id,
                )
            )
        ).scalar_one_or_none()
        if task is None or run is None:
            raise LifecycleError(
                "Verification run does not belong to this task."
            )
        existing = await db.execute(
            select(ExperienceAttempt.id).where(
                ExperienceAttempt.verification_run_id == run_id,
                ExperienceAttempt.id != attempt.id,
            )
        )
        if existing.scalar_one_or_none() is not None:
            raise LifecycleError(
                "Verification run is already linked to another attempt."
            )
        if attempt.verification_run_id not in (None, run_id):
            raise LifecycleError(
                "This attempt is already linked to another verification run."
            )
        evidence = dict(attempt.evidence or {})
        linked_request = evidence.get("verification_request_id")
        if linked_request not in (None, request_id):
            raise LifecycleError(
                "Attempt verification is bound to another request."
            )
        evidence["verification_request_id"] = request_id
        attempt.verification_run_id = run_id
        attempt.evidence = evidence
        await db.commit()
        await db.refresh(attempt)
        return task, run

    async def evaluate_device_attempt(
        self,
        db: AsyncSession,
        *,
        experience: EngineeringExperience,
        attempt: ExperienceAttempt,
        request,
        run_id: int,
    ) -> dict[str, Any]:
        """Evaluate and link only the run already bound to this attempt."""
        from app.verification.models import CriterionEvaluation, Evaluation

        task, run = await self.associate_device_verification_run(
            db,
            experience=experience,
            attempt=attempt,
            request=request,
            run_id=run_id,
        )
        report = None
        if attempt.evaluation_id is not None:
            evaluation_result = await db.execute(
                select(Evaluation).where(
                    Evaluation.id == attempt.evaluation_id,
                    Evaluation.task_id == task.id,
                    Evaluation.run_id == run.id,
                )
            )
            evaluation = evaluation_result.scalar_one_or_none()
            if evaluation is None:
                raise LifecycleError(
                    "Attempt evaluation does not belong to its exact run."
                )
            criterion_result = await db.execute(
                select(CriterionEvaluation)
                .where(CriterionEvaluation.evaluation_id == evaluation.id)
                .order_by(CriterionEvaluation.id)
            )
            report = {
                "evaluation": evaluation,
                "criterion_evaluations": list(criterion_result.scalars()),
            }
        else:
            report = await verification_service.evaluate_run(
                db, task=task, run_id=run.id
            )
        evaluation = report.get("evaluation")
        if (
            evaluation is None
            or evaluation.run_id != run.id
            or evaluation.task_id != task.id
        ):
            raise LifecycleError(
                "Verification Engine returned an evaluation for another run."
            )
        if attempt.evaluation_id not in (None, evaluation.id):
            raise LifecycleError(
                "Attempt is already linked to another evaluation."
            )
        attempt.verification_run_id = run.id
        attempt.evaluation_id = evaluation.id
        await db.commit()
        await db.refresh(attempt)
        return report

    # ----------------------------------------------------------
    # Status aggregation for the console
    # ----------------------------------------------------------

    async def task_status(
        self,
        db: AsyncSession,
        *,
        experience: EngineeringExperience,
    ) -> dict[str, Any]:
        """One traceable snapshot of the whole lifecycle."""
        from app.database.models import (
            CorrectionRun,
            HumanReview,
            WorkMemo,
        )

        attempts = (
            (
                await db.execute(
                    select(ExperienceAttempt)
                    .where(
                        ExperienceAttempt.experience_id
                        == experience.id
                    )
                    .order_by(ExperienceAttempt.attempt_number.asc())
                )
            )
            .scalars()
            .all()
        )
        memos = (
            (
                await db.execute(
                    select(WorkMemo)
                    .where(
                        WorkMemo.experience_id == experience.id
                    )
                    .order_by(WorkMemo.id.asc())
                )
            )
            .scalars()
            .all()
        )
        corrections = (
            (
                await db.execute(
                    select(CorrectionRun)
                    .where(
                        CorrectionRun.experience_id == experience.id
                    )
                    .order_by(CorrectionRun.id.asc())
                )
            )
            .scalars()
            .all()
        )
        reviews = (
            (
                await db.execute(
                    select(HumanReview)
                    .where(
                        HumanReview.experience_id == experience.id
                    )
                    .order_by(HumanReview.id.asc())
                )
            )
            .scalars()
            .all()
        )
        evaluation = await self.latest_evaluation(
            db, experience=experience
        )
        return {
            "experience_id": experience.id,
            "title": experience.title,
            "status": experience.status,
            "project_root": experience.project_root,
            "verification_task_id": (
                experience.verification_task_id
            ),
            "has_investigation": bool(experience.investigation),
            "has_plan": bool(experience.plan),
            "investigation": experience.investigation,
            "plan": experience.plan,
            "attempts": [
                {
                    "id": a.id,
                    "attempt_number": a.attempt_number,
                    "attempt_kind": a.attempt_kind,
                    "outcome": a.outcome,
                    "started_at": a.started_at,
                    "finished_at": a.finished_at,
                    "files_changed": a.files_changed,
                    "error_summary": a.error_summary,
                    "verification_run_id": a.verification_run_id,
                    "evaluation_id": a.evaluation_id,
                }
                for a in attempts
            ],
            "memos": [
                {
                    "id": m.id,
                    "attempt_id": m.attempt_id,
                    "generated_by": m.generated_by,
                    "created_at": m.created_at,
                }
                for m in memos
            ],
            "corrections": [
                {
                    "id": c.id,
                    "retry_number": c.retry_number,
                    "stop_reason": c.stop_reason,
                    "detail": c.detail,
                    "parent_attempt_id": c.parent_attempt_id,
                    "correction_attempt_id": (
                        c.correction_attempt_id
                    ),
                    "evaluation_id": c.evaluation_id,
                }
                for c in corrections
            ],
            "reviews": [
                {
                    "id": r.id,
                    "status": r.status,
                    "decision": r.decision,
                    "requested_by_user_id": (
                        r.requested_by_user_id
                    ),
                    "reviewer_user_id": r.reviewer_user_id,
                }
                for r in reviews
            ],
            "latest_evaluation": (
                {
                    "id": evaluation.id,
                    "decision": evaluation.decision,
                    "decision_reason": (
                        evaluation.decision_reason
                    ),
                    "score": evaluation.score,
                    "coverage": evaluation.coverage,
                }
                if evaluation is not None
                else None
            ),
        }


lifecycle_controller = LifecycleController()
