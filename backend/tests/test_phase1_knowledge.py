"""Phase 1 — Persistent Engineering Knowledge tests.

Covers:
- Creating experiences
- Recording attempts (success/failed)
- Status transitions with evidence validation
- Creating reusable knowledge
- Promoting experience → knowledge
- API access
- Agent integration
"""

import asyncio
import uuid
from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import AsyncSessionLocal, engine
from app.database.models import EngineeringExperience, ReusableKnowledge
from app.knowledge.service import experience_service, knowledge_service
from app.main import app
from app.security.password import hash_password
from app.database.models import User


# -------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------


async def create_test_user(db: AsyncSession) -> User:
    email = f"phase1_{uuid.uuid4().hex[:8]}@test.com"
    username = f"phase1_{uuid.uuid4().hex[:6]}"
    user = User(email=email, username=username, password_hash=hash_password("TestPass123!"), email_verified=True, email_verified_at=datetime.now(timezone.utc))
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def get_auth_token(email: str, password: str = "TestPass123!") -> str:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post("/auth/login", data={"username": email, "password": password})
        assert resp.status_code == 200, resp.text
        return resp.json()["access_token"]


# -------------------------------------------------------------------
# Service — Experience
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_experience_persistence():
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        user = await create_test_user(db)
        exp = await experience_service.create(
            db,
            user_id=user.id,
            data={
                "title": "Fix login bug",
                "description": "Login fails on invalid password",
                "project_name": "myapp",
                "task_type": "bug_fix",
                "technologies": ["fastapi", "postgres"],
                "languages": ["python"],
            },
        )
        assert exp.id is not None
        assert exp.status == "proposed"
        assert exp.attempts_count == 0
        assert exp.title == "Fix login bug"
        # Verify persistence
        fetched = await experience_service.get(db, exp.id)
        assert fetched is not None
        assert fetched.title == exp.title
        # Cleanup
        await db.delete(fetched)
        await db.delete(user)
        await db.commit()


@pytest.mark.asyncio
async def test_experience_status_transitions():
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        user = await create_test_user(db)
        exp = await experience_service.create(
            db, user_id=user.id, data={"title": "Transition test"}
        )
        # proposed -> attempted (valid)
        exp = await experience_service.transition_status(db, exp, "attempted")
        assert exp.status == "attempted"
        # attempted -> validated
        exp = await experience_service.transition_status(db, exp, "validated")
        assert exp.status == "validated"
        # validated -> verified requires evidence
        with pytest.raises(ValueError, match="evidence"):
            await experience_service.transition_status(db, exp, "verified")
        exp = await experience_service.transition_status(
            db, exp, "verified", evidence={"tests": "passed", "build": "ok"}
        )
        assert exp.status == "verified"
        assert exp.verified_at is not None
        # verified -> rejected allowed
        exp = await experience_service.transition_status(db, exp, "rejected")
        assert exp.status == "rejected"
        # rejected -> proposed allowed
        exp = await experience_service.transition_status(db, exp, "proposed")
        assert exp.status == "proposed"
        # invalid: proposed -> verified without evidence should fail (we tested via validated, but try direct)
        exp2 = await experience_service.create(
            db, user_id=user.id, data={"title": "Invalid direct verified"}
        )
        with pytest.raises(ValueError, match="evidence"):
            await experience_service.transition_status(db, exp2, "verified")
        # invalid transition: verified -> proposed should fail
        exp3 = await experience_service.create(
            db, user_id=user.id, data={"title": "Verify then bad transition"}
        )
        exp3 = await experience_service.transition_status(
            db, exp3, "verified", evidence={"ok": True}
        )
        with pytest.raises(ValueError, match="Invalid transition"):
            await experience_service.transition_status(db, exp3, "proposed")
        # Cleanup
        for e in [exp, exp2, exp3]:
            await db.delete(e)
        await db.delete(user)
        await db.commit()


@pytest.mark.asyncio
async def test_record_successful_and_failed_attempts():
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        user = await create_test_user(db)
        exp = await experience_service.create(
            db, user_id=user.id, data={"title": "Attempt tracking"}
        )
        assert exp.attempts_count == 0
        # First attempt — success (validated)
        attempt1 = await experience_service.record_attempt(
            db, exp, {"description": "First try", "outcome": "success", "evidence": {"log": "ok"}}
        )
        assert attempt1.attempt_number == 1
        assert attempt1.outcome == "validated"
        # Refresh exp
        exp = await experience_service.get(db, exp.id)
        assert exp.attempts_count == 1
        assert exp.status == "attempted" or exp.status == "validated"  # first success from proposed -> attempted then to validated
        # Second attempt — failed
        attempt2 = await experience_service.record_attempt(
            db, exp, {"description": "Second try failed", "outcome": "failed"}
        )
        assert attempt2.attempt_number == 2
        assert attempt2.outcome == "failed"
        exp = await experience_service.get(db, exp.id)
        assert exp.attempts_count == 2
        # Check list_attempts
        attempts = await experience_service.list_attempts(db, exp.id)
        assert len(attempts) == 2
        # Cleanup
        for a in attempts:
            await db.delete(a)
        await db.delete(exp)
        await db.delete(user)
        await db.commit()


@pytest.mark.asyncio
async def test_experience_list_filtering():
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        user = await create_test_user(db)
        exp1 = await experience_service.create(
            db, user_id=user.id, data={"title": "E1", "project_name": "projA"}
        )
        exp2 = await experience_service.create(
            db, user_id=user.id, data={"title": "E2", "project_name": "projB"}
        )
        # Transition one to validated with evidence
        exp1 = await experience_service.transition_status(
            db, exp1, "validated", evidence={"note": "val"}
        )
        # Actually validated transition doesn't require evidence per our code (only verified does), but we pass
        # Filter by project_name
        lst = await experience_service.list(db, user_id=user.id, project_name="projA")
        assert len(lst) == 1
        assert lst[0].id == exp1.id
        lst2 = await experience_service.list(db, user_id=user.id, status="proposed")
        # exp2 is still proposed
        assert any(x.id == exp2.id for x in lst2)
        # Cleanup
        await db.delete(exp1)
        await db.delete(exp2)
        await db.delete(user)
        await db.commit()


# -------------------------------------------------------------------
# Service — Knowledge
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_reusable_knowledge():
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        user = await create_test_user(db)
        kn = await knowledge_service.create(
            db,
            created_by_user_id=user.id,
            data={
                "title": "FastAPI dependency injection pattern",
                "category": "pattern",
                "summary": "Use Depends for auth",
                "description": "Reusable pattern for auth",
                "technologies": ["fastapi"],
            },
        )
        assert kn.id is not None
        assert kn.status == "proposed"
        assert kn.category == "pattern"
        assert kn.is_active is True
        # Transition to validated
        kn = await knowledge_service.transition_status(db, kn, "validated")
        assert kn.status == "validated"
        # Verified without evidence should fail
        with pytest.raises(ValueError, match="evidence"):
            await knowledge_service.transition_status(db, kn, "verified")
        kn = await knowledge_service.transition_status(
            db, kn, "verified", evidence={"tests": "passed"}
        )
        assert kn.status == "verified"
        assert kn.verified_at is not None
        # Invalid category
        with pytest.raises(ValueError, match="Invalid category"):
            await knowledge_service.create(
                db,
                created_by_user_id=user.id,
                data={"title": "Bad", "category": "invalid_cat"},
            )
        # Cleanup
        await db.delete(kn)
        await db.delete(user)
        await db.commit()


@pytest.mark.asyncio
async def test_create_knowledge_from_experience():
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        user = await create_test_user(db)
        exp = await experience_service.create(
            db, user_id=user.id, data={"title": "Source exp", "evidence": {"note": "done"}}
        )
        # Not validated yet -> should fail
        with pytest.raises(ValueError, match="validated/verified"):
            await knowledge_service.create_from_experience(
                db, exp, {"title": "Knowledge from exp", "category": "bug_fix"}, user.id
            )
        # Validate exp
        exp = await experience_service.transition_status(db, exp, "validated")
        # Now promote without explicit evidence (should use exp evidence)
        kn = await knowledge_service.create_from_experience(
            db, exp, {"title": "Knowledge from exp", "category": "bug_fix"}, user.id
        )
        assert kn.source_experience_id == exp.id
        assert kn.status == "proposed"
        # Cleanup
        await db.delete(kn)
        await db.delete(exp)
        await db.delete(user)
        await db.commit()


@pytest.mark.asyncio
async def test_knowledge_evidence_validation():
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        user = await create_test_user(db)
        kn = await knowledge_service.create(
            db,
            created_by_user_id=user.id,
            data={"title": "Evidence test", "category": "other"},
        )
        # proposed -> verified directly should require evidence (our map allows but evidence check fails)
        with pytest.raises(ValueError, match="evidence"):
            await knowledge_service.transition_status(db, kn, "verified")
        # with evidence succeeds
        kn = await knowledge_service.transition_status(
            db, kn, "verified", evidence={"validation": "tests passed"}
        )
        assert kn.status == "verified"
        # verified -> attempted should fail (not allowed)
        with pytest.raises(ValueError, match="Invalid transition"):
            await knowledge_service.transition_status(db, kn, "attempted")
        await db.delete(kn)
        await db.delete(user)
        await db.commit()


# -------------------------------------------------------------------
# API — Experiences
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_api_experiences_crud():
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        user = await create_test_user(db)
        token = await get_auth_token(user.email)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"Authorization": f"Bearer {token}"}
            # Create
            resp = await client.post(
                "/experiences/",
                json={"title": "API exp", "description": "via API", "project_name": "api_proj"},
                headers=headers,
            )
            assert resp.status_code == 201, resp.text
            exp_id = resp.json()["id"]
            assert resp.json()["status"] == "proposed"
            # List
            resp = await client.get("/experiences/", headers=headers)
            assert resp.status_code == 200
            assert any(x["id"] == exp_id for x in resp.json())
            # Get
            resp = await client.get(f"/experiences/{exp_id}", headers=headers)
            assert resp.status_code == 200
            assert resp.json()["title"] == "API exp"
            # Update
            resp = await client.patch(
                f"/experiences/{exp_id}", json={"description": "updated"}, headers=headers
            )
            assert resp.status_code == 200
            assert resp.json()["description"] == "updated"
            # Transition status
            resp = await client.post(
                f"/experiences/{exp_id}/status", json={"status": "attempted"}, headers=headers
            )
            assert resp.status_code == 200
            assert resp.json()["status"] == "attempted"
            # Record attempt (attempted outcome keeps status as attempted, not failed)
            resp = await client.post(
                f"/experiences/{exp_id}/attempts",
                json={"description": "api attempt", "outcome": "attempted"},
                headers=headers,
            )
            assert resp.status_code == 201, resp.text
            assert resp.json()["attempt_number"] == 1
            # List attempts
            resp = await client.get(f"/experiences/{exp_id}/attempts", headers=headers)
            assert resp.status_code == 200
            assert len(resp.json()) == 1
            # Invalid transition should 400 (attempted -> verified without evidence)
            resp = await client.post(
                f"/experiences/{exp_id}/status",
                json={"status": "verified"},
                headers=headers,
            )
            assert resp.status_code == 400
            # With evidence should succeed (attempted -> verified allowed in our map)
            resp = await client.post(
                f"/experiences/{exp_id}/status",
                json={"status": "verified", "evidence": {"tests": "ok"}},
                headers=headers,
            )
            assert resp.status_code == 200
            assert resp.json()["status"] == "verified"
        # Cleanup via service (direct DB)
        # Need fresh session to delete
        async with AsyncSessionLocal() as db2:
            # Delete attempts and exp
            result = await db2.execute(
                select(EngineeringExperience).where(EngineeringExperience.id == exp_id)
            )
            exp = result.scalar_one_or_none()
            if exp:
                atts_result = await db2.execute(
                    select(EngineeringExperience).where(EngineeringExperience.id == exp_id)
                )
                # Actually delete attempts via query
                from app.database.models import ExperienceAttempt

                att_res = await db2.execute(
                    select(ExperienceAttempt).where(ExperienceAttempt.experience_id == exp_id)
                )
                for a in att_res.scalars().all():
                    await db2.delete(a)
                await db2.delete(exp)
                await db2.commit()
            # Delete user
            u_res = await db2.execute(select(User).where(User.id == user.id))
            u = u_res.scalar_one_or_none()
            if u:
                await db2.delete(u)
                await db2.commit()


@pytest.mark.asyncio
async def test_api_knowledge_crud():
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        user = await create_test_user(db)
        token = await get_auth_token(user.email)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"Authorization": f"Bearer {token}"}
            # Create knowledge
            resp = await client.post(
                "/knowledge/",
                json={"title": "API knowledge", "category": "pattern", "summary": "api test"},
                headers=headers,
            )
            assert resp.status_code == 201, resp.text
            kn_id = resp.json()["id"]
            # List
            resp = await client.get("/knowledge/", headers=headers)
            assert resp.status_code == 200
            # Get
            resp = await client.get(f"/knowledge/{kn_id}", headers=headers)
            assert resp.status_code == 200
            # Update
            resp = await client.patch(
                f"/knowledge/{kn_id}", json={"description": "updated desc"}, headers=headers
            )
            assert resp.status_code == 200
            # Transition to validated
            resp = await client.post(
                f"/knowledge/{kn_id}/status", json={"status": "validated"}, headers=headers
            )
            assert resp.status_code == 200
            assert resp.json()["status"] == "validated"
            # Verify without evidence should fail
            resp = await client.post(
                f"/knowledge/{kn_id}/status", json={"status": "verified"}, headers=headers
            )
            assert resp.status_code == 400
            # With evidence succeed
            resp = await client.post(
                f"/knowledge/{kn_id}/status",
                json={"status": "verified", "evidence": {"tests": "passed"}},
                headers=headers,
            )
            assert resp.status_code == 200
            assert resp.json()["status"] == "verified"
        # Cleanup
        async with AsyncSessionLocal() as db2:
            res = await db2.execute(select(ReusableKnowledge).where(ReusableKnowledge.id == kn_id))
            kn = res.scalar_one_or_none()
            if kn:
                await db2.delete(kn)
                await db2.commit()
            u_res = await db2.execute(select(User).where(User.id == user.id))
            u = u_res.scalar_one_or_none()
            if u:
                await db2.delete(u)
                await db2.commit()


@pytest.mark.asyncio
async def test_api_knowledge_from_experience():
    await engine.dispose()
    async with AsyncSessionLocal() as db:
        user = await create_test_user(db)
        token = await get_auth_token(user.email)
        # Create experience via API
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            headers = {"Authorization": f"Bearer {token}"}
            resp = await client.post(
                "/experiences/",
                json={"title": "Source for promotion", "evidence": {"note": "done"}},
                headers=headers,
            )
            assert resp.status_code == 201
            exp_id = resp.json()["id"]
            # Promote should fail while proposed
            resp = await client.post(
                f"/knowledge/from-experience/{exp_id}",
                json={"title": "Promoted", "category": "bug_fix"},
                headers=headers,
            )
            assert resp.status_code == 400
            # Validate experience
            resp = await client.post(
                f"/experiences/{exp_id}/status", json={"status": "validated"}, headers=headers
            )
            assert resp.status_code == 200
            # Now promote should succeed
            resp = await client.post(
                f"/knowledge/from-experience/{exp_id}",
                json={"title": "Promoted", "category": "bug_fix"},
                headers=headers,
            )
            assert resp.status_code == 201, resp.text
            kn_id = resp.json()["id"]
            assert resp.json()["source_experience_id"] == exp_id
        # Cleanup
        async with AsyncSessionLocal() as db2:
            for model, mid in [(ReusableKnowledge, kn_id), (EngineeringExperience, exp_id)]:
                res = await db2.execute(select(model).where(model.id == mid))
                obj = res.scalar_one_or_none()
                if obj:
                    # For experience, delete attempts if any
                    if model == EngineeringExperience:
                        from app.database.models import ExperienceAttempt

                        att_res = await db2.execute(
                            select(ExperienceAttempt).where(ExperienceAttempt.experience_id == mid)
                        )
                        for a in att_res.scalars().all():
                            await db2.delete(a)
                    await db2.delete(obj)
                    await db2.commit()
            u_res = await db2.execute(select(User).where(User.id == user.id))
            u = u_res.scalar_one_or_none()
            if u:
                await db2.delete(u)
                await db2.commit()


# -------------------------------------------------------------------
# Agent integration
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_agent_executor_records_experience(monkeypatch):
    """AgentExecutor should record experience when user_id/db provided."""
    await engine.dispose()
    from pathlib import Path

    from app.ai.agent.executor import AgentExecutor
    from app.ai.agent.router import Intent
    from app.ai.investigation.models import InvestigationEvidence, InvestigationResult

    class FakeToolResult:
        def __init__(self, success=True, data=None, error=None):
            self.success = success
            self.data = data
            self.error = error

    class FakeToolExecutor:
        async def execute(self, tool_name, **kwargs):
            return FakeToolResult(success=True, data={"success": True, "context": {"languages": ["python"]}})

    class FakeProjectTool:
        root = Path(".")

    class FakePlanner:
        def __init__(self, root):
            self.root = root

        def plan(self, project_context, objective):
            return {
                "success": True,
                "plan": {"project_root": str(self.root), "objective": objective, "priority": "low", "step_count": 0, "steps": [], "warnings": []},
                "findings": [],
            }

    class FakeInvestigationEngine:
        def __init__(self, root):
            self.root = root

        async def investigate_all(self, findings):
            return []

    class FakeAIProvider:
        async def generate(self, prompt):
            return "Mocked analysis result for " + prompt[:20]

    class FakeAIService:
        def __init__(self):
            self.provider = FakeAIProvider()

    import app.ai.agent.executor as exec_mod

    monkeypatch.setattr(exec_mod, "project_tool", FakeProjectTool())
    monkeypatch.setattr(exec_mod, "tool_executor", FakeToolExecutor())
    monkeypatch.setattr(exec_mod, "EngineeringPlanner", FakePlanner)
    monkeypatch.setattr(exec_mod, "InvestigationEngine", FakeInvestigationEngine)
    monkeypatch.setattr(exec_mod, "ai_service", FakeAIService())

    async with AsyncSessionLocal() as db:
        user = await create_test_user(db)
        executor = AgentExecutor()
        result = await executor.execute(
            Intent.PROJECT_ANALYSIS,
            "Analyze test project",
            user_id=user.id,
            db=db,
        )
        assert "Mocked analysis" in result
        exps = await experience_service.list(db, user_id=user.id)
        found = [e for e in exps if "Analyze test project" in e.title]
        assert len(found) >= 1
        exp = found[0]
        assert exp.task_type == "investigation"
        assert exp.status == "proposed"
        assert exp.evidence is not None
        await db.delete(exp)
        await db.delete(user)
        await db.commit()


@pytest.mark.asyncio
async def test_agent_executor_no_recording_without_db(monkeypatch):
    """Without db/user_id, executor should not attempt to record and should not fail."""
    await engine.dispose()
    from pathlib import Path

    from app.ai.agent.executor import AgentExecutor
    from app.ai.agent.router import Intent

    class FakeToolResult:
        def __init__(self, success=True, data=None, error=None):
            self.success = success
            self.data = data
            self.error = error

    class FakeToolExecutor:
        async def execute(self, tool_name, **kwargs):
            return FakeToolResult(success=True, data={"success": True, "context": {"languages": ["python"]}})

    class FakeProjectTool:
        root = Path(".")

    class FakePlanner:
        def __init__(self, root):
            self.root = root

        def plan(self, project_context, objective):
            return {
                "success": True,
                "plan": {"project_root": str(self.root), "objective": objective, "priority": "low", "step_count": 0, "steps": [], "warnings": []},
                "findings": [],
            }

    class FakeInvestigationEngine:
        def __init__(self, root):
            self.root = root

        async def investigate_all(self, findings):
            return []

    class FakeAIProvider:
        async def generate(self, prompt):
            return "Analysis without DB"

    class FakeAIService:
        def __init__(self):
            self.provider = FakeAIProvider()

    import app.ai.agent.executor as exec_mod

    monkeypatch.setattr(exec_mod, "project_tool", FakeProjectTool())
    monkeypatch.setattr(exec_mod, "tool_executor", FakeToolExecutor())
    monkeypatch.setattr(exec_mod, "EngineeringPlanner", FakePlanner)
    monkeypatch.setattr(exec_mod, "InvestigationEngine", FakeInvestigationEngine)
    monkeypatch.setattr(exec_mod, "ai_service", FakeAIService())

    executor = AgentExecutor()
    result = await executor.execute(Intent.PROJECT_ANALYSIS, "Analyze without DB")
    assert "Analysis without DB" in result
