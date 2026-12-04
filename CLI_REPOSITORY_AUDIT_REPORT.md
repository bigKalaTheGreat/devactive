# DevActive CLI — Repository-Wide Read-Only Audit Report

**Repository:** `/workspaces/devactive`  
**Audit type:** STRICTLY READ-ONLY  
**Audit date/time:** Tue Dec 1 23:21:31 UTC 2026  
**Git branch:** `main`  
**Current commit:** `6e1878b7808566a062143e97dff727ecfabe5d87`  
**Working tree state:** clean except pre-existing `modified: frontend/README.md` and untracked `session-ses_dd5f.md`

---

## A. Executive Summary

DevActive today has a **partially built, read-only-focused CLI** that is architecturally well-defined but operationally incomplete. The CLI exists as a Python package (`cli/devactive/`) with packaging, config, login/logout, device registration, project discovery/sync/authorization, task polling/ack/status, propose/apply, investigate, verify, exec, and report commands. Most CLI commands are implemented with mocked-backend unit tests. However:

- There is **no `devactive fix` command** (Section 13 of AGENTS.md lists it as the future repair workflow).
- There is **no end-to-end live integration** with a running backend — all CLI tests mock the HTTP layer and keyring.
- The CLI **cannot write files** except through the `tasks apply` supervised apply flow (which requires an accepted proposal, user confirmation digest, hash binding, backup, and rollback).
- `tasks exec` is **read-only** (git-status snapshot or allowlisted instruction-bundle inspection); it never writes.
- `tasks propose` is **preview-only**; `tasks apply` enforces owner approval via a typed confirmation string and post-approval revalidation.

The repository generally corresponds to AGENTS.md's documented architecture, but AGENTS.md describes several capabilities (MongoDB knowledge store, Agent Console, email verification with Resend, VIP/entitlements, `devactive fix`) that are either deferred, planned, or not yet implemented. The CLI itself is at an early foundation stage (packaging + config in CLI README; auth/discovery/tasks/exec in later stages that are now partially implemented in code but not yet integrated against a live backend).

---

## B. AGENTS.md Assessment

AGENTS.md is the authoritative project instruction and architecture reference (1061 lines, sections 1–23). Key requirements and their implementation status:

| Area | AGENTS.md requirement | Implementation status |
|------|----------------------|----------------------|
| Project identity | Autonomous AI software engineering agent | PARTIALLY COMPLIANT — orchestration components exist |
| AI provider layer | Baseten + Gemini, provider-independent | PARTIALLY COMPLIANT — providers exist, not verified live |
| Engineering orchestration | AgentRouter, AIService/Orchestrator, InvestigationEngine, EngineeringPlanner, AgentExecutor, ToolRegistry/Executor | PARTIALLY COMPLIANT — components exist in backend/app |
| GEDEM | Mathematical decision engine, `a* = argmax gain/cost` | IMPLEMENTED — `app/devices/gedem_engine.py`, configurable via `DEVACTIVE_INVESTIGATION_ENGINE` |
| Persistent knowledge | PostgreSQL during hackathon; MongoDB deferred | COMPLIANT — PostgreSQL used; MongoDB not introduced |
| Email auth / recovery | Resend provider, verification codes, password recovery | NOT VERIFIED — backend email routes exist; live integration not audited |
| Verification Engine | Stages 1, 2, 2.5, 3B, 3C, 3D implemented; correction loops/human review/Agent Console future | PARTIALLY COMPLIANT — verification service exists; Agent Console not implemented |
| CLI | `devactive login`, `init`, `analyze`, `fix`, `chat`, `learn` | PARTIALLY COMPLIANT — `login` exists; `fix` absent; `init`/`analyze`/`chat`/`learn` absent |
| Project discovery/CLI | Register device, discover projects, authorize, secure cloud-to-CLI | PARTIALLY COMPLIANT — CLI has these commands; backend routes exist |
| Native tool architecture | ToolRegistry/Executor/BaseTool, load_tools at startup | IMPLEMENTED — `app/tools/registry.py`, `executor.py`, `base.py`, `loader.py` |
| Dual investigation engines | `llm` (default) + `gedem`, shared constraints | IMPLEMENTED — `app/devices/service.py` dispatches by `settings.investigation_engine` |
| Firebase Analyzer | Separate browser-based feature, protected | EXCLUDED — PROTECTED ANALYZER (not inspected) |

No AGENTS.md file exists outside the root. `AGENTS_old.md` exists at root but was not inspected as the authoritative document (root AGENTS.md governs).

---

## C. CLI Status

### Package structure and entry point

- Package: `cli/devactive/` (`__init__.py`, `api.py`, `cli.py`, `config.py`, `credentials.py`, `discovery.py`, `execution.py`)
- Packaging: `cli/pyproject.toml` — project name `devactive-cli`, version `0.1.0`, console script `devactive = "devactive.cli:main"`, dependency `keyring>=24`
- Entry point: `cli.py:main()` → `build_parser()` → command dispatch

### Registered CLI commands (from `cli.py:build_parser()`)

| Command | Subcommands | Implemented? | Notes |
|---------|------------|--------------|-------|
| `--version` | — | Yes | `cli.py:43` |
| `config` | `init [--api-url]`, `show`, `set api-url <value>` | Yes | `cli.py:181-221` |
| `login` | — | Yes | `cli.py:224-281` |
| `status` | — | Yes | `cli.py:284-303` |
| `setup` | — | Yes | `cli.py:616-994` (login, scan-root, discover, sync, authorize) |
| `logout` | — | Yes | `cli.py:306-338` |
| `scan-root` | `add <dir>`, `list`, `remove <dir>` | Yes | `cli.py:1014-1049` |
| `discover` | — | Yes | `cli.py:1052-1064` |
| `sync` | — | Yes | `cli.py:1079-1112` |
| `projects` | `list`, `authorize <id>`, `revoke <id>` | Yes | `cli.py:1115-1142`, `1439-1464` |
| `tasks` | `poll`, `status <id>`, `ack <id>`, `exec <id>`, `report <id>`, `propose <id>`, `apply <id>`, `repair-propose <id>`, `verify <id>` | Yes | `cli.py:1484-3172` |
| `investigate` | `<objective>` | Yes | `cli.py:1145-1411` |

### Missing commands (AGENTS.md Section 13 lists these)

- `devactive init` — NOT IMPLEMENTED (CLI README says "Authentication, discovery, tasks, and execution arrive in later stages"; `config init` exists but no standalone `init`)
- `devactive analyze` — NOT IMPLEMENTED
- `devactive fix` — NOT IMPLEMENTED (the future repair workflow per AGENTS.md §13 and §23)
- `devactive chat` — NOT IMPLEMENTED
- `devactive learn` — NOT IMPLEMENTED

### Command behaviors established from source

- `devactive config init` — writes `config.json` to OS config dir (0o600 POSIX), default API URL `http://localhost:8000`
- `devactive login` — prompts email/username + password, calls `POST /auth/login` for JWT, calls `POST /devices` to register device, stores `device_secret` in OS keyring (never plaintext), saves device UUID/username to config
- `devactive status` — shows API URL, user, device UUID, confirms device secret stored in keyring
- `devactive setup` — login/reuse device, detect project root from CWD, register scan root, discover projects, selective sync, owner-authorized project authorization (never automatic)
- `devactive logout` — revokes device remotely via `POST /devices/me/revoke`, clears local credentials
- `devactive scan-root add/list/remove` — manages permitted scan directories (excluded dirs: `.git`, `node_modules`, `.venv`, `build`, `dist`, etc.)
- `devactive discover` — lists discovered project metadata (name, path, technologies, markers)
- `devactive sync` — syncs all discovered projects to backend via `POST /projects/sync`
- `devactive projects list/authorize/revoke` — lists device projects with status; authorize/revoke require owner JWT token
- `devactive tasks poll` — claims pending deliveries, presents instructions, auto-acks, crash-recovery for claimed-but-unacked deliveries
- `devactive tasks status <id>` — inspects one delivery (status, instructions, expires_at)
- `devactive tasks ack <id>` — acknowledges a claimed delivery after presenting instructions
- `devactive tasks exec <id>` — read-only: validates instruction bundle, runs `git-status` snapshot or allowlisted inspection steps, requires `APPROVE <id>` confirmation, never writes files
- `devactive tasks report <id>` — retries submitting a stored terminal execution outcome (no re-execution)
- `devactive tasks propose <id>` — preview-only fix proposal; reads bounded files, sends to `POST /delivery/{id}/proposal`, requires `PROPOSE <id>` then `ACCEPT <id>`; no files modified
- `devactive tasks apply <id>` — applies an accepted proposal after re-verification; requires `APPLY <id> <digest>` plus per-operation confirmations (`DELETE`/`REPLACE`); hash-binding, backup to quarantine, rollback on failure, post-write verification
- `devactive tasks repair-propose <id> --plan-file ...` — converts a serialized EngineeringPlan to a supervised proposal via `POST /repair-proposal`, stores as accepted in journal
- `devactive tasks verify <id>` — creates verification run, collects read-only evidence (file_presence, static_analysis), submits results, triggers evaluation, displays decision
- `devactive investigate <objective>` — resolves project root from CWD, validates scan-root confinement, finds owner-authorized project, collects initial evidence (review_structure + inspect_dependency), iterates with backend `/devices/me/investigate`, executes local inspections, displays findings/evidence

---

## D. CLI-to-Backend Architecture and Execution Flow

The CLI is a **thin client** that talks to the FastAPI backend over HTTP (standard library `urllib`, no external HTTP client). All device-side calls use `X-Device-UUID` + `X-Device-Secret` headers; owner-side calls use `Authorization: Bearer <JWT>`.

### Flow diagram

```
CLI (local machine)                          Backend (FastAPI)
-------                                      ---------------
devactive login                              POST /auth/login  (JWT)
                                             POST /devices     (device_uuid + device_secret)
                                             [secret stored in OS keyring]

devactive setup                              POST /projects/sync  (metadata only)
                                             GET /devices/me/projects
                                             POST /projects/{id}/authorize  (owner JWT)

devactive tasks poll                         GET /devices/me/deliveries
                                             POST /.../{id}/claim
                                             POST /.../{id}/delivered  (ack)

devactive exec                               GET /delivery/{id}  (instructions bundle)
                                             [read-only git-status / inspect steps]
                                             POST /.../{id}/executions  (report outcome)

devactive propose                            GET /delivery/{id}
                                             read local files (bounded)
                                             POST /.../{id}/proposal  (preview only)

devactive apply                              GET /delivery/{id}
                                             [hash binding, preflight, backup, write, rollback]
                                             POST /.../{id}/executions  (report)

devactive investigate                        GET /devices/me/projects
                                             collect local evidence (read-only)
                                             POST /devices/me/investigate  (reason over evidence)
                                             [loop: execute inspections, resend evidence]

devactive verify                             POST /.../{id}/verify  (create run + snapshot)
                                             collect read-only evidence
                                             POST /.../{id}/verify/results
                                             POST /.../{id}/verify/evaluate
```

### Backend routes actually connected to the CLI (verified in source)

| CLI api.py function | Backend route | Auth | File in backend |
|---------------------|--------------|------|-----------------|
| `login` | `POST /auth/login` | form credentials | `app/api/routes/auth.py` |
| `register_device` | `POST /devices` | JWT | `app/api/routes/devices.py:68` |
| `sync_project` | `POST /projects/sync` | device creds | `app/api/routes/projects.py:169` |
| `list_device_projects` | `GET /devices/me/projects` | device creds | `app/api/routes/devices.py:115` |
| `authorize_project` | `POST /projects/{id}/authorize` | JWT | `app/api/routes/projects.py:212` |
| `revoke_project` | `POST /projects/{id}/revoke` | JWT | `app/api/routes/projects.py:236` |
| `list_my_deliveries` | `GET /devices/me/deliveries` | device creds | `app/api/routes/deliveries.py:196` |
| `claim_delivery` | `POST /.../{id}/claim` | device creds | `app/api/routes/deliveries.py:223` |
| `ack_delivered` | `POST /.../{id}/delivered` | device creds | `app/api/routes/deliveries.py:240` |
| `submit_execution` | `POST /.../{id}/executions` | device creds | `app/api/routes/deliveries.py:287` |
| `request_proposal` | `POST /.../{id}/proposal` | device creds | `app/api/routes/deliveries.py:316` |
| `request_repair_proposal` | `POST /.../{id}/repair-proposal` | device creds | `app/api/routes/deliveries.py:386` |
| `request_verification_run` | `POST /.../{id}/verify` | device creds | `app/api/routes/deliveries.py:471` |
| `submit_check_results` | `POST /.../{id}/verify/results` | device creds | `app/api/routes/deliveries.py:577` |
| `evaluate_verification_run` | `POST /.../{id}/verify/evaluate` | device creds | `app/api/routes/deliveries.py:652` |
| `get_delivery` | `GET /.../{id}` | device creds | `app/api/routes/deliveries.py:207` |
| `revoke_self` | `POST /devices/me/revoke` | device creds | `app/api/routes/devices.py:148` |
| `investigate_reason` | `POST /devices/me/investigate` | device creds | `app/api/routes/devices.py:200` |

### Backend investigation dispatch (service.py)

- `investigate_reason` (service.py:547) — resolves device + authorized project, redacts evidence, selects engine by `settings.investigation_engine`
- `_llm_investigate` (service.py:663) — delegates to `ai_service.generate_investigation_reasoning()`, validates provider response against allowed kinds
- `_gedem_investigate` (service.py:866) — GEDEM mathematical engine
- Both return shape: `status`, `next_inspections`, `findings`, `iteration`, `metrics`, `investigation_engine`

### Components actually connected to CLI

- **AgentRouter / SemanticIntentParser** — exist in backend (`app/ai/agent/`), used by `backend/devactive_cli.py` (separate terminal CLI), NOT connected to the `devactive` CLI package
- **InvestigationEngine** — exists (`app/ai/investigation/engine.py`), native tool path; the `devactive` CLI uses its own `_STEP_RUNNERS` in `execution.py`, not the backend InvestigationEngine directly
- **ToolRegistry / ToolExecutor** — exist (`app/tools/`), loaded at backend startup (`app/main.py:35`); not directly invoked by the `devactive` CLI
- **AgentExecutor** — exists; not connected to the `devactive` CLI
- **EngineeringPlanner** — exists (`app/ai/planning/`); used by repair-proposal backend conversion
- **Verification Engine** — exists (`app/verification/`); connected via CLI `tasks verify`
- **ProjectIntelligence / DependencyAuditor / TechnologyDetector / CodeAnalyzer / SyntaxValidator** — exist in backend; not directly connected to the `devactive` CLI

---

## E. Repository-Wide Implementation Status

### Backend architecture

- **FastAPI app** (`app/main.py`) — CORS, health endpoints, routers registered: auth, users, conversations, messages, experiences, knowledge, verification, agent_tasks, reviews, analyzer, analyzer_history, deliveries, devices, projects
- **Tools** (`app/tools/`) — `registry.py`, `executor.py`, `base.py`, `loader.py` (loads web_search, project_intelligence, project_read, project_search, project_compare, syntax_validator), plus `project_read.py`, `project_search.py`, `project_compare.py`, `project_intelligence.py`, `syntax_validator.py`, `web_search.py`
- **AI** (`app/ai/`) — `service.py`, `orchestrator.py`, `ollama.py`, `providers/`, `agent/`, `investigation/`, `planning/`, `lifecycle/`, `learning/`, `tool_reasoning.py`
- **Devices** (`app/devices/`) — `service.py` (device/project registry, investigation dispatch), `device_auth.py`, `delivery.py`, `instructions.py`, `proposals.py`, `reports.py`, `gedem_engine.py`, `investigation_metrics.py`
- **Verification** (`app/verification/`) — `service.py`, `evaluation.py`, `models.py`, `policy.py`, `runner.py`, `projects.py`, `schemas.py`
- **Database** (`app/database/`) — SQLAlchemy async, Alembic migrations, PostgreSQL
- **Auth** (`app/security/`, `app/users/`, `app/api/routes/auth.py`) — JWT, password hashing, email verification/recovery routes
- **Email** (`app/email/`) — provider interface + Resend adapter (per AGENTS.md §10)

### Knowledge infrastructure

- AGENTS.md §6: PostgreSQL remains the engineering knowledge store during hackathon; MongoDB deferred
- `app/knowledge/` — knowledge models/services exist; no MongoDB dependencies introduced (compliant)
- RAG/embeddings — `app/rag/` exists

### Gaps / divergences

- **`devactive fix` command absent** — AGENTS.md §13 identifies `devactive fix "<objective>"` as the future repair workflow; `tasks propose`/`tasks apply` provide part of the repair lifecycle but there is no top-level `fix` command
- **No live backend integration test** — all CLI tests mock `api_module._request` and keyring; no end-to-end test against a running FastAPI server
- **Agent Console** — AGENTS.md §11/§12 lists it as a future stage; frontend (`frontend/`) is Next.js but the Analyzer is protected/excluded; Agent Console implementation status not verified
- **Email verification / password recovery** — routes exist but live Resend integration not verified in this audit
- **MongoDB** — correctly not introduced (compliant with AGENTS.md §6)

---

## F. AGENTS.md Compliance Matrix

| AGENTS.md requirement | Relevant implementation | Status | Evidence | Gap |
|---|---|---|---|---|
| Native tool architecture (ToolRegistry/Executor/BaseTool) | `app/tools/registry.py`, `executor.py`, `base.py`, `loader.py` | COMPLIANT | `app/main.py:35` calls `load_tools()`; six tools registered | None |
| GEDEM decision engine, `argmax gain/cost` | `app/devices/gedem_engine.py` | COMPLIANT | `GEDemEngine.select_next_inspection`; `settings.investigation_engine` | None |
| Dual engines llm/gedem, shared constraints | `app/devices/service.py:547` (`investigate_reason`) | COMPLIANT | Dispatches to `_llm_investigate` or `_gedem_investigate`; same result shape | None |
| CLI: `login` | `cli/devactive/cli.py:224`, `api.py:69` | COMPLIANT | JWT + device registration, keyring storage | Needs live backend test |
| CLI: project discover/sync/authorize | `cli/devactive/cli.py` (setup, discover, sync, projects) | COMPLIANT | `discovery.py`, `api.py` sync/authorize | Needs live backend test |
| CLI: task poll/ack/status/exec/report | `cli/devactive/cli.py:1484-3172` | COMPLIANT | Read-only exec; ack after instructions; report retries | Needs live backend test |
| CLI: propose/apply (preview + supervised apply) | `cli/devactive/cli.py:1778-2570`, `execution.py` apply | COMPLIANT | Hash binding, digest confirmation, backup, rollback | Needs live backend test |
| CLI: investigate | `cli/devactive/cli.py:1145`, `execution.py` collect_initial_evidence | COMPLIANT | Scan-root confinement, authorized project, iterate with backend | Needs live backend test |
| CLI: verify | `cli/devactive/cli.py:2688` | COMPLIANT | Read-only evidence, submit results, evaluate | Needs live backend test |
| CLI: `fix` command | — | NOT IMPLEMENTED | No `fix` subcommand in `build_parser()` | AGENTS.md §13 future workflow |
| CLI: `init`, `analyze`, `chat`, `learn` | — | NOT IMPLEMENTED | Only `config init` exists | AGENTS.md §13 planned commands |
| Email verification + recovery (Resend) | `app/email/`, auth routes | NOT VERIFIED | Routes exist; live Resend not tested | Protected/not audited |
| MongoDB knowledge store | — | COMPLIANT (deferred) | No MongoDB dependencies; PostgreSQL used | None (intentionally deferred) |
| Agent Console | — | NOT IMPLEMENTED | Future stage per AGENTS.md §11/§12 | Not built |
| Provider independence (Baseten/Gemini) | `app/ai/providers/`, `ollama.py` | PARTIALLY COMPLIANT | Providers exist; live reachability not verified | Not tested |
| Firebase Analyzer (protected) | `frontend/` (excluded) | EXCLUDED — PROTECTED ANALYZER | Not inspected per audit rules | Audit limitation |

---

## G. Security and Reliability Findings

### Confirmed (source-verified)

1. **CLI secret storage is secure by design.** `credentials.py` uses OS keyring (Secret Service/Keychain/Credential Manager); raises `CredentialStorageError` rather than falling back to plaintext. Config file is 0o600; config dir 0o700. (`cli/devactive/credentials.py`, `config.py`)

2. **`tasks exec` is read-only.** `run_confined_step` only allows `git-status` snapshot; `run_bundle` executes allowlisted inspection steps (`inspect_source`, `review_structure`, `inspect_dependency`, `inspect_migration`) that read but never write. (`execution.py:317-743`)

3. **`tasks apply` enforces multi-factor approval.** Requires `APPROVE <id>` (propose flow: `PROPOSE <id>` then `ACCEPT <id>`), plus digest-bound confirmation and per-operation `DELETE`/`REPLACE` confirmations. Post-approval revalidation re-checks delivery status, project authorization, root, and proposal integrity. (`cli.py:2048-2570`)

4. **Apply has backup + rollback.** Quarantine backups before destructive ops; rollback restores originals on write failure; post-write hash verification. (`execution.py:1208-1271`, `cli.py:2410-2547`)

5. **Path traversal and symlink protection.** `resolve_project_root`, `locate_apply_target`, `resolve_apply_target`, `_validate_bundle_path` all reject traversal, absolute paths, drive letters, NUL bytes, and symlink escapes. (`execution.py:220-1032`)

6. **Secret redaction.** `redact_secrets` masks API keys, bearer tokens, private keys in evidence and output. (`execution.py:293-314`, `cli.py` proposes diffs through `redact_secrets`)

7. **Device/project reauthorization before execution.** `fetch_authorized_project` rechecks backend authorization status immediately before exec/apply/verify. (`execution.py:270-290`)

### Severity assessment

- No critical vulnerabilities found in source review (read-only; no live penetration testing performed).
- The main reliability gap is **absence of live end-to-end integration tests** — all CLI tests mock the HTTP layer, so backend contract drift is not caught automatically.

### Not verifiable in this audit (read-only restriction)

- Live Resend email delivery behavior
- Production CORS/trusted origins/HTTPS configuration
- Ollama/AI provider reachability from a hosted backend
- Rate limiting under load

---

## H. Test Coverage

### CLI tests inspected (not executed — no venv/pytest available in this environment)

| Test file | Stage | Mocked? | Key coverage |
|-----------|-------|---------|--------------|
| `cli/tests/test_cli.py` | 3.1 | Yes | config init/show/set, URL validation, secret masking, POSIX permissions, XDG/macOS/Windows paths |
| `cli/tests/test_auth.py` | 3.2 | Yes | login/register/store secret, logout/revoke, credential errors |
| `cli/tests/test_discover.py` | 3.3 | Yes | scan-root add/list/remove, discovery of python/node/go/nested projects, excluded dirs |
| `cli/tests/test_projects.py` | 3.4 | Yes | projects list, authorize, revoke |
| `cli/tests/test_tasks.py` | 3.5 | Yes | task list, poll claim+ack, claim conflict tolerance, status |
| `cli/tests/test_tasks_ack.py` | 3.5.1 | Yes | ack after claim, already-delivered, cancelled refusal, crash recovery |
| `cli/tests/test_exec.py` | 3.6B | Yes | exec snapshot, traversal/symlink rejection, missing/not-dir, revoked project, pending refusal, missing approval, duplicate active, timeout, truncation/redaction, cancel, interrupted recovery, journal corruption/permissions |
| `cli/tests/test_propose.py` | 3.6G | Yes | accept flow journals hashes, decline modifies nothing, wrong experience refused, oversized file refused |
| `cli/tests/test_apply.py` | 3.6H | Yes | successful apply, hash mismatch rejects all, wrong delivery/missing approval, declined refused, symlink escape, partial write rollback, interrupted recovery, duplicate/legacy refused, repair-proposal compatibility |
| `cli/tests/test_report.py` | 3.6C | Yes | execution report submission, retry, idempotency |
| `cli/tests/test_investigate.py` | Stage 1 | Yes | subcommand exists, not logged in, no scan roots, no project detected, out of scan root, unauthorized project, sufficient evidence, additional inspection roundtrip, path traversal rejection, secret redaction, provider error, malformed response, max iterations, validation rejections, collect_initial_evidence |
| `cli/tests/test_verify.py` | 7D | Yes | verify subcommand, successful flow, file_presence/static_analysis evidence, syntax fail, missing file fail, traversal, revoked device, unauthorized project, journal linkage, no project modification |

### Backend tests inspected (not executed)

65 test files in `backend/tests/` covering auth, devices, projects, deliveries, verification stages 1/2/2.5b/3b/3cd/7d, investigation engine, GEDEM budget, instruction bundles, proposals, repair planning, correction, syntax validators, email auth tokens, password recovery, etc.

### Test execution status

- **No tests were executed** in this audit. The environment lacks a Python venv with `pytest` and `keyring` installed at the expected locations (`cli/venv` referenced in README does not exist; `python3 -m pytest` and `import keyring`/`import pytest` produced no output). Running tests was not possible without installing dependencies, which is prohibited (read-only restriction).
- Tests are **inspected via source reading only**, not executed.
- Exact test commands (from README): `./venv/bin/python -m pytest cli/tests -q` (CLI), backend tests presumably `pytest backend/tests -q` — neither executed.

### Known pre-existing issues

- `frontend/README.md` is modified (75 lines deleted) in the working tree — pre-existing, not caused by this audit.
- `session-ses_dd5f.md` is untracked — pre-existing.

---

## I. Outstanding Development Work

### Critical blockers

1. **No live backend for CLI integration** — CLI commands require a running FastAPI backend at `http://localhost:8000`; no deployment or smoke-test evidence exists.
2. **No `devactive fix` command** — the top-level repair workflow from AGENTS.md §13 is absent; `tasks propose`/`tasks apply` provide the apply half but there is no `fix` entry point that combines investigate + plan + propose + apply + verify.
3. **No end-to-end tests** — all CLI tests mock HTTP/keyring; no contract tests against a real backend.

### Required improvements

1. Implement `devactive fix "<objective>"` combining investigate → EngineeringPlanner → repair-propose → apply → verify (reusing existing `execution.py` supervised apply).
2. Add live integration tests against a test backend (TestClient or running server) to catch contract drift.
3. Validate email verification / password recovery with Resend (AGENTS.md §10).
4. Confirm production configuration validation at startup (`validate_production_settings`).

### Optional enhancements

- `devactive init`, `analyze`, `chat`, `learn` commands (AGENTS.md §13 planned)
- VIP entitlement enforcement for CLI (AGENTS.md §12)
- Agent Console integration (AGENTS.md §11/§12)

### Future capabilities (per roadmap, not in scope)

- MongoDB knowledge store migration (post-hackathon)
- GEDEM comparative evaluation vs LLM (default remains `llm` until proven)
- Payments/subscriptions (Paystack/Flutterwave)

---

## J. Recommended Implementation Roadmap

1. **Stand up a test backend** — run FastAPI app against a test PostgreSQL; seed a device, project, delivery.
2. **Add CLI integration tests** — replace HTTP mocks with a real backend for at least one happy path (poll → exec → report).
3. **Implement `devactive fix`** — wire investigate + planner + repair-propose + apply + verify through existing `execution.py` and `api.py` helpers; no new execution infrastructure.
4. **Validate email auth flows** — Resend provider, verification codes, password recovery (AGENTS.md §10).
5. **Run deployment smoke tests** — registration, login, conversation persistence (AGENTS.md §12).
6. **Add GEDEM vs LLM comparative evaluation** — before promoting GEDEM from default `llm`.

All stages reuse existing architecture (ToolRegistry, ToolExecutor, InvestigationEngine, AgentExecutor, Verification Engine); no parallel systems or MCP.

---

## K. Final Verdict

1. **What is genuinely working today?** The CLI command surface (config, login/logout/status, setup, scan-root, discover, sync, projects authorize/revoke, tasks poll/ack/status/exec/report/propose/apply/repair-propose/verify, investigate) is implemented in source with unit tests. `tasks exec` is read-only; `tasks apply` is supervised with approval, hash binding, backup, and rollback. Backend routes for all device-side operations exist.

2. **What is incomplete?** `devactive fix` (and `init`/`analyze`/`chat`/`learn`); no live backend integration; no end-to-end tests; email verification/password recovery not validated live; Agent Console not built.

3. **Where does the CLI currently stand?** Foundation + task delivery + supervised apply + investigate + verify are implemented at the unit-test level. It is a **partially complete, read-mostly CLI** awaiting live backend integration and the `fix` workflow.

4. **What prevents the CLI from becoming a complete autonomous engineering interface?** Missing live backend integration, missing `fix` command, missing end-to-end tests, and no VIP entitlement enforcement. Investigation can run but cannot yet author and apply repairs end-to-end through a single `fix` command.

5. **What should be implemented next?** `devactive fix` (reusing existing apply/propose/investigate), live integration tests, email auth validation, deployment smoke tests.

6. **Does the repository comply with AGENTS.md?** Largely, for implemented areas. Native tool architecture, GEDEM, dual engines, PostgreSQL (not MongoDB), and CLI device/project/task flows are compliant. `fix`, Agent Console, VIP entitlements, and live Resend integration are not yet implemented (planned/deferred per AGENTS.md).

7. **Which requirements cannot be verified because of the protected Analyzer exclusion?** Anything involving the Firebase Hybrid Code Analyzer (frontend `/analyze` page, Firebase AI Logic SDK, `PREFER_ON_DEVICE`, App Check, `inferenceSource` reporting, reCAPTCHA, Analyzer-specific env vars, Analyzer frontend components/backend endpoints, Analyzer tests, Analyzer deployment config). The Analyzer is in `frontend/` and shares the frontend directory but was strictly excluded per audit rules.

---

## L. Audit Limitations

- **Read-only only:** No files modified, no tests executed, no commands that could change repository state run.
- **No test execution:** `pytest`/`keyring` not available in environment; tests inspected by source reading only.
- **No live backend:** All CLI HTTP calls untested against a real server; contract validity assumed from source, not verified.
- **Firebase Analyzer excluded:** Strictly per audit rules; no Analyzer files inspected, tested, or validated. Any dependency between non-Analyzer code and the Analyzer was not traced into the Analyzer implementation.
- **No network calls:** No AI providers, Resend, or external services contacted.
- **Git state:** Pre-existing `frontend/README.md` modification and untracked `session-ses_dd5f.md` left untouched.

---

### Git state confirmation

The only new change attributable to this audit is the creation of:

`CLI_REPOSITORY_AUDIT_REPORT.md`

All pre-existing changes (`frontend/README.md` modification, `session-ses_dd5f.md` untracked) remain untouched. No commits, pushes, or staging were performed.
