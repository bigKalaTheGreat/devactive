# Automated-Test Boundaries

## Normal runs make no external AI calls

`backend/tests/conftest.py` fits the shared `ai_service` singleton with
`BlockedAIProvider` for every ordinary test. Any code path that reaches
`provider.generate()` without installing its own fake fails loudly
instead of contacting Baseten, Ollama, Gemini, or any future provider.
Existing tests install fakes via `monkeypatch`, which override the
guard after fixtures run.

Ordinary suite (no credits consumed):

```bash
cd backend && PYTHONPATH=. python3 -m pytest
```

## Opt-in live provider tests

Deliberate live-provider tests use `@pytest.mark.integration`. They are
deselected from ordinary runs and execute only under:

```bash
cd backend && PYTHONPATH=. python3 -m pytest -m integration
```

Running those tests may consume API credits. They must fail clearly
when provider configuration is unavailable and must never silently
fall back to a real provider during normal tests.

## Auth rate-limit isolation

All HTTP tests share httpx's ASGI transport default client
(`127.0.0.1`), so they previously drew from a single PostgreSQL
hourly bucket (30/hour) and late-running tests failed with HTTP 429
depending on execution order. The conftest fixture maps that
transport-default IP to a unique per-test value. Direct-call tests
with crafted IPs and all production behavior are unchanged.
Production rate limiting is not modified in any way.
