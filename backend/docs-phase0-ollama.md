# DevActive Phase 0 — Local Ollama Reasoning

Phase 0 activates Ollama as DevActive's **primary local AI reasoning provider**.
Gemini and Baseten remain available as `AI_PROVIDER=gemini|baseten` but are no longer the default.

No database migrations, no RAG changes, no learning engine, and no Git pipeline changes are included in Phase 0.

---

## 1. Installation

### macOS / Linux

Install Ollama from https://ollama.com/download:

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

### Windows

Download the installer from https://ollama.com/download and run it.

### Verify

```bash
ollama --version
ollama serve
# In another terminal:
curl http://localhost:11434/api/tags
```

---

## 2. Model Setup

DevActive's default model is `llama3.1:8b` (`OLLAMA_MODEL` in `app/core/config.py:19` and `backend/.env.example`).

Pull it:

```bash
ollama pull llama3.1:8b
ollama list              # verify
ollama show llama3.1:8b  # model details
```

Recommended alternatives (any Ollama model works):

```bash
# Smaller / faster — good for development laptops
ollama pull llama3.2:3b
ollama pull qwen2.5-coder:7b   # strong for code
ollama pull mistral:7b

# Larger / stronger — needs more RAM/VRAM
ollama pull llama3.1:70b
ollama pull qwen2.5-coder:14b
```

Set the chosen model via environment:

```bash
export OLLAMA_MODEL=qwen2.5-coder:7b
# or in backend/.env:
# OLLAMA_MODEL=qwen2.5-coder:7b
```

Restart the backend after changing the model so `app/ai/service.py` picks up the new `LocalProvider` configuration.

---

## 3. Environment Variables

| Variable | Default | Description |
|---|---|---|
| `AI_PROVIDER` | `local` | Reasoning provider: `local` (Ollama), `gemini`, `baseten` |
| `OLLAMA_HOST` | `http://localhost:11434` | Ollama server URL (scheme + host + port) |
| `OLLAMA_MODEL` | `llama3.1:8b` | Model name as shown by `ollama list` |
| `OLLAMA_CONNECT_TIMEOUT` | `10.0` | Seconds to wait for connection |
| `OLLAMA_GENERATE_TIMEOUT` | `120.0` | Seconds to wait for generation |
| `OLLAMA_KEEP_ALIVE` | `5m` | Ollama keep-alive for loaded model |
| `BASETEN_API_KEY` | *(none)* | Baseten API key — set in `backend/.env`, never committed (see `backend/.env.example`) |
| `BASETEN_MODEL` | `meta-models/muse-spark-open-1026` | Baseten model (OpenAI-compatible) |
| `BASETEN_BASE_URL` | `https://inference.baseten.co/v1` | Baseten endpoint |
| `BASETEN_CONNECT_TIMEOUT` | `10.0` | Seconds to wait for Baseten connection |
| `BASETEN_GENERATE_TIMEOUT` | `90.0` | Seconds to wait for Baseten generation |
| `GEMINI_API_KEY` | *(none)* | Gemini API key — set in `backend/.env`, never committed |

Set in `backend/.env` or as process environment variables. `backend/app/core/config.py:4-59` reads them via `pydantic-settings` (`SettingsConfigDict(env_file=".env")`). Never commit `backend/.env` (git-ignored via `/.gitignore:9`).

Baseten configuration (added Phase 0 — external reasoning):
- Defaults are pre-wired to `https://inference.baseten.co/v1` and `meta-models/muse-spark-open-1026` per request.
- All credentials are loaded securely from `backend/.env` via `settings.baseten_api_key`; they are never logged, never returned from `/health` endpoints, and never exposed in error messages.
- Provider selection remains explicit; no automatic fallback occurs.

Ollama remains the primary local provider and works without any external key.

---

## 4. Running DevActive with Local Reasoning

```bash
# Terminal 1 — Ollama
ollama serve

# Terminal 2 — ensure model is pulled
ollama pull llama3.1:8b

# Terminal 3 — backend
cd backend
# Copy and edit if needed:
cp .env.example .env
# Ensure AI_PROVIDER=local and OLLAMA_* are correct
AI_PROVIDER=local uvicorn app.main:app --reload --port 8000

# Terminal 4 — frontend
cd frontend
npm run dev
```

Check health:

```bash
curl http://localhost:8000/health
curl http://localhost:8000/health/ollama
curl http://localhost:8000/health/ai
```

Expected `health/ollama` success:

```json
{
  "available": true,
  "host": "http://localhost:11434",
  "model": "llama3.1:8b",
  "model_available": true,
  "models": ["llama3.1:8b", "..."],
  "error": null,
  "status_code": null
}
```

If `available: false`, see error field — e.g., `Ollama unavailable at ... Is Ollama running? Try: ollama serve`.

CLI also uses the same provider:

```bash
cd backend
AI_PROVIDER=local python -m devactive_cli
# or
devactive
```

---

## 5. Switching Providers

```bash
# Use Gemini explicitly
AI_PROVIDER=gemini GEMINI_API_KEY=... uvicorn app.main:app --reload

# Use Baseten — see below for setup
AI_PROVIDER=baseten BASETEN_API_KEY=... uvicorn app.main:app --reload

# Back to local (default if AI_PROVIDER unset)
AI_PROVIDER=local uvicorn app.main:app --reload
```

### Baseten Setup (Muse Spark Open 1026)

Baseten is an **external assistance** provider per `AGENTS.md:76`. Ollama remains primary; Baseten is used only when `AI_PROVIDER=baseten`.

1. Create or reuse a Baseten account: https://app.baseten.co
2. Generate an API key: https://app.baseten.co/settings/api-keys
3. Configure DevActive **without pasting the key into chat**:

```bash
cd backend
cp .env.example .env  # if needed
# Edit backend/.env and set:
# AI_PROVIDER=baseten
# BASETEN_API_KEY=your_key_here
# BASETEN_MODEL=meta-models/muse-spark-open-1026
# BASETEN_BASE_URL=https://inference.baseten.co/v1
# Optionally tune:
# BASETEN_CONNECT_TIMEOUT=10.0
# BASETEN_GENERATE_TIMEOUT=90.0
```

4. Start the backend — no Ollama required when using Baseten (7.6 GB RAM constraint):

```bash
uvicorn app.main:app --reload --port 8000
curl http://localhost:8000/health/ai
# Expected: {"provider":"baseten"} — key never exposed
```

5. Do **not** commit `backend/.env`. It is ignored via `/.gitignore:9` and verified in tests that errors never contain the key.

Baseten errors are reported explicitly (per `AGENTS.md:86`):

- Missing key: `BASETEN_API_KEY is not set. Set BASETEN_API_KEY in backend/.env ...`
- Authentication: `Baseten authentication failed ... Check BASETEN_API_KEY`
- Timeout: `Baseten request timed out after 90.0s ... Consider increasing BASENTEN_GENERATE_TIMEOUT`
- Rate limit: `Baseten rate limit exceeded ...`
- Not found: `Baseten model 'meta-models/muse-spark-open-1026' not found ...`
- Connection: `Baseten unavailable at https://inference.baseten.co/v1 ...`

No silent fallback occurs. If `AI_PROVIDER=baseten` and the request fails, the error is returned directly; DevActive does not automatically switch to `local` or `gemini`.

Ollama errors remain unchanged:

- `Ollama unavailable at http://localhost:11434. Is Ollama running? Try: ollama serve`
- `Ollama model 'llama3.1:8b' not found ... Install it with: ollama pull llama3.1:8b`
- `Ollama generation timed out after 120.0s ... Consider increasing OLLAMA_GENERATE_TIMEOUT`

---

## 6. Testing (Mocked — no external services required)

```bash
cd backend
pytest tests/test_local_provider.py tests/test_ollama_health.py tests/test_baseten_provider.py -v
# Full suite
pytest -q
```

- Ollama calls are mocked in `tests/test_local_provider.py` and `tests/test_ollama_health.py`.
- Baseten calls are mocked in `tests/test_baseten_provider.py` (covers init, success, missing key, API errors, timeout, key-leak check via `AsyncOpenAI` mock).
- No running Ollama server and no real Baseten API key are required.

---

## 7. Limitations (Phase 0)

- No persistent knowledge store yet (Phase 1).
- No knowledge retrieval integration into `agent/executor.py` (Phase 2).
- No Learning Engine (Phase 3).
- No verified knowledge distillation from Gemini/Baseten (Phase 4).
- No autonomy metrics (Phase 5).
- Model quality depends on chosen Ollama model; `llama3.1:8b` is a balanced default but `qwen2.5-coder:7b/14b` may be stronger for code tasks.
- First generation after idle may be slower (model loading); `OLLAMA_KEEP_ALIVE=5m` mitigates this.
