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
DevActive's intelligence consists of three fundamental components:
Local Reasoning Engine
Ollama is the primary local AI inference provider.

The local model is responsible for reasoning, understanding instructions, analysing problems, planning solutions and generating code.
Persistent Engineering Knowledge
DevActive must maintain persistent knowledge beyond individual conversations.

Knowledge includes:
- Programming language concepts.
- Framework and library knowledge.
- Software architecture patterns.
- Debugging techniques.
- Verified solutions.
- Engineering best practices.
- Failed approaches and their explanations.
- Lessons learned from engineering tasks.
Knowledge must survive application restarts and remain available across projects.
Learning Engine
The Learning Engine records engineering experiences and converts appropriately validated experiences into reusable knowledge.

It must distinguish between:
- Proposed solutions.
- Attempted solutions.
- Validated solutions.
- Verified reusable knowledge.
- Failed attempts.
- Rejected or superseded knowledge.
Generated answers must never automatically be considered learned or verified knowledge.
4. AI Provider Policy
Supported providers:
- Ollama: primary local reasoning.
- Gemini: external AI assistance.
- Baseten Muse Spark Open 1026: external AI assistance.
External providers should assist when local reasoning is insufficient.

External responses must be evaluated and validated before their contributions are accepted as reusable knowledge.

API keys must be stored in environment variables and never committed to Git.

The architecture must remain provider-independent through the existing AIProvider abstraction.

Provider failure must be handled explicitly. Do not silently change providers or conceal inference failures.
5. Existing Architecture to Preserve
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
6. Engineering Safety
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
7. Technology Standards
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
Local AI
- Ollama.
- Local language models.
- Embedding models.
Current Engineering Knowledge Infrastructure
For the current hackathon and until the explicitly planned post-hackathon migration:
- PostgreSQL remains the store for the existing engineering experiences and reusable engineering knowledge.
- Preserve the current knowledge models, services, migrations, embeddings and retrieval implementation.
- Do not introduce MongoDB dependencies, connections, collections, migrations or data movement during the hackathon.
- Do not alter or remove existing engineering knowledge records.
MongoDB Atlas is the planned future dedicated store for persistent engineering knowledge. Integration and migration are deferred until after the hackathon, currently targeted for next week. That future work requires a separately approved migration plan.

Do not introduce additional dependencies without establishing their necessity and obtaining approval where the change affects architecture.
8. Development Principles
- Preserve existing working functionality.
- Prefer incremental implementation.
- Keep components modular and reusable.
- Avoid unnecessary hardcoding.
- Avoid duplicated services and abstractions.
- Use asynchronous operations where appropriate.
- Handle errors explicitly.
- Use configuration rather than hardcoded credentials or environment-specific values.
- Maintain cross-platform compatibility across Linux, Windows and macOS.
- Add tests for new functionality.
- Update documentation when architecture or behaviour changes.
9. Implementation Roadmap
Development must follow the approved sequence while distinguishing current work from future architecture.
Current hackathon priorities
- Preserve the working engineering intelligence and knowledge implementation.
- Complete email verification and email-based password recovery using Resend.
- Prepare and validate the initial cloud deployment.
- Avoid unrelated architectural migrations or destabilising changes.
Engineering intelligence roadmap
Phase 0: Activate and maintain local Ollama reasoning.

Phase 1: Persistent engineering knowledge. Preserve the existing PostgreSQL implementation during the hackathon. A migration of engineering knowledge to MongoDB Atlas is planned for after the hackathon (currently targeted for next week) and must not begin without a separate approved plan.

Phase 2: Integrate and improve knowledge retrieval in analysis and coding workflows.

Phase 3: Implement and improve the engineering Learning Engine, including evidence-based extraction and verification of reusable knowledge.

Phase 4: Introduce external AI assistance and verified knowledge distillation.

Phase 5: Implement autonomy metrics and independent capability evaluation.

Phase 6: Investigate model fine-tuning and advanced local intelligence.

Phase 7: VIP entitlements, subscriptions and payment infrastructure.

Phase 8: Downloadable DevActive CLI and premium developer experience.

Do not skip phases or combine unrelated architectural changes without explicit approval. Do not treat a planned phase or migration as completed until it has been implemented and validated.
10. Agent Working Instructions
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
11. Email-Based Authentication and Account Recovery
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
12. Definition of Success
DevActive succeeds when it can independently understand software projects, investigate problems, implement reliable solutions, validate its work and progressively improve through persistent, evidence-based engineering knowledge.

External AI providers should become optional sources of assistance rather than permanent dependencies.
13. Initial Deployment Direction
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

14. DEVACTIVE PROJECT DISCOVERY, MANAGEMENT, CLI AND CLOUD CONNECTIVITY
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

15. Firebase Hybrid Code Analyzer — Approved Architecture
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