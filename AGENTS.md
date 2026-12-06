DevActive — Agent Instructions
1. Project Identity
DevActive is an autonomous AI software engineering agent designed to understand, investigate, analyse, debug, improve and maintain software projects across programming languages, frameworks and platforms.

Its long-term objective is to develop independent software engineering capabilities through local AI reasoning, persistent engineering knowledge, experience-based learning and continuous evaluation.

DevActive must not become permanently dependent on external AI providers.
2. Long-Term Vision
DevActive should progressively develop the ability to:
- Understand unfamiliar software repositories.
- Identify programming languages, frameworks, dependencies and architecture.
- Investigate software defects using evidence.
- Understand the causes of technical problems.
- Develop and implement appropriate solutions.
- Validate changes using relevant tests and engineering tools.
- Learn from successful and unsuccessful engineering attempts.
- Store reusable engineering knowledge permanently.
- Retrieve and apply accumulated knowledge across projects.
- Improve its independent problem-solving capabilities over time.
The ultimate objective is an AI software engineering agent capable of independently solving increasingly complex coding problems.
3. Core Intelligence Architecture

DevActive's intelligence is built around a provider-independent reasoning and orchestration architecture.

**AI Provider Layer**

DevActive currently uses:
- Baseten
- Google Gemini

These providers supply AI inference for reasoning, understanding instructions, analysing problems, planning solutions and generating code.

The provider abstraction allows DevActive to select and use configured providers without coupling its engineering architecture to a particular model vendor.

**Engineering Orchestration Layer**

DevActive's native engineering components coordinate intelligence and execution:

- AgentRouter
- AIService and AIOrchestrator
- InvestigationEngine
- EngineeringPlanner
- AgentExecutor
- ToolRegistry and ToolExecutor

These components manage investigation, planning, tool selection, code generation, execution and engineering workflows.

**GEDEM Decision Mechanism**

GEDEM provides a mathematical decision mechanism for investigation. It operates within the shared investigation workflow alongside LLM-driven decision-making.

**Persistent Engineering Knowledge**

DevActive uses MongoDB as its dedicated persistent engineering knowledge store, while PostgreSQL remains its operational database.

**Architectural Principle**

DevActive must remain provider-independent. No external AI provider or local model should become a permanent architectural dependency. Additional inference providers, including locally hosted models, may be integrated through the existing provider abstraction when deliberately configured.
4. Existing Architecture to Preserve
The following components already exist and should be extended rather than unnecessarily rewritten:
- AgentRouter and SemanticIntentParser.
- AgentExecutor.
- AIService and AIOrchestrator.
- ToolRegistry and ToolExecutor.
- ProjectIntelligence.
- DependencyAuditor.
- TechnologyDetector.
- CodeAnalyzer.
- EngineeringPlanner.
- InvestigationEngine.
- SyntaxValidator.
- ProjectSearchTool and ProjectReadTool.
- ConversationContextService.
- ConversationSummarizer.
- Existing RAG and embedding infrastructure.
- Git-safe project modification and publishing pipeline.
Before implementing a new capability, inspect the existing implementation to avoid duplicating functionality.
5. Engineering Safety
Safety is mandatory.

Before modifying a project:
1. Identify the project root.
2. Inspect the Git working tree.
3. Understand the relevant files.
4. Gather evidence.
5. Develop an implementation plan.
6. Validate proposed file paths and operations.
7. Preserve original file contents for rollback.
After modifications:
1. Run relevant syntax checks.
2. Run appropriate tests.
3. Run applicable build and validation commands.
4. Inspect the resulting Git diff.
5. Roll back unsafe changes when necessary.
Never automatically merge pull requests.

Never overwrite unrelated user changes.

Never stage or commit files outside the intended change set.

Do not claim that a solution works without appropriate validation.
Verification Integrity Contract (mandatory)
The following invariant governs all agents and all engineering work, current and future. The detailed authoritative specification is `backend/docs/verification-integrity-contract.md`.
- Determine whether completed work satisfies its requirements using authoritative, approved requirements and independently obtained, traceable verification evidence.
- Never treat the implementation agent's assertions, confidence, explanations, generated tests, or predictions as proof of successful completion.
- Justify every verification decision with evidence relevant to the requirement being evaluated. Missing, insufficient, ambiguous, or unavailable evidence must never be interpreted as success.
- Preserve requirement authority, evidence provenance, evaluation history, and the distinction between machine verification and human approval.
- No agent may silently modify the conditions by which its own work is judged. Frozen checklists freeze text, not legitimacy: approval provenance is part of the contract.
6. Technology Standards
Backend
- Python.
- FastAPI.
- Async SQLAlchemy.
- PostgreSQL.
- Alembic.
- Pydantic Settings.
Frontend
- Next.js.
- React.
- TypeScript.
AI Providers (Production)
- Baseten.
- Google Gemini.

Ollama/local AI is not part of the current production provider architecture and must not be selected as a production default or used as an automatic fallback.
Current Engineering Knowledge Infrastructure
For the current hackathon and until the explicitly planned post-hackathon migration:
- PostgreSQL remains the store for the existing engineering experiences and reusable engineering knowledge.
- Preserve the current knowledge models, services, migrations, embeddings and retrieval implementation.
- Do not introduce MongoDB dependencies, connections, collections, migrations or data movement during the hackathon.
- Do not alter or remove existing engineering knowledge records.
MongoDB Atlas is the planned future dedicated store for persistent engineering knowledge. Integration and migration are deferred until after the hackathon, currently targeted for next week. That future work requires a separately approved migration plan.

Do not introduce additional dependencies without establishing their necessity and obtaining approval where the change affects architecture.
7. Development Principles
- Preserve existing working functionality.
- Audit existing implementations, dependencies and integration points before substantial architectural changes.
- Prefer incremental implementation.
- Keep components modular and reusable.
- Avoid unnecessary hardcoding.
- Avoid duplicated services and abstractions.
- Use asynchronous operations where appropriate.
- Handle errors explicitly.
- Use configuration rather than hardcoded credentials or environment-specific values.
- Maintain cross-platform compatibility across Linux, Windows and macOS.
- Add tests for new functionality.
- Add or update tests for architectural invariants.
- Update documentation when architecture or behaviour changes.
- Report the exact files changed and actual test results.
- Distinguish implemented capability from documentation of that capability.
- Never claim a capability is implemented without executable evidence.
- Never commit or push changes without explicit user authorization.
8. Implementation Roadmap
Development must follow the approved sequence while distinguishing current work from future architecture.
Current hackathon priorities
- Preserve the working engineering intelligence and knowledge implementation.
- Complete email verification and email-based password recovery using Resend.
- Prepare and validate the initial cloud deployment.
- Avoid unrelated architectural migrations or destabilising changes.
Engineering intelligence roadmap
Phase 0: Configure and validate Baseten and Google Gemini production providers.

Phase 1: Persistent engineering knowledge. Preserve the existing PostgreSQL implementation during the hackathon. A migration of engineering knowledge to MongoDB Atlas is planned for after the hackathon (currently targeted for next week) and must not begin without a separate approved plan.

Phase 2: Integrate and improve knowledge retrieval in analysis and coding workflows.

Phase 3: Implement and improve the engineering Learning Engine, including evidence-based extraction and verification of reusable knowledge.

Phase 4: Introduce external AI assistance and verified knowledge distillation.

Phase 5: Implement autonomy metrics and independent capability evaluation.

Phase 6: Investigate model fine-tuning and advanced local intelligence.

Phase 7: VIP entitlements, subscriptions and payment infrastructure.

Phase 8: Downloadable DevActive CLI and premium developer experience.

Do not skip phases or combine unrelated architectural changes without explicit approval. Do not treat a planned phase or migration as completed until it has been implemented and validated.
9. Agent Working Instructions
Before making changes:
- Read this document.
- Inspect relevant existing implementations.
- Identify dependencies and integration points.
- Explain the proposed approach.
- Avoid changing unrelated files.
For each implementation task:
- Follow the requested scope.
- Make the smallest coherent set of changes.
- Preserve existing interfaces unless changes are justified.
- Add or update tests.
- Run the relevant tests.
- Report files changed and validation results.
Do not claim completion when tests have not been run.

Do not silently modify architecture beyond the approved task.
10. Email-Based Authentication and Account Recovery
This section defines the approved authentication direction for DevActive. New authentication functionality must follow these principles while preserving existing accounts and authentication capabilities.
Primary Authentication Identity
- Email address is the primary authentication identity for new accounts.
- Registration uses a username, email address and password.
- Email ownership must be verified through a verification flow before the account is treated as verified.
- Email addresses must be normalized consistently and uniqueness must be enforced.
- Preserve existing users and their account records.
- Do not unexpectedly lock existing users out or silently invalidate existing sessions when introducing verification. Define and test a safe compatibility and rollout strategy.
Email Verification
- Send verification messages through the configured transactional email provider.
- Generate cryptographically secure, time-limited, single-use verification codes or tokens.
- Store only a secure hash of verification codes/tokens where applicable; never store plaintext OTPs.
- Enforce expiry, single-use semantics, maximum verification attempts and resend cooldowns.
- Invalidate older outstanding codes when a new code is issued, where appropriate.
- Apply rate limits to issuance and verification requests.
- Do not reveal sensitive account-existence information through verification responses.
- Do not expose verification codes or secrets in production API responses or logs.
Email-Based Password Recovery
- Password recovery uses the email address associated with the account.
- The backend must issue a secure, time-limited recovery code or token and deliver it through the configured email provider.
- A user must successfully complete the recovery verification step before setting a new password.
- Recovery codes/tokens must be single-use and invalidated after successful password reset.
- Apply rate limits, resend cooldowns and maximum verification attempts.
- Use generic responses that do not reveal whether an email address is registered.
- Preserve the existing password hashing implementation and JWT authentication/authorization behaviour unless a separately reviewed change is approved.
Email Provider Architecture
- Resend is the currently selected transactional email provider.
- Keep email delivery separate from authentication and account-management logic.
- Define or preserve a reusable email-provider interface; implement Resend behind that interface as a provider adapter.
- Keep provider-specific request formats, response handling and errors inside the Resend adapter.
- Handle provider timeouts, rejected requests, rate limits and delivery failures explicitly.
- Do not silently claim an email was delivered when the provider reports a failure.
- The provider must be replaceable without rewriting authentication workflows.
Configuration and Sending Domain
Use environment configuration; do not hardcode credentials or sender addresses in application code.

Expected backend configuration:
- RESEND_API_KEY
- RESEND_FROM_EMAIL
The current development sender is onboarding@resend.dev (optionally displayed as DevActive <onboarding@resend.dev>). Resend's test sender is for controlled testing and is not the final unrestricted production sender. Before sending authentication email to arbitrary users in production, configure and verify an appropriate sending domain with Resend and update RESEND_FROM_EMAIL accordingly.
- Keep API keys in local environment files or an approved secrets manager.
- Never commit .env files, API keys or other secrets to Git.
- Validate required production configuration at startup and report missing or invalid configuration without exposing secret values.
- A development mock email provider may be used for automated tests and local development, but it must be explicitly disabled in production and must not create a production verification bypass.
OTP and Account Security
- Generate codes using a cryptographically secure random generator.
- Store only secure hashes of verification and recovery codes.
- Enforce code expiry, single-use semantics, maximum attempts and resend cooldowns.
- Apply rate limits by account/email, IP address and relevant request context.
- Protect against brute force, replay, enumeration and email-sending abuse.
- Never expose OTPs, passwords, password hashes or provider credentials in production API responses or logs.
- Do not use an AI model to generate, validate or approve authentication codes.
Existing Account Compatibility and Migration
- Existing DevActive accounts and their records must be preserved.
- Do not delete, recreate or silently invalidate existing users when introducing email verification or password recovery.
- Inspect the current registration, login, user model and JWT flow before proposing schema or API changes.
- Plan any required database changes as incremental Alembic migrations.
- Preserve existing password hashing, JWT authentication, authorization and account ownership checks unless a separately reviewed change is required.
- Include rollback considerations and tests for existing accounts and newly registered accounts.
Deferred Phone Authentication
Phone-number registration, SMS verification, automated voice verification and phone-based password recovery are deferred. They are not part of the current hackathon scope and must not be implemented unless explicitly approved in a future task.
Implementation Priority
Before implementation:
1. Inspect the existing user model, registration and login routes, JWT flow, password hashing, frontend authentication state and migrations.
2. Identify the least disruptive way to add email verification and password recovery while preserving existing accounts.
3. Inspect the current Resend configuration and existing email-related code before introducing new abstractions or dependencies.
4. Propose the database, provider, API and frontend changes before implementation.
5. Implement incrementally, add tests and validate the complete registration, verification, login and recovery flows.
Do not replace the existing authentication system wholesale or introduce provider-specific shortcuts that violate these requirements.
11. Definition of Success
DevActive succeeds when it can independently understand software projects, investigate problems, implement reliable solutions, validate its work and progressively improve through persistent, evidence-based engineering knowledge.

External AI providers should become optional sources of assistance rather than permanent dependencies.
12. Initial Deployment Direction
The following is the intended initial deployment architecture. It is a plan, not a statement that DevActive has already been deployed.
- Frontend: Vercel for the Next.js application.
- Backend: Render or another explicitly approved hosting provider for the FastAPI application.
- Application database: managed PostgreSQL.
- Current engineering knowledge store during the hackathon: the existing PostgreSQL implementation.
- Transactional email: Resend.
- Production AI inference: a cloud-accessible provider or an explicitly approved hosted model. A local Ollama instance is not automatically accessible to a cloud-hosted backend.
Platform-provided subdomains may be used for the initial launch; a custom domain is optional at this stage.

Before deployment:
- Confirm the Git working tree and repository state.
- Ensure secrets, .env files, local databases, virtual environments and generated build artifacts are not committed.
- Configure production environment variables through the hosting provider's secret/configuration facilities.
- Configure CORS, trusted origins, HTTPS, database connectivity, migrations, health checks and production logging appropriately.
- Verify that production email uses an approved verified sending domain rather than relying on the Resend test sender.
- Confirm that the configured AI provider is reachable from the hosted backend.
- Run deployment smoke tests and verify registration, login, conversation persistence and other critical workflows.
Do not claim deployment is complete until the services are deployed and their critical workflows have been tested.
Future Architecture: Engineering Verification Engine and Agent Console
The Verification Engine is under staged, separately approved implementation: Stage 1 (task, ground-truth and checklist foundation), Stage 2 (evidence-linked check runner), Stage 2.5 (approval provenance and snapshots), and Stage 3 (3B criterion evaluation; 3C scoring, coverage and overall decisions; 3D evaluation APIs) are implemented. Correction loops, work memos, human review, and the Agent Console remain future stages. Do not implement any stage until a separately approved task requires it. All verification work is governed by the Verification Integrity Contract (`backend/docs/verification-integrity-contract.md`).
Engineering Verification Engine
The Verification Engine validates engineering work against authoritative ground truth instead of trusting implementation output.
- Generate structured verification checklists from user requirements and acceptance criteria.
- Discover applicable verification tools dynamically based on project technology and environment.
- Inspect changed files and relevant surrounding code.
- Run syntax checks, static analysis, tests, builds and relevant security checks.
- Verify API contracts, database changes and regressions.
- Compare implementation results against authoritative ground truth.
- Collect evidence for each checklist item.
- Distinguish passed, failed, skipped, incomplete and blocked checks.
- Calculate configurable verification scores and thresholds.
- Retain verification history.
Integrate with the existing AgentExecutor, ToolRegistry and orchestration architecture. Avoid duplicate validation systems: extend the existing validators, syntax checkers, test runners and investigation tools rather than building parallel ones.
Ground Truth and Thresholds
Ground truth must derive from approved requirements, acceptance criteria, project contracts, documented constraints and expected behavior.
- Support configurable weighted thresholds, such as 95%.
- Mandatory checks remain hard gates. Critical security failures, data-integrity failures and unmet mandatory requirements cannot be overridden by a high overall score.
- Possible outcomes: VERIFIED, PARTIALLY VERIFIED, UNVERIFIED, FAILED.
- Skipped or unavailable checks must never count as passed.
Automatic Correction and Reruns
1. Execute implementation.
2. Run verification checklist.
3. Compare results against ground truth.
4. Identify failed checks and evidence.
5. Give the agent actionable correction instructions.
6. Correct the implementation.
7. Rerun verification.
8. Compare results with previous runs.
9. Continue until mandatory checks pass and the configured threshold is achieved.
- Include retry limits, execution budgets and time budgets to prevent endless loops.
- Every rerun must retain its results, evidence, timestamps and relationship to earlier runs.
Agent Console
The human reviewer must be able to:
- View tasks, plans and checklists.
- Inspect changed files and diffs.
- Inspect individual verification results and evidence.
- See the threshold and actual score.
- See failed, skipped and incomplete checks.
- Submit memos with observations, corrections, additional requirements and review instructions.
- Request reruns and additional checks.
- Approve, reject or request corrections.
- Inspect verification and memo history.
Submitted memos must become part of the task's review context and be considered during subsequent agent corrections and verification.
Technical verification and human approval must remain separate decisions: a VERIFIED score does not equal human approval, and human approval must not be recorded unless a human explicitly gives it.
Architecture Flow
User Task
→ Agent Router
→ Project Intelligence
→ Engineering Planner
→ Agent Executor
→ Verification Engine
→ Ground Truth Comparison
→ Verification Evidence
→ Agent Correction/Rerun Loop
→ Agent Console Review
→ Human Approval
→ Authorized Completion
Knowledge Distinction
Keep these concepts separate:
- Engineering Experiences: task-specific records of what was attempted and observed.
- Reusable Knowledge: curated, verified lessons reusable across projects.
- Verification Evidence: per-check results proving a specific implementation meets ground truth.
- Human Approval: an explicit reviewer decision, never inferred from scores or evidence.
Do not merge them into one model.
Safety and Roadmap
- Document safe execution boundaries before enabling autonomous verification and correction.
- Protect secrets: verification evidence and logs must never contain credentials, tokens, keys or personal data.
- Require explicit authorization for destructive operations and deployment.
- Require human approval for high-risk changes.
- Later verification stages (scoring and decisions, correction loops, work memos, human review, Agent Console) remain future work after authentication hardening and deployment preparation. Do not implement any unapproved stage.
- MongoDB remains deferred until after the hackathon. PostgreSQL remains the current engineering knowledge store.
- Do not implement the Agent Console or any unapproved verification stage in this task.
Future Product: VIP Access, CLI and Monetisation
This section defines future commercial requirements for DevActive. These requirements are part of the long-term product vision but must not interrupt the existing engineering roadmap.
1. Product Access Levels
DevActive will eventually support two primary access levels:
Free
- Access to the web application.
- Basic AI coding assistance.
- Basic engineering knowledge capabilities.
- Access subject to defined usage limits.
VIP
- All Free capabilities.
- Access to the downloadable DevActive CLI.
- Advanced repository analysis.
- Expanded engineering knowledge capabilities.
- Advanced autonomous coding workflows.
- Higher AI usage limits and additional premium capabilities.
Access levels must be enforced by the backend, not merely by frontend visibility controls.
2. DevActive CLI
DevActive will provide a downloadable command-line application for VIP subscribers.

Supported platforms:
- Linux
- Windows
- macOS
Planned commands include:
- devactive login
- devactive init
- devactive analyze
- devactive fix
- devactive chat
- devactive learn
The CLI should integrate with the existing DevActive backend, authentication system, AI services and persistent engineering knowledge.

CLI access and premium operations must require a valid VIP entitlement.

The CLI must not duplicate the backend's engineering intelligence or independently maintain conflicting knowledge systems.
3. Payments and Subscriptions
DevActive will introduce a payment system that allows users to purchase VIP access.

Requirements:
- Free and VIP subscription plans.
- Secure payment processing.
- Subscription lifecycle management.
- Payment verification.
- Webhook processing.
- Subscription renewal and expiration.
- Cancellation and entitlement updates.
- Transaction history.
- Payment and subscription audit records.
Potential payment providers include Paystack and Flutterwave. Final provider selection will happen during the monetisation phase.

Never activate VIP privileges based solely on a frontend payment-success message. Payment confirmation must be independently verified by the backend.
4. Entitlement Architecture
Implement a central entitlement system that determines what each user can access.

Entitlements should be checked by the backend for:
- CLI authentication and usage.
- Premium AI features.
- Advanced autonomous coding capabilities.
- Premium knowledge and learning functionality.
The architecture should support additional subscription tiers and premium features without requiring major changes to existing application logic.
5. Development Priority
These requirements are future milestones.

The current development roadmap remains authoritative:
1. Phase 1 — Persistent Engineering Knowledge.
2. Phase 2 — Knowledge Retrieval.
3. Phase 3 — Learning Engine.
4. Phase 4 — External AI Assistance and Verified Knowledge Distillation.
5. Phase 5 — Autonomy Metrics and Evaluation.
6. Phase 6 — Model Fine-tuning and Advanced Local Intelligence.
After the core engineering intelligence is sufficiently mature, introduce:
7. Phase 7 — VIP Entitlements, Subscription and Payment Infrastructure.
8. Phase 8 — Downloadable DevActive CLI and Premium Developer Experience.
The CLI and monetisation architecture must integrate with the existing system rather than compromise its engineering intelligence roadmap.

Do not implement these future milestones during an earlier phase unless explicitly instructed.

13. DEVACTIVE PROJECT DISCOVERY, MANAGEMENT, CLI AND CLOUD CONNECTIVITY
This section is the approved roadmap entry for connecting DevActive Cloud, the independently installable DevActive CLI, and the Agent Console. It adds direction only; it does not change the Verification Integrity Contract, existing authorization safeguards, or the phased roadmap above. Where this section refers to a future stage, that stage requires its own separately approved task before implementation.
Product objective
Users should be able to:
1. Create a DevActive account.
2. Install the independently distributable DevActive CLI.
3. Authenticate using their existing DevActive account.
4. Register their computer as a DevActive device.
5. Discover software projects on their local computer.
6. See discovered projects in the Agent Console.
7. Explicitly authorize selected projects.
8. Revoke project access at any time.
9. Submit engineering tasks through the CLI or Agent Console.
10. Have DevActive execute authorized work locally under strict execution controls.
11. Review changes, verification evidence and human approval requests.
Required capabilities
- Linux, Windows and macOS support.
- Multiple devices per user.
- Multiple projects per device.
- Local project discovery.
- Project ownership and authorization.
- Device registration and revocation.
- Secure cloud-to-CLI communication.
- Controlled local execution.
- Agent Console integration.
- Future Git repository integration.
- Future team accounts.
Critical distinction: discovery is not authorization
- Project discovery MUST NOT automatically authorize project access.
- The CLI may report project names, paths and limited metadata (for example detected technologies or marker files) only from explicitly permitted scan locations.
- The user must explicitly authorize each project before DevActive can access its contents or execute tasks against it.
- Do not indiscriminately scan the entire filesystem. Discovery locations are user-configured; safe defaults must exclude `.git`, `node_modules`, virtual environments, build directories and other irrelevant folders.
- A newly discovered project has status `DISCOVERED` (or `AWAITING_AUTHORIZATION`). Only explicitly authorized projects become available for task execution, and authorization is rechecked immediately before execution.
Native local CLI workflows
- DevActive must support project-independent terminal workflows, including `devactive investigate "<objective>"`.
- The future repair workflow is `devactive fix "<objective>"`.
- The CLI must operate from explicitly authorized project roots without requiring DevActive source code to be copied into target projects.
- Local filesystem access and execution must remain on the user's machine through the authenticated CLI.
- The cloud backend must not assume that it can access arbitrary local filesystem paths.
- Preserve and integrate with the native architecture listed in Section 5, including AIService and configured providers, ToolRegistry and ToolExecutor, InvestigationEngine, EngineeringPlanner, AgentExecutor, the Verification Engine, and the device authentication and delivery architecture in this section.
- Do not introduce MCP or a competing agent or tool framework.
- Existing CLI access and premium-operation entitlement requirements remain in force.
Autonomous repair safety
- The future `devactive fix` workflow is not complete until it supports investigation based on actual local evidence, engineering planning based on findings, explicit approval before protected modifications, supervised local execution, test execution with captured results, independent Verification Engine evaluation, traceable reporting, and explicit human review where required.
- Investigation alone does not authorize source modification.
Implementation roadmap
1. Project Discovery, Management and CLI Architecture Audit.
2. Persistent Project Registration and Ownership.
3. CLI Foundation, Installation and Authentication.
4. Device Registration and Local Project Discovery.
5. Explicit Project Authorization and Revocation.
6. Secure Cloud-to-CLI Communication.
7. Agent Console Integration.
8. End-to-End Security and Lifecycle Testing.
9. Public CLI Distribution and Deployment.
Do not rewrite unrelated AGENTS.md sections or duplicate existing requirements when implementing this roadmap.

14. Firebase Hybrid Code Analyzer — Approved Architecture
This section records permanent decisions for the separate browser-based Hybrid Code Analyzer feature. It adds direction only; it does not change the Verification Integrity Contract, existing authorization safeguards, or the phased roadmap above. Where this section refers to a future stage, that stage requires its own separately approved task before implementation.
- DevActive retains its existing Baseten/Gemini AI orchestration. The existing AI chat, Agent Console, CLI, and Verification Engine must not be modified to implement this feature.
- Firebase is a separate browser-based code-analysis feature. It must never replace, wrap, or silently fall back to the existing Baseten/Gemini orchestration.
- Use the official Firebase AI Logic Web SDK hybrid inference API, version 12.5.0 or later (`firebase/ai`: `getAI`, `getGenerativeModel`, `GoogleAIBackend`, `InferenceMode`).
- Use `PREFER_ON_DEVICE`. Firebase handles cloud fallback. Never implement a separate Chrome Prompt API router.
- Use actual Firebase `response.inferenceSource` metadata to report `ON_DEVICE` or `IN_CLOUD`. Never simulate, infer, or manually toggle inference-origin labels. A label may be displayed only when confirmed by the actual response.
- Firebase App Check is required for cloud inference. Use an officially supported web attestation provider. Never put service-account credentials or private API secrets in frontend code; read only public configuration through `NEXT_PUBLIC_FIREBASE_*` environment variables.
- Clearly disclose that cloud fallback may transmit submitted code to a cloud-hosted model. Do not describe `PREFER_ON_DEVICE` as a guarantee of local execution.
- Do not claim on-device support on unsupported browsers or hardware. Compatible on-device demonstration target: desktop Chrome 139 or later, with the required model and browser capabilities available.
- Automated tests must use mocks for the Firebase SDK and must never claim mocked tests prove genuine on-device execution.

15. Dual Investigation Engine Architecture and GEDEM Decisioning — Approved Architecture
This section records permanent project-wide requirements for the investigation engines. It extends the existing InvestigationEngine and native CLI architecture without replacing or weakening the Verification Integrity Contract, authorization safeguards, evidence integrity rules or phased roadmap.
Dual selectable engines
DevActive must support two selectable investigation engines:
- `llm`: the existing LLM-driven investigation engine.
- `gedem`: the mathematical GEDEM decision engine.
Configuration must use:
`DEVACTIVE_INVESTIGATION_ENGINE=llm`
The default remains `llm` until GEDEM has passed independent testing and comparative evaluation. Unknown or invalid configuration must be handled explicitly rather than silently selecting an unintended engine.
Both engines must use shared:
- AI provider configuration.
- CLI inspection tools.
- Evidence schemas.
- Project authorization.
- Filesystem confinement.
- Security and redaction controls.
- Evidence integrity rules.
Do not silently replace the existing LLM engine when implementing GEDEM.
GEDEM mathematical decision rule
The intended decision rule is:
\[
a_t^* = \arg\max_{a \in T} \frac{\mathbb{E}[\Delta I(O;E_{t+1}) \mid a,E_t,\theta]}{C(a)}
\]
Where:
- \(O\) is the engineering investigation objective.
- \(E_t\) is accumulated evidence.
- \(T\) is the set of permitted inspection actions.
- \(\theta\) is model-learned engineering knowledge.
- \(\Delta I\) is expected information gain.
- \(C(a)\) is measurable inspection cost.
- \(a^*\) is the selected next inspection.
The mathematical decision must happen in executable code. GEDEM must calculate action scores and select the highest-scoring permitted action.
The LLM may interpret objectives, identify uncertainties, and propose candidate inspections or information-gain estimates. However:
- The model must not control final action ranking.
- The model must not invent authoritative inspection costs.
- The model must not bypass permitted inspection tools.
- GEDEM must calculate scores and select the highest-scoring permitted action.
Heuristic information-gain estimates must be explicitly identified as estimates, not exact information-theoretic measurements.
Relationship between model intelligence and mathematics
Preserve the distinction between:
1. Foundation-model intelligence: Baseten/Gemini and other configured providers' learned capabilities.
2. Mathematical decision engine: explicit information-gain and cost-based action selection.
3. Engineering experience learning: future improvement using observed investigation outcomes.
4. Independent verification: evidence-based evaluation of completed work.
Do not modify foundation-model weights or claim that DevActive is retraining its provider models unless a separately approved implementation explicitly introduces that capability.
Evidence-driven investigation loop
The intended workflow is:
1. Receive an engineering objective.
2. Discover the project using generic project-independent mechanisms.
3. Collect initial local evidence.
4. Represent uncertainties and unresolved evidence gaps.
5. Identify permitted candidate inspections.
6. Estimate expected information gain.
7. Calculate measurable inspection costs.
8. Select the highest-value action using the mathematical decision rule.
9. Execute the inspection locally.
10. Validate and accumulate its evidence.
11. Repeat until an explicit stopping condition is reached.
12. Produce findings supported by traceable evidence.
The complete accumulated evidence must remain available across reasoning rounds.
Do not introduce hardcoded project names, language-specific investigation scripts, or task-specific keyword dispatch as substitutes for general reasoning.
Token efficiency and resource measurement
Token efficiency is a measurable engineering objective. Track separately:
- Provider input tokens.
- Provider output tokens.
- Provider calls.
- Local inspections.
- Evidence bytes transmitted.
- Investigation duration.
- Estimated provider cost where pricing is configured.
Use actual provider usage metadata where available. Clearly label estimates when actual usage is unavailable.
Minimize duplicate evidence, unnecessary source excerpts and repeated context while preserving evidence provenance and finding support.
Do not claim GEDEM reduces tokens or costs until comparative measurements demonstrate it.
Evidence integrity
Both investigation engines must preserve these rules:
- Findings must reference valid submitted evidence.
- `CONFIRMED_BUG` requires successful, non-truncated supporting evidence.
- `NO_CONFIRMED_PROBLEM` requires successful, relevant inspection evidence.
- Only `INSUFFICIENT_EVIDENCE` may have empty supporting evidence references.
- Failed or truncated evidence cannot independently support confirmed findings.
- Model confidence and assertions are not independent proof.
- Missing evidence is never success.
- AI findings are not independently verified merely because they reference evidence.
The Verification Integrity Contract remains authoritative for completed-work verification.

16. Native Tool Architecture — Authoritative Shared Infrastructure
DevActive maintains a single, authoritative native tool architecture. All
decision mechanisms (LLM-driven or GEDEM mathematical) must operate within
this shared infrastructure. No parallel tool registry, executor, or
filesystem-inspection system may be created merely to support another
decision engine.

Tool registration.
- All tools are registered in the central ToolRegistry
  (app/tools/registry.py). Each tool implements BaseTool
  (app/tools/base.py) and exposes a unique name, description, and
  async execute method.
- ToolExecutor (app/tools/executor.py) is the single execution
  entry point. It looks up a tool in the registry, executes it, and
  normalizes the result into ToolExecutionResult.
- Tool loading (app/tools/loader.py) registers the canonical tool set
  at application startup: web_search, project_intelligence,
  project_read, project_search, project_compare, syntax_validator.
- Tools register themselves; no tool is invoked outside the registry.

Tool definitions and schemas.
- BaseTool.metadata() returns name and description for the reasoning
  layer. ToolResult (success, data, error) is the uniform result type.
- Tool arguments are validated by each tool's execute implementation.
- Execution failures are returned as ToolResult(success=False, ...),
  never raised as exceptions across the registry boundary.

Tool discovery and availability.
- ToolRegistry.describe_tools() returns metadata for all registered
  tools. The reasoning layer inspects this to understand available
  capabilities.
- ToolExecutor.available_tools() mirrors the registry listing.

Authorization and project boundaries.
- project_read and project_search enforce project-root confinement
  lexically and at resolve time (resolve() + relative_to containment).
- The InvestigationEngine (app/ai/investigation/engine.py) uses
  ToolExecutor to run project_read and project_search, never direct
  filesystem access.
- CLI-side inspection (cli/devactive/execution.py) enforces
  scan-root confinement, path validation, and project-root containment
  before any local execution.

Tool selection vs tool execution.
- Selecting a tool and executing it are separate responsibilities.
- A decision mechanism may select a tool or action, but it must not
  bypass the established execution safeguards (validation, confinement,
  redaction, budget, authorization).
- Tool results enter the existing result-handling architecture
  (ToolResultReasoner in app/ai/tool_reasoning.py converts results into
  structured reasoning context).

Evidence production and resource limits.
- Tools produce evidence through ToolResult and ToolExecutionResult.
- Evidence is bounded, redacted, and tagged with success/truncation
  status before being submitted to reasoning.
- File reads are capped (MAX_FILE_SIZE, MAX_DIR_ENTRIES,
  MAX_FILE_READ_BYTES). Timeouts apply per execution.

Security enforcement.
- No tool may write files, run shell commands, or access the network
  except through explicitly registered, reviewed capabilities.
- Path traversal, absolute paths, drive-letter paths, and NUL bytes
  are rejected at the lexical level.
- Secrets are redacted from evidence before transmission.

All decision mechanisms must operate within this existing tool
architecture. New tools should be introduced only when they provide a
genuinely new capability, and must use established registration,
validation, authorization, and execution conventions.

17. Interchangeable Investigation Decision Mechanisms
DevActive supports two selectable investigation decision mechanisms,
configured through DEVACTIVE_INVESTIGATION_ENGINE:

- llm (default): the existing LLM-driven investigation mechanism.
  It uses the configured AI provider (via AIService) to reason over
  bounded evidence and propose inspections or terminal findings. The
  provider does not execute tools; it proposes, and the shared service
  layer validates.

- gedem: the mathematical GEDEM decision engine. It computes
  Score(a) = estimated_information_gain(a) / measured_cost(a) over
  permitted actions and selects the argmax in executable code. The
  model may supply advisory information-gain estimates, but cannot
  override mathematical selection or supply authoritative costs.

Shared constraints (apply to both engines identically):
- Both use the same AI provider configuration (for GEDEM's advisory
  gain estimates and for the LLM's reasoning).
- Both use the same CLI inspection tools (inspect_source,
  review_structure, inspect_dependency, inspect_migration).
- Both share the same evidence schema, validation, and redaction.
- Both are bound by the same project authorization and device
  authorization gates.
- Both operate within the same filesystem confinement and scan-root
  boundaries.
- Both enforce the same evidence integrity rules
  (Section 16 of this document).
- Both produce results through the same shared investigation result
  contract (status, next_inspections, findings, iteration, metrics,
  investigation_engine).

Switching mechanisms must not require changing the CLI command,
project structure, tools, authorization, or downstream engineering
workflow. The default remains llm until GEDEM has passed independent
testing and comparative evaluation. Invalid configuration is rejected
explicitly, never silently reinterpreted.

Do not claim the mathematical mechanism is superior without
comparative evidence.

18. Shared Investigation Lifecycle
The investigation lifecycle is a shared engineering capability owned
by no single decision mechanism. It applies equally to the LLM and
GEDEM engines:

1. Receive an engineering objective (from user, task, or CLI).
2. Understand the relevant project context (markers, technologies,
   structure — discovered generically, never hardcoded).
3. Discover available capabilities (registered tools, permitted
   inspection kinds).
4. Establish investigation context (objective, evidence set,
   iteration count, metrics).
5. Identify uncertainties and evidence gaps from accumulated evidence.
6. Determine eligible actions (permitted inspection kinds and targets).
7. Select an action through the configured decision mechanism (LLM
   proposal or GEDEM argmax).
8. Execute the selected action through the existing tool architecture
   (CLI local execution or InvestigationEngine tool path).
9. Collect and validate results (success/failure, truncation,
   redaction, evidence integrity).
10. Update accumulated knowledge and evidence (append new evidence,
    retain full history across rounds).
11. Select subsequent actions (repeat from step 5 as needed).
12. Determine whether investigation should continue or terminate
    (sufficient findings, insufficient evidence, budget exhaustion,
    stopping threshold).
13. Produce findings and traceable evidence (classification,
    evidence_ids, confidence as advisory only).
14. Hand results to downstream engineering capabilities (planning,
    delivery, verification).

The next action is determined dynamically from the objective,
available capabilities, current context, evidence, constraints, and
selected decision mechanism. Do not hardcode predetermined
investigation sequences or topic-specific keyword dispatch.

19. Architecture Evolution and Approval Discipline
AGENTS.md is a project architectural authority, but it does not
silently authorize arbitrary architectural changes. Before introducing
a new framework, agent architecture, tool system, execution system,
provider abstraction, database, knowledge store, workflow engine,
major service boundary, autonomous permission, or parallel subsystem,
the agent must establish:

1. The existing capability and its current state.
2. The specific limitation it addresses.
3. Why extending the existing architecture is insufficient.
4. The proposed alternative.
5. Compatibility implications with existing components.
6. Maintenance cost and long-term ownership.
7. Security and authorization implications.
8. Whether explicit approval is required.

Prefer a minimal extension to an established architecture when it
satisfies the requirement. Do not create duplicate systems that
perform the same responsibility. If the actual implementation
contradicts the intended architecture, document the findings and stop
for approval before making changes.

20. Implementation Truth and Documentation Accuracy
Documentation must accurately distinguish actual implementation from
intended architecture. Use explicit distinctions:

- Implemented: present in code with regression tests.
- Tested: covered by focused and regression tests.
- Partially implemented: present but not fully integrated or verified.
- Experimental: proof-of-concept, not production-ready.
- Planned: approved direction, not yet built.
- Deferred: intentionally postponed to a future phase.

Do not represent an architectural goal as an operational capability.
Do not assume a passing unit test proves full operational integration.
Do not assume a component is integrated merely because its class,
endpoint, or configuration exists. Integration must be supported by
evidence from the actual execution path.

When documentation and code disagree about what is implemented, the
code is the source of truth. Update documentation when architecture
or behaviour changes; never let documentation drift from
implementation.

21. GEDEM Integration Audit Report
This section records the findings of the GEDEM integration audit
and the corrections applied to align GEDEM with DevActive's native
tool architecture.

21.1 Existing LLM tool-selection architecture
The LLM mechanism uses AIService.generate_investigation_reasoning()
(app/ai/service.py:361), which calls the configured AI provider
directly with bounded evidence. The provider proposes inspections
(next_inspections) or terminal findings (findings). The service layer
(app/devices/service.py:_llm_investigate) validates proposed
inspections against allowlisted kinds, path safety, dependency
references, and cost constraints; it validates findings against
evidence-reference integrity rules (Section 16). The LLM never
executes tools directly.

21.2 Existing native tool registry and executor
The native tool architecture consists of:
- ToolRegistry (app/tools/registry.py): central registration and
  dispatch.
- ToolExecutor (app/tools/executor.py): normalized execution through
  the registry.
- BaseTool (app/tools/base.py): abstract interface (name, description,
  execute, metadata).
- ToolResult (app/tools/base.py): uniform result type.
- load_tools() (app/tools/loader.py): registers six tools at startup
  (web_search, project_intelligence, project_read, project_search,
  project_compare, syntax_validator).
- Tools are loaded in app/main.py:32 and backend/devactive_cli.py:92.

21.3 Actual GEDEM action-selection implementation
GEDEM (app/devices/gedem_engine.py) implements
a* = argmax over permitted actions of
estimated_information_gain / measured_cost. It generates candidate
inspections (review_structure, inspect_dependency, inspect_source,
inspect_migration) from evidence gaps and heuristic rules, estimates
gain via heuristic-first evaluation with optional AI provider advisory
input, calculates measured cost from previously collected evidence
(evidence-based, no direct filesystem access), and selects the argmax
in executable code (GEDemEngine.select_next_inspection).

21.4 Whether GEDEM selects from existing native tool capabilities
GEDEM does not select from the native ToolRegistry. It selects from
InspectionCandidate actions using INSTRUCTION_KINDS
(gedem_engine.py:34) that exactly match the CLI's allowlisted
inspection kinds (cli/devactive/execution.py:362). GEDEM's selected
candidate is converted to a next_inspections entry in
app/devices/service.py:_gedem_investigate, which the CLI then executes
through its own local inspection runners
(cli/devactive/execution.py:_STEP_RUNNERS), not through the native
ToolExecutor.

21.5 Whether GEDEM has introduced parallel inspection or execution infrastructure
No. GEDEM uses the same INSTRUCTION_KINDS as the CLI, shares the same
evidence schema and validation, and does not introduce a separate
executor. Selected inspections are returned to the CLI for local
execution through the existing CLI runners. Cost calculation uses
collected evidence rather than direct filesystem reads, eliminating
the previous parallel filesystem-inspection path.

21.6 Whether engine switching is genuinely functional
Yes. settings.investigation_engine (app/core/config.py:113) selects
between "llm" and "gedem". investigate_reason
(app/devices/service.py:547) dispatches to _llm_investigate or
_gedem_investigate based on the setting. Both return the same result
shape (status, next_inspections, findings, iteration, metrics,
investigation_engine). The CLI loop (cli/devactive/cli.py:cmd_investigate)
is engine-agnostic: it sends evidence, receives next_inspections or
findings, and executes inspections locally regardless of engine.

21.7 Architectural discrepancies (corrected)
1. GEDEM's separate INSTRUCTION_KINDS abstraction — CORRECTED.
   gedem_engine.py INSTRUCTION_KINDS now exactly matches the CLI's
   INSTRUCTION_KINDS (cli/devactive/execution.py:362). Both define
   the same set: inspect_source, review_structure,
   inspect_dependency, inspect_migration. GEDEM selects only actions
   the CLI can execute.

2. Direct filesystem access in GEDEM cost calculation — CORRECTED.
   CostCalculator no longer reads the filesystem (os.listdir,
   os.path.getsize removed). Cost estimation uses previously collected
   evidence: byte length of matching excerpts for bytes cost, line
   count of directory-listing excerpts for entries cost, bounded
   defaults when no matching evidence exists.

3. Evidence budgeting and candidate generation internal to
   gedem_engine.py — UNCHANGED (documented design decision, not a
   discrepancy requiring correction).

21.8 Corrections implemented
- Removed direct `os` filesystem access from CostCalculator.
  calculate_cost() now accepts collected evidence instead of
  project_root, estimating costs from evidence excerpts.
- InformationGainEstimator now uses deterministic heuristic gain
  by default (no AI provider call required). The provider is
  consulted only as optional advisory input, with minimal relevant
  evidence filtered to the candidate's action/path.
- GEDemEngine.select_next_inspection() no longer takes project_root;
  cost estimation uses evidence only.
- _gedem_investigate in app/devices/service.py no longer passes
  project_root to the GEDEM engine.

21.9 Relevant file paths
- app/devices/gedem_engine.py — GEDEM engine, candidates, cost model
- app/devices/investigation_metrics.py — token/effort metrics
- app/devices/service.py — investigation dispatch (_llm_investigate,
  _gedem_investigate), evidence validation
- app/core/config.py — investigation_engine setting and gedem budgets
- app/tools/registry.py — ToolRegistry
- app/tools/executor.py — ToolExecutor
- app/tools/base.py — BaseTool, ToolResult
- app/tools/loader.py — load_tools()
- app/ai/investigation/engine.py — InvestigationEngine (native tool path)
- cli/devactive/execution.py — CLI inspection runners and validation
- cli/devactive/cli.py — cmd_investigate loop
- cli/devactive/api.py — investigate_reason HTTP helper

22. AGENTS.md Change Report
Original document structure: 16 numbered sections covering project
identity, vision, intelligence architecture, AI provider policy,
existing architecture to preserve, engineering safety, technology
standards, knowledge infrastructure, development principles,
implementation roadmap, agent working instructions, email-based
authentication, definition of success, deployment direction,
verification engine, VIP/CLI/monetisation, project discovery/CLI,
Firebase hybrid analyzer, and dual investigation engine/GEDEM.

22. AGENTS.md Change Report
Original document structure: 16 numbered sections covering project
identity, vision, intelligence architecture, AI provider policy,
existing architecture to preserve, engineering safety, technology
standards, knowledge infrastructure, development principles,
implementation roadmap, agent working instructions, email-based
authentication, definition of success, deployment direction,
verification engine, VIP/CLI/monetisation, project discovery/CLI,
Firebase hybrid analyzer, and dual investigation engine/GEDEM.

Architectural ambiguities identified:
- The native tool architecture (ToolRegistry, ToolExecutor, BaseTool,
  load_tools) was not documented as authoritative shared
  infrastructure.
- The distinction between LLM and GEDEM decision mechanisms existed
  in Section 16 but the shared constraints binding both engines were
  not enumerated.
- The shared investigation lifecycle (steps 1-14) was not documented
  as a capability owned by no single engine.
- GEDEM's relationship to the native ToolRegistry was not analyzed or
  disclosed.
- Architecture evolution/approval discipline and implementation
  truth/documentation accuracy principles were not codified.

Sections added or revised:
- Section 17 (new): Native Tool Architecture — Authoritative Shared
  Infrastructure.
- Section 18 (new): Interchangeable Investigation Decision
  Mechanisms (complements existing Section 16).
- Section 19 (new): Shared Investigation Lifecycle.
- Section 20 (new): Architecture Evolution and Approval Discipline.
- Section 21 (new): Implementation Truth and Documentation Accuracy.
- Section 21 (new): GEDEM Integration Audit Report.
- Section 22 (new): AGENTS.md Change Report.
- Section 23 (new): Progressive Correction Integrity Rules.

Important existing rules preserved:
- All Sections 1-16 remain unchanged, including the Verification
  Integrity Contract reference, GEDEM mathematical decision rule,
  default LLM engine, evidence integrity rules, Firebase architecture,
  email authentication requirements, PostgreSQL/MongoDB direction,
  and CLI/cloud separation rules.

How shared tool architecture is now defined:
- Section 17 establishes ToolRegistry/ToolExecutor/BaseTool as the
  single authoritative system, with all decision mechanisms required
  to operate within it.

How LLM and GEDEM decision mechanisms are distinguished:
- Section 18 (with Section 16) defines both engines, their shared
  constraints, configuration control, default, and the prohibition on
  the model overriding GEDEM's mathematical selection.

How authorization, evidence, verification, and repair boundaries are defined:
- Existing Sections 6, 11, 13, 14, 16 cover these; new Sections 17
  and 18 reinforce that both engines share the same authorization,
  evidence, and safety boundaries without duplication.

git diff --check: No whitespace or conflict markers introduced.
Files changed: AGENTS.md (documentation only; no application code
modified).

23. Progressive Correction Integrity Rules
DevActive supports progressive correction: when an executed repair
fails independent verification, a subsequent correction cycle may
propose a different repair strategy rather than blindly repeating the
same failed modification. This section establishes permanent integrity
rules for that lifecycle. It does not change the Verification Integrity
Contract, existing authorization safeguards, evidence integrity rules,
attempt limits, or the phased roadmap.

Failed repairs must not be blindly repeated.
- When a correction executes but independent verification remains
  unresolved, the next cycle must re-investigate the current project
  state before proposing a new repair.
- Unresolved failures should trigger fresh investigation to inform
  subsequent repair strategies, not repetition of the same modification.

Repair identity represents the actual proposed modification.
- Repair identity must capture the actual proposed modification
  (operation type, target path, source hash, proposed content hash),
  not merely the criterion, filename, or AI-generated explanation.
- Same-file modifications are not automatically duplicates.
- Different-file modifications are not automatically new strategies.
- Materially different changes to the same file may justify a new repair
  only when repair identity evidence supports it.

Only actually executed repairs count as previous attempts.
- A repair counts as a previous attempt only when it was actually
  executed (a correction attempt exists and reached execution).
- Proposed, pending approval, rejected, blocked, or never-executed
  repairs must not be treated as failed executions and must not block a
  new repair strategy on that basis alone.

Execution history, rollback status, and verification outcomes remain distinguishable.
- CorrectionRun stop reasons (verified, retry_limit_reached,
  budget_exhausted, human_review_required, cannot_proceed,
  execution_failed, completed_unresolved, duplicate_repair,
  approval_required) must remain distinct and interpretable.
- Rollback status and independent verification outcomes must be
  preserved and distinguishable; no history row may be overwritten.

Human approval binds to the exact repair proposal.
- Approval must bind to the exact repair proposal (plan fingerprint).
- Any material change to the proposed modification invalidates previous
  approval and requires fresh review by a reviewer different from the
  requester.
- Approval does not bypass attempt limits, budgets, or duplicate
  detection.

Progressive correction respects attempt limits, execution budgets, and terminal conditions.
- Every correction cycle consumes attempt budget or stops at a terminal
  condition. Infinite retry is impossible by construction.
- Attempt limits, execution budgets, and terminal stops must not be
  weakened or bypassed to obtain a passing result.

All repairs use existing supervised execution safeguards.
- Repairs must execute through the existing supervised execution path
  (AgentExecutor through run_supervised, project-root confinement,
  timeouts, secret redaction, publishing disabled by default).
- No parallel execution infrastructure may be introduced for repairs.

Repair success is established through independent verification.
- Repair success must be established by the independent Verification
  Engine producing a VERIFIED evaluation, not by agent claims or
  execution output alone.
- Agent assertions, confidence, or explanations are not proof of
  successful repair.

Approved requirements, verification criteria, evidence integrity, and
verification policies must never be weakened.
- No change to authoritative requirements, criterion meaning,
  verification policy, thresholds, evidence rules, or evaluation
  behavior may be made to obtain a passing result.
- Frozen (approved) criteria remain immutable.

Reuse existing evidence; avoid redundant infrastructure.
- Reuse existing fingerprints, proposal validation, execution records,
  and journal evidence where reliable.
- Do not introduce redundant fingerprinting or duplicate-detection
  infrastructure parallel to the existing correction lifecycle.

When evidence is insufficient, fail safely.
- When repair identity or execution evidence is insufficient to
  determine whether a repair is new, executed, or successful, the
  cycle must fail safely rather than assume the repair is new,
  executed, or successful.
