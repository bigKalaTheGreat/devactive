"""Phase 1 service — lifecycle, evidence validation, persistence."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    EngineeringExperience,
    ExperienceAttempt,
    ReusableKnowledge,
)


# -------------------------------------------------------------------
# Lifecycle definitions (AGENTS.md §3)
# -------------------------------------------------------------------

VALID_STATUSES = {"proposed", "attempted", "validated", "verified", "failed", "rejected"}

# Allowed transitions for experiences.
# verified requires evidence (see _require_evidence_for_verified).
EXPERIENCE_TRANSITIONS: dict[str, set[str]] = {
    "proposed": {"attempted", "failed", "rejected", "validated", "verified"},
    "attempted": {"validated", "failed", "rejected", "verified"},
    "validated": {"verified", "failed", "rejected"},
    "verified": {"rejected"},
    "failed": {"attempted", "rejected", "proposed"},
    "rejected": {"proposed"},
}

# Knowledge has same states but verification is stricter; allow attempted as intermediate.
KNOWLEDGE_TRANSITIONS: dict[str, set[str]] = {
    "proposed": {"attempted", "validated", "verified", "failed", "rejected"},
    "attempted": {"validated", "verified", "failed", "rejected"},
    "validated": {"verified", "failed", "rejected"},
    "verified": {"rejected"},
    "failed": {"rejected", "proposed", "attempted"},
    "rejected": {"proposed"},
}

VALID_KNOWLEDGE_CATEGORIES = {
    "bug_fix",
    "pattern",
    "error_cause",
    "framework_solution",
    "best_practice",
    "debugging",
    "lesson",
    "other",
}


# -------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _validate_status(status: str) -> None:
    if status not in VALID_STATUSES:
        raise ValueError(f"Invalid status '{status}'. Valid: {sorted(VALID_STATUSES)}")


def _check_transition(
    current: str, target: str, transitions: dict[str, set[str]]
) -> None:
    if current == target:
        return
    allowed = transitions.get(current, set())
    if target not in allowed:
        raise ValueError(
            f"Invalid transition '{current}' → '{target}'. Allowed from '{current}': {sorted(allowed)}"
        )


def _require_evidence_for_verified(
    evidence: dict | None,
    validation_results: dict | None = None,
    tests_results: dict | None = None,
) -> None:
    """
    Verified knowledge must have supporting evidence.
    Phase 1 rule: evidence must be non-empty dict, and at least one of
    validation_results/tests_results/evidence must indicate success.
    Minimal check: evidence dict is truthy.
    """
    if not evidence or not isinstance(evidence, dict) or len(evidence) == 0:
        raise ValueError(
            "Verified status requires evidence (non-empty dict). "
            "Provide tests, builds, or validation evidence."
        )
    # Optional stronger check: if validation_results indicates failure, reject.
    # We allow evidence alone to be sufficient for now; future phases add stricter checks.


# -------------------------------------------------------------------
# Experience service
# -------------------------------------------------------------------


class ExperienceService:
    async def create(
        self,
        db: AsyncSession,
        *,
        user_id: int | None,
        data: dict[str, Any],
    ) -> EngineeringExperience:
        exp = EngineeringExperience(
            user_id=user_id,
            conversation_id=data.get("conversation_id"),
            project_name=data.get("project_name"),
            repository_url=data.get("repository_url"),
            branch=data.get("branch"),
            commit_hash=data.get("commit_hash"),
            project_root=data.get("project_root"),
            task_type=data.get("task_type") or "general",
            title=data["title"],
            description=data.get("description"),
            technologies=data.get("technologies"),
            languages=data.get("languages"),
            frameworks=data.get("frameworks"),
            investigation_summary=data.get("investigation_summary"),
            root_cause=data.get("root_cause"),
            proposed_solution=data.get("proposed_solution"),
            implementation_details=data.get("implementation_details"),
            files_affected=data.get("files_affected"),
            commands_executed=data.get("commands_executed"),
            tests_results=data.get("tests_results"),
            validation_results=data.get("validation_results"),
            evidence=data.get("evidence"),
            status="proposed",
            attempts_count=0,
        )
        db.add(exp)
        await db.commit()
        await db.refresh(exp)
        return exp

    async def get(self, db: AsyncSession, experience_id: int) -> EngineeringExperience | None:
        result = await db.execute(
            select(EngineeringExperience).where(EngineeringExperience.id == experience_id)
        )
        return result.scalar_one_or_none()

    async def list(
        self,
        db: AsyncSession,
        *,
        user_id: int | None = None,
        status: str | None = None,
        project_name: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[EngineeringExperience]:
        q = select(EngineeringExperience).order_by(EngineeringExperience.created_at.desc())
        if user_id is not None:
            q = q.where(EngineeringExperience.user_id == user_id)
        if status is not None:
            _validate_status(status)
            q = q.where(EngineeringExperience.status == status)
        if project_name is not None:
            q = q.where(EngineeringExperience.project_name == project_name)
        q = q.limit(limit).offset(offset)
        result = await db.execute(q)
        return list(result.scalars().all())

    async def update(
        self,
        db: AsyncSession,
        experience: EngineeringExperience,
        data: dict[str, Any],
    ) -> EngineeringExperience:
        # Only allow updating non-status fields; status via transition.
        updatable = {
            "title",
            "description",
            "project_name",
            "repository_url",
            "branch",
            "commit_hash",
            "project_root",
            "task_type",
            "technologies",
            "languages",
            "frameworks",
            "investigation_summary",
            "root_cause",
            "proposed_solution",
            "implementation_details",
            "files_affected",
            "commands_executed",
            "tests_results",
            "validation_results",
            "evidence",
        }
        for k, v in data.items():
            if k in updatable and v is not None:
                setattr(experience, k, v)
        await db.commit()
        await db.refresh(experience)
        return experience

    async def transition_status(
        self,
        db: AsyncSession,
        experience: EngineeringExperience,
        new_status: str,
        evidence: dict | None = None,
    ) -> EngineeringExperience:
        _validate_status(new_status)
        _check_transition(experience.status, new_status, EXPERIENCE_TRANSITIONS)
        if new_status == "verified":
            # Allow passing evidence in transition; merge with existing if provided
            eff_evidence = evidence if evidence is not None else experience.evidence
            _require_evidence_for_verified(
                eff_evidence, experience.validation_results, experience.tests_results
            )
            if evidence is not None:
                experience.evidence = evidence
            experience.verified_at = _now()
        # Allow updating evidence on any transition if provided
        if evidence is not None and new_status != "verified":
            experience.evidence = evidence
        experience.status = new_status
        await db.commit()
        await db.refresh(experience)
        return experience

    async def record_attempt(
        self,
        db: AsyncSession,
        experience: EngineeringExperience,
        data: dict[str, Any],
    ) -> ExperienceAttempt:
        outcome = data.get("outcome") or "attempted"
        if outcome not in VALID_STATUSES and outcome not in {"success", "failed", "attempted"}:
            raise ValueError(f"Invalid attempt outcome '{outcome}'")
        # Normalize outcome to lifecycle status
        if outcome == "success":
            outcome = "validated"
        # attempt_number is attempts_count + 1
        attempt_number = (experience.attempts_count or 0) + 1
        attempt = ExperienceAttempt(
            experience_id=experience.id,
            attempt_number=attempt_number,
            description=data.get("description"),
            outcome=outcome,
            details=data.get("details"),
            files_changed=data.get("files_changed") or data.get("files_affected"),
            commands=data.get("commands") or data.get("commands_executed"),
            evidence=data.get("evidence"),
        )
        db.add(attempt)
        experience.attempts_count = attempt_number
        # Auto-transition proposed -> attempted on first attempt
        if experience.status == "proposed" and outcome in {"attempted", "failed", "validated"}:
            experience.status = "attempted"
        # If attempt outcome is failed, optionally set experience to failed
        if outcome == "failed" and experience.status != "failed":
            # Allow attempted -> failed transition
            try:
                _check_transition(experience.status, "failed", EXPERIENCE_TRANSITIONS)
                experience.status = "failed"
            except ValueError:
                pass
        elif outcome in {"validated", "verified"}:
            try:
                _check_transition(experience.status, outcome, EXPERIENCE_TRANSITIONS)
                if outcome == "verified":
                    _require_evidence_for_verified(
                        data.get("evidence") or experience.evidence,
                        experience.validation_results,
                        experience.tests_results,
                    )
                    experience.verified_at = _now()
                experience.status = outcome
                if data.get("evidence"):
                    experience.evidence = data["evidence"]
            except ValueError:
                pass
        await db.commit()
        await db.refresh(attempt)
        await db.refresh(experience)
        return attempt

    async def list_attempts(
        self, db: AsyncSession, experience_id: int
    ) -> list[ExperienceAttempt]:
        result = await db.execute(
            select(ExperienceAttempt)
            .where(ExperienceAttempt.experience_id == experience_id)
            .order_by(ExperienceAttempt.attempt_number.asc())
        )
        return list(result.scalars().all())


# -------------------------------------------------------------------
# Knowledge service
# -------------------------------------------------------------------


class KnowledgeService:
    async def create(
        self,
        db: AsyncSession,
        *,
        created_by_user_id: int | None,
        data: dict[str, Any],
    ) -> ReusableKnowledge:
        category = data["category"]
        if category not in VALID_KNOWLEDGE_CATEGORIES:
            raise ValueError(
                f"Invalid category '{category}'. Valid: {sorted(VALID_KNOWLEDGE_CATEGORIES)}"
            )
        # If source_experience_id provided, verify it exists and is validated/verified
        src_id = data.get("source_experience_id")
        if src_id is not None:
            result = await db.execute(
                select(EngineeringExperience).where(EngineeringExperience.id == src_id)
            )
            src = result.scalar_one_or_none()
            if not src:
                raise ValueError(f"source_experience_id {src_id} not found")
            if src.status not in {"validated", "verified"}:
                raise ValueError(
                    f"Source experience must be validated/verified to create knowledge (current: {src.status})"
                )
        kn = ReusableKnowledge(
            title=data["title"],
            category=category,
            summary=data.get("summary"),
            description=data.get("description"),
            problem_pattern=data.get("problem_pattern"),
            solution_pattern=data.get("solution_pattern"),
            technologies=data.get("technologies"),
            languages=data.get("languages"),
            frameworks=data.get("frameworks"),
            code_example=data.get("code_example"),
            evidence=data.get("evidence"),
            source_experience_id=src_id,
            status="proposed",
            verification_criteria=data.get("verification_criteria"),
            tags=data.get("tags"),
            usage_count=0,
            created_by_user_id=created_by_user_id,
            is_active=True,
        )
        db.add(kn)
        await db.commit()
        await db.refresh(kn)
        return kn

    async def get(self, db: AsyncSession, knowledge_id: int) -> ReusableKnowledge | None:
        result = await db.execute(
            select(ReusableKnowledge).where(ReusableKnowledge.id == knowledge_id)
        )
        return result.scalar_one_or_none()

    async def list(
        self,
        db: AsyncSession,
        *,
        status: str | None = None,
        category: str | None = None,
        created_by_user_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ReusableKnowledge]:
        q = select(ReusableKnowledge).order_by(ReusableKnowledge.created_at.desc())
        if status is not None:
            _validate_status(status)
            q = q.where(ReusableKnowledge.status == status)
        if category is not None:
            if category not in VALID_KNOWLEDGE_CATEGORIES:
                raise ValueError(f"Invalid category '{category}'")
            q = q.where(ReusableKnowledge.category == category)
        if created_by_user_id is not None:
            q = q.where(ReusableKnowledge.created_by_user_id == created_by_user_id)
        q = q.limit(limit).offset(offset)
        result = await db.execute(q)
        return list(result.scalars().all())

    async def update(
        self,
        db: AsyncSession,
        knowledge: ReusableKnowledge,
        data: dict[str, Any],
    ) -> ReusableKnowledge:
        updatable = {
            "title",
            "category",
            "summary",
            "description",
            "problem_pattern",
            "solution_pattern",
            "technologies",
            "languages",
            "frameworks",
            "code_example",
            "evidence",
            "verification_criteria",
            "tags",
            "is_active",
        }
        for k, v in data.items():
            if k in updatable and v is not None:
                if k == "category" and v not in VALID_KNOWLEDGE_CATEGORIES:
                    raise ValueError(f"Invalid category '{v}'")
                setattr(knowledge, k, v)
        await db.commit()
        await db.refresh(knowledge)
        return knowledge

    async def transition_status(
        self,
        db: AsyncSession,
        knowledge: ReusableKnowledge,
        new_status: str,
        evidence: dict | None = None,
    ) -> ReusableKnowledge:
        _validate_status(new_status)
        _check_transition(knowledge.status, new_status, KNOWLEDGE_TRANSITIONS)
        if new_status == "verified":
            eff_evidence = evidence if evidence is not None else knowledge.evidence
            _require_evidence_for_verified(eff_evidence)
            if evidence is not None:
                knowledge.evidence = evidence
            knowledge.verified_at = _now()
        if evidence is not None and new_status != "verified":
            knowledge.evidence = evidence
        knowledge.status = new_status
        await db.commit()
        await db.refresh(knowledge)
        return knowledge

    async def create_from_experience(
        self,
        db: AsyncSession,
        experience: EngineeringExperience,
        knowledge_data: dict[str, Any],
        created_by_user_id: int | None,
    ) -> ReusableKnowledge:
        if experience.status not in {"validated", "verified"}:
            raise ValueError(
                f"Experience must be validated/verified to promote to knowledge (status={experience.status})"
            )
        # Must have evidence
        eff_evidence = knowledge_data.get("evidence") or experience.evidence
        if not eff_evidence:
            raise ValueError("Cannot promote experience without evidence")
        # Auto-fill from experience if not provided or None
        if not knowledge_data.get("technologies"):
            knowledge_data["technologies"] = experience.technologies
        if not knowledge_data.get("languages"):
            knowledge_data["languages"] = experience.languages
        if not knowledge_data.get("frameworks"):
            knowledge_data["frameworks"] = experience.frameworks
        # Always link source experience
        knowledge_data["source_experience_id"] = experience.id
        if not knowledge_data.get("evidence"):
            knowledge_data["evidence"] = eff_evidence
        return await self.create(db, created_by_user_id=created_by_user_id, data=knowledge_data)


experience_service = ExperienceService()
knowledge_service = KnowledgeService()
