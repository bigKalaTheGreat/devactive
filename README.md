## License

MIT License. See [LICENSE](./LICENSE).

# DevActive

**Don't just generate code. Understand it. Investigate it. Improve it. Verify it. Learn from what works.**

DevActive is an autonomous AI software engineering agent designed to help developers understand unfamiliar repositories, analyze code, investigate defects, plan fixes, execute supervised changes, and independently verify engineering work against explicit requirements.

It is being developed to go beyond conventional AI coding assistants. Rather than simply generating code or suggesting solutions, DevActive aims to support a complete engineering lifecycle: understanding a project, gathering evidence, identifying root causes, planning changes, executing controlled actions, verifying results, and eventually learning from successfully verified engineering experiences.

External AI providers assist with reasoning and analysis. Their assertions are never treated as proof. Verification of completed work is independent from implementation and must be supported by evidence.

---

## 1. Why DevActive Started

AI coding assistants have made it easier to generate code, explain programming concepts, and suggest fixes. However, generating a plausible solution is not the same as solving an engineering problem reliably.

Developers still need to understand unfamiliar codebases, identify the actual causes of defects, determine which changes are safe, execute those changes, and establish whether the result genuinely works.

DevActive was conceived around this problem.

The original vision was to create an AI engineering partner capable of working with real software projects rather than functioning only as a conversational code generator.

The project has progressively developed around several principles:

- Understand the repository before making changes.
- Investigate problems using relevant evidence.
- Distinguish symptoms from root causes.
- Plan engineering work before execution.
- Keep code execution controlled and within authorized project boundaries.
- Independently verify completed work.
- Preserve engineering history and traceability.
- Eventually turn verified engineering experiences into reusable knowledge.

Firebase AI Logic represents an important milestone in this journey. Its integration adds hybrid AI inference to DevActive's existing engineering workflow rather than creating an isolated AI demonstration.

The longer-term ambition is to develop DevActive into an engineering system that can improve through evidence-backed experience.

---

## 2. Core Features

### AI Chat Workspace

- AI chat workspace with persistent conversations and messages.
- Conversation memory and summarization.
- Authenticated conversation ownership.
- Context-aware responses using the existing orchestration architecture.
- Pluggable AI provider integration.
- Web search capabilities through configurable search providers.

### Authentication and Account Management

- Email-based registration.
- Email verification.
- Login and authentication.
- Password recovery.
- JWT-based access and refresh authentication.
- User-scoped application data.

Transactional email is provided through a configurable email provider adapter.

### Project Intelligence

DevActive includes capabilities for understanding software projects and analyzing their structure.

These include:

- Technology and framework detection.
- Code analysis.
- Project metrics.
- Hotspot analysis.
- Dependency auditing.
- Multi-language project inspection.

Supported dependency manifest ecosystems include Python, Node.js, Go, Rust, JVM, .NET, PHP, Ruby, Swift, Dart, C++, and Elixir.

Syntax validation includes Python, JavaScript, TypeScript, Go, Java, Kotlin, and Rust.

Actual support depends on the available analyzers and validation tools configured for each language.

### Agent Pipeline

DevActive uses an existing engineering orchestration architecture rather than a separate parallel agent system.

The pipeline includes:

- Request routing.
- Intent parsing.
- Investigation engine.
- Engineering planner.
- Agent executor.
- Knowledge and retrieval integration.
- Tool registry and tool execution.
- Evidence collection.
- Task and execution reporting.

The architecture is intended to allow agents to investigate unfamiliar repositories and work through bounded engineering tasks using registered capabilities.

### Agent Console

The Agent Console supports a structured engineering workflow.

A typical task lifecycle includes:

1. Submit an engineering task.
2. Investigate the relevant project and collect evidence.
3. Develop an engineering plan.
4. Execute controlled attempts.
5. Record engineering memos and outcomes.
6. Verify independently.
7. Perform bounded corrections where permitted.
8. Re-run verification.
9. Request human review when necessary.

Verification remains separate from implementation. The system records relationships between attempts, verification runs, evaluations, memos, corrections, and reviews.

### Independent Verification Engine

The Independent Verification Engine evaluates engineering outcomes against explicit requirements and evidence.

Its capabilities include:

- Ground-truth criteria.
- Evidence-linked check runs.
- Criterion evaluation.
- Scoring and coverage.
- Overall verification decisions.
- Provenance snapshots.
- Owner-scoped evaluation APIs.

The verification process is designed to distinguish successful outcomes from incomplete, blocked, failed, or human-review-required outcomes.

An AI agent claiming that a repair is complete does not establish that the repair is correct.

Verification must rely on independently evaluated evidence.

### Supervised Local Execution

DevActive supports controlled local execution through its CLI and engineering workflows.

Execution is constrained by:

- Authorized project roots.
- Explicit project authorization.
- One execution at a time in the supervised execution workflow.
- Wall-clock timeouts.
- Redaction of secrets from persisted output.
- Execution reporting and review workflows.

Git publishing and automatic commits are not performed by the supervised execution workflow.

### Device and Project Management

DevActive includes device and project-management capabilities:

- Device registration.
- Local project discovery and synchronization.
- Explicit project authorization.
- Project authorization revocation.
- Task delivery.
- Execution reports.
- Proposals.
- Human review workflows.

These capabilities support controlled coordination between the DevActive service and authorized development environments.

### Web Search

DevActive supports pluggable web search providers for retrieving current external information.

Provider integrations include Serper, SearXNG, DuckDuckGo, and Google, subject to configuration.

### Python CLI

The DevActive command-line interface supports developer workflows including:

- Configuration.
- Authentication.
- Device management.
- Project discovery.
- Project authorization.
- Task execution.
- Proposals.
- Reporting.

The CLI uses Python and `argparse`, with the operating system keyring for device secrets.

### Dual-Engine Code Analyzer

DevActive provides two independent code analysis engines:

1. **DevActive Backend** — uses the DevActive backend API and its configured AI providers.
2. **Firebase Hybrid** — uses Firebase AI Logic and Google's Gemini Developer API.

Both provide a code-analysis workflow, but they have separate execution paths.

The Analyzer supports code explanation, bug detection, suggested corrections, and follow-up assistance.

### Persistent Analyzer History

**Status: Implemented.**

Analyzer History is persisted in PostgreSQL and associated with authenticated users.

Users can:

- Save analysis sessions.
- Retrieve previous sessions.
- Reopen saved work.
- Restore earlier analysis context.
- Continue working after refreshing the application or returning later.

The backend enforces session ownership so that users cannot access another user's private analysis sessions.

Persistent Analyzer History is an operational feature. It must not be confused with the separate future Persistent Engineering Knowledge system.

### Firebase Hybrid Code Analyzer

The Firebase Hybrid Analyzer uses Firebase AI Logic with Google's Gemini Developer API.

The integration includes:

- Firebase AI Logic.
- `GoogleAIBackend`.
- `InferenceMode.PREFER_ON_DEVICE`.
- Firebase App Check.
- `ReCaptchaEnterpriseProvider`.

The `PREFER_ON_DEVICE` mode expresses a preference for on-device execution. It does not guarantee that every request executes locally.

When device capabilities, browser compatibility, or model availability prevent on-device execution, Firebase may process the request in the cloud.

DevActive reports inference origin using actual Firebase response metadata:

- `ON_DEVICE`
- `IN_CLOUD`
- `UNCONFIRMED`

The application must not claim on-device execution without evidence from the actual response.

**Demonstrated behavior:** a recorded demonstration used `gemini-3.5-flash-lite` and reported `IN_CLOUD`. This demonstrates Firebase Hybrid integration and cloud inference, not successful on-device execution.

The Firebase integration is separate from the DevActive backend provider configuration. A Firebase failure does not silently switch the request to the DevActive Backend engine.

### Firebase App Check and Security

The Firebase integration uses Firebase App Check with the reCAPTCHA Enterprise web provider.

The frontend initializes App Check using `ReCaptchaEnterpriseProvider`.

App Check helps protect Firebase services by verifying requests from appropriately configured applications.

The integration is designed to fail closed when required configuration is unavailable. Local development debug tokens must not be treated as production credentials.

The Firebase Hybrid integration is a protected component. Changes to its initialization, inference settings, App Check configuration, source reporting, and execution routing should be made only when explicitly required and carefully tested.

### Chrome Extension — Version 1

**Status: Version 1 implemented and tested locally; additional integration and interaction work remains.**

DevActive includes a Chrome Extension built using Chrome Manifest V3.

The extension brings the Analyzer workflow into the browser while reusing existing DevActive authentication and backend services.

The first version includes:

- DevActive authentication integration.
- Sign-in and account-related flows.
- Code analysis.
- Follow-up assistance.
- Analyzer API communication.
- Local extension storage through `chrome.storage.local`.
- Analyzer history integration.
- Browser context-menu integration.
- Chrome Side Panel functionality.

Version 1 has been implemented and tested in the local development environment.

Some toolbar, Side Panel, and context-menu interactions still require debugging and further integration work. The extension is not yet a finished public Chrome Web Store release.

---

## 3. Architecture and Technologies

| Layer | Technology |
|---|---|
| Backend | Python 3.11+, FastAPI, async SQLAlchemy, PostgreSQL, Alembic, Pydantic Settings |
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS |
| Backend AI providers | Baseten Muse Spark and Google Gemini |
| Hybrid AI | Firebase AI Logic and Gemini Developer API |
| Application security | Firebase App Check and reCAPTCHA Enterprise |
| Operational database | PostgreSQL |
| Persistent Analyzer History | PostgreSQL |
| Current retrieval implementation | Limited in-memory RAG and embeddings prototype |
| Future knowledge database | Google Cloud Firestore |
| Future knowledge artifact storage | Google Cloud Storage |
| Email | Resend provider adapter and mock provider |
| CLI | Python, `argparse`, OS keyring |
| Search | Serper, SearXNG, DuckDuckGo, Google |
| Chrome extension | Manifest V3, Side Panel, context menu, `chrome.storage.local` |
| Frontend hosting | Cloudflare Workers |
| Backend hosting | Render |

### AI provider configuration

The DevActive backend supports Baseten and Google Gemini as configured AI providers.

Baseten uses an OpenAI-compatible API endpoint. The configured model has included:

`meta-models/muse-spark-open-1026`

Firebase AI Logic is a separate frontend Analyzer execution path.

Ollama is not the production default and is not part of the current production provider plan. There must be no silent fallback to a local Ollama provider in production.

Provider selection must remain explicit and consistent with the backend configuration and production validation.

### How a chat message flows

1. The browser sends a message to `POST /conversations/{id}/messages` with an authenticated JWT.
2. The backend validates the request and saves the user message.
3. The backend loads the relevant conversation context and memory.
4. The orchestration layer determines which capabilities are appropriate, such as trusted knowledge, web search, or direct reasoning.
5. The configured AI provider generates the response.
6. The backend persists the assistant message.
7. Both messages are returned to the frontend.

Agent Console tasks follow a separate lifecycle involving investigation, planning, execution, memos, independent verification, bounded corrections, re-verification, and human review.

The Firebase Hybrid Analyzer follows its own Firebase AI Logic execution path rather than routing Firebase inference through the backend AI provider.

---

## 4. Persistent Engineering Knowledge

**Status: Under development. The current retrieval implementation is not yet a reliable, fully persistent engineering learning system.**

DevActive's long-term vision is to develop a system that can preserve useful engineering experiences, identify successful solutions, and reuse verified knowledge in future engineering tasks.

This is different from storing conversation history or previous Analyzer sessions.

### Current knowledge implementation and limitations

Earlier knowledge and retrieval work introduced RAG and embedding-based retrieval concepts.

However, the engineering knowledge audit identified significant limitations:

- Retrieval was implemented as a limited in-memory prototype.
- The implementation contained four hardcoded documents.
- Embedding and cosine-similarity retrieval were not backed by a complete persistent knowledge store.
- The implementation did not establish a complete production-ready knowledge write path.
- The knowledge system did not yet provide a complete lifecycle for collecting, independently validating, storing, and retrieving reusable engineering experiences.
- The existing retrieval implementation should not be represented as a fully operational autonomous learning system.

PostgreSQL conversation persistence and Analyzer History do not, by themselves, establish persistent reusable engineering knowledge.

The next development stage is therefore to build a properly governed knowledge pipeline.

## 5. The Three-Level Engineering Knowledge Model (3LEKM)

**Status: Proposed future architecture.**

The proposed Three-Level Engineering Knowledge Model is intended to transform verified engineering experiences into reusable mathematical knowledge.

It consists of three levels.

### Level 1 — Verified Code Knowledge

The first level collects code and engineering solutions that have demonstrated correctness.

Potential sources include:

- Correct code from successful engineering tasks.
- Repairs that have passed independent verification.
- Implementations supported by successful tests.
- Known-good code patterns.
- Engineering solutions with traceable evidence.

A solution must not qualify simply because an AI model generated it or declared it correct.

Evidence, testing, and independent verification determine whether a candidate can enter this level.

Failed, rejected, incomplete, and unverified attempts should remain distinguishable from verified successful experiences. They may be useful for understanding failure, but they must not be treated as proven reusable solutions.

**Output:** a collection of evidence-backed engineering examples.

### Level 2 — Comparative Knowledge and Canonicalization

The second level examines the verified examples collected in Level 1.

It identifies implementations that solve the same or substantially similar engineering problems.

For example, DevActive may encounter multiple implementations of the same functionality. It compares their characteristics and identifies the strongest reusable engineering approach.

Potential comparison criteria include:

- Functional correctness.
- Independent verification results.
- Test coverage and test outcomes.
- Security.
- Reliability.
- Performance.
- Maintainability.
- Compatibility.
- Quality of supporting evidence.

The system should identify duplicates, group equivalent implementations, rank their quality, and select the strongest-supported patterns.

Where multiple implementations are combined, the resulting implementation must be validated again.

**Output:** curated canonical engineering patterns derived from verified examples.

### Level 3 — Mathematical Engineering Knowledge Model

The third level transforms the curated knowledge from Level 2 into a structured mathematical representation.

Instead of storing only source-code snippets, DevActive aims to represent the engineering concepts, properties, constraints, and relationships underlying successful solutions.

Potential model elements include:

- Engineering concepts and entities.
- Relationships between components.
- Dependencies and constraints.
- Input and output characteristics.
- Preconditions and postconditions.
- Known failure conditions.
- Verified solution patterns.
- Quality and confidence measurements.
- Provenance and references to supporting evidence.

Possible mathematical representations include:

- Structured knowledge graphs.
- Feature representations.
- Vectors and embeddings.
- Relationship matrices.
- Other mathematical structures appropriate to the engineering domain.

The final artifact is a versioned **Canonical Engineering Knowledge Model**.

This is not automatically a trained AI model or a replacement for the underlying AI providers. It is a structured mathematical representation of verified engineering knowledge that can support future retrieval, comparison, reasoning, and engineering recommendations.

**Output:** reusable, versioned mathematical engineering knowledge models.

### Knowledge processing pipeline

```text
          Engineering Code and Solutions
                       |
                       v
          LEVEL 1: VERIFIED CODE KNOWLEDGE
                       |
             Independent verification
                       |
                       v
          LEVEL 2: COMPARATIVE KNOWLEDGE
                       |
             Deduplication and ranking
                       |
             Canonical pattern selection
                       |
                       v
          LEVEL 3: MATHEMATICAL MODEL
                       |
             Structured relationships
             Concepts and constraints
             Evidence and provenance
                       |
                       v
                GOOGLE CLOUD
                       |
             Firestore + Cloud Storage
                       |
                       v
             Future Retrieval and Reuse
                       |
                       v
              New Investigations
```

### How Firebase AI Logic could contribute

Firebase AI Logic could support selected analysis and extraction stages of this future pipeline.

Potential uses include:

1. Analyze code and identify engineering concepts.
2. Explain similarities and differences between implementations.
3. Identify candidate reusable patterns.
4. Help produce structured representations.
5. Assist with classifying and organizing candidate engineering knowledge.

However, AI-generated extraction and comparisons must not independently certify correctness.

The Independent Verification Engine and evidence-based quality checks remain responsible for determining whether a candidate is suitable for acceptance.

### Planned Google Cloud storage architecture

**Storage platform: Google Cloud.**

The proposed architecture uses two complementary storage services.

#### Google Cloud Firestore — Primary Knowledge Database

Cloud Firestore is planned as the primary database for structured engineering knowledge models.

It will store information such as:

- Knowledge model identifiers.
- Model versions.
- Engineering domains.
- Programming languages.
- Concepts and relationships.
- Canonical engineering patterns.
- Dependencies and constraints.
- Quality measurements.
- Verification status.
- Provenance and evidence references.
- References to larger stored artifacts.

Firestore's document-oriented structure is intended to organize versioned knowledge records and their associated metadata.

#### Google Cloud Storage — Knowledge Artifact Storage

Google Cloud Storage is planned for larger artifacts that should not be stored directly inside Firestore documents.

Potential artifacts include:

- Serialized mathematical knowledge structures.
- Large engineering graphs.
- Verified code snapshots.
- Supporting analysis artifacts.
- Versioned model exports.
- Larger evidence packages.

Firestore documents can reference the corresponding Cloud Storage objects.

This separates searchable knowledge metadata from larger persistent engineering artifacts.

### Proposed knowledge model document

A future Firestore document could follow a structure similar to:

```json
{
  "model_id": "knowledge-model-001",
  "model_version": 1,
  "domain": "software-engineering",
  "language": "python",
  "concepts": [],
  "relationships": [],
  "constraints": [],
  "canonical_patterns": [],
  "quality_metrics": {},
  "verification_status": "verified",
  "evidence_references": [],
  "artifact_reference": null,
  "created_at": null,
  "updated_at": null
}
```

This is an illustrative proposed structure, not an existing production schema.

The eventual implementation must support model versioning, traceability, controlled updates, and identification of the verified examples that contributed to each model.

### Storage responsibility separation

| System | Responsibility | Status |
|---|---|---|
| PostgreSQL | Users, authentication, conversations, Analyzer History, operational application data | Implemented |
| Google Cloud Firestore | Structured engineering knowledge models and metadata | Planned |
| Google Cloud Storage | Large mathematical structures and knowledge artifacts | Planned |
| Firebase AI Logic | Hybrid code analysis and potential future knowledge extraction | Integrated; future extraction workflows planned |
| Independent Verification Engine | Evidence-based validation of engineering work and knowledge candidates | Existing implementation |

The planned Google Cloud knowledge architecture does not replace PostgreSQL.

---

## 6. Production Infrastructure

DevActive is deployed using separate managed services for the frontend, backend, database, and transactional email.

### Cloudflare — Frontend

- Platform: Cloudflare Workers.
- Framework: Next.js.
- Adapter: OpenNext Cloudflare.
- Tooling: `@opennextjs/cloudflare` and Wrangler.
- Deployment command: `cd frontend && npm run deploy:cf`.
- Deployment: manual frontend deployment.

Production frontend:

https://devactive.ayandipe4john.workers.dev

Dashboard:

https://dash.cloudflare.com/

The production URL is the deployed Cloudflare Workers application. Localhost addresses are only for local development.

### Render — Backend API

- Platform: Render Web Service.
- Framework: FastAPI.
- Database integration: Render PostgreSQL.
- Health endpoint: `GET /health`.
- Deployment: controlled by the project owner.

Production API:

https://devactive-api.onrender.com

Health check:

https://devactive-api.onrender.com/health

Dashboard:

https://dashboard.render.com/

Render Auto-Deploy has been disabled by the project owner. Backend deployment is therefore controlled separately from code pushes.

The production start command and environment settings are managed in the Render service configuration. Development commands using `--reload` must not be confused with the production service command.

### Render — PostgreSQL

The application uses a separate managed Render PostgreSQL service.

PostgreSQL is used for:

- User and application data.
- Conversations and messages.
- Persistent Analyzer History.
- Other operational records.

The backend uses async SQLAlchemy and Alembic migrations to manage the database schema.

Persistent Analyzer History is stored in the `analyzer_sessions` table and associated with authenticated users.

Dashboard:

https://dashboard.render.com/

### Resend — Transactional Email

Resend provides transactional email delivery through the backend email provider adapter.

Implementation:

`backend/app/email/resend.py`

The system supports:

- Email verification.
- Password-reset email flows.
- Mock email delivery for local development and tests.

The mock provider is not intended for production.

`RESEND_API_KEY` is private server-side configuration and must never be committed to GitHub.

A verified production sending domain should be configured before sending email to arbitrary users.

Dashboard:

https://resend.com/

### Firebase — Hybrid AI and App Check

Firebase provides:

- Firebase AI Logic.
- Gemini Developer API integration.
- Hybrid inference configuration.
- Firebase App Check.
- reCAPTCHA Enterprise web provider integration.

Firebase is an AI and application-security integration, not the production host for the Next.js frontend or the operational PostgreSQL database.

---

## 7. Repository Layout

```text
devactive/
├── backend/
│   ├── app/
│   │   ├── ai/
│   │   ├── core/
│   │   ├── email/
│   │   ├── models/
│   │   ├── routers/
│   │   ├── services/
│   │   └── ...
│   ├── alembic/
│   ├── docs/
│   ├── scripts/
│   └── tests/
├── frontend/
│   ├── app/
│   ├── components/
│   ├── lib/
│   ├── extension/
│   └── public/
├── cli/
├── docker-compose.yml
└── README.md
```

### Main directories

- `backend/` — FastAPI application, AI systems, verification engine, database models, migrations, email, tools, and tests.
- `backend/docs/` — verification integrity contract, stage reports, Agent Console design, knowledge design, and test boundaries.
- `frontend/` — Next.js application, chat, conversations, authentication pages, Analyzer workspace, Firebase integration, and API clients.
- `frontend/extension/` — Chrome Extension Manifest V3 implementation.
- `cli/` — Python `devactive` command-line interface and tests.
- `docker-compose.yml` — legacy PostgreSQL development definition. It contains a leftover `flighttrack` service and is not the DevActive production configuration.

---

## 8. Getting Started

### Prerequisites

- Python 3.11 or later.
- Node.js compatible with the frontend package configuration.
- npm.
- PostgreSQL.
- Git.
- Firebase project configuration for Firebase Hybrid Analyzer functionality.

### Backend installation

Create the backend environment file:

```bash
cp backend/.env.example backend/.env
```

Configure the required database, authentication, AI provider, and email settings.

Install dependencies using the repository's Python dependency configuration.

### Fresh database setup

For a new local database:

```bash
export DATABASE_URL="postgresql+asyncpg://USER:PASSWORD@HOST:PORT/DB"
```

Run the database bootstrap check:

```bash
python backend/scripts/init_devactive_db.py --check
```

Initialize the foundational schema:

```bash
python backend/scripts/init_devactive_db.py
```

Run Alembic migrations:

```bash
cd backend

python -m alembic heads
python -m alembic upgrade head
python -m alembic current
```

The bootstrap script creates only foundational tables and refuses to run against a database that already contains tables.

Alembic owns subsequent schema changes. Never edit migrations that have already been applied or rewrite migration history casually.

### Start the backend locally

From the `backend/` directory:

```bash
uvicorn app.main:app --reload
```

The local API is normally available at:

```text
http://localhost:8000
```

### Frontend installation

In another terminal:

```bash
cd frontend
npm install
```

Create the local environment file:

```bash
cp .env.example .env.local
```

For local development against a local backend:

```env
NEXT_PUBLIC_API_URL=http://localhost:8000
```

Configure the remaining Firebase and frontend environment variables using `frontend/.env.example`.

Start the frontend:

```bash
npm run dev
```

The local frontend is available at:

```text
http://localhost:3000
```

**Local development addresses are not production addresses.**

The deployed application is available at:

- Frontend: https://devactive.ayandipe4john.workers.dev
- Backend: https://devactive-api.onrender.com

---

## 9. Environment Configuration

Environment variables must be configured according to the environment in which the application runs.

The example files are the authoritative source for exact variable names:

- `backend/.env.example`
- `frontend/.env.example`

### Backend configuration categories

- Database connection.
- JWT authentication and token settings.
- AI provider selection.
- Baseten API credentials and model settings.
- Gemini API credentials.
- Search provider configuration.
- Resend transactional email settings.
- Investigation project roots.
- Other application-specific settings.

### Frontend configuration categories

- Backend API URL.
- Firebase web application configuration.
- Firebase App Check site key.
- Firebase Hybrid cloud model configuration.
- Local-only App Check debug configuration.

### Security requirements

Never commit:

- `.env` or `.env.local`.
- Database credentials.
- JWT secrets.
- Baseten API keys.
- Gemini API keys.
- Resend API keys.
- Firebase Admin service-account credentials.
- Cloudflare or Render deployment credentials.
- Private tokens or other secrets.

Production secrets must be configured through the relevant hosting platform's secret and environment-variable settings.

Firebase public web configuration and reCAPTCHA site keys are client-side configuration, but private administrative credentials must remain protected.

---

## 10. Testing

Run tests appropriate to the component being changed.

### Backend

From the backend directory:

```bash
PYTHONPATH=. python3 -m pytest
```

### CLI

From the repository root:

```bash
./venv/bin/python -m pytest cli/tests -q
```

### Frontend

From the frontend directory:

```bash
npm run lint
npm run build
```

### Firebase tests

```bash
npm run test:firebase
```

### Analyzer tests

```bash
npm run test:analyzer
```

### General frontend tests

```bash
npm run test
```

Consult `package.json` for the exact available scripts before running them.

Automated tests using mocked Firebase dependencies validate application logic and error handling. They do not prove that genuine on-device inference occurred.

Test reports must distinguish passed tests, failed tests, skipped tests, and pre-existing failures. A test suite passing does not automatically establish that every production capability is complete.

---

## 11. Development and Engineering Principles

DevActive follows these engineering principles:

1. **Evidence before conclusions:** investigate the relevant code and collect evidence before proposing a repair.
2. **Root cause before modification:** distinguish the actual cause of a defect from its visible symptoms.
3. **Controlled execution:** keep engineering actions within authorized project boundaries.
4. **Independent verification:** implementation claims must be checked independently.
5. **Traceability:** preserve relationships between tasks, attempts, evidence, verification, and outcomes.
6. **Human oversight:** machine verification and human approval remain separate.
7. **User isolation:** enforce ownership of user data and authenticated sessions.
8. **Explicit provider behavior:** avoid silent provider switching and hidden fallback.
9. **Protected integrations:** avoid unrelated changes to Firebase AI Logic and App Check.
10. **Verified knowledge:** reusable engineering knowledge must have evidence and a defensible validation history.

---

## 12. Current Development Status

The following table distinguishes implemented capabilities from work that is still being developed or planned.

| Capability | Current status |
|---|---|
| DevActive frontend and backend | Implemented and deployed |
| Email authentication and JWT workflows | Existing implementation |
| AI chat and conversation persistence | Existing implementation |
| Project intelligence and dependency analysis | Existing implementation |
| Agent pipeline and tool execution | Existing implementation |
| Agent Console workflows | Existing implementation |
| Independent Verification Engine | Existing implementation |
| Supervised local execution | Existing implementation |
| Device and project management | Existing implementation |
| Python CLI | Existing implementation |
| Baseten and Gemini backend providers | Configured provider architecture |
| Firebase Hybrid Code Analyzer | Implemented and demonstrated |
| Firebase App Check with reCAPTCHA Enterprise | Integrated |
| Inference-source reporting | Implemented |
| Persistent Analyzer History | Implemented with PostgreSQL |
| Chrome Extension v1 | Implemented and locally tested; further integration work required |
| RAG and embedding retrieval | Limited prototype; not production-ready |
| Complete Persistent Engineering Knowledge | Under development |
| Three-Level Engineering Knowledge Model | Proposed architecture |
| Google Cloud Firestore knowledge storage | Planned |
| Google Cloud Storage artifact storage | Planned |
| Reliable reusable engineering knowledge retrieval | Future development |

---

## 13. Roadmap — 2027 and Beyond

The next development phase focuses on completing the engineering platform and building the foundation for persistent, reusable engineering intelligence.

### Phase 1 — Complete Existing Platform Capabilities

Priorities:

- Complete Chrome Extension v1 integration and interaction testing.
- Improve Side Panel and context-menu behavior.
- Strengthen Analyzer and history integration.
- Continue improving project understanding and repository-wide intelligence.
- Improve the stability and observability of existing agent workflows.
- Continue validating the production deployment and authentication experience.

### Phase 2 — Strengthen Autonomous Engineering

Priorities:

- Improve investigation across unfamiliar repositories.
- Improve root-cause analysis and evidence collection.
- Strengthen engineering planning.
- Expand supervised repair workflows.
- Improve bounded correction and re-verification.
- Strengthen the Independent Verification Engine.
- Improve provenance and traceability across engineering tasks.

The objective is to make DevActive more capable of completing bounded engineering tasks while maintaining independent verification and human oversight.

### Phase 3 — Build Persistent Engineering Knowledge

Priorities:

- Establish a reliable engineering experience lifecycle.
- Capture successful, failed, incomplete, and rejected attempts distinctly.
- Require evidence and verification before accepting reusable knowledge.
- Improve duplicate detection and solution comparison.
- Establish canonical engineering patterns.
- Build reliable retrieval rather than relying on the current limited in-memory RAG prototype.

### Phase 4 — Implement the Three-Level Engineering Knowledge Model

Implement the proposed architecture:

**Level 1 — Verified Code Knowledge**

Collect code and engineering experiences supported by evidence and successful verification.

**Level 2 — Comparative Knowledge**

Compare implementations, identify equivalent solutions, remove duplicates, evaluate quality, and select canonical patterns.

**Level 3 — Mathematical Engineering Knowledge**

Transform selected patterns into structured mathematical models representing engineering concepts, dependencies, constraints, and relationships.

### Phase 5 — Google Cloud Persistent Knowledge Infrastructure

Introduce Google Cloud as the planned persistent storage platform for reusable engineering knowledge.

**Cloud Firestore:**

- Structured knowledge models.
- Model metadata.
- Version information.
- Engineering concepts and relationships.
- Canonical patterns.
- Quality measurements.
- Verification and provenance references.

**Google Cloud Storage:**

- Serialized mathematical models.
- Larger engineering graphs.
- Verified code snapshots.
- Supporting evidence packages.
- Versioned knowledge artifacts.

The implementation should include secure access, versioning, traceability, controlled updates, and reliable retrieval.

PostgreSQL remains the operational database for existing application data and Analyzer History.

### Phase 6 — Connect Knowledge to Future Engineering Work

Once the knowledge system is reliable:

- Retrieve relevant verified patterns during new investigations.
- Use prior engineering experiences to improve planning.
- Compare new problems with previously solved problems.
- Use structured knowledge to support root-cause analysis.
- Recommend reusable approaches with evidence.
- Track whether retrieved knowledge actually improves engineering outcomes.
- Update knowledge only through controlled validation and versioning.

### Long-term Vision

The long-term objective is to make DevActive an engineering system that can:

1. Understand software projects.
2. Investigate defects.
3. Plan and execute controlled repairs.
4. Independently verify results.
5. Preserve successful engineering experiences.
6. Transform verified experiences into reusable mathematical knowledge.
7. Apply that knowledge to future engineering investigations.
8. Continuously improve without treating unverified AI output as truth.

---

## About DevActive

DevActive is being developed as an autonomous AI software engineering partner.

Its vision extends beyond code generation and conversational assistance. It aims to combine project understanding, investigation, controlled execution, independent verification, persistent developer workflows, and eventually reusable engineering knowledge.

The Firebase Hybrid Code Analyzer is an important milestone in this journey. Persistent Analyzer History provides continuity for developer work, while the Chrome Extension extends the Analyzer into the browser.

The next major step is to build the reliable engineering knowledge infrastructure that will allow DevActive to preserve, structure, and reuse lessons from verified engineering experiences.

**DevActive: From AI-assisted coding to evidence-driven autonomous engineering.**
