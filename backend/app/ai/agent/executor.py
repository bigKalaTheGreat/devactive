from __future__ import annotations
import sys

import ast
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from app.tools.executor import tool_executor
from datetime import datetime
from pathlib import Path
from typing import Any
from app.ai.agent.intent_parser import (
    ParsedIntent,
    SemanticIntentParser,
)

from app.ai.agent.router import Intent
from app.ai.agent.intent_parser import ParsedIntent
from app.ai.investigation import InvestigationEngine
from app.ai.planning import EngineeringPlanner
from app.ai.planning.models import EngineeringPlan, PlanStep
from app.ai.service import ai_service
from app.ai.tools.calculator import calculator_tool
from app.ai.tools.project import project_tool
from app.ai.tools.dependency_audit import DependencyAuditor
from app.ai.tools.web_search import web_search_tool


# ============================================================
# CHANGE MODEL
# ============================================================


@dataclass
class FileChange:
    """
    Represents one proposed modification to a project file.
    """

    path: str
    content: str
    action: str = "write"


@dataclass
class OriginalFileState:
    """
    Represents the state of a file before DevActive modifies it.

    This allows DevActive to safely restore files if validation
    fails after the automatic fix is applied.
    """

    path: str
    existed: bool
    content: str | None


# ============================================================
# FIX PROPOSAL PROMPT (shared by apply + preview paths)
# ============================================================

_FIX_PROMPT_TEMPLATE = """
You are DevActive, an autonomous software engineering
agent.

The user wants you to fix their project.

USER REQUEST:

{message}

PROJECT ROOT:

{root_label}

PROJECT CONTEXT:

{context}

Your job is to identify the actual problem and propose
the smallest safe code changes required to fix it.

The project can use ANY programming language,
framework, database, frontend, backend, or architecture.

Do not assume Python, JavaScript, Go, Rust, Java,
or any particular technology.

IMPORTANT:

You are NOT allowed to directly modify files.

Instead, return a JSON object describing the proposed
changes.

The response MUST contain ONLY valid JSON.

Use this exact structure:

{{
    "summary": "short explanation of the fix",
    "changes": [
        {{
            "path": "relative/path/to/file",
            "action": "write",
            "content": "complete new file content"
        }}
    ]
}}

Actions are "write" (create or overwrite with complete content),
"delete" (remove the file; content must be ""), or "replace"
(overwrite with complete content). Deletion and replacement
require separate explicit approval downstream and are never
applied automatically.

Rules:

1. Only include files that actually need modification.
2. Paths must be relative to the project root.
3. Never use absolute paths.
4. Never use paths containing '..'.
5. Never modify files outside the project.
6. Only propose files listed in the project context.
7. Preserve existing functionality.
8. Make the smallest reasonable change.
9. Do not invent files unless creating a genuinely
   required file is necessary.
10. If a file needs modification, provide its COMPLETE
    resulting content.
11. Do not provide patches.
12. Do not provide markdown.
13. Do not provide explanations outside the JSON.
14. Do not claim tests were run.
15. Do not claim a fix was applied.
16. If no safe fix can be determined, return:

{{
    "summary": "No safe automatic fix could be determined.",
    "changes": []
}}

The executor will validate and apply the changes.

Return ONLY JSON.
"""

# Bounds for preview-only proposals (mirror context caps).
PROPOSAL_MAX_FILES = 30
PROPOSAL_MAX_CONTENT_CHARS = 100_000
PROPOSAL_MAX_DIFF_CHARS = 20_000


# ============================================================
# AGENT EXECUTOR
# ============================================================


class AgentExecutor:
    """
    Executes DevActive capabilities.

    Project fixing follows this pipeline:

        Git safety check
            ↓
        collect project context
            ↓
        AI analysis / fix planning
            ↓
        parse proposed changes
            ↓
        validate proposed paths
            ↓
        capture original file state
            ↓
        apply changes
            ↓
        layered project validation
            ↓
        rollback if critical validation fails
            ↓
        inspect Git changes
            ↓
        create Git branch
            ↓
        commit changes
            ↓
        push branch
            ↓
        create GitHub PR
            ↓
        return PR URL

    DevActive does NOT merge pull requests.

    Validation is intentionally layered and project-aware.
    DevActive does not claim universal correctness. It runs
    the strongest safe validation commands it can detect.
    """

    # =========================================================
    # VALIDATION CONFIGURATION
    # =========================================================

    VALIDATION_TIMEOUT = 180

    COMMAND_OUTPUT_LIMIT = 12000

    RUNTIME_OUTPUT_LIMIT = 6000

    # Commands that can create caches/build artifacts are
    # allowed because they are part of project validation.
    # Generated artifacts are ignored by Git where appropriate.

    # =========================================================
    # MAIN EXECUTION
    # =========================================================

    async def execute(
        self,
        intent: Intent,
        message: str,
        *,
        user_id: int | None = None,
        db=None,
    ) -> str | None:
        """
        Execute the appropriate DevActive capability.

        Phase 1 — Knowledge integration:
        If user_id and db (AsyncSession) are provided for PROJECT_FIX /
        PROJECT_ANALYSIS, the executor will record an engineering experience
        with evidence and lifecycle status. This is opt-in and never
        disrupts existing call sites (tests pass without db).
        """

        print(
            f"[AgentExecutor] Intent: {intent}"
        )

        print(
            f"[AgentExecutor] Message: {message}"
        )
        parsed_intent = None

        if intent in {
            Intent.PROJECT_SEARCH,
            Intent.PROJECT_ANALYSIS,
        }:
            parsed_intent = self._parse_semantic_intent(
                message
            )

            print(
                "[AgentExecutor] Parsed intent: "
                f"{parsed_intent}"
            )

        if intent == Intent.TOOL_REQUIRED:
            return self._execute_tool(message)

        if intent == Intent.LIVE_INFORMATION:
            return await self._execute_live_information(
                message
            )

        if intent == Intent.PROJECT_SEARCH:
            return await self._search_project(message,
        parsed_intent=parsed_intent,)

        if intent == Intent.PROJECT_READ:
            return self._read_project_file(message)

        if intent == Intent.PROJECT_ANALYSIS:
            return await self._analyze_project(message, user_id=user_id, db=db)

        if intent == Intent.DEPENDENCY_AUDIT:
            return self._audit_dependencies(message)

        if intent == Intent.PROJECT_FIX:
            return await self._fix_project(message, user_id=user_id, db=db)

        return None

    # =========================================================
    # STRUCTURED REPAIR APPLICATION (Stage 7E.4)
    # =========================================================

    async def apply_structured_repair(
        self,
        plan: EngineeringPlan,
        project_root: str,
    ) -> str:
        """
        Apply the exact approved modifications from a structured repair
        plan without regenerating or reinterpreting content.

        Each modification step (write / replace / delete) targets a file
        inside the authorized project root. The approved ``proposed
        content`` is written verbatim. Original file state is captured
        before any write so changes can be rolled back on failure.

        Returns a result summary listing the applied files.
        """

        root = Path(project_root).resolve()
        modification_steps = [
            step
            for step in plan.steps
            if step.modification_type in ("write", "replace", "delete")
        ]

        if not modification_steps:
            return (
                "STRUCTURED REPAIR RESULT\n"
                "Status: NO_MODIFICATION_STEPS\n"
                "No modification steps were present in the approved "
                "repair plan."
            )

        changes: list[FileChange] = []
        for step in modification_steps:
            target = (step.target or "").strip()
            if not target:
                raise ValueError(
                    f"Step {step.order}: modification requires a target path."
                )
            target_path = (root / target).resolve()
            try:
                target_path.relative_to(root)
            except ValueError as exc:
                raise ValueError(
                    f"Step {step.order}: target {target!r} resolves "
                    "outside the authorized project root."
                ) from exc

            if step.modification_type == "delete":
                changes.append(
                    FileChange(path=target, content="", action="delete")
                )
            else:
                content = step.proposed_content
                if content is None:
                    raise ValueError(
                        f"Step {step.order}: no proposed content for "
                        f"{target}; approved content is required."
                    )
                changes.append(
                    FileChange(
                        path=target,
                        content=content,
                        action=step.modification_type,
                    )
                )

        # Source freshness: verify the current source state matches the
        # approved source hash before any modification is applied. Fail
        # closed: a changed source invalidates the approved plan.
        for step in modification_steps:
            target = (step.target or "").strip()
            target_path = (root / target).resolve()
            approved_hash = step.source_content_hash
            current_exists = target_path.exists()

            if step.modification_type == "delete":
                if not current_exists:
                    raise ValueError(
                        f"Step {step.order}: file {target} expected to "
                        "exist for deletion but is missing."
                    )
                current_hash = hashlib.sha256(
                    target_path.read_bytes()
                ).hexdigest()
                if current_hash != approved_hash:
                    raise ValueError(
                        f"Step {step.order}: source file {target} "
                        "changed since approval; refusing to delete."
                    )
            else:
                if approved_hash is None:
                    if current_exists:
                        raise ValueError(
                            f"Step {step.order}: file {target} "
                            "unexpectedly exists; refusing to overwrite."
                        )
                else:
                    if not current_exists:
                        raise ValueError(
                            f"Step {step.order}: file {target} expected "
                            "to exist but is missing."
                        )
                    current_hash = hashlib.sha256(
                        target_path.read_bytes()
                    ).hexdigest()
                    if current_hash != approved_hash:
                        raise ValueError(
                            f"Step {step.order}: source file {target} "
                            "changed since approval; refusing to modify."
                        )

        original_states = self._capture_original_file_states(changes)
        applied_files: list[str] = []

        try:
            for change in changes:
                target_path = (root / change.path).resolve()
                if change.action == "delete":
                    if target_path.exists():
                        target_path.unlink()
                else:
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    target_path.write_text(
                        change.content, encoding="utf-8"
                    )
                applied_files.append(change.path)
        except Exception as exc:
            rollback_success = self._restore_original_file_states(
                original_states
            )
            if rollback_success:
                return (
                    "STRUCTURED REPAIR RESULT\n"
                    "Status: ROLLED_BACK\n"
                    f"DevActive applied the structured repair but could "
                    f"not complete it: {exc}\n\n"
                    "The changes were rolled back."
                )
            return (
                "STRUCTURED REPAIR RESULT\n"
                "Status: ROLLBACK_FAILED\n"
                f"DevActive applied the structured repair but could not "
                f"complete it: {exc}\n\n"
                "WARNING: Automatic rollback failed. "
                "Please inspect the project root manually."
            )

        return (
            "STRUCTURED REPAIR RESULT\n"
            "Status: APPLIED\n"
            f"Applied files: {', '.join(applied_files)}\n"
            f"Plan ID: {plan.plan_id}\n"
        )

    def _parse_semantic_intent(
        self,
        message: str,
    ) -> ParsedIntent:
        """
        Parse a project request into structured intent
        information.

        The router remains responsible for selecting the
        capability. The semantic parser provides additional
        information such as target and query.
        """

        return SemanticIntentParser.parse(
            message
        )

    # =========================================================
    # CALCULATOR
    # =========================================================

    def _execute_tool(
        self,
        message: str,
    ) -> str:
        """
        Execute a deterministic local tool.
        """

        expression = self._extract_expression(
            message
        )

        if not expression:
            return (
                "I identified that this request may "
                "require a tool, but I could not identify "
                "a valid mathematical expression."
            )

        try:
            result = calculator_tool.calculate(
                expression
            )

            return str(result)

        except (
            ValueError,
            ZeroDivisionError,
        ) as exc:

            return f"Tool execution failed: {exc}"

    # =========================================================
    # LIVE INFORMATION
    # =========================================================

    async def _execute_live_information(
        self,
        message: str,
    ) -> str:
        """
        Retrieve current web information and allow
        the AI provider to synthesize the results.
        """

        query = web_search_tool.clean_query(
            message
        )

        print(
            f"[AgentExecutor] Search query: {query}"
        )

        if not query:
            return (
                "I could not determine what information "
                "to search for."
            )

        try:

            results = await web_search_tool.search(
                query
            )

        except Exception as exc:

            print(
                "[AgentExecutor] Web search exception: "
                f"{exc}"
            )

            return (
                "DevActive live search failed: "
                f"{exc}"
            )

        print(
            "[AgentExecutor] Search results: "
            f"{len(results)}"
        )

        if not results:
            return (
                "DevActive could not retrieve live "
                "information from the web at this time."
            )

        web_context = (
            web_search_tool.format_results(
                results
            )
        )

        synthesis_prompt = f"""
You are DevActive, an AI software engineering agent.

The user asked:

{message}

DevActive retrieved the following public web
information:

{web_context}

Answer the user's question using the retrieved
information.

Rules:

1. Use retrieved sources as evidence.
2. Do not invent facts.
3. If information is insufficient, say so.
4. Prefer authoritative sources.
5. Make clear when information is current.
6. Give a direct useful answer.
7. Do not expose internal implementation details.
8. Do not claim that you personally browsed the web.
9. Include source names or URLs when useful.

USER QUESTION:

{message}
"""

        try:

            answer = await ai_service.provider.generate(
                synthesis_prompt
            )

        except Exception as exc:

            print(
                "[AgentExecutor] AI synthesis failed: "
                f"{exc}"
            )

            return web_context

        return answer
    # =========================================================
    # PROJECT ROOT DISCOVERY
    # =========================================================

    @staticmethod
    def _discover_project_root() -> Path:
        """
        Discover the project root from the current working
        directory.

        Git repository root has highest priority. If the
        current directory is not inside a Git repository,
        walk upward looking for common project markers.
        """

        current = Path.cwd().resolve()

        # -----------------------------------------------------
        # Git repository
        # -----------------------------------------------------

        for candidate in (
            current,
            *current.parents,
        ):
            if (candidate / ".git").exists():
                return candidate

        # -----------------------------------------------------
        # Common project markers
        # -----------------------------------------------------

        project_markers = {
            "pyproject.toml",
            "package.json",
            "go.mod",
            "Cargo.toml",
            "pom.xml",
            "build.gradle",
            "build.gradle.kts",
            "composer.json",
            "Gemfile",
            "mix.exs",
            "pubspec.yaml",
            "Package.swift",
            "CMakeLists.txt",
        }

        for candidate in (
            current,
            *current.parents,
        ):
            if any(
                (candidate / marker).exists()
                for marker in project_markers
            ):
                return candidate

        # -----------------------------------------------------
        # Fallback
        # -----------------------------------------------------

        return current

    # =========================================================
    # PROJECT SEARCH
    # =========================================================

    async def _search_project(
        self,
        message: str,
        parsed_intent: ParsedIntent | None = None,
    ) -> str:
        """
        Search the current project for files or content.

        Filename searches are handled deterministically by
        ProjectSearchTool so DevActive does not rely on the
        AI model to determine filesystem facts.
        """

        query = (
            parsed_intent.query
            if parsed_intent is not None
            else self._extract_project_query(message)
        )

        if not query:
            return (
                "Please tell me what you want me to "
                "search for in the project."
            )

        print(
            f"[ProjectSearchTool] Searching for: {query}"
        )

        try:
            project_root = self._discover_project_root()

            result = await tool_executor.execute(
                "project_search",
                query=query,
                root=str(project_root),
                search_content=True,
                max_results=200,
            )

        except Exception as exc:

            print(
                "[ProjectSearchTool] Search failed: "
                f"{exc}"
            )

            return (
                "DevActive could not search the project: "
                f"{exc}"
            )

        if not result.success:
            return (
                "DevActive could not search the project: "
                f"{result.error or 'unknown error'}"
            )

        data = result.data or {}

        results = data.get(
            "results",
            [],
        )

        if not results:
            return (
                f"No project files found matching: "
                f"{query}"
            )

        lines = [
            f"Found {len(results)} matching file(s):",
            "",
        ]

        for item in results:
            path = item.get(
                "path",
                "",
            )

            if path:
                lines.append(
                    f"- {path}"
                )

        return "\n".join(lines)

    # =========================================================
    # PROJECT FILE READING
    # =========================================================

    def _read_project_file(
        self,
        message: str,
    ) -> str:
        """
        Read a project file.
        """

        relative_path = self._extract_file_path(
            message
        )

        if not relative_path:
            return (
                "Please specify the project file you "
                "want me to read."
            )

        try:

            content = project_tool.read_file(
                relative_path
            )

        except Exception as exc:

            return (
                f"Could not read project file: {exc}"
            )

        if content is None:
            return (
                f"Project file not found: "
                f"{relative_path}"
            )

        return (
            f"===== {relative_path} =====\n\n"
            f"{content}"
        )

    # =========================================================
    # PROJECT ANALYSIS
    # =========================================================

    async def _analyze_project(
        self,
        message: str,
        *,
        user_id: int | None = None,
        db=None,
    ) -> str:
        """
        Analyze the project using:

            Project Intelligence
                ↓
            Engineering Planner
                ↓
            Investigation Engine
                ↓
            Evidence-based AI analysis

        This phase is completely read-only.

        It does not:

            - modify files
            - execute shell commands
            - install dependencies
            - create branches
            - commit changes
            - push changes
            - create pull requests

        Phase 1 — Engineering experience is recorded when db and user_id
        are provided. The record is read-only and never auto-verified.
        """

        project_root = project_tool.root

        print(
            "[ProjectIntelligence] Starting project analysis..."
        )

        print(
            "[ProjectIntelligence] Project root: "
            f"{project_root}"
        )

        # ---------------------------------------------------------
        # STEP 1 — PROJECT INTELLIGENCE
        # ---------------------------------------------------------

        try:
            result = await tool_executor.execute(
                "project_intelligence",
                root=str(project_root),
            )
        except Exception as exc:
            print(
                "[ProjectIntelligence] Tool execution failed: "
                f"{exc}"
            )

            return (
                "DevActive could not analyze the project: "
                f"{exc}"
            )

        if not result.success:
            print(
                "[ProjectIntelligence] Analysis failed: "
                f"{result.error}"
            )

            return (
                "DevActive project intelligence analysis failed: "
                f"{result.error}"
            )

        project_intelligence = result.data

        if not project_intelligence:
            return (
                "DevActive could not find enough information "
                "to analyze the project."
            )

        print(
            "[ProjectIntelligence] Project intelligence collected."
        )

        # ---------------------------------------------------------
        # STEP 2 — ENGINEERING PLAN
        # ---------------------------------------------------------

        print(
            "[EngineeringPlanner] Building engineering plan..."
        )

        try:
            planner = EngineeringPlanner(
                project_root
            )

            planning_result = planner.plan(
                project_context=project_intelligence,
                objective=message,
            )

        except Exception as exc:
            print(
                "[EngineeringPlanner] Planning failed: "
                f"{exc}"
            )

            return (
                "DevActive could not build an engineering plan: "
                f"{exc}"
            )

        if not planning_result.get(
            "success",
            False,
        ):
            return (
                "DevActive could not create an engineering plan."
            )

        plan = planning_result.get(
            "plan",
            {},
        )

        findings = planning_result.get(
            "findings",
            [],
        )

        print(
            "[EngineeringPlanner] Plan created."
        )

        print(
            "[EngineeringPlanner] Steps: "
            f"{plan.get('step_count', 0)}"
        )

        print(
            "[EngineeringPlanner] Findings: "
            f"{len(findings)}"
        )

        # ---------------------------------------------------------
        # STEP 3 — INVESTIGATION
        # ---------------------------------------------------------

        print(
            "[InvestigationEngine] Starting evidence-based "
            "investigation..."
        )

        try:
            investigation_engine = InvestigationEngine(
                project_root
            )

            investigation_results = (
                await investigation_engine.investigate_all(
                    findings
                )
            )

        except Exception as exc:
            print(
                "[InvestigationEngine] Investigation failed: "
                f"{exc}"
            )

            return (
                "DevActive could not investigate the "
                f"engineering findings: {exc}"
            )

        print(
            "[InvestigationEngine] Investigation completed."
        )

        print(
            "[InvestigationEngine] Results: "
            f"{len(investigation_results)}"
        )

        # ---------------------------------------------------------
        # STEP 4 — SERIALIZE CONTEXT
        # ---------------------------------------------------------

        try:
            intelligence_context = json.dumps(
                project_intelligence,
                indent=2,
                default=str,
            )

            planning_context = json.dumps(
                planning_result,
                indent=2,
                default=str,
            )

            investigation_context = json.dumps(
                [
                    result.to_dict()
                    for result in investigation_results
                ],
                indent=2,
                default=str,
            )

        except Exception as exc:
            print(
                "[ProjectIntelligence] Context serialization failed: "
                f"{exc}"
            )

            return (
                "DevActive could not prepare the project "
                f"analysis context: {exc}"
            )

        # ---------------------------------------------------------
        # STEP 5 — EVIDENCE-BASED AI ANALYSIS
        # ---------------------------------------------------------

        analysis_prompt = f"""
    You are DevActive, an AI software engineering agent.

    The user wants DevActive to analyze their software project.

    USER REQUEST:

    {message}

    PROJECT ROOT:

    {project_root}

    ============================================================
    PROJECT INTELLIGENCE
    ============================================================

    {intelligence_context}

    ============================================================
    ENGINEERING PLAN
    ============================================================

    {planning_context}

    ============================================================
    INVESTIGATION RESULTS
    ============================================================

    {investigation_context}

    ============================================================
    YOUR TASK
    ============================================================

    Produce an evidence-based engineering analysis of the
    software project.

    You have been given three levels of information:

    1. PROJECT INTELLIGENCE

    This describes what DevActive detected about the project,
    including:

    - programming languages
    - ecosystems
    - frameworks
    - libraries
    - development tools
    - dependencies
    - source-file metrics
    - entry points
    - architectural signals
    - code hotspots
    - source-file structure
    - imports
    - functions
    - classes
    - detected issues

    2. ENGINEERING PLAN

    This contains prioritized findings and recommended
    engineering investigation steps.

    3. INVESTIGATION RESULTS

    These contain evidence collected by DevActive by inspecting
    actual project files.

    Use the investigation evidence to determine whether a
    finding is actually supported by the source.

    ============================================================
    EVIDENCE RULES
    ============================================================

    These rules are extremely important.

    DO NOT invent files.

    DO NOT invent code.

    DO NOT invent dependencies.

    DO NOT invent errors.

    DO NOT claim a problem is confirmed unless the supplied
    evidence supports that conclusion.

    A hotspot is NOT automatically a bug.

    A large file is NOT automatically a bug.

    A TODO is NOT automatically a bug.

    A backup directory is NOT automatically dangerous.

    Two similarly named files are NOT automatically duplicates.

    If evidence only indicates that something deserves further
    inspection, classify it as a potential issue rather than a
    confirmed bug.

    When investigation evidence is insufficient, explicitly say:

    "Insufficient evidence to confirm."

    Distinguish between:

    - CONFIRMED_BUG
    - POTENTIAL_BUG
    - ARCHITECTURAL_RISK
    - MAINTAINABILITY_HOTSPOT
    - NO_CONFIRMED_PROBLEM
    - INSUFFICIENT_EVIDENCE

    Use the investigation confidence values as supporting
    information, but do not blindly trust them.

    The actual evidence has priority.

    ============================================================
    ENGINEERING ANALYSIS
    ============================================================

    Look for evidence of:

    1. Syntax errors
    2. Import errors
    3. Undefined names
    4. Incorrect function calls
    5. Incorrect class usage
    6. Logic errors
    7. Async/await problems
    8. Database problems
    9. API problems
    10. Configuration problems
    11. Security problems
    12. File/path problems
    13. Dependency problems
    14. Frontend/backend integration problems
    15. API endpoint mismatches
    16. HTTP method mismatches
    17. Request/response mismatches
    18. Authentication mismatches
    19. CORS problems
    20. Type mismatches
    21. Build problems
    22. Runtime failures
    23. Architectural problems
    24. High-risk code hotspots
    25. Dependency inconsistencies
    26. Maintainability problems
    27. Overly large or complex source files

    Only report a specific problem when the supplied evidence
    supports it.

    ============================================================
    IMPORTANT SAFETY RULE
    ============================================================

    This is an analysis-only operation.

    Do NOT:

    - modify files
    - execute commands
    - install dependencies
    - create branches
    - commit changes
    - push changes
    - create pull requests
    - claim that tests were executed

    ============================================================
    RETURN FORMAT
    ============================================================

    PROJECT SUMMARY

    Briefly describe the project based on the supplied evidence.

    CONFIRMED FINDINGS

    List only problems that the investigation evidence actually
    supports.

    For every confirmed finding include:

    - severity
    - classification
    - file
    - evidence
    - why it matters

    POTENTIAL ISSUES

    List findings that deserve further investigation but cannot
    currently be confirmed.

    For every potential issue include:

    - severity
    - classification
    - file
    - evidence
    - what additional investigation is required

    NO CONFIRMED PROBLEMS

    If a finding was investigated but the evidence does not
    support calling it a bug, explicitly mention that.

    ARCHITECTURAL OBSERVATIONS

    Discuss:

    - architectural signals
    - code hotspots
    - large files
    - coupling indicators
    - maintainability concerns

    Do not automatically describe these as bugs.

    DEPENDENCY OBSERVATIONS

    Discuss dependency findings supported by the dependency
    analysis.

    RECOMMENDED ENGINEERING PLAN

    Present the highest-priority engineering actions.

    Separate:

    - confirmed fixes
    - further investigation
    - maintainability improvements

    SAFETY STATUS

    Clearly state:

    - No files were modified.
    - No shell commands were executed as part of this analysis.
    - No tests were executed as part of this analysis.
    - No dependencies were installed.
    - No Git changes were made.
    - No branches were created.
    - No commits were created.
    - No changes were pushed.
    - No pull request was created.
    """

        print(
            "[ProjectIntelligence] Sending project intelligence, "
            "engineering plan, and investigation evidence to AI..."
        )

        try:
            answer = await ai_service.provider.generate(
                analysis_prompt
            )

        except Exception as exc:
            print(
                "[ProjectIntelligence] AI analysis failed: "
                f"{exc}"
            )

            return (
                "DevActive project analysis failed: "
                f"{exc}"
            )

        print(
            "[ProjectIntelligence] Evidence-based analysis completed."
        )

        # Phase 1 — record analysis experience (non-blocking)
        if db is not None and user_id is not None:
            try:
                from app.knowledge.service import experience_service as _exp_svc

                await _exp_svc.create(
                    db,
                    user_id=user_id,
                    data={
                        "project_name": str(project_tool.root.name),
                        "project_root": str(project_tool.root),
                        "task_type": "investigation",
                        "title": f"Analysis: {message[:200]}",
                        "description": message,
                        "investigation_summary": investigation_context[:4000]
                        if "investigation_context" in locals()
                        else None,
                        "proposed_solution": answer[:2000],
                        "implementation_details": answer[:4000],
                        "technologies": project_intelligence.get("technologies", {}).get(
                            "languages", []
                        )
                        if isinstance(project_intelligence, dict)
                        else None,
                        "evidence": {
                            "project_intelligence": project_intelligence,
                            "planning_result": planning_result
                            if "planning_result" in locals()
                            else None,
                            "investigation_count": len(investigation_results)
                            if "investigation_results" in locals()
                            else 0,
                        },
                    },
                )
                print("[Knowledge] Analysis experience recorded.")
            except Exception as _k_exc:
                print(f"[Knowledge] Failed to record analysis experience: {_k_exc}")

        return answer
        # =========================================================
    # DEPENDENCY AUDIT
    # =========================================================

    def _audit_dependencies(
        self,
        message: str,
    ) -> str:
        """
        Audit project dependencies across detected ecosystems.

        The auditor is read-only.

        It does NOT:
            - modify dependency manifests
            - install packages
            - uninstall packages
            - modify source code
            - create Git branches
            - commit changes
            - push changes
            - create pull requests

        Its responsibility is to inspect the project and report
        dependency problems. Modification is handled separately
        by the project-fixing pipeline.
        """

        print(
            "[DependencyAudit] Starting dependency audit..."
        )

        print(
            "[DependencyAudit] Project root: "
            f"{project_tool.root}"
        )

        try:

            auditor = DependencyAuditor(
                project_tool.root
            )

            report = auditor.audit()

        except Exception as exc:

            print(
                "[DependencyAudit] Audit failed: "
                f"{exc}"
            )

            return (
                "DevActive dependency audit failed: "
                f"{exc}"
            )

        status = report.get(
            "status",
            "UNKNOWN",
        )

        summary = report.get(
            "summary",
            "Dependency audit completed.",
        )

        ecosystems = report.get(
            "ecosystems",
            [],
        )

        problems = report.get(
            "problems",
            [],
        )

        lines = [
            "DEPENDENCY AUDIT RESULT",
            "",
            f"Status: {status}",
            "",
            f"Summary: {summary}",
        ]

        if ecosystems:

            lines.extend(
                [
                    "",
                    "Detected ecosystems:",
                ]
            )

            for ecosystem in ecosystems:

                lines.append(
                    f"- {ecosystem}"
                )

        if problems:

            lines.extend(
                [
                    "",
                    "Dependency issues:",
                ]
            )

            for problem in problems:

                problem_type = problem.get(
                    "type",
                    "dependency_issue",
                )

                module = problem.get(
                    "module",
                )

                message_text = problem.get(
                    "message",
                )

                if message_text:

                    lines.append(
                        f"- [{problem_type}] "
                        f"{message_text}"
                    )

                elif module:

                    lines.append(
                        f"- [{problem_type}] "
                        f"{module}"
                    )

                else:

                    lines.append(
                        f"- [{problem_type}] "
                        f"{problem}"
                    )

        else:

            lines.extend(
                [
                    "",
                    "Dependency issues:",
                    "- None detected.",
                ]
            )

        lines.extend(
            [
                "",
                "Audit mode:",
                "Read-only. No project files were modified.",
            ]
        )

        return "\n".join(
            lines
        )

    # =========================================================
    # PROJECT FIX
    # =========================================================

    async def _fix_project(
        self,
        message: str,
        *,
        user_id: int | None = None,
        db=None,
    ) -> str:
        """
        Analyze and automatically fix the project.

        Pipeline:

            check Git working tree
                ↓
            collect context
                ↓
            AI proposes changes
                ↓
            parse changes
                ↓
            validate paths
                ↓
            capture original files
                ↓
            apply changes
                ↓
            layered validation
                ↓
            rollback on critical failure
                ↓
            inspect Git changes
                ↓
            create branch
                ↓
            commit
                ↓
            push
                ↓
            create PR
                ↓
            return PR URL

        Phase 1 — When user_id and db are supplied, an engineering
        experience is recorded with evidence and outcome (validated/failed).
        Never auto-verified; requires evidence.
        """

        # -----------------------------------------------------
        # Git safety check
        # -----------------------------------------------------

        print(
            "[ProjectFix] Checking Git working tree..."
        )

        try:

            if not self._git_working_tree_clean():

                return (
                    "DevActive did not apply the automatic fix "
                    "because the Git working tree already contains "
                    "uncommitted changes.\n\n"
                    "Please commit or stash your existing changes "
                    "and run the fix again."
                )

        except Exception as exc:

            return (
                "DevActive could not safely inspect the Git "
                f"working tree: {exc}"
            )

        # -----------------------------------------------------
        # Collect project files
        # -----------------------------------------------------

        print(
            "[ProjectFix] Collecting project files..."
        )

        print(
            f"[ProjectFix] Project root: "
            f"{project_tool.root}"
        )

        try:

            project_context = (
                project_tool.collect_project_context(
                    max_files=30,
                    max_chars_per_file=10000,
                    request=message,
                )
            )

        except Exception as exc:

            return (
                "DevActive could not collect the "
                f"project files: {exc}"
            )

        if not project_context.strip():

            return (
                "DevActive could not find analyzable "
                "project files."
            )

        print(
            "[ProjectFix] Project context collected."
        )

        print(
            "[ProjectFix] Context size: "
            f"{len(project_context)} characters"
        )

        # -----------------------------------------------------
        # Ask AI for structured changes
        # -----------------------------------------------------

        fix_prompt = _FIX_PROMPT_TEMPLATE.format(
            message=message,
            root_label=project_tool.root,
            context=project_context,
        )

        print(
            "[ProjectFix] Sending project context "
            "to AI for fix planning..."
        )

        try:

            raw_response = (
                await ai_service.provider.generate(
                    fix_prompt
                )
            )

        except Exception as exc:

            print(
                "[ProjectFix] AI fix planning failed: "
                f"{exc}"
            )

            return (
                "DevActive could not generate a fix plan: "
                f"{exc}"
            )

        # -----------------------------------------------------
        # Parse AI response
        # -----------------------------------------------------

        print(
            "[ProjectFix] Parsing AI fix plan..."
        )

        try:

            fix_plan = self._parse_fix_plan(
                raw_response
            )

        except ValueError as exc:

            print(
                "[ProjectFix] Invalid AI fix plan: "
                f"{exc}"
            )

            return (
                "DevActive could not determine a safe "
                f"automatic fix: {exc}"
            )

        changes = fix_plan.get(
            "changes",
            [],
        )

        if not changes:

            summary = fix_plan.get(
                "summary",
                "No safe automatic fix was determined.",
            )

            return (
                f"{summary}\n\n"
                "No files were changed."
            )

        print(
            "[ProjectFix] Proposed changes: "
            f"{len(changes)}"
        )

        # -----------------------------------------------------
        # Validate changes BEFORE writing
        # -----------------------------------------------------

        print(
            "[ProjectFix] Validating proposed paths..."
        )

        try:

            validated_changes = (
                self._validate_changes(
                    changes
                )
            )

        except ValueError as exc:

            print(
                "[ProjectFix] Change validation failed: "
                f"{exc}"
            )

            return (
                "DevActive rejected the proposed fix "
                f"because it was unsafe: {exc}"
            )

        print(
            "[ProjectFix] All proposed paths validated."
        )

        # -----------------------------------------------------
        # Capture original file state
        # -----------------------------------------------------

        print(
            "[ProjectFix] Capturing original file state..."
        )

        try:

            original_states = (
                self._capture_original_file_states(
                    validated_changes
                )
            )

        except Exception as exc:

            print(
                "[ProjectFix] Could not capture original "
                f"file state: {exc}"
            )

            return (
                "DevActive could not safely prepare the "
                f"automatic fix: {exc}"
            )

        # -----------------------------------------------------
        # Capture initial Git state
        # -----------------------------------------------------

        before_status = (
            self._git_status_porcelain()
        )

        before_diff = self._git_diff()

        # -----------------------------------------------------
        # Apply changes
        # -----------------------------------------------------

        print(
            "[ProjectFix] Applying changes..."
        )

        applied_files: list[str] = []

        try:

            for change in validated_changes:

                path = change.path

                print(
                    f"[ProjectFix] Writing: {path}"
                )

                project_tool.write_file(
                    path,
                    change.content,
                )

                applied_files.append(
                    path
                )

        except Exception as exc:

            print(
                "[ProjectFix] Failed while applying changes: "
                f"{exc}"
            )

            rollback_success = (
                self._restore_original_file_states(
                    original_states
                )
            )

            if rollback_success:

                return (
                    "DevActive started applying the fix "
                    f"but could not complete it: {exc}\n\n"
                    "The changes were rolled back."
                )

            return (
                "DevActive started applying the fix "
                f"but could not complete it: {exc}\n\n"
                "WARNING: Automatic rollback failed. "
                "Please inspect the Git working tree manually."
            )

        # -----------------------------------------------------
        # Layered project validation
        # -----------------------------------------------------

        print(
            "[ProjectFix] Validating resulting project..."
        )

        validation_report = (
            self._validate_project()
        )

        validation_failed = (
            validation_report.get(
                "critical_failure",
                False,
            )
        )

        validation_summary = (
            validation_report.get(
                "summary",
                "Validation completed.",
            )
        )

        validation_details = (
            validation_report.get(
                "details",
                "",
            )
        )

        # -----------------------------------------------------
        # Validation failure → rollback
        # -----------------------------------------------------

        if validation_failed:

            print(
                "[ProjectFix] Validation failed."
            )

            print(
                "[ProjectFix] Rolling back DevActive changes..."
            )

            rollback_success = (
                self._restore_original_file_states(
                    original_states
                )
            )

            result_lines = [
                "PROJECT FIX RESULT",
                "",
                "Status: FAILED",
                "",
                "The automatic fix was not published because "
                "project validation failed.",
                "",
                "Validation Summary:",
                validation_summary,
                "",
                "Validation Details:",
                validation_details,
                "",
                "Rollback:",
            ]

            if rollback_success:

                result_lines.append(
                    "DevActive changes were rolled back successfully."
                )

            else:

                result_lines.append(
                    "WARNING: Automatic rollback failed. "
                    "Please inspect the Git working tree manually."
                )

            result_lines.extend(
                [
                    "",
                    "GitHub:",
                    (
                        "PUBLISH SKIPPED because project "
                        "validation reported failures."
                    ),
                ]
            )

            # Phase 1 — record failed fix experience
            if db is not None and user_id is not None:
                try:
                    from app.knowledge.service import experience_service as _exp_svc

                    _exp = await _exp_svc.create(
                        db,
                        user_id=user_id,
                        data={
                            "project_name": str(project_tool.root.name),
                            "project_root": str(project_tool.root),
                            "task_type": "fix",
                            "title": f"Fix: {message[:200]}",
                            "description": message,
                            "investigation_summary": validation_summary,
                            "root_cause": validation_details[:2000],
                            "proposed_solution": fix_plan.get("summary", "")[:2000],
                            "files_affected": applied_files,
                            "validation_results": validation_report,
                            "evidence": {
                                "validation_summary": validation_summary,
                                "validation_details": validation_details,
                                "rollback": rollback_success,
                            },
                        },
                    )
                    await _exp_svc.transition_status(db, _exp, "failed")
                    print("[Knowledge] Fix experience recorded as failed.")
                except Exception as _k_exc:
                    print(f"[Knowledge] Failed to record fix experience (failed path): {_k_exc}")

            return "\n".join(
                result_lines
            )

        # -----------------------------------------------------
        # Git diff / status after successful validation
        # -----------------------------------------------------

        print(
            "[ProjectFix] Collecting Git changes..."
        )

        after_status = (
            self._git_status_porcelain()
        )

        after_diff = (
            self._git_diff()
        )

        diff_summary = (
            self._summarize_diff(
                before_diff,
                after_diff,
                before_status,
                after_status,
            )
        )

        # -----------------------------------------------------
        # Result summary
        # -----------------------------------------------------

        summary = fix_plan.get(
            "summary",
            "Project changes applied.",
        )

        result_lines = [
            "PROJECT FIX RESULT",
            "",
            "Status: VALIDATION PASSED",
            "",
            f"Summary: {summary}",
            "",
            "Files changed:",
        ]

        for path in applied_files:

            result_lines.append(
                f"- {path}"
            )

        result_lines.extend(
            [
                "",
                "Validation Summary:",
                validation_summary,
                "",
                "Validation Details:",
                validation_details,
                "",
                "Git changes:",
                diff_summary,
            ]
        )

        # -----------------------------------------------------
        # Verify DevActive actually produced changes
        # -----------------------------------------------------

        if not self._git_changes_exist():

            result_lines.extend(
                [
                    "",
                    "GitHub:",
                    (
                        "PUBLISH SKIPPED because no Git "
                        "changes were detected after applying "
                        "the fix."
                    ),
                ]
            )

            return "\n".join(
                result_lines
            )

        # -----------------------------------------------------
        # Publish changes
        # -----------------------------------------------------

        print(
            "[ProjectFix] Validation passed."
        )

        print(
            "[ProjectFix] Publishing changes..."
        )

        publish_result = (
            self._publish_changes(
                message=message,
                summary=summary,
                validation_result=validation_details,
                diff=after_diff,
                applied_files=applied_files,
            )
        )

        result_lines.extend(
            [
                "",
                "GitHub:",
                publish_result,
            ]
        )

        # Phase 1 — record successful fix experience (validated, not auto-verified)
        if db is not None and user_id is not None:
            try:
                from app.knowledge.service import experience_service as _exp_svc

                _exp = await _exp_svc.create(
                    db,
                    user_id=user_id,
                    data={
                        "project_name": str(project_tool.root.name),
                        "project_root": str(project_tool.root),
                        "task_type": "fix",
                        "title": f"Fix: {message[:200]}",
                        "description": message,
                        "investigation_summary": validation_summary,
                        "proposed_solution": summary[:2000],
                        "implementation_details": f"Files: {applied_files}",
                        "files_affected": applied_files,
                        "commands_executed": ["git status", "validation"],
                        "validation_results": validation_report,
                        "evidence": {
                            "validation_summary": validation_summary,
                            "validation_details": validation_details,
                            "diff_summary": diff_summary,
                            "publish_result": publish_result,
                        },
                    },
                )
                await _exp_svc.transition_status(db, _exp, "validated")
                print("[Knowledge] Fix experience recorded as validated.")
            except Exception as _k_exc:
                print(f"[Knowledge] Failed to record fix experience (success path): {_k_exc}")

        return "\n".join(
            result_lines
        )

    # =========================================================
    # FIX PLAN PARSER
    # =========================================================

    @staticmethod
    def _parse_fix_plan(
        response: str,
    ) -> dict[str, Any]:
        """
        Parse a structured JSON fix plan from the AI.
        """

        if not response:

            raise ValueError(
                "The AI returned an empty response."
            )

        text = response.strip()

        if text.startswith("```"):

            text = re.sub(
                r"^```(?:json)?\s*",
                "",
                text,
                flags=re.IGNORECASE,
            )

            text = re.sub(
                r"\s*```$",
                "",
                text,
            )

            text = text.strip()

        try:

            data = json.loads(
                text
            )

        except json.JSONDecodeError as exc:

            raise ValueError(
                "The AI response was not valid JSON."
            ) from exc

        if not isinstance(
            data,
            dict,
        ):

            raise ValueError(
                "The AI fix plan must be a JSON object."
            )

        changes = data.get(
            "changes"
        )

        if changes is None:

            raise ValueError(
                "The AI fix plan does not contain "
                "a changes list."
            )

        if not isinstance(
            changes,
            list,
        ):

            raise ValueError(
                "The changes field must be a list."
            )

        return data

    async def propose_fix_preview(
        self,
        *,
        instruction: str,
        root_label: str,
        files: list[dict[str, str]],
    ) -> dict[str, Any]:
        """Preview-only fix proposal. NEVER writes files or reads disk.

        ``files`` maps relative paths to their current contents as
        supplied by the caller. The AI response is parsed with
        :meth:`_parse_fix_plan`, validated with
        :meth:`_validate_changes`, bound to the caller-supplied
        SHA-256 hashes, and rendered as bounded unified diffs.
        Proposals for files outside ``files`` are rejected.
        """

        if not files or len(files) > PROPOSAL_MAX_FILES:
            raise ValueError(
                "Between 1 and "
                f"{PROPOSAL_MAX_FILES} files are required."
            )
        originals: dict[str, str] = {}
        total = 0
        for entry in files:
            path = entry.get("path", "")
            content = entry.get("content", "")
            if not isinstance(path, str) or not isinstance(content, str):
                raise ValueError("Proposal files must have path and content.")
            if len(content) > PROPOSAL_MAX_CONTENT_CHARS:
                raise ValueError(f"File {path!r} exceeds size limit.")
            total += len(content)
            if total > PROPOSAL_MAX_CONTENT_CHARS * PROPOSAL_MAX_FILES:
                raise ValueError("Proposal context exceeds size limit.")
            originals[path] = content
        context = "\n\n".join(
            f"--- {path} ---\n{originals[path]}" for path in originals
        )
        prompt = _FIX_PROMPT_TEMPLATE.format(
            message=instruction,
            root_label=root_label,
            context=context,
        )
        try:
            raw_response = await ai_service.provider.generate(prompt)
        except Exception as exc:
            raise ValueError(f"AI proposal failed: {exc}")
        fix_plan = self._parse_fix_plan(raw_response)
        changes = fix_plan.get("changes", [])
        if not changes:
            return {
                "summary": fix_plan.get(
                    "summary", "No safe automatic fix was determined."
                ),
                "files": [],
            }
        validated = self._validate_changes(
            changes, allow_destructive=True
        )
        if len(validated) > PROPOSAL_MAX_FILES:
            raise ValueError("Proposal exceeds file limit.")
        rendered: list[dict[str, Any]] = []
        for change in validated:
            # Paths not among the supplied originals are new-file
            # creations, bound to empty original content. Lexical
            # safety is already enforced by _validate_changes; the
            # CLI must additionally verify the target does not exist
            # and its parent is inside the project root.
            is_create = change.path not in originals
            original = originals.get(change.path, "")
            if len(change.content) > PROPOSAL_MAX_CONTENT_CHARS:
                raise ValueError(f"Proposed file {change.path!r} is too large.")
            if change.action == "delete" and change.content != "":
                raise ValueError(
                    f"Delete proposal for {change.path!r} must not "
                    "carry content."
                )
            original_hash = hashlib.sha256(
                original.encode("utf-8")
            ).hexdigest()
            proposed_hash = hashlib.sha256(
                change.content.encode("utf-8")
            ).hexdigest()
            diff_lines = list(
                difflib.unified_diff(
                    original.splitlines(),
                    change.content.splitlines(),
                    fromfile=f"a/{change.path}",
                    tofile=f"b/{change.path}",
                    lineterm="",
                )
            )
            diff = "\n".join(diff_lines)
            truncated = len(diff) > PROPOSAL_MAX_DIFF_CHARS
            if truncated:
                diff = diff[:PROPOSAL_MAX_DIFF_CHARS]
            rendered.append(
                {
                    "path": change.path,
                    "op": "create"
                    if is_create
                    else change.action,
                    "create": is_create,
                    "original_sha256": original_hash,
                    "proposed_sha256": proposed_hash,
                    "proposed_content": change.content,
                    "diff": diff,
                    "truncated": truncated,
                }
            )
        return {
            "summary": fix_plan.get("summary", ""),
            "files": rendered,
        }

    # =========================================================
    # CHANGE VALIDATION
    # =========================================================

    def _validate_changes(
        self,
        changes: list[Any],
        *,
        allow_destructive: bool = False,
    ) -> list[FileChange]:
        """
        Validate all proposed changes before anything
        is written. Destructive actions (delete/replace) are
        rejected unless explicitly allowed by the caller; the
        server-side apply path never allows them.
        """

        validated: list[FileChange] = []
        seen_paths: set[str] = set()

        for index, raw_change in enumerate(
            changes,
            start=1,
        ):

            if not isinstance(
                raw_change,
                dict,
            ):

                raise ValueError(
                    f"Change #{index} is not an object."
                )

            path = raw_change.get(
                "path"
            )

            content = raw_change.get(
                "content"
            )

            action = raw_change.get(
                "action",
                "write",
            )

            if not isinstance(
                path,
                str,
            ):

                raise ValueError(
                    f"Change #{index} has an invalid path."
                )

            if not isinstance(
                content,
                str,
            ):

                raise ValueError(
                    f"Change #{index} has invalid content."
                )

            allowed = ("write", "delete", "replace") if allow_destructive else ("write",)
            if action not in allowed:

                raise ValueError(
                    f"Unsupported action '{action}' "
                    f"for change #{index}."
                )

            path = path.strip()

            normalized = path.replace(
                "\\",
                "/",
            )

            if normalized in seen_paths:

                raise ValueError(
                    f"Duplicate file path in change plan: "
                    f"{normalized}"
                )

            seen_paths.add(
                normalized
            )

            if not path:

                raise ValueError(
                    f"Change #{index} has an empty path."
                )

            if re.match(
                r"^[A-Za-z]:/",
                normalized,
            ):

                raise ValueError(
                    f"Absolute path rejected: {path}"
                )

            if normalized.startswith(
                "//"
            ):

                raise ValueError(
                    f"Absolute path rejected: {path}"
                )

            if normalized.startswith(
                "/"
            ):

                raise ValueError(
                    f"Absolute path rejected: {path}"
                )

            parts = Path(
                normalized
            ).parts

            if ".." in parts:

                raise ValueError(
                    f"Path traversal rejected: {path}"
                )

            try:

                project_tool._resolve_safe_path(
                    normalized
                )

            except Exception as exc:

                raise ValueError(
                    f"Unsafe project path '{path}': "
                    f"{exc}"
                ) from exc

            validated.append(
                FileChange(
                    path=normalized,
                    content=content,
                    action=action,
                )
            )

        return validated

    # =========================================================
    # ORIGINAL FILE STATE
    # =========================================================

    def _capture_original_file_states(
        self,
        changes: list[FileChange],
    ) -> list[OriginalFileState]:
        """
        Capture the state of every file before DevActive
        modifies it.
        """

        states: list[OriginalFileState] = []

        for change in changes:

            safe_path = (
                project_tool._resolve_safe_path(
                    change.path
                )
            )

            if safe_path.exists():

                if not safe_path.is_file():

                    raise ValueError(
                        f"Target path is not a file: "
                        f"{change.path}"
                    )

                content = safe_path.read_text(
                    encoding="utf-8"
                )

                states.append(
                    OriginalFileState(
                        path=change.path,
                        existed=True,
                        content=content,
                    )
                )

            else:

                states.append(
                    OriginalFileState(
                        path=change.path,
                        existed=False,
                        content=None,
                    )
                )

        return states

    def _restore_original_file_states(
        self,
        states: list[OriginalFileState],
    ) -> bool:
        """
        Restore files to the state they had before
        DevActive applied the automatic fix.
        """

        try:

            for state in states:

                safe_path = (
                    project_tool._resolve_safe_path(
                        state.path
                    )
                )

                if state.existed:

                    if state.content is None:

                        print(
                            "[Rollback] Original content "
                            f"missing for {state.path}"
                        )

                        return False

                    safe_path.parent.mkdir(
                        parents=True,
                        exist_ok=True,
                    )

                    safe_path.write_text(
                        state.content,
                        encoding="utf-8",
                    )

                    print(
                        "[Rollback] Restored: "
                        f"{state.path}"
                    )

                else:

                    if safe_path.exists():

                        if safe_path.is_file():

                            safe_path.unlink()

                            print(
                                "[Rollback] Removed newly "
                                f"created file: {state.path}"
                            )

                        elif safe_path.is_dir():

                            return False

            return True

        except Exception as exc:

            print(
                "[Rollback] File restoration failed: "
                f"{exc}"
            )

            return False

    # =========================================================
    # PROJECT VALIDATION
    # =========================================================

    def _validate_project(
        self,
    ) -> dict[str, Any]:
        """
        Perform layered project validation.

        Validation layers:

            1. Static validation
            2. Dependency/import validation
            3. Project tests
            4. Build validation
            5. Runtime smoke validation

        The validator distinguishes:

            PASS
            FAIL
            SKIPPED

        A skipped validator is NOT treated as a failure.

        However, DevActive will not report complete validation
        when no meaningful project-specific validation could
        be executed.

        Critical failures cause the automatic fix to roll back.
        """

        root = project_tool.root

        results: list[dict[str, Any]] = []

        print(
            "[ProjectValidation] Starting layered validation..."
        )

        # =====================================================
        # PYTHON
        # =====================================================

        python_files = self._discover_python_files()

        if (
            python_files
            or (root / "pyproject.toml").exists()
            or (root / "requirements.txt").exists()
            or (root / "requirements-dev.txt").exists()
            or (root / "Pipfile").exists()
            or (root / "poetry.lock").exists()
        ):

            print(
                "[ProjectValidation] Python project detected."
            )

            results.append(
                self._validate_python_syntax(
                    python_files
                )
            )

            pytest_result = (
                self._detect_and_run_python_tests()
            )

            if pytest_result is not None:

                results.append(
                    pytest_result
                )

        # =====================================================
        # NODE / JAVASCRIPT / TYPESCRIPT
        # =====================================================

        package_json = root / "package.json"

        if package_json.exists():

            print(
                "[ProjectValidation] Node project detected."
            )

            package_data = (
                self._read_json_file(
                    package_json
                )
            )

            scripts = package_data.get(
                "scripts",
                {},
            )

            if not isinstance(
                scripts,
                dict,
            ):

                scripts = {}

            node_modules_exists = (
                root / "node_modules"
            ).exists()

            if (
                "test" in scripts
                and node_modules_exists
            ):

                results.append(
                    self._run_command(
                        [
                            "npm",
                            "test",
                        ],
                        timeout=self.VALIDATION_TIMEOUT,
                    )
                )

            elif "test" in scripts:

                results.append(
                    self._skipped_validation(
                        "npm test",
                        (
                            "node_modules directory was not "
                            "found."
                        ),
                    )
                )

            if "build" in scripts:

                if node_modules_exists:

                    results.append(
                        self._run_command(
                            [
                                "npm",
                                "run",
                                "build",
                            ],
                            timeout=self.VALIDATION_TIMEOUT,
                        )
                    )

                else:

                    results.append(
                        self._skipped_validation(
                            "npm run build",
                            (
                                "node_modules directory was "
                                "not found."
                            ),
                        )
                    )

            elif "build" not in scripts:

                print(
                    "[ProjectValidation] No npm build script detected."
                )

        # =====================================================
        # GO
        # =====================================================

        if (
            root / "go.mod"
        ).exists():

            print(
                "[ProjectValidation] Go project detected."
            )

            results.append(
                self._run_command(
                    [
                        "go",
                        "test",
                        "./...",
                    ],
                    timeout=self.VALIDATION_TIMEOUT,
                )
            )

        # =====================================================
        # RUST
        # =====================================================

        if (
            root / "Cargo.toml"
        ).exists():

            print(
                "[ProjectValidation] Rust project detected."
            )

            results.append(
                self._run_command(
                    [
                        "cargo",
                        "check",
                    ],
                    timeout=self.VALIDATION_TIMEOUT,
                )
            )

            results.append(
                self._run_command(
                    [
                        "cargo",
                        "test",
                    ],
                    timeout=self.VALIDATION_TIMEOUT,
                )
            )

        # =====================================================
        # JAVA / MAVEN
        # =====================================================

        if (
            root / "pom.xml"
        ).exists():

            print(
                "[ProjectValidation] Maven project detected."
            )

            results.append(
                self._run_command(
                    [
                        "mvn",
                        "test",
                        "-q",
                    ],
                    timeout=self.VALIDATION_TIMEOUT,
                )
            )

        # =====================================================
        # JAVA / GRADLE
        # =====================================================

        if (
            (root / "build.gradle").exists()
            or (root / "build.gradle.kts").exists()
        ):

            print(
                "[ProjectValidation] Gradle project detected."
            )

            gradle_command = (
                self._detect_gradle_test_command()
            )

            if gradle_command:

                results.append(
                    self._run_command(
                        gradle_command,
                        timeout=self.VALIDATION_TIMEOUT,
                    )
                )

            else:

                results.append(
                    self._skipped_validation(
                        "Gradle test",
                        (
                            "No usable Gradle executable "
                            "was detected."
                        ),
                    )
                )

        # =====================================================
        # .NET
        # =====================================================

        if (
            list(root.glob("*.sln"))
            or list(root.glob("*.slnx"))
            or list(root.glob("*.csproj"))
        ):

            print(
                "[ProjectValidation] .NET project detected."
            )

            results.append(
                self._run_command(
                    [
                        "dotnet",
                        "test",
                    ],
                    timeout=self.VALIDATION_TIMEOUT,
                )
            )

        # =====================================================
        # PHP / COMPOSER
        # =====================================================

        composer_json = root / "composer.json"

        if composer_json.exists():

            print(
                "[ProjectValidation] Composer project detected."
            )

            composer_data = (
                self._read_json_file(
                    composer_json
                )
            )

            composer_scripts = composer_data.get(
                "scripts",
                {},
            )

            if (
                isinstance(
                    composer_scripts,
                    dict,
                )
                and "test" in composer_scripts
            ):

                if (root / "vendor").exists():

                    results.append(
                        self._run_command(
                            [
                                "composer",
                                "test",
                            ],
                            timeout=self.VALIDATION_TIMEOUT,
                        )
                    )

                else:

                    results.append(
                        self._skipped_validation(
                            "composer test",
                            (
                                "vendor directory was not "
                                "found."
                            ),
                        )
                    )

        # =====================================================
        # RUNTIME SMOKE TEST
        # =====================================================

        runtime_result = (
            self._runtime_smoke_validation()
        )

        if runtime_result is not None:

            results.append(
                runtime_result
            )

        # =====================================================
        # ANALYZE RESULTS
        # =====================================================

        return self._build_validation_report(
            results
        )

    # =========================================================
    # PYTHON FILE DISCOVERY
    # =========================================================

    def _discover_python_files(
        self,
    ) -> list[Path]:
        """
        Discover Python source files while ignoring generated
        and dependency directories.
        """

        root = project_tool.root

        try:

            files = list(
                root.rglob("*.py")
            )

        except Exception as exc:

            print(
                "[ProjectValidation] Python discovery failed: "
                f"{exc}"
            )

            return []

        return [
            path
            for path in files
            if not self._is_ignored_validation_path(
                path
            )
        ]

    # =========================================================
    # PYTHON SYNTAX
    # =========================================================

    def _validate_python_syntax(
        self,
        python_files: list[Path],
    ) -> dict[str, Any]:
        """
        Validate Python files using AST parsing.

        This catches syntax errors without creating
        __pycache__ or .pyc files.
        """

        print(
            "[ProjectValidation] Checking Python syntax..."
        )

        if not python_files:

            return self._skipped_validation(
                "Python AST syntax validation",
                "No Python source files were found.",
            )

        failures: list[str] = []

        for path in python_files:

            try:

                source = path.read_text(
                    encoding="utf-8"
                )

                ast.parse(
                    source,
                    filename=str(path),
                )

            except SyntaxError as exc:

                try:

                    relative_path = (
                        path.relative_to(
                            project_tool.root
                        )
                    )

                except ValueError:

                    relative_path = path

                failures.append(
                    (
                        f"{relative_path}: "
                        f"line {exc.lineno}: "
                        f"{exc.msg}"
                    )
                )

            except UnicodeDecodeError as exc:

                failures.append(
                    (
                        f"{path}: "
                        f"could not decode file as UTF-8: "
                        f"{exc}"
                    )
                )

            except Exception as exc:

                failures.append(
                    (
                        f"{path}: "
                        f"validation error: "
                        f"{exc}"
                    )
                )

        if failures:

            return {
                "status": "FAIL",
                "success": False,
                "critical": True,
                "command": "Python AST syntax validation",
                "output": "\n".join(
                    failures
                ),
                "returncode": 1,
            }

        return {
            "status": "PASS",
            "success": True,
            "critical": True,
            "command": "Python AST syntax validation",
            "output": (
                f"Validated {len(python_files)} Python file(s)."
            ),
            "returncode": 0,
        }

    # =========================================================
    # PYTHON IMPORT VALIDATION
    # =========================================================

    def _validate_python_imports(
        self,
        python_files: list[Path],
    ) -> dict[str, Any]:
        """
        Perform Python import validation.

        This attempts to detect missing Python dependencies
        and invalid imports.

        It intentionally uses a subprocess so a failing import
        cannot corrupt the main DevActive process.
        """

        print(
            "[ProjectValidation] Checking Python imports..."
        )

        if not python_files:

            return self._skipped_validation(
                "Python import validation",
                "No Python source files were found.",
            )

        python_command = sys.executable

        if not python_command:
            return self._skipped_validation(
                "Python import validation",
                "Python executable was not found.",
            )
        script = r"""
import ast
import importlib
import sys
from pathlib import Path

root = Path.cwd().resolve()

if str(root) not in sys.path:
    sys.path.insert(0, str(root))

ignored = {
    ".git",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
}
def is_local_module(module: str) -> bool:
    parts = module.split(".")

    module_file = root.joinpath(
        *parts
    ).with_suffix(".py")

    package_dir = root.joinpath(
        *parts
    )

    package_init = (
        package_dir / "__init__.py"
    )

    namespace_package = (
        package_dir.is_dir()
    )

    return (
        module_file.is_file()
        or package_init.is_file()
        or namespace_package
    )
modules = set()

for path in root.rglob("*.py"):
    if any(part in ignored for part in path.parts):
        continue

    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
    except Exception:
        continue

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name.split(".")[0])

        elif isinstance(node, ast.ImportFrom):
            if node.module and node.level == 0:
                modules.add(node.module.split(".")[0])

stdlib = set(sys.stdlib_module_names)

failures = []

for module in sorted(modules):
    if module in stdlib:
        continue

    if is_local_module(module):
        continue

    try:
        importlib.import_module(module)
    except ModuleNotFoundError as exc:
        missing_name = exc.name or module

        if missing_name == module:
            failures.append(
                f"Missing import/dependency: {module}"
            )
    except ImportError as exc:
        failures.append(
            f"ImportError for {module}: {exc}"
        )
    except Exception as exc:
        print(
            f"WARNING: importing {module} raised "
            f"{type(exc).__name__}: {exc}",
            file=sys.stderr,
        )

if failures:
    for failure in failures:
        print(failure, file=sys.stderr)

    sys.exit(1)

print(
    f"Validated imports for {len(modules)} module(s)."
)
"""

        result = self._run_command(
            [
                python_command,
                "-c",
                script,
            ],
            timeout=60,
        )

        result["command"] = (
            "Python import/dependency validation"
        )

        result["critical"] = True

        return result

    # =========================================================
    # PYTHON TEST DETECTION
    # =========================================================

    def _detect_and_run_python_tests(
        self,
    ) -> dict[str, Any] | None:
        """
        Detect pytest and run it when a test suite appears
        to exist.
        """

        root = project_tool.root

        test_directories = (
            root / "tests",
            root / "test",
        )

        test_files = []

        for directory in test_directories:

            if directory.exists():

                test_files.extend(
                    directory.rglob("test_*.py")
                )

                test_files.extend(
                    directory.rglob("*_test.py")
                )

        test_files.extend(
            root.glob("test_*.py")
        )

        test_files.extend(
            root.glob("*_test.py")
        )

        test_files = [
            path
            for path in test_files
            if not self._is_ignored_validation_path(
                path
            )
        ]

        if not test_files:

            return self._skipped_validation(
                "pytest",
                "No Python test files were detected.",
            )

        if not self._command_exists(
            "pytest"
        ):

            return self._skipped_validation(
                "pytest",
                (
                    "pytest is not installed or is not "
                    "available in PATH."
                ),
            )

        print(
            "[ProjectValidation] Running pytest..."
        )

        return self._run_command(
            [
                "pytest",
                "-q",
            ],
            timeout=self.VALIDATION_TIMEOUT,
        )

    # =========================================================
    # JSON HELPER
    # =========================================================

    @staticmethod
    def _read_json_file(
        path: Path,
    ) -> dict[str, Any]:
        """
        Safely read a JSON project configuration file.
        """

        try:

            data = json.loads(
                path.read_text(
                    encoding="utf-8"
                )
            )

            if isinstance(
                data,
                dict,
            ):

                return data

        except Exception as exc:

            print(
                f"[ProjectValidation] Could not parse "
                f"{path.name}: {exc}"
            )

        return {}

    # =========================================================
    # GRADLE COMMAND DETECTION
    # =========================================================

    def _detect_gradle_test_command(
        self,
    ) -> list[str] | None:
        """
        Detect the safest Gradle test command.
        """

        root = project_tool.root

        if os.name == "nt":

            gradlew_bat = root / "gradlew.bat"

            if gradlew_bat.exists():

                return [
                    str(gradlew_bat),
                    "test",
                ]

        else:

            gradlew = root / "gradlew"

            if gradlew.exists():

                return [
                    "./gradlew",
                    "test",
                ]

        if self._command_exists(
            "gradle"
        ):

            return [
                "gradle",
                "test",
            ]

        return None

    # =========================================================
    # RUNTIME SMOKE VALIDATION
    # =========================================================

    def _runtime_smoke_validation(
        self,
    ) -> dict[str, Any] | None:
        """
        Attempt a safe runtime smoke test when a clear
        project-native command exists.

        DevActive intentionally avoids blindly starting arbitrary
        applications because doing so can create side effects,
        hang indefinitely, bind ports, connect to production
        systems, or mutate databases.

        Therefore this layer only executes explicit, recognizable
        smoke/test scripts.
        """

        root = project_tool.root

        package_json = root / "package.json"

        if package_json.exists():

            package_data = (
                self._read_json_file(
                    package_json
                )
            )

            scripts = package_data.get(
                "scripts",
                {},
            )

            if isinstance(
                scripts,
                dict,
            ):

                smoke_script = None

                for name in (
                    "smoke",
                    "test:smoke",
                    "integration",
                ):

                    if name in scripts:

                        smoke_script = name
                        break

                if smoke_script:

                    if not (
                        root / "node_modules"
                    ).exists():

                        return self._skipped_validation(
                            f"npm run {smoke_script}",
                            "node_modules directory was not found.",
                        )

                    return self._run_command(
                        [
                            "npm",
                            "run",
                            smoke_script,
                        ],
                        timeout=self.VALIDATION_TIMEOUT,
                    )

        return None

    # =========================================================
    # SKIPPED VALIDATION
    # =========================================================

    @staticmethod
    def _skipped_validation(
        command: str,
        reason: str,
    ) -> dict[str, Any]:
        """
        Create a standardized skipped validation result.
        """

        print(
            "[ProjectValidation] SKIPPED: "
            f"{command} — {reason}"
        )

        return {
            "status": "SKIPPED",
            "success": True,
            "critical": False,
            "command": command,
            "output": reason,
            "returncode": None,
        }

    # =========================================================
    # VALIDATION REPORT
    # =========================================================

    def _build_validation_report(
        self,
        results: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """
        Build a normalized project validation report.
        """

        if not results:

            return {
                "critical_failure": True,
                "validated": False,
                "summary": (
                    "FAIL: No project-specific validation "
                    "could be detected."
                ),
                "details": (
                    "DevActive could not identify a safe "
                    "validation strategy for this project."
                ),
                "results": [],
            }

        failures = [
            result
            for result in results
            if result.get("status") == "FAIL"
        ]

        passes = [
            result
            for result in results
            if result.get("status") == "PASS"
        ]

        skipped = [
            result
            for result in results
            if result.get("status") == "SKIPPED"
        ]

        critical_failures = [
            result
            for result in failures
            if result.get("critical", True)
        ]

        details: list[str] = []

        for result in results:

            status = result.get(
                "status",
                "UNKNOWN",
            )

            command = result.get(
                "command",
                "unknown validation",
            )

            details.append(
                f"{status}: {command}"
            )

            output = result.get(
                "output",
                "",
            )

            if output:

                clean_output = (
                    str(output).strip()
                )

                if len(clean_output) > 3000:

                    clean_output = (
                        clean_output[-3000:]
                    )

                details.append(
                    clean_output
                )

                details.append("")

        if critical_failures:

            summary = (
                f"FAIL: {len(critical_failures)} "
                "critical validation check(s) failed."
            )

            critical_failure = True
            validated = False

        elif failures:

            summary = (
                f"FAIL: {len(failures)} validation "
                "check(s) failed."
            )

            critical_failure = True
            validated = False

        elif passes:

            summary = (
                f"PASS: {len(passes)} validation "
                "check(s) passed; "
                f"{len(skipped)} check(s) skipped."
            )

            critical_failure = False
            validated = True

        else:

            summary = (
                "FAIL: No meaningful validation "
                "check was executed."
            )

            critical_failure = True
            validated = False

        print(
            "[ProjectValidation] "
            f"{summary}"
        )

        return {
            "critical_failure": critical_failure,
            "validated": validated,
            "summary": summary,
            "details": "\n".join(
                details
            ).strip(),
            "results": results,
        }

    # =========================================================
    # VALIDATION PATH FILTER
    # =========================================================

    @staticmethod
    def _is_ignored_validation_path(
        path: Path,
    ) -> bool:
        """
        Ignore common generated/dependency directories
        during recursive validation.
        """

        ignored = {
            ".git",
            ".venv",
            "venv",
            "env",
            "node_modules",
            "__pycache__",
            ".mypy_cache",
            ".pytest_cache",
            ".ruff_cache",
            ".tox",
            ".nox",
            "dist",
            "build",
            "target",
            "vendor",
            ".gradle",
        }

        return any(
            part in ignored
            for part in path.parts
        )

    # =========================================================
    # COMMAND EXECUTION
    # =========================================================

    def _run_command(
        self,
        command: list[str],
        timeout: int = 120,
    ) -> dict[str, Any]:
        """
        Run a command inside the project root.

        Output is truncated to prevent enormous compiler/test
        logs from consuming DevActive memory or AI context.
        """

        command_text = " ".join(
            self._safe_command_display(
                item
                for item in command
            )
        )

        print(
            f"[Command] Running: {command_text}"
        )

        try:

            process = subprocess.run(
                command,
                cwd=project_tool.root,
                capture_output=True,
                text=True,
                timeout=timeout,
                shell=False,
            )

            output = (
                process.stdout
                + "\n"
                + process.stderr
            ).strip()

            output = self._truncate_output(
                output,
                self.COMMAND_OUTPUT_LIMIT,
            )

            success = (
                process.returncode == 0
            )

            return {
                "status": (
                    "PASS"
                    if success
                    else "FAIL"
                ),
                "success": success,
                "critical": True,
                "command": command_text,
                "output": output,
                "returncode": process.returncode,
            }

        except subprocess.TimeoutExpired:

            return {
                "status": "FAIL",
                "success": False,
                "critical": True,
                "command": command_text,
                "output": (
                    f"Command timed out after "
                    f"{timeout} seconds."
                ),
                "returncode": None,
            }

        except FileNotFoundError:

            return {
                "status": "FAIL",
                "success": False,
                "critical": True,
                "command": command_text,
                "output": (
                    "Required command was not found "
                    "on this system."
                ),
                "returncode": None,
            }

        except Exception as exc:

            return {
                "status": "FAIL",
                "success": False,
                "critical": True,
                "command": command_text,
                "output": str(exc),
                "returncode": None,
            }

    # =========================================================
    # COMMAND DISPLAY SAFETY
    # =========================================================

    @staticmethod
    def _safe_command_display(
        values: Any,
    ) -> list[str]:
        """
        Convert command values into safe display strings.
        """

        return [
            str(value)
            for value in values
        ]

    # =========================================================
    # OUTPUT TRUNCATION
    # =========================================================

    @staticmethod
    def _truncate_output(
        output: str,
        limit: int,
    ) -> str:
        """
        Keep command output within a safe size.
        """

        if not output:

            return ""

        if len(output) <= limit:

            return output

        omitted = (
            len(output) - limit
        )

        return (
            output[:limit]
            + "\n\n"
            f"... DevActive truncated {omitted} "
            "characters of command output ..."
        )

    # =========================================================
    # GIT DIFF
    # =========================================================

    def _git_diff(
        self,
    ) -> str:
        """
        Return a Git diff containing tracked changes and
        untracked DevActive files.
        """

        sections: list[str] = []

        try:

            process = subprocess.run(
                [
                    "git",
                    "diff",
                    "--no-ext-diff",
                    "HEAD",
                    "--",
                ],
                cwd=project_tool.root,
                capture_output=True,
                text=True,
                timeout=30,
                shell=False,
            )

            if process.returncode == 0:

                if process.stdout.strip():

                    sections.append(
                        process.stdout.strip()
                    )

            else:

                print(
                    "[Git] Could not collect tracked diff: "
                    f"{process.stderr.strip()}"
                )

        except Exception as exc:

            print(
                "[Git] Could not collect tracked diff: "
                f"{exc}"
            )

        try:

            status = self._git_status_porcelain()

            for line in status.splitlines():

                if not line:
                    continue

                status_code = line[:2]

                path_text = line[3:]

                if " -> " in path_text:

                    path_text = (
                        path_text.split(
                            " -> ",
                            1,
                        )[-1]
                    )

                if "?" not in status_code:
                    continue

                normalized = (
                    path_text.strip()
                    .replace(
                        "\\",
                        "/",
                    )
                )

                try:

                    safe_path = (
                        project_tool._resolve_safe_path(
                            normalized
                        )
                    )

                except Exception:

                    continue

                if not safe_path.exists():
                    continue

                if not safe_path.is_file():
                    continue

                try:

                    content = safe_path.read_text(
                        encoding="utf-8"
                    )

                except Exception:

                    content = (
                        "[Binary or unreadable file]"
                    )

                sections.append(
                    (
                        f"diff --git a/{normalized} "
                        f"b/{normalized}\n"
                        f"new file mode 100644\n"
                        f"--- /dev/null\n"
                        f"+++ b/{normalized}\n"
                        f"@@ -0,0 +1 @@\n"
                        + "\n".join(
                            f"+{line}"
                            for line in content.splitlines()
                        )
                    )
                )

        except Exception as exc:

            print(
                "[Git] Could not collect untracked "
                f"files: {exc}"
            )

        return "\n\n".join(
            sections
        ).strip()

    # =========================================================
    # GIT CHANGES EXIST
    # =========================================================

    def _git_changes_exist(
        self,
    ) -> bool:
        """
        Return True when Git reports any working-tree changes.
        """

        try:

            status = (
                self._git_status_porcelain()
            )

            return bool(
                status.strip()
            )

        except Exception as exc:

            print(
                "[Git] Could not determine whether "
                f"changes exist: {exc}"
            )

            return False

    # =========================================================
    # DIFF SUMMARY
    # =========================================================

    def _summarize_diff(
        self,
        before: str,
        after: str,
        before_status: str = "",
        after_status: str = "",
    ) -> str:
        """
        Produce a user-readable summary of Git changes.
        """

        if not after_status.strip():

            return (
                "No Git changes detected."
            )

        lines = after.splitlines()

        changed_files: list[str] = []

        for line in lines:

            if line.startswith(
                "+++ b/"
            ):

                path = line[6:]

                if path not in changed_files:

                    changed_files.append(
                        path
                    )

        for status_line in after_status.splitlines():

            if not status_line:
                continue

            status_code = status_line[:2]

            if "?" in status_code:

                path = status_line[3:].strip()

                if " -> " in path:

                    path = (
                        path.split(
                            " -> ",
                            1,
                        )[-1]
                    )

                path = path.replace(
                    "\\",
                    "/",
                )

                if path not in changed_files:

                    changed_files.append(
                        path
                    )

        additions = sum(
            1
            for line in lines
            if (
                line.startswith("+")
                and not line.startswith("+++")
            )
        )

        deletions = sum(
            1
            for line in lines
            if (
                line.startswith("-")
                and not line.startswith("---")
            )
        )

        result = [
            f"Changed files: {len(changed_files)}",
            f"Additions: {additions}",
            f"Deletions: {deletions}",
        ]

        if changed_files:

            result.append("")
            result.append(
                "Files:"
            )

            for path in changed_files:

                result.append(
                    f"- {path}"
                )

        result.append("")
        result.append(
            "Changes are currently uncommitted."
        )

        return "\n".join(
            result
        )

    # =========================================================
    # GIT STATUS
    # =========================================================

    def _git_status_porcelain(
        self,
    ) -> str:
        """
        Return the Git working-tree status.
        """

        result = self._run_command(
            [
                "git",
                "status",
                "--porcelain",
            ],
            timeout=30,
        )

        if not result["success"]:

            raise RuntimeError(
                result["output"]
                or
                "Could not determine Git "
                "working-tree status."
            )

        return result["output"].strip()

    # =========================================================
    # GIT WORKING TREE
    # =========================================================

    def _git_working_tree_clean(
        self,
    ) -> bool:
        """
        Return True when the Git working tree is clean.
        """

        return not bool(
            self._git_status_porcelain()
        )

    # =========================================================
    # GIT / GITHUB PUBLISHING
    # =========================================================

    def _publish_changes(
        self,
        message: str,
        summary: str,
        validation_result: str,
        diff: str,
        applied_files: list[str],
    ) -> str:
        """
        Commit, push, and create a GitHub pull request.

        DevActive NEVER merges the pull request.

        Safety guarantees:
        - Only DevActive-intended files may be committed.
        - Unexpected staged files stop publishing.
        - Missing intended files stop publishing.
        - DevActive never automatically merges a pull request.
        """

        print(
            "[GitPublish] Preparing project for GitHub..."
        )

        if not self._is_git_repository():

            return (
                "Publishing skipped.\n\n"
                "The project is not a Git repository."
            )

        if not self._command_exists(
            "gh"
        ):

            return (
                "Publishing could not continue.\n\n"
                "GitHub CLI (gh) is not installed "
                "or is not available in PATH.\n\n"
                "Install GitHub CLI and authenticate "
                "before asking DevActive to publish."
            )

        auth_result = self._run_command(
            [
                "gh",
                "auth",
                "status",
            ],
            timeout=30,
        )

        if not auth_result["success"]:

            return (
                "Publishing could not continue.\n\n"
                "GitHub CLI authentication is not available.\n\n"
                "Run 'gh auth login' and authenticate "
                "your GitHub account."
            )

        current_branch = (
            self._git_current_branch()
        )

        if not current_branch:

            return (
                "Publishing failed because DevActive "
                "could not determine the current Git branch."
            )

        print(
            "[GitPublish] Current branch: "
            f"{current_branch}"
        )

        protected_branches = {
            "main",
            "master",
        }

        if current_branch in protected_branches:

            branch_name = (
                self._create_fix_branch()
            )

            if not branch_name:

                return (
                    "Publishing failed because DevActive "
                    "could not create a dedicated fix branch."
                )

        else:

            branch_name = current_branch

        print(
            "[GitPublish] Publishing branch: "
            f"{branch_name}"
        )

        status_result = self._run_command(
            [
                "git",
                "status",
                "--porcelain",
            ],
            timeout=30,
        )

        if not status_result["success"]:

            return (
                "Publishing failed while checking "
                "the Git working tree.\n\n"
                f"{status_result['output']}"
            )

        if not status_result["output"].strip():

            return (
                "Publishing stopped because there are "
                "no changes to commit."
            )

        print(
            "[GitPublish] Staging DevActive changes..."
        )

        add_command = [
            "git",
            "add",
            "--",
        ]

        for path in applied_files:

            add_command.append(
                path
            )

        add_result = self._run_command(
            add_command,
            timeout=30,
        )

        if not add_result["success"]:

            return (
                "Publishing failed while staging "
                f"changes:\n{add_result['output']}"
            )

        # ---------------------------------------------------------
        # STAGED FILE SAFETY CHECK
        # ---------------------------------------------------------

        staged_result = self._run_command(
            [
                "git",
                "diff",
                "--cached",
                "--name-only",
            ],
            timeout=30,
        )

        if not staged_result["success"]:

            return (
                "Publishing failed while checking "
                "staged changes."
            )

        staged_files = {
            line.strip().replace(
                "\\",
                "/",
            )
            for line in staged_result["output"].splitlines()
            if line.strip()
        }

        intended_files = {
            str(path).strip().replace(
                "\\",
                "/",
            )
            for path in applied_files
            if str(path).strip()
        }

        if not staged_files:

            return (
                "Publishing stopped because DevActive "
                "did not produce any staged changes."
            )

        # DevActive must never commit files that it did
        # not explicitly intend to publish.
        if staged_files != intended_files:

            unexpected_files = sorted(
                staged_files - intended_files
            )

            missing_files = sorted(
                intended_files - staged_files
            )

            details = []

            if unexpected_files:

                details.append(
                    "Unexpected staged files: "
                    + ", ".join(
                        unexpected_files
                    )
                )

            if missing_files:

                details.append(
                    "Expected files were not staged: "
                    + ", ".join(
                        missing_files
                    )
                )

            return (
                "Publishing stopped because the staged "
                "files do not exactly match the files "
                "DevActive intended to publish.\n\n"
                + "\n".join(details)
                + "\n\n"
                "No commit, push, or pull request was created."
            )

        # ---------------------------------------------------------
        # COMMIT
        # ---------------------------------------------------------

        issue_references = (
            self._extract_issue_references(
                message
            )
        )

        commit_message = (
            self._build_commit_message(
                summary
            )
        )

        print(
            "[GitPublish] Commit message: "
            f"{commit_message}"
        )

        commit_result = self._run_command(
            [
                "git",
                "commit",
                "-m",
                commit_message,
            ],
            timeout=60,
        )

        if not commit_result["success"]:

            return (
                "Publishing failed while creating "
                "the Git commit.\n\n"
                f"{commit_result['output']}"
            )

        print(
            "[GitPublish] Commit successful."
        )

        # ---------------------------------------------------------
        # PUSH
        # ---------------------------------------------------------

        print(
            "[GitPublish] Pushing changes..."
        )

        push_result = self._run_command(
            [
                "git",
                "push",
                "-u",
                "origin",
                branch_name,
            ],
            timeout=180,
        )

        if not push_result["success"]:

            return (
                "Changes were committed locally, but "
                "DevActive could not push the branch.\n\n"
                f"Branch: {branch_name}\n\n"
                "Git output:\n"
                f"{push_result['output']}"
            )

        print(
            "[GitPublish] Push successful."
        )

        # ---------------------------------------------------------
        # PULL REQUEST
        # ---------------------------------------------------------

        pr_title = (
            self._build_pr_title(
                summary
            )
        )

        pr_body = (
            self._build_pr_body(
                message=message,
                summary=summary,
                validation_result=validation_result,
                diff=diff,
                issue_references=issue_references,
            )
        )

        print(
            "[GitPublish] Creating pull request..."
        )

        pr_result = self._run_command(
            [
                "gh",
                "pr",
                "create",
                "--title",
                pr_title,
                "--body",
                pr_body,
            ],
            timeout=120,
        )

        if not pr_result["success"]:

            return (
                "Changes were successfully committed "
                "and pushed, but DevActive could not "
                "create the pull request.\n\n"
                f"Branch: {branch_name}\n\n"
                "GitHub output:\n"
                f"{pr_result['output']}"
            )

        pr_url = (
            self._extract_pr_url(
                pr_result["output"]
            )
        )

        if not pr_url:

            return (
                "Changes were successfully committed "
                "and pushed.\n\n"
                "The pull request appears to have been "
                "created, but DevActive could not extract "
                "its URL.\n\n"
                f"GitHub output:\n"
                f"{pr_result['output']}"
            )

        print(
            "[GitPublish] Pull request created: "
            f"{pr_url}"
        )

        result_lines = [
            "GITHUB PUBLISH RESULT",
            "",
            "Status: SUCCESS",
            "",
            f"Branch: {branch_name}",
            f"Commit: {commit_message}",
            "",
            "Changes were pushed successfully.",
            "",
            "Pull Request:",
            pr_url,
            "",
            "No merge was performed.",
        ]

        if issue_references:

            result_lines.extend(
                [
                    "",
                    "Issue references:",
                ]
            )

            for reference in issue_references:

                result_lines.append(
                    f"- {reference}"
                )

            result_lines.extend(
                [
                    "",
                    (
                        "GitHub will apply the issue-closing "
                        "reference when the pull request is merged."
                    ),
                ]
            )

        return "\n".join(
            result_lines
        )

    # =========================================================
    # GIT REPOSITORY CHECK
    # =========================================================

    def _is_git_repository(
        self,
    ) -> bool:
        """
        Determine whether the project is a Git repository.
        """

        result = self._run_command(
            [
                "git",
                "rev-parse",
                "--is-inside-work-tree",
            ],
            timeout=30,
        )

        return (
            result["success"]
            and result["output"].strip() == "true"
        )

    # =========================================================
    # COMMAND AVAILABILITY
    # =========================================================

    @staticmethod
    def _command_exists(
        command: str,
    ) -> bool:
        """
        Check whether a command exists in PATH.

        Works on Windows and Unix-like systems.
        """

        try:

            if os.name == "nt":

                check_command = [
                    "where",
                    command,
                ]

            else:

                check_command = [
                    "which",
                    command,
                ]

            result = subprocess.run(
                check_command,
                capture_output=True,
                text=True,
                timeout=10,
                shell=False,
            )

            return (
                result.returncode == 0
            )

        except Exception:

            return False

    # =========================================================
    # CURRENT GIT BRANCH
    # =========================================================

    def _git_current_branch(
        self,
    ) -> str | None:
        """
        Return the currently checked-out Git branch.
        """

        result = self._run_command(
            [
                "git",
                "branch",
                "--show-current",
            ],
            timeout=30,
        )

        if not result["success"]:

            return None

        branch = (
            result["output"].strip()
        )

        return (
            branch
            if branch
            else None
        )

    # =========================================================
    # CREATE FIX BRANCH
    # =========================================================

    def _create_fix_branch(
        self,
    ) -> str | None:
        """
        Create a dedicated DevActive fix branch.

        DevActive will never commit directly to main/master.
        """

        timestamp = (
            datetime.now().strftime(
                "%Y%m%d-%H%M%S"
            )
        )

        branch_name = (
            f"devactive/fix-{timestamp}"
        )

        print(
            "[GitPublish] Creating branch: "
            f"{branch_name}"
        )

        result = self._run_command(
            [
                "git",
                "checkout",
                "-b",
                branch_name,
            ],
            timeout=30,
        )

        if not result["success"]:

            print(
                "[GitPublish] Branch creation failed: "
                f"{result['output']}"
            )

            return None

        return branch_name

    # =========================================================
    # ISSUE REFERENCE EXTRACTION
    # =========================================================

    @staticmethod
    def _extract_issue_references(
        message: str,
    ) -> list[str]:
        """
        Extract GitHub issue references from the user's request.
        """

        if not message:

            return []

        pattern = re.compile(
            r"\b("
            r"close(?:s|d)?|"
            r"fix(?:e[sd])?|"
            r"resolve(?:s|d)?"
            r")\s+#(\d+)",
            re.IGNORECASE,
        )

        matches = pattern.findall(
            message
        )

        references: list[str] = []

        for action, number in matches:

            action_lower = (
                action.lower()
            )

            if action_lower.startswith(
                "close"
            ):

                keyword = "Closes"

            elif action_lower.startswith(
                "fix"
            ):

                keyword = "Fixes"

            else:

                keyword = "Resolves"

            reference = (
                f"{keyword} #{number}"
            )

            if reference not in references:

                references.append(
                    reference
                )

        return references

    # =========================================================
    # COMMIT MESSAGE
    # =========================================================

    @staticmethod
    def _build_commit_message(
        summary: str,
    ) -> str:
        """
        Build a safe Git commit message.
        """

        text = (
            summary
            or "Apply DevActive project fix"
        )

        text = " ".join(
            text.split()
        ).strip()

        if not text:

            text = (
                "Apply DevActive project fix"
            )

        if len(text) > 100:

            text = (
                text[:97]
                + "..."
            )

        return (
            f"fix: {text}"
        )

    # =========================================================
    # PR TITLE
    # =========================================================

    @staticmethod
    def _build_pr_title(
        summary: str,
    ) -> str:
        """
        Build a GitHub pull request title.
        """

        text = (
            summary
            or "Apply DevActive project fix"
        )

        text = " ".join(
            text.split()
        ).strip()

        if not text:

            text = (
                "Apply DevActive project fix"
            )

        if len(text) > 100:

            text = (
                text[:97]
                + "..."
            )

        return (
            f"fix: {text}"
        )

    # =========================================================
    # PR BODY
    # =========================================================

    @staticmethod
    def _build_pr_body(
        message: str,
        summary: str,
        validation_result: str,
        diff: str,
        issue_references: list[str],
    ) -> str:
        """
        Build the GitHub pull request body.
        """

        lines = [
            "## DevActive Automated Fix",
            "",
            "### User Request",
            "",
            message.strip(),
            "",
            "### Summary",
            "",
            summary.strip(),
            "",
            "### Validation",
            "",
            validation_result.strip(),
            "",
            "### Changes",
            "",
        ]

        if diff.strip():

            diff_lines = (
                diff.splitlines()
            )

            changed_files: list[str] = []

            for line in diff_lines:

                if line.startswith(
                    "+++ b/"
                ):

                    path = line[6:]

                    if path not in changed_files:

                        changed_files.append(
                            path
                        )

            if changed_files:

                for path in changed_files:

                    lines.append(
                        f"- `{path}`"
                    )

            else:

                lines.append(
                    "Git changes were detected."
                )

        else:

            lines.append(
                "Git changes were detected."
            )

        if issue_references:

            lines.extend(
                [
                    "",
                    "### Issues",
                    "",
                ]
            )

            for reference in issue_references:

                lines.append(
                    reference
                )

        lines.extend(
            [
                "",
                "---",
                "",
                "Generated by DevActive.",
                "",
                "This pull request was created automatically.",
                "No merge was performed.",
            ]
        )

        return "\n".join(
            lines
        )

    # =========================================================
    # PR URL EXTRACTION
    # =========================================================

    @staticmethod
    def _extract_pr_url(
        output: str,
    ) -> str | None:
        """
        Extract a GitHub pull request URL from gh output.
        """

        if not output:

            return None

        match = re.search(
            r"https://github\.com/"
            r"[^/\s]+/"
            r"[^/\s]+/"
            r"pull/"
            r"\d+",
            output,
        )

        if not match:

            return None

        return match.group(0)

    # =========================================================
    # EXPRESSION EXTRACTION
    # =========================================================

    @staticmethod
    def _extract_expression(
        message: str,
    ) -> str | None:
        """
        Extract a mathematical expression.
        """

        text = message.strip()

        if not text:
            return None

        prefixes = (
            "calculate ",
            "compute ",
            "what is ",
            "solve ",
        )

        lowered = text.lower()

        for prefix in prefixes:

            if lowered.startswith(
                prefix
            ):

                expression = (
                    text[len(prefix):].strip()
                )

                if expression.endswith("?"):

                    expression = (
                        expression[:-1].strip()
                    )

                return expression

        allowed_characters = set(
            "0123456789+-*/().% "
        )

        if all(
            character in allowed_characters
            for character in text
        ):

            return text

        return None

    # =========================================================
    # PROJECT QUERY EXTRACTION
    # =========================================================

    @staticmethod
    def _extract_project_query(
        message: str,
    ) -> str | None:
        """
        Extract a project search query.
        """

        text = message.strip()

        if not text:
            return None

        prefixes = (
            "search project for ",
            "search the project for ",
            "search project ",
            "search the project ",
            "search codebase for ",
            "search the codebase for ",
            "find in project ",
            "find in the project ",
            "find in codebase ",
            "find in the codebase ",
            "find project ",
            "find ",
            "locate in project ",
            "locate in the project ",
            "look for in project ",
            "look for in the project ",
        )

        lowered = text.lower()
        # Handle natural-language file queries such as:
        # "how many executor.py is available in this project"
        # "how many executor.py files are there"
        # "find all executor.py files"
        natural_prefixes = (
            "how many ",
            "find all ",
            "locate all ",
            "where is ",
            "where are ",
            "which files ",
            "what files ",
        )

        for prefix in natural_prefixes:

            if lowered.startswith(prefix):

                remainder = (
                    text[len(prefix):].strip()
                )

                if not remainder:
                    return None

                noise_phrases = (
                    " is available in this project",
                    " are available in this project",
                    " is available in the project",
                    " are available in the project",
                    " exist in this project",
                    " exists in this project",
                    " exist in the project",
                    " exists in the project",
                    " file exist in this project",
                    " files exist in this project",
                    " file exists in this project",
                    " files exists in this project",
                    " files are there",
                    " files are available",
                    " files in this project",
                    " files in the project",
                )

                remainder_lower = remainder.lower()

                for noise in noise_phrases:

                    if remainder_lower.endswith(noise):

                        remainder = remainder[
                            :len(remainder) - len(noise)
                        ].strip()

                        break

                if remainder:
                    return remainder

        for prefix in prefixes:

            if lowered.startswith(
                prefix
            ):

                query = (
                    text[len(prefix):].strip()
                )

                if query:

                    return query

        return text

    # =========================================================
    # FILE PATH EXTRACTION
    # =========================================================

    @staticmethod
    def _extract_file_path(
        message: str,
    ) -> str | None:
        """
        Extract a project-relative file path.
        """

        text = message.strip()

        if not text:
            return None

        prefixes = (
            "read file ",
            "read the file ",
            "open file ",
            "open the file ",
            "show file ",
            "show the file ",
            "inspect file ",
            "inspect the file ",
            "view file ",
            "view the file ",
            "read ",
            "open ",
            "show ",
            "inspect ",
            "view ",
        )

        lowered = text.lower()

        for prefix in prefixes:

            if lowered.startswith(
                prefix
            ):

                path = (
                    text[len(prefix):].strip()
                )

                if path:

                    return path

        return text


# ============================================================
# GLOBAL EXECUTOR
# ============================================================


agent_executor = AgentExecutor()

