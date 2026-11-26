"""DevActive Code Analyzer API tests.

Covers POST /analyzer/analyze against the real app with a real
database user and login token:
- authentication required
- empty input and oversized code rejected
- successful analysis via the configured provider
- provider failure and empty output handled safely

The AI provider is mocked in every test (monkeypatch): no real
external AI request is ever made.
"""

import uuid
from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.ai.providers.base import AIProvider
from app.ai.service import ai_service
from app.database.connection import AsyncSessionLocal
from app.database.models import AnalyzerSession, User
from app.main import app
from app.security.password import hash_password
from sqlalchemy.ext.asyncio import AsyncSession


class FakeSuccessProvider(AIProvider):
    """Captures the prompt and returns fixed analysis text."""

    def __init__(self, analysis_text: str = "No bugs found."):
        self.analysis_text = analysis_text
        self.prompts: list[str] = []
        self.calls = 0

    async def generate(self, prompt: str) -> str:
        self.calls += 1
        self.prompts.append(prompt)
        return self.analysis_text


class FakeFailingProvider(AIProvider):
    """Simulates a provider-side error."""

    def __init__(self):
        self.calls = 0

    async def generate(self, prompt: str) -> str:
        self.calls += 1
        raise RuntimeError("provider exploded")


class FakeEmptyProvider(AIProvider):
    """Simulates a provider returning no usable text."""

    def __init__(self):
        self.calls = 0

    async def generate(self, prompt: str) -> str:
        self.calls += 1
        return "   "


class FakeGeminiProvider(AIProvider):
    """Stands in for the real Gemini provider (class-name identity)."""

    async def generate(self, prompt: str) -> str:
        return "Gemini analysis."


class FakeBasetenProvider(AIProvider):
    """Stands in for the real Baseten provider (instance model)."""

    def __init__(self):
        self.model = "meta-models/muse-spark-open-1026"

    async def generate(self, prompt: str) -> str:
        return "Baseten analysis."


async def create_test_user(password: str = "TestPass123!") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"analyzer_{uuid.uuid4().hex[:8]}@test.com",
            username=f"analyzer_{uuid.uuid4().hex[:6]}",
            password_hash=hash_password(password),
            email_verified=True,
            email_verified_at=datetime.now(timezone.utc),
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user


async def delete_test_user(user_id: int) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(
            text("DELETE FROM users WHERE id = :uid"), {"uid": user_id}
        )
        await db.commit()


async def get_auth_token(email: str, password: str = "TestPass123!") -> str:
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/auth/login", data={"username": email, "password": password}
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["access_token"]


def auth_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def valid_payload(**overrides) -> dict:
    payload = {
        "code": "def add(a, b):\n    return a + b\n",
        "language": "python",
        "instruction": "Review this code for bugs.",
    }
    payload.update(overrides)
    return payload


def install_provider(monkeypatch, provider: AIProvider):
    """Mock the provider and prove the chat pipeline is not used."""
    monkeypatch.setattr(ai_service, "provider", provider)

    async def _must_not_run(*args, **kwargs):
        raise AssertionError(
            "ai_service.generate_response must not be used by /analyzer/analyze"
        )

    monkeypatch.setattr(ai_service, "generate_response", _must_not_run)


async def post_analyze(token: str | None, payload: dict):
    transport = ASGITransport(app=app)
    headers = auth_headers(token) if token else {}
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        return await client.post(
            "/analyzer/analyze", json=payload, headers=headers
        )


@pytest.mark.asyncio(loop_scope="module")
async def test_analyze_requires_authentication(monkeypatch):
    install_provider(monkeypatch, FakeSuccessProvider())
    resp = await post_analyze(None, valid_payload())
    assert resp.status_code == 401


@pytest.mark.asyncio(loop_scope="module")
async def test_analyze_rejects_empty_code(monkeypatch):
    install_provider(monkeypatch, FakeSuccessProvider())
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        resp = await post_analyze(token, valid_payload(code="   "))
        assert resp.status_code == 422
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio(loop_scope="module")
async def test_analyze_rejects_empty_language(monkeypatch):
    install_provider(monkeypatch, FakeSuccessProvider())
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        resp = await post_analyze(token, valid_payload(language="  "))
        assert resp.status_code == 422
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio(loop_scope="module")
async def test_analyze_rejects_empty_instruction(monkeypatch):
    install_provider(monkeypatch, FakeSuccessProvider())
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        resp = await post_analyze(token, valid_payload(instruction=" "))
        assert resp.status_code == 422
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio(loop_scope="module")
async def test_analyze_rejects_oversized_code(monkeypatch):
    install_provider(monkeypatch, FakeSuccessProvider())
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        big_code = "x = 1\n" * 3000  # well over 12,000 characters
        assert len(big_code) > 12000
        resp = await post_analyze(token, valid_payload(code=big_code))
        assert resp.status_code == 422
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio(loop_scope="module")
async def test_analyze_success(monkeypatch):
    provider = FakeSuccessProvider("Looks good: no issues found.")
    install_provider(monkeypatch, provider)
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        resp = await post_analyze(token, valid_payload())
    finally:
        await delete_test_user(user.id)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["analysis_text"] == "Looks good: no issues found."
    assert isinstance(body["provider"], str) and body["provider"]
    assert isinstance(body["model_name"], str) and body["model_name"]
    assert isinstance(body["latency_ms"], int) and body["latency_ms"] >= 0

    # Exactly one direct provider call carrying the submitted material.
    assert provider.calls == 1
    prompt = provider.prompts[0]
    assert "def add" in prompt
    assert "python" in prompt
    assert "Review this code for bugs." in prompt


@pytest.mark.asyncio(loop_scope="module")
async def test_analyze_gemini_identity(monkeypatch):
    install_provider(monkeypatch, FakeGeminiProvider())
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        resp = await post_analyze(token, valid_payload())
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["provider"] == "gemini"
        assert body["model_name"] == "gemini-3.5-flash-lite"
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio(loop_scope="module")
async def test_analyze_baseten_identity(monkeypatch):
    install_provider(monkeypatch, FakeBasetenProvider())
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        resp = await post_analyze(token, valid_payload())
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["provider"] == "baseten"
        assert body["model_name"] == "meta-models/muse-spark-open-1026"
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio(loop_scope="module")
async def test_analyze_provider_failure_is_safe(monkeypatch):
    install_provider(monkeypatch, FakeFailingProvider())
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        resp = await post_analyze(token, valid_payload())
        assert resp.status_code == 502
        assert "failed" in resp.json()["detail"].lower()
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio(loop_scope="module")
async def test_analyze_empty_output_is_safe(monkeypatch):
    install_provider(monkeypatch, FakeEmptyProvider())
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        resp = await post_analyze(token, valid_payload())
        assert resp.status_code == 502
    finally:
        await delete_test_user(user.id)


async def post_assist(token: str | None, payload: dict):
    transport = ASGITransport(app=app)
    headers = auth_headers(token) if token else {}
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        return await client.post(
            "/analyzer/assist", json=payload, headers=headers
        )


def valid_assist_payload(**overrides) -> dict:
    payload = {
        "code": "def add(a, b):\n    return a + b\n",
        "language": "python",
        "analysis_text": "The function looks correct.",
        "instruction": "Correct this finding.",
    }
    payload.update(overrides)
    return payload


@pytest.mark.asyncio(loop_scope="module")
async def test_assist_requires_authentication(monkeypatch):
    install_provider(monkeypatch, FakeSuccessProvider())
    resp = await post_assist(None, valid_assist_payload())
    assert resp.status_code == 401


@pytest.mark.asyncio(loop_scope="module")
async def test_assist_rejects_empty_code(monkeypatch):
    install_provider(monkeypatch, FakeSuccessProvider())
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        resp = await post_assist(token, valid_assist_payload(code="   "))
        assert resp.status_code == 422
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio(loop_scope="module")
async def test_assist_rejects_empty_analysis(monkeypatch):
    install_provider(monkeypatch, FakeSuccessProvider())
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        resp = await post_assist(
            token, valid_assist_payload(analysis_text="   ")
        )
        assert resp.status_code == 422
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio(loop_scope="module")
async def test_assist_rejects_empty_instruction(monkeypatch):
    install_provider(monkeypatch, FakeSuccessProvider())
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        resp = await post_assist(
            token, valid_assist_payload(instruction=" ")
        )
        assert resp.status_code == 422
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio(loop_scope="module")
async def test_assist_success(monkeypatch):
    provider = FakeSuccessProvider(
        "Proposed fix: use `return a + b` with input validation."
    )
    install_provider(monkeypatch, provider)
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        resp = await post_assist(token, valid_assist_payload())
    finally:
        await delete_test_user(user.id)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["assistance_text"] == (
        "Proposed fix: use `return a + b` with input validation."
    )
    assert isinstance(body["provider"], str) and body["provider"]
    assert isinstance(body["model_name"], str) and body["model_name"]
    assert isinstance(body["latency_ms"], int) and body["latency_ms"] >= 0

    # Exactly one direct provider call carrying the submitted material.
    assert provider.calls == 1
    prompt = provider.prompts[0]
    assert "def add" in prompt
    assert "python" in prompt
    assert "Correct this finding." in prompt
    assert "Previous analysis" in prompt
    # The assist prompt must mention that changes are proposed, not applied.
    assert "proposed correction" in prompt.lower()
    assert "project files" in prompt.lower()


@pytest.mark.asyncio(loop_scope="module")
async def test_assist_does_not_use_orchestrator(monkeypatch):
    """Prove the assist endpoint does not route through generate_response."""
    install_provider(monkeypatch, FakeSuccessProvider())

    orchestrator_calls = 0

    async def _must_not_run(*args, **kwargs):
        nonlocal orchestrator_calls
        orchestrator_calls += 1
        raise AssertionError(
            "ai_service.generate_response must not be used by /analyzer/assist"
        )

    monkeypatch.setattr(ai_service, "generate_response", _must_not_run)
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        resp = await post_assist(token, valid_assist_payload())
    finally:
        await delete_test_user(user.id)

    assert resp.status_code == 200
    assert orchestrator_calls == 0


@pytest.mark.asyncio(loop_scope="module")
async def test_assist_provider_failure_is_safe(monkeypatch):
    install_provider(monkeypatch, FakeFailingProvider())
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        resp = await post_assist(token, valid_assist_payload())
        assert resp.status_code == 502
        assert "failed" in resp.json()["detail"].lower()
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio(loop_scope="module")
async def test_assist_empty_output_is_safe(monkeypatch):
    install_provider(monkeypatch, FakeEmptyProvider())
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        resp = await post_assist(token, valid_assist_payload())
        assert resp.status_code == 502
    finally:
        await delete_test_user(user.id)


async def create_analyzer_session(user_id: int, db) -> int:
    session = AnalyzerSession(
        user_id=user_id,
        engine="backend",
        title="Test session",
        code="def foo(): pass",
        language="python",
        instruction="Review this.",
        result="No issues found.",
        provider="test",
        model_name="test-model",
        latency_ms=10,
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session.id


async def post_assist_with_parent(token: str | None, parent_session_id: int | None):
    payload = valid_assist_payload()
    if parent_session_id is not None:
        payload["parent_session_id"] = parent_session_id
    transport = ASGITransport(app=app)
    headers = auth_headers(token) if token else {}
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        return await client.post(
            "/analyzer/assist", json=payload, headers=headers
        )


async def get_session(session_id: int, token: str | None):
    transport = ASGITransport(app=app)
    headers = auth_headers(token) if token else {}
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        return await client.get(
            f"/analyzer/sessions/{session_id}", headers=headers
        )


@pytest.mark.asyncio(loop_scope="module")
async def test_assist_rejects_foreign_parent_session(monkeypatch):
    install_provider(monkeypatch, FakeSuccessProvider())
    owner = await create_test_user()
    try:
        owner_token = await get_auth_token(owner.email)
        async with AsyncSessionLocal() as db:
            parent_id = await create_analyzer_session(owner.id, db)
        attacker = await create_test_user()
        try:
            attacker_token = await get_auth_token(attacker.email)
            resp = await post_assist_with_parent(attacker_token, parent_id)
            assert resp.status_code == 404, resp.text
        finally:
            await delete_test_user(attacker.id)
    finally:
        await delete_test_user(owner.id)


@pytest.mark.asyncio(loop_scope="module")
async def test_assist_rejects_nonexistent_parent_session(monkeypatch):
    install_provider(monkeypatch, FakeSuccessProvider())
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        resp = await post_assist_with_parent(token, 999999)
        assert resp.status_code == 404, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio(loop_scope="module")
async def test_assist_allows_same_user_parent_session(monkeypatch):
    install_provider(monkeypatch, FakeSuccessProvider())
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        async with AsyncSessionLocal() as db:
            parent_id = await create_analyzer_session(user.id, db)
        resp = await post_assist_with_parent(token, parent_id)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["assistance_text"] == "No bugs found."
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio(loop_scope="module")
async def test_assist_persistence_failure_returns_error(monkeypatch):
    install_provider(monkeypatch, FakeSuccessProvider())
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)

        original_commit = AsyncSession.commit
        call_count = 0

        async def _failing_commit(self):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise RuntimeError("database write failed")
            return await original_commit(self)

        monkeypatch.setattr(AsyncSession, "commit", _failing_commit)

        resp = await post_assist(token, valid_assist_payload())
        assert resp.status_code == 500, resp.text
        assert "saved" in resp.json()["detail"].lower()

        monkeypatch.undo()
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio(loop_scope="module")
async def test_analyze_persistence_failure_returns_error(monkeypatch):
    install_provider(monkeypatch, FakeSuccessProvider())
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)

        original_commit = AsyncSession.commit
        call_count = 0

        async def _failing_commit(self):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise RuntimeError("database write failed")
            return await original_commit(self)

        monkeypatch.setattr(AsyncSession, "commit", _failing_commit)

        resp = await post_analyze(token, valid_payload())
        assert resp.status_code == 500, resp.text
        assert "saved" in resp.json()["detail"].lower()

        monkeypatch.undo()
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio(loop_scope="module")
async def test_history_rejects_cross_user_access(monkeypatch):
    install_provider(monkeypatch, FakeSuccessProvider())
    owner = await create_test_user()
    try:
        owner_token = await get_auth_token(owner.email)
        async with AsyncSessionLocal() as db:
            session_id = await create_analyzer_session(owner.id, db)
        attacker = await create_test_user()
        try:
            attacker_token = await get_auth_token(attacker.email)
            resp = await get_session(session_id, attacker_token)
            assert resp.status_code == 404, resp.text
        finally:
            await delete_test_user(attacker.id)
    finally:
        await delete_test_user(owner.id)


@pytest.mark.asyncio(loop_scope="module")
async def test_history_allows_owner_access(monkeypatch):
    install_provider(monkeypatch, FakeSuccessProvider())
    user = await create_test_user()
    try:
        token = await get_auth_token(user.email)
        async with AsyncSessionLocal() as db:
            session_id = await create_analyzer_session(user.id, db)
        resp = await get_session(session_id, token)
        assert resp.status_code == 200, resp.text
        assert resp.json()["id"] == session_id
    finally:
        await delete_test_user(user.id)
