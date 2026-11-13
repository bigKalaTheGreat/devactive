## License

MIT License. See [LICENSE](./LICENSE).

# DevActive

DevActive is an autonomous AI software engineering agent. It helps developers understand unfamiliar repositories, analyse code, investigate defects, plan fixes, execute supervised changes, and verify the work against explicit requirements with traceable evidence.

External AI providers assist with reasoning. Verification of completed work is independent from implementation: agent assertions are never treated as proof.

## Features

- AI chat workspace with persistent conversations, messages, conversation memory, and summarization.
- Email-based registration, email verification, login, and password recovery with JWT authentication.
- Project intelligence: technology detection, code analysis, hotspot and metrics analysis.
- Multi-language dependency auditing, including Python, Node, Go, Rust, JVM, .NET, PHP, Ruby, Swift, Dart, C++, and Elixir manifest support.
- Multi-language syntax validation, including Python, JavaScript, TypeScript, Go, Java, Kotlin, and Rust.
- Agent pipeline: request routing, intent parsing, investigation engine, engineering planner, agent executor, RAG retrieval, and tool execution.
- Agent Console: submit a task, investigate, plan, execute attempts, write memos, verify independently, run bounded corrections, and request human review.
- Independent Verification Engine: ground-truth criteria, evidence-linked check runs, criterion evaluation, scoring, coverage, overall decisions, provenance snapshots, and owner-scoped evaluation APIs.
- Supervised local execution through the CLI: one execution at a time, inside an authorized project root, under a wall-clock timeout, with secrets redacted from persisted output. Git publishing and automatic commits are not performed by the supervised execution workflow.
- Device registration, local project discovery and sync, explicit project authorization and revocation, task delivery, execution reports, proposals, and review workflow.
- Pluggable web search providers for live information.
- Transactional email through a provider adapter, with a mock provider for tests and local development.
- Python command-line interface (CLI) for configuration, authentication, device management, project discovery, task execution, proposals, and reporting.

## Architecture and Technologies

| Layer | Technology |
|---|---|
| Backend | Python 3.11+, FastAPI, async SQLAlchemy, PostgreSQL, Alembic, Pydantic Settings |
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS |
| AI providers | Baseten Muse Spark Open 1026 (OpenAI-compatible API), Gemini |
| Knowledge | PostgreSQL-backed engineering experiences and reusable knowledge, RAG and embeddings retrieval |
| Email | Resend provider adapter, mock provider for tests and local development |
| CLI | Python, argparse, OS keyring for device secrets |
| Search | Pluggable providers, including Serper, Searxng, DuckDuckGo, and Google |

### How a chat message flows

1. The browser sends the message to `POST /conversations/{id}/messages` with a JWT.
2. The backend saves the user message and loads conversation memory.
3. The orchestration layer decides which capability applies (trusted knowledge, web search, or direct reasoning).
4. The configured AI provider generates the final response.
5. The backend persists the assistant message and returns both messages.

Agent Console work follows a separate lifecycle: submit, investigate, plan, execute, memo, verify, bounded correction, re-verify, and human review when needed. Verification uses the unchanged evaluation path and records links between attempts, runs, evaluations, memos, corrections, and reviews.

## Repository Layout

- `backend/` — FastAPI application, AI systems, verification engine, database models, migrations, email, tools, and tests.
- `backend/docs/` — verification integrity contract, stage reports, Agent Console design, knowledge design, and test boundaries.
- `frontend/` — Next.js application: chat, conversations, authentication pages, and API clients.
- `cli/` — installable `devactive` command-line interface and its tests.
- `docker-compose.yml` — local PostgreSQL service definition.

## Backend Installation and Usage

### Prerequisites

- Python 3.11 or later.
- PostgreSQL 16 reachable from the machine.
- A configured AI provider (Baseten or Gemini).

### Fresh Database Setup

```bash
cp backend/.env.example backend/.env

# Edit backend/.env: DATABASE_URL, JWT_SECRET, provider keys.

export DATABASE_URL="postgresql+asyncpg://USER@HOST:PORT/DB"

python backend/scripts/init_devactive_db.py --check
python backend/scripts/init_devactive_db.py

cd backend

python -m alembic heads
python -m alembic upgrade head
python -m alembic current

uvicorn app.main:app --reload
```

The bootstrap script creates only the foundational tables and refuses to run against a database that already contains tables. Alembic owns all later schema changes. Never edit applied migrations or rewrite migration history.

### Health Checks

- `GET /` — service status.
- `GET /health` — environment status.
- `GET /health/db` — PostgreSQL connectivity.
- `GET /health/ai` — configured AI provider report without exposing keys.

After startup, register a user, complete email verification, log in, and create or select a conversation.

## Frontend Installation and Usage

```bash
cd frontend

npm install
npm run dev
```

Other scripts:

```bash
npm run build
npm run start
npm run lint
```

The frontend talks to the backend address in `NEXT_PUBLIC_API_URL` and defaults to `http://localhost:8000`.

Available pages include login, registration, email verification, forgot password, password reset, and the console chat workspace.

## CLI Installation and Usage

Install in development mode:

```bash
./venv/bin/python -m pip install -e ./cli

cd /tmp && devactive --version && devactive --help
```

### Current Commands

```bash
devactive config init [--api-url URL]

devactive config show
devactive config set api-url URL

devactive login
devactive status
devactive logout

devactive scan-root add <dir>
devactive scan-root list
devactive scan-root remove <dir>

devactive discover
devactive sync

devactive projects list
devactive projects authorize <project_id>
devactive projects revoke <project_id>

devactive tasks poll
devactive tasks status <task_id>
devactive tasks ack <task_id>
devactive tasks exec <task_id>
devactive tasks report <task_id>
devactive tasks propose <task_id>
devactive tasks apply <task_id>
```

Configuration lives in the OS-appropriate config directory, never inside a project. Device secrets are stored in the OS keyring.

Discovery never implies authorization: a newly discovered project stays unauthorized until its owner explicitly authorizes it, and authorization is rechecked before execution.

## Environment Configuration

Copy `backend/.env.example` to `backend/.env` and set values there. Never commit `.env` files, API keys, or other secrets. Production must use a verified sending domain rather than a test sender.

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection string |
| `JWT_SECRET`, `JWT_ALGORITHM`, `JWT_EXPIRATION_MINUTES`, `REFRESH_TOKEN_EXPIRATION_DAYS` | Authentication token settings |
| `AI_PROVIDER` | Selects the reasoning provider (`baseten` or `gemini`) |
| `BASETEN_API_KEY`, `BASETEN_MODEL`, `BASETEN_BASE_URL`, `BASETEN_CONNECT_TIMEOUT`, `BASETEN_GENERATE_TIMEOUT` | Baseten Muse Spark Open 1026 settings |
| `GEMINI_API_KEY` | Gemini API key |
| `SEARCH_PROVIDER`, `SERPER_API_KEY`, `SEARXNG_URL` | Live-information search settings |
| `EMAIL_PROVIDER` | `mock` for local development and tests, `resend` for production |
| `RESEND_API_KEY`, `RESEND_FROM_EMAIL`, `RESEND_BASE_URL`, `FRONTEND_BASE_URL` | Transactional email settings |
| `VERIFICATION_PROJECT_ROOTS` | Comma-separated absolute directories the verification check runner may inspect |
| `NEXT_PUBLIC_API_URL` | Backend address used by the frontend |

## Testing Instructions

### Backend Tests

The ordinary backend suite makes no external AI calls. A shared fixture blocks real provider access unless a test installs its own fake.

```bash
cd backend

PYTHONPATH=. python3 -m pytest
```

### Opt-in Live Provider Tests

These tests may consume API credits and must fail clearly when provider configuration is unavailable.

```bash
cd backend

PYTHONPATH=. python3 -m pytest -m integration
```

### CLI Tests

```bash
./venv/bin/python -m pytest cli/tests -q
```

### Frontend Checks

```bash
cd frontend

npm run lint
npm run build
```

## Agent Console, Supervised Execution, and Verification Engine

The Agent Console coordinates existing systems rather than reimplementing them. A thin lifecycle controller connects the investigation engine, engineering planner, agent executor through a supervised adapter, memo generation, and the Verification Engine.

### Supervised Execution Guarantees

- Executions run one at a time under a global lock.
- Work runs inside the authorized project root, restored afterwards.
- Each execution has a wall-clock timeout and conservative correction budgets.
- Git publishing and automatic commits are not performed by the supervised execution workflow.
- Secrets are redacted from persisted output.

### Independent Verification

The Verification Engine validates work against authoritative ground truth:

- Acceptance criteria carry source type, authority, requirement class, and weight.
- Agent-suggested criteria stay proposed and are excluded from evaluation.
- Approved criteria and their checks are frozen and immutable.
- Evidence integrity is fail-closed: wrong task or run, unknown checks, method mismatches, duplicates, missing results, or malformed snapshots fail rather than pass.
- Criterion outcomes include pass, fail, blocked, needs-human-review, and incomplete.
- Overall decisions include VERIFIED, PARTIALLY VERIFIED, UNVERIFIED, and FAILED, with a 0.95 score threshold and full coverage requirement under the current evaluation policy.
- Machine verification and human approval remain separate decisions. A verification score never equals human approval, and approval is recorded only when a human explicitly gives it.

## AI Providers

The configured AI providers are Baseten and Gemini.

- Baseten Muse Spark Open 1026 is accessed through an OpenAI-compatible endpoint with explicit timeouts and no silent retries.
- Provider failures raise clear errors covering authentication, rate limits, connection problems, unknown models, timeouts, and empty responses.
- No silent provider fallback is performed. Misconfiguration fails loudly with setup instructions instead of switching providers behind the operator's back.

## Database

PostgreSQL remains the operational database for application data, engineering experiences, reusable knowledge, authentication records, verification data, devices, projects, and deliveries. Schema changes ship as incremental Alembic migrations.

MongoDB Atlas is deferred to a future, separately approved migration. There is no MongoDB integration in the current codebase.

## Firebase Hybrid Inference

**Status: Planned, not implemented.**

There is currently no Firebase integration, Firebase configuration, Firebase dependency, App Check setup, or browser-based inference in the repository.

The planned direction is a dedicated, isolated browser code-analysis surface that keeps the existing server-side Baseten and Gemini orchestration unchanged.

It will need:

- Explicit Firebase project configuration.
- Firebase AI Logic Web SDK setup using its hybrid inference capability.
- Firebase App Check enforcement.
- Genuine inference-origin reporting that distinguishes actually executed on-device inference from actually executed cloud inference.

Mocked or manually toggled origin labels are not acceptable.

## Limitations and Roadmap

Accurate as of the current codebase:

- No production deployment is claimed. Hosting, custom domains, production secrets management, production email domain verification, and deployment smoke tests are still ahead.
- No VIP entitlements, subscriptions, payments, or premium access enforcement are implemented.
- No phone-number, SMS, or voice authentication is implemented.
- Public CLI distribution is not complete.
- The MongoDB Atlas knowledge migration is deferred and must not begin without a separate approved plan.
- Firebase browser hybrid inference is planned only, as described above.

