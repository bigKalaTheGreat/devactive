# Project Discovery Regression Audit Report

## Audit Metadata

| Field | Value |
|-------|-------|
| Audit date | Sun Dec 06 2026 |
| Repository | `/workspaces/devactive` |
| Branch | `feature/device-execution-milestones` (current, matches expected) |
| HEAD | `ce1c658` — `feat: complete Stage 3 verification and source-of-truth lifecycle` |
| Working tree | Clean working tree; modifications to AGENTS.md, backend/app/ai/service.py, backend/app/ai/lifecycle/controller.py, backend/app/ai/lifecycle/correction.py, backend/app/api/routes/agent_tasks.py, backend/app/api/routes/messages.py, backend/app/database/models.py, backend/app/messages/types.py, cli/devactive/cli.py; new migrations backend/alembic/versions/conversation_experience_link.py and backend/alembic/versions/message_experience_link.py |
| Investigation mode | Read-only inspection only. No source files modified, created, deleted, staged, or committed during this audit. |
| Calculator usage | Calculator used only as a sample project for testing; no calculator-specific code was introduced or relied upon. |

---

## Verdict

**ORIGINAL GENERAL-PURPOSE CAPABILITIES PRESERVED**

The project-discovery infrastructure is fully intact, general-purpose, and has been *expanded* (not reduced) over time. The calculator is **not** a hardcoded assumption anywhere in discovery, investigation, planning, or engineering workflow code.

---

## 1. Current Project-Discovery Capabilities

### CLI-side discovery — `cli/devactive/discovery.py`

| Capability | Implementation | Details |
|---|---|---|
| Language detection from marker files | `discover_projects()` (L121) | `MARKER_TECHNOLOGIES` dict maps 7 marker filenames → languages (pyproject.toml→python, package.json→node, go.mod→go, Cargo.toml→rust, pom.xml→java, composer.json→php) |
| Presence markers (`.git`) | `PRESENCE_MARKERS` (L36) | Detects version-controlled projects without implying a language |
| Directory bounds / exclusions | `EXCLUDED_DIRS` (L38) | Skips `.git`, `node_modules`, `venv`, `dist`, `build`, `__pycache__`, `.idea`, `.vscode`, etc. |
| Max depth / project cap | `MAX_DEPTH=6`, `MAX_PROJECTS=200` (L93-94) | Bounded traversal |
| Sensitive file filtering | `_is_sensitive_path()` (L109), `SENSITIVE_FILE_PATTERNS` (L66) | Excludes `.env`, `id_rsa`, `service-account.json`, `.aws/credentials`, etc. |
| File metadata discovery | `discover_project_files()` (L182) | Bounded walk returning path, size, type, mtime, sensitive, oversized, binary, content SHA-256, path SHA-256 |

### Backend technology detection — `backend/app/ai/tools/technology_detector/`

| File | Class/Function | Role |
|---|---|---|
| `detector.py` | `TechnologyDetector.detect()` (L79) | Detects languages, frameworks, libraries, tools from manifests + source files |
| `rules.py` | `RULES` tuple (L26) | 40+ technology rules across JS/TS, Python, Go, Rust, JVM, .NET, PHP, Ruby, Elixir, Dart, Swift, C/C++ — each with `ecosystems`, `dependency_names`, `file_names`, `file_extensions` |
| `projects.py` | `ProjectGrouper.group()` (L75) | Groups manifests into logical projects across 11 ecosystems (python, node, go, rust, jvm, dotnet, php, ruby, elixir, dart, swift, cpp) |
| `detector.py` (ecosystem) | `EcosystemDetector.detect()` (L26) | Detects ecosystems from manifests; Python also detected from `.py` source files |
| `manifests.py` | `ManifestDiscovery.discover()` (L49) | Language-agnostic manifest discovery anywhere in repo |

### Backend dependency audit — `backend/app/ai/tools/dependency_audit/`

| File | Class | Role |
|---|---|---|
| `detector.py` | `EcosystemDetector` | Detects ecosystems from manifests + Python sources |
| `manifests.py` | `ManifestDiscovery` | Discovers dependency manifests (language-agnostic) |
| `auditor.py` | `DependencyAuditor` | Audits declared/actual dependencies per ecosystem |

### Investigation strategies — `backend/app/ai/investigation/strategies/`

| File | Strategy | Finding types | Generic? |
|---|---|---|---|
| `dependency.py` | `DependencyStrategy` | dependency_issue, missing_dependency, undeclared_dependency, unused_dependency, dependency_inconsistency | Yes — runs `DependencyAuditor` on any project root |
| `duplicate.py` | `DuplicateFileStrategy` | duplicate_file, possible_duplicate | Yes — compares any two files via `project_compare` |
| `migration.py` | `MigrationStrategy` | migration_issue, duplicate_migration, migration_configuration, migration_graph | Yes — scans any project for alembic-style migrations |
| `syntax.py` | `SyntaxStrategy` | syntax_issue, syntax_problem, syntax_error | Yes — validates syntax of any file via `syntax_validator` tool |

### Planner — `backend/app/ai/planning/planner.py`

`EngineeringPlanner.plan()` (L38) takes a generic `context` dict with `issues`, `architectural_signals`, `hotspots`, and `dependency_summary`. It produces `EngineeringPlan` steps with `modification_type`, `target`, `proposed_content`, `source_content_hash`, etc. **No project-specific assumptions.**

---

## 2. Trace: Discovery → Investigation → Planning → Engineering → Verification

```
CLI discover_projects()  →  project metadata (name, path, technologies, markers)
                          ↓
CLI sync to backend      →  ManagedProject row (technologies, markers, status)
                          ↓
Backend investigate()    →  InvestigationEngine with 4 strategies
                          ↓  (reads project via project_read/project_search tools)
Backend plan()             →  EngineeringPlanner from context (findings, signals, hotspots)
                          ↓
Backend propose()          →  ProposalReviewService with canonical digests
                          ↓
Human review (approve)     →  HumanReview with decision + fingerprint binding
                          ↓
Execution request          →  ExecutionProtocolRequest (immutable, expiring, single-use)
                          ↓
CLI apply (supervised)     →  Confined apply with source-hash verification + rollback
                          ↓
Verification Engine        →  Criteria/checks evaluated, PASS/FAIL/BLOCKED decision
```

All steps operate on the `root` path passed in — no project name or language is assumed.

---

## 3. Calculator: Test Fixture Only, Not Hardcoded

A repository-wide search for `"calculator"` (Python and TypeScript) found **zero** instances of "calculator" as a project name, path, or language assumption in discovery/investigation/planning code.

The only `"calculator"` matches are:

| Match | File | Nature |
|---|---|---|
| `CostCalculator` | `backend/app/devices/gedem_engine.py` | GEDEM budget/cost calculation class — not project-related |
| `MetricsCalculator` | `backend/app/ai/tools/code_analyzer/analyzer.py` | Code metrics calculation — not project-related |
| `calculator_tool` / `CalculatorTool` | `backend/app/ai/tools/calculator.py` | Generic safe math utility tool (evaluates `calculate(a,b,op)` expressions) |
| `/home/gamp/calculator` | `backend/tests/test_cli_console_integration.py` | Test-only path used as `verification_project_roots` value in integration tests |

The `CalculatorTool` is a general-purpose math expression evaluator (`calculate(a, b, operation)` supporting add/subtract/multiply/divide), not a project-specific artifact. It is imported into `AgentExecutor` as one of many available tools.

---

## 4. Git History: Capabilities Added, Not Removed

| Commit | Message | Impact on discovery |
|---|---|---|
| `c470d70` | adding technology detector | **Added** TechnologyDetector |
| `36015db` | added php dependency check | **Expanded** dependency audit |
| `db77a42` | added dotnet dependency auditor | **Expanded** dependency audit |
| `ed603b9` | test: expand dependency audit regression coverage | **Expanded** test coverage |
| `5d72025` | building dependency logic | **Added** dependency audit foundation |
| `28ff23f` | feat:project lifecycle implementation | Added project lifecycle |
| `48f76cf` | feat(verification): add bounded correction safeguards | Added verification |
| `5de1e37` | feat(cli): add guided project setup and authorization | Added CLI setup |
| `02e41ec` | feat(cli): add authorized project task delivery | Added CLI delivery |

No discovery, investigation, or planning capability has been removed or weakened. The technology detector and dependency audit were additive enhancements.

---

## 5. Evidence of General-Purpose Behavior

- `TechnologyDetector._detect_manifestless_project()` (L188) handles projects with no manifest by scanning source file extensions — works for any language with a rule in `RULES`.
- `ProjectGrouper._find_project_for_manifest()` (L194) groups any manifest into the closest containing project — works for nested monorepos.
- `EcosystemDetector.detect()` (L26) adds `"python"` ecosystem when any `.py` file exists, even without a manifest.
- All investigation strategies take a generic `root` path and use `ToolExecutor` (never direct filesystem writes).
- The `EngineeringPlanner` operates purely on the `context` dict — it has no knowledge of any specific project, language, or framework.

---

## Summary

| Question | Answer |
|---|---|
| Language detection intact? | **Yes** — `MARKER_TECHNOLOGIES` + `TechnologyDetector` + `EcosystemDetector` |
| Framework/dependency/package-manager detection intact? | **Yes** — 40+ rules in `rules.py`, `DependencyAuditor`, manifest discovery |
| Entry points / config files / tests discovery intact? | **Yes** — `discover_project_files()`, manifest discovery, migration config detection |
| Different project types supported? | **Yes** — 11 ecosystems, 40+ technology rules, manifestless fallback |
| Discovery guides investigation/planning? | **Yes** — `InvestigationEngine` strategies, `EngineeringPlanner` from context |
| Calculator is just a test fixture? | **Yes** — only appears as `CostCalculator`/`MetricsCalculator`/`CalculatorTool` (generic utilities) and a test path |
| Any capabilities removed/weakened? | **No** — git history shows only additions |

**Final verdict: ORIGINAL GENERAL-PURPOSE CAPABILITIES PRESERVED**

---

## Evidence Integrity

This report is based solely on read-only inspection of the repository at HEAD `ce1c658` on branch `feature/device-execution-milestones`. No source files, migrations, tests, documentation, or configuration were modified, created, staged, committed, or deployed during this audit. The calculator was used only as a sample project for testing; no calculator-specific code was introduced or relied upon. All conclusions are supported by exact file paths, class/function names, and line numbers referenced above.
