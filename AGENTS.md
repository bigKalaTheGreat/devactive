# DevActive — Agent Instructions

## 1. Project Identity

DevActive is an autonomous AI software engineering agent designed to understand, investigate, analyse, debug, improve and maintain software projects across programming languages, frameworks and platforms.

Its long-term objective is to develop independent software engineering capabilities through local AI reasoning, persistent engineering knowledge, experience-based learning and continuous evaluation.

DevActive must not become permanently dependent on external AI providers.

## 2. Long-Term Vision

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

## 3. Core Intelligence Architecture

DevActive's intelligence consists of three fundamental components:

### Local Reasoning Engine

Ollama is the primary local AI inference provider.

The local model is responsible for reasoning, understanding instructions, analysing problems, planning solutions and generating code.

### Persistent Engineering Knowledge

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

### Learning Engine

The Learning Engine records engineering experiences and converts appropriately validated experiences into reusable knowledge.

It must distinguish between:

- Proposed solutions.
- Attempted solutions.
- Validated solutions.
- Verified reusable knowledge.
- Failed attempts.
- Rejected or superseded knowledge.

Generated answers must never automatically be considered learned or verified knowledge.

## 4. AI Provider Policy

Supported providers:

- Ollama: primary local reasoning.
- Gemini: external AI assistance.
- Baseten Muse Spark Open 1026: external AI assistance.

External providers should assist when local reasoning is insufficient.

External responses must be evaluated and validated before their contributions are accepted as reusable knowledge.

API keys must be stored in environment variables and never committed to Git.

The architecture must remain provider-independent through the existing AIProvider abstraction.

Provider failure must be handled explicitly. Do not silently change providers or conceal inference failures.

## 5. Existing Architecture to Preserve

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

## 6. Engineering Safety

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

## 7. Technology Standards

### Backend

- Python.
- FastAPI.
- Async SQLAlchemy.
- PostgreSQL.
- Alembic.
- Pydantic Settings.

### Frontend

- Next.js.
- React.
- TypeScript.

### Local AI

- Ollama.
- Local language models.
- Embedding models.

### Knowledge Infrastructure

- PostgreSQL.
- pgvector or an appropriately evaluated persistent vector-storage solution.
- Semantic retrieval.

Do not introduce additional dependencies without establishing their necessity.

## 8. Development Principles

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

## 9. Implementation Roadmap

Development must follow this sequence:

Phase 0: Activate local Ollama reasoning.

Phase 1: Build persistent engineering knowledge storage.

Phase 2: Integrate knowledge retrieval into analysis and coding workflows.

Phase 3: Implement the engineering Learning Engine.

Phase 4: Introduce external AI assistance and verified knowledge distillation.

Phase 5: Implement autonomy metrics and independent capability evaluation.

Phase 6: Investigate model fine-tuning and advanced local intelligence.

Do not skip phases or combine unrelated architectural changes without explicit approval.

## 10. Agent Working Instructions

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

## 11. Definition of Success

DevActive succeeds when it can independently understand software projects, investigate problems, implement reliable solutions, validate its work and progressively improve through persistent, evidence-based engineering knowledge.

External AI providers should become optional sources of assistance rather than permanent dependencies.

# Future Product: VIP Access, CLI and Monetisation

This section defines future commercial requirements for DevActive. These requirements are part of the long-term product vision but must not interrupt the existing engineering roadmap.

## 1. Product Access Levels

DevActive will eventually support two primary access levels:

### Free
- Access to the web application.
- Basic AI coding assistance.
- Basic engineering knowledge capabilities.
- Access subject to defined usage limits.

### VIP
- All Free capabilities.
- Access to the downloadable DevActive CLI.
- Advanced repository analysis.
- Expanded engineering knowledge capabilities.
- Advanced autonomous coding workflows.
- Higher AI usage limits and additional premium capabilities.

Access levels must be enforced by the backend, not merely by frontend visibility controls.

## 2. DevActive CLI

DevActive will provide a downloadable command-line application for VIP subscribers.

Supported platforms:
- Linux
- Windows
- macOS

Planned commands include:

- `devactive login`
- `devactive init`
- `devactive analyze`
- `devactive fix`
- `devactive chat`
- `devactive learn`

The CLI should integrate with the existing DevActive backend, authentication system, AI services and persistent engineering knowledge.

CLI access and premium operations must require a valid VIP entitlement.

The CLI must not duplicate the backend's engineering intelligence or independently maintain conflicting knowledge systems.

## 3. Payments and Subscriptions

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

## 4. Entitlement Architecture

Implement a central entitlement system that determines what each user can access.

Entitlements should be checked by the backend for:
- CLI authentication and usage.
- Premium AI features.
- Advanced autonomous coding capabilities.
- Premium knowledge and learning functionality.

The architecture should support additional subscription tiers and premium features without requiring major changes to existing application logic.

## 5. Development Priority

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
