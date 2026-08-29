from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from app.ai.agent.router import Intent
from app.ai.service import ai_service
from app.ai.tools.calculator import calculator_tool
from app.ai.tools.project import project_tool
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


# ============================================================
# AGENT EXECUTOR
# ============================================================


class AgentExecutor:
    """
    Executes DevActive capabilities.

    Project fixing follows this pipeline:

        AI analysis
            ↓
        AI proposed changes
            ↓
        validate proposed paths
            ↓
        apply changes
            ↓
        validate project
            ↓
        inspect Git diff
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

    The implementation is project-agnostic and
    language-agnostic.
    """

    # =========================================================
    # MAIN EXECUTION
    # =========================================================

    async def execute(
        self,
        intent: Intent,
        message: str,
    ) -> str | None:
        """
        Execute the appropriate DevActive capability.
        """

        print(
            f"[AgentExecutor] Intent: {intent}"
        )

        print(
            f"[AgentExecutor] Message: {message}"
        )

        if intent == Intent.TOOL_REQUIRED:
            return self._execute_tool(message)

        if intent == Intent.LIVE_INFORMATION:
            return await self._execute_live_information(
                message
            )

        if intent == Intent.PROJECT_SEARCH:
            return self._search_project(message)

        if intent == Intent.PROJECT_READ:
            return self._read_project_file(message)

        if intent == Intent.PROJECT_ANALYSIS:
            return await self._analyze_project(message)

        if intent == Intent.PROJECT_FIX:
            return await self._fix_project(message)

        return None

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
    # PROJECT SEARCH
    # =========================================================

    def _search_project(
        self,
        message: str,
    ) -> str:
        """
        Search the detected project.
        """

        query = self._extract_project_query(
            message
        )

        if not query:
            return (
                "Please tell me what you want me to "
                "search for in the project."
            )

        print(
            f"[ProjectTool] Searching for: {query}"
        )

        try:
            matches = project_tool.search(
                query
            )

        except Exception as exc:

            print(
                "[ProjectTool] Project search failed: "
                f"{exc}"
            )

            return (
                "DevActive could not search the project: "
                f"{exc}"
            )

        if not matches:
            return (
                f"No project files contain: {query}"
            )

        lines = [
            f"Found {len(matches)} matching file(s):",
            "",
        ]

        for path in matches[:30]:
            lines.append(
                f"- {path}"
            )

        if len(matches) > 30:
            lines.append("")
            lines.append(
                f"...and {len(matches) - 30} more."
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
    ) -> str:
        """
        Analyze the actual project source code.
        """

        print(
            "[ProjectTool] Collecting project files..."
        )

        print(
            f"[ProjectTool] Project root: "
            f"{project_tool.root}"
        )

        try:
            project_context = (
                project_tool.collect_project_context(
                    max_files=30,
                    max_chars_per_file=10000,
                )
            )

        except Exception as exc:

            print(
                "[ProjectTool] Project collection failed: "
                f"{exc}"
            )

            return (
                "DevActive could not collect the "
                f"project files: {exc}"
            )

        if not project_context.strip():
            return (
                "DevActive could not find any "
                "analyzable project files."
            )

        print(
            "[ProjectTool] Project context collected."
        )

        print(
            "[ProjectTool] Context size: "
            f"{len(project_context)} characters"
        )

        analysis_prompt = f"""
You are DevActive, an AI software engineering agent.

The user wants DevActive to analyze their project.

USER REQUEST:

{message}

PROJECT ROOT:

{project_tool.root}

PROJECT CONTEXT:

{project_context}

Analyze the actual supplied project.

Look for:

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

Rules:

- Do not invent files.
- Do not invent code.
- Only identify problems supported by supplied code.
- Identify exact files.
- Distinguish confirmed bugs from potential issues.
- Do not make changes.
- Do not pretend tests were executed.
- Do not assume a specific programming language.
- Do not assume a specific framework.

Return a useful engineering analysis.

USER REQUEST:

{message}
"""

        print(
            "[ProjectTool] Sending project context "
            "to AI for analysis..."
        )

        try:
            answer = await ai_service.provider.generate(
                analysis_prompt
            )

        except Exception as exc:

            print(
                "[ProjectTool] Project analysis failed: "
                f"{exc}"
            )

            return (
                "DevActive project analysis failed: "
                f"{exc}"
            )

        return answer

    # =========================================================
    # PROJECT FIX
    # =========================================================

    async def _fix_project(
        self,
        message: str,
    ) -> str:
        """
        Analyze and automatically fix the project.

        Pipeline:

            collect context
                ↓
            AI proposes changes
                ↓
            parse changes
                ↓
            validate paths
                ↓
            apply changes
                ↓
            validate project
                ↓
            inspect git diff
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
        """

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

        fix_prompt = f"""
You are DevActive, an autonomous software engineering
agent.

The user wants you to fix their project.

USER REQUEST:

{message}

PROJECT ROOT:

{project_tool.root}

PROJECT CONTEXT:

{project_context}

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

Rules:

1. Only include files that actually need modification.
2. Paths must be relative to the project root.
3. Never use absolute paths.
4. Never use paths containing '..'.
5. Never modify files outside the project.
6. Preserve existing functionality.
7. Make the smallest reasonable change.
8. Do not invent files unless creating a genuinely
   required file is necessary.
9. If a file needs modification, provide its COMPLETE
   resulting content.
10. Do not provide patches.
11. Do not provide markdown.
12. Do not provide explanations outside the JSON.
13. Do not claim tests were run.
14. Do not claim a fix was applied.
15. If no safe fix can be determined, return:

{{
    "summary": "No safe automatic fix could be determined.",
    "changes": []
}}

The executor will validate and apply the changes.

Return ONLY JSON.
"""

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
        # Capture initial git state
        # -----------------------------------------------------

        before_diff = self._git_diff()

        # -----------------------------------------------------
        # Apply changes
        # -----------------------------------------------------

        print(
            "[ProjectFix] Applying changes..."
        )

        applied_files = []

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

            return (
                "DevActive started applying the fix but "
                f"could not complete it: {exc}"
            )

        # -----------------------------------------------------
        # Validate resulting project
        # -----------------------------------------------------

        print(
            "[ProjectFix] Validating resulting project..."
        )

        validation_result = (
            self._validate_project()
        )

        # -----------------------------------------------------
        # Git diff
        # -----------------------------------------------------

        print(
            "[ProjectFix] Collecting Git diff..."
        )

        after_diff = self._git_diff()

        diff_summary = self._summarize_diff(
            before_diff,
            after_diff,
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
                "Validation:",
                validation_result,
                "",
                "Git diff:",
                diff_summary,
            ]
        )

        # -----------------------------------------------------
        # DO NOT PUSH FAILED FIXES
        # -----------------------------------------------------

        validation_failed = (
            "FAIL:" in validation_result
            or "failed." in validation_result.lower()
        )

        if validation_failed:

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

            return "\n".join(
                result_lines
            )

        # -----------------------------------------------------
        # No diff means nothing useful to publish
        # -----------------------------------------------------

        if not after_diff.strip():

            result_lines.extend(
                [
                    "",
                    "GitHub:",
                    (
                        "PUBLISH SKIPPED because no Git "
                        "diff was detected."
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
                validation_result=validation_result,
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

        # -----------------------------------------------------
        # Remove accidental markdown fences
        # -----------------------------------------------------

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

    # =========================================================
    # CHANGE VALIDATION
    # =========================================================

    def _validate_changes(
        self,
        changes: list[Any],
    ) -> list[FileChange]:
        """
        Validate all proposed changes before anything
        is written.

        This prevents the AI from writing outside the
        detected project root.
        """

        validated: list[FileChange] = []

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

            if action != "write":

                raise ValueError(
                    f"Unsupported action '{action}' "
                    f"for change #{index}."
                )

            path = path.strip()

            if not path:

                raise ValueError(
                    f"Change #{index} has an empty path."
                )

            # -------------------------------------------------
            # Normalize Windows separators
            # -------------------------------------------------

            normalized = path.replace(
                "\\",
                "/",
            )

            # -------------------------------------------------
            # Reject absolute Windows paths
            # -------------------------------------------------

            if re.match(
                r"^[A-Za-z]:/",
                normalized,
            ):

                raise ValueError(
                    f"Absolute path rejected: {path}"
                )

            # -------------------------------------------------
            # Reject Unix absolute paths
            # -------------------------------------------------

            if normalized.startswith("/"):

                raise ValueError(
                    f"Absolute path rejected: {path}"
                )

            # -------------------------------------------------
            # Reject traversal
            # -------------------------------------------------

            parts = Path(
                normalized
            ).parts

            if ".." in parts:

                raise ValueError(
                    f"Path traversal rejected: {path}"
                )

            # -------------------------------------------------
            # Validate through ProjectTool
            # -------------------------------------------------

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
    # PROJECT VALIDATION
    # =========================================================

    def _validate_project(
        self,
    ) -> str:
        """
        Perform lightweight project validation.

        This is language-agnostic.

        Validation commands are selected from recognizable
        project configuration files.
        """

        root = project_tool.root

        checks: list[dict[str, Any]] = []

        # -----------------------------------------------------
        # Python
        # -----------------------------------------------------

        if (
            (root / "pyproject.toml").exists()
            or (root / "requirements.txt").exists()
            or list(root.glob("*.py"))
        ):

            checks.append(
                self._run_command(
                    [
                        "python",
                        "-m",
                        "compileall",
                        "-q",
                        ".",
                    ],
                    timeout=60,
                )
            )

        # -----------------------------------------------------
        # Node / JavaScript / TypeScript
        # -----------------------------------------------------

        package_json = (
            root / "package.json"
        )

        if package_json.exists():

            try:

                package_data = json.loads(
                    package_json.read_text(
                        encoding="utf-8"
                    )
                )

            except Exception:

                package_data = {}

            scripts = package_data.get(
                "scripts",
                {},
            )

            if (
                isinstance(
                    scripts,
                    dict,
                )
                and "build" in scripts
            ):

                checks.append(
                    self._run_command(
                        [
                            "npm",
                            "run",
                            "build",
                        ],
                        timeout=180,
                    )
                )

            elif (
                isinstance(
                    scripts,
                    dict,
                )
                and "test" in scripts
            ):

                checks.append(
                    self._run_command(
                        [
                            "npm",
                            "test",
                            "--",
                            "--runInBand",
                        ],
                        timeout=180,
                    )
                )

            else:

                print(
                    "[ProjectValidation] package.json "
                    "found but no build/test script detected."
                )

        # -----------------------------------------------------
        # Go
        # -----------------------------------------------------

        if (
            root / "go.mod"
        ).exists():

            checks.append(
                self._run_command(
                    [
                        "go",
                        "test",
                        "./...",
                    ],
                    timeout=180,
                )
            )

        # -----------------------------------------------------
        # Rust
        # -----------------------------------------------------

        if (
            root / "Cargo.toml"
        ).exists():

            checks.append(
                self._run_command(
                    [
                        "cargo",
                        "check",
                    ],
                    timeout=180,
                )
            )

        # -----------------------------------------------------
        # Java / Maven
        # -----------------------------------------------------

        if (
            root / "pom.xml"
        ).exists():

            checks.append(
                self._run_command(
                    [
                        "mvn",
                        "test",
                        "-q",
                    ],
                    timeout=180,
                )
            )

        # -----------------------------------------------------
        # Java / Gradle
        # -----------------------------------------------------

        if (
            (root / "build.gradle").exists()
            or (root / "build.gradle.kts").exists()
        ):

            if (
                root / "gradlew.bat"
            ).exists():

                checks.append(
                    self._run_command(
                        [
                            "gradlew.bat",
                            "test",
                        ],
                        timeout=180,
                    )
                )

            elif (
                root / "gradlew"
            ).exists():

                checks.append(
                    self._run_command(
                        [
                            "./gradlew",
                            "test",
                        ],
                        timeout=180,
                    )
                )

            else:

                checks.append(
                    self._run_command(
                        [
                            "gradle",
                            "test",
                        ],
                        timeout=180,
                    )
                )

        # -----------------------------------------------------
        # .NET
        # -----------------------------------------------------

        if (
            list(root.glob("*.sln"))
            or list(root.glob("*.slnx"))
            or list(root.glob("*.csproj"))
        ):

            checks.append(
                self._run_command(
                    [
                        "dotnet",
                        "test",
                    ],
                    timeout=180,
                )
            )

        # -----------------------------------------------------
        # PHP / Composer
        # -----------------------------------------------------

        composer_json = (
            root / "composer.json"
        )

        if composer_json.exists():

            vendor_dir = (
                root / "vendor"
            )

            if vendor_dir.exists():

                checks.append(
                    self._run_command(
                        [
                            "composer",
                            "test",
                        ],
                        timeout=180,
                    )
                )

        # -----------------------------------------------------
        # No recognized validation command
        # -----------------------------------------------------

        if not checks:

            return (
                "No project-specific validation command "
                "was detected. Changes were applied, but "
                "automatic validation was not available."
            )

        successful = [
            result
            for result in checks
            if result["success"]
        ]

        failed = [
            result
            for result in checks
            if not result["success"]
        ]

        lines: list[str] = []

        for result in checks:

            if result["success"]:

                lines.append(
                    f"PASS: {result['command']}"
                )

            else:

                lines.append(
                    f"FAIL: {result['command']}"
                )

                if result["output"]:

                    lines.append(
                        result["output"][-3000:]
                    )

        if failed:

            lines.insert(
                0,
                (
                    f"{len(failed)} validation command(s) "
                    "failed."
                ),
            )

        else:

            lines.insert(
                0,
                (
                    f"{len(successful)} validation "
                    "command(s) passed."
                ),
            )

        return "\n".join(
            lines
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
        """

        command_text = " ".join(
            command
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

            return {
                "success": process.returncode == 0,
                "command": command_text,
                "output": output,
                "returncode": process.returncode,
            }

        except subprocess.TimeoutExpired:

            return {
                "success": False,
                "command": command_text,
                "output": (
                    f"Command timed out after "
                    f"{timeout} seconds."
                ),
                "returncode": None,
            }

        except FileNotFoundError:

            return {
                "success": False,
                "command": command_text,
                "output": (
                    "Required command was not found "
                    "on this system."
                ),
                "returncode": None,
            }

        except Exception as exc:

            return {
                "success": False,
                "command": command_text,
                "output": str(exc),
                "returncode": None,
            }

    # =========================================================
    # GIT DIFF
    # =========================================================

    def _git_diff(
        self,
    ) -> str:
        """
        Return the current Git diff.

        Read-only operation.
        """

        try:

            process = subprocess.run(
                [
                    "git",
                    "diff",
                    "--",
                ],
                cwd=project_tool.root,
                capture_output=True,
                text=True,
                timeout=30,
                shell=False,
            )

            return process.stdout.strip()

        except Exception as exc:

            print(
                "[Git] Could not collect diff: "
                f"{exc}"
            )

            return ""

    # =========================================================
    # DIFF SUMMARY
    # =========================================================

    @staticmethod
    def _summarize_diff(
        before: str,
        after: str,
    ) -> str:
        """
        Produce a user-readable summary of the Git diff.
        """

        if not after.strip():

            return (
                "No Git diff detected."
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

        Pipeline:

            verify Git
                ↓
            verify GitHub CLI
                ↓
            verify authentication
                ↓
            create fix branch if necessary
                ↓
            git add
                ↓
            git commit
                ↓
            git push
                ↓
            gh pr create
                ↓
            return PR URL
        """

        print(
            "[GitPublish] Preparing project for GitHub..."
        )

        # -----------------------------------------------------
        # Verify Git repository
        # -----------------------------------------------------

        if not self._is_git_repository():

            return (
                "Publishing skipped.\n\n"
                "The project is not a Git repository."
            )

        # -----------------------------------------------------
        # Verify GitHub CLI
        # -----------------------------------------------------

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

        # -----------------------------------------------------
        # Verify GitHub authentication
        # -----------------------------------------------------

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

        # -----------------------------------------------------
        # Get current branch
        # -----------------------------------------------------

        current_branch = (
            self._git_current_branch()
        )

        if not current_branch:

            return (
                "Publishing failed because DevActive "
                "could not determine the current Git branch."
            )

        print(
            f"[GitPublish] Current branch: "
            f"{current_branch}"
        )

        # -----------------------------------------------------
        # Never publish directly to main/master
        # -----------------------------------------------------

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
            f"[GitPublish] Publishing branch: "
            f"{branch_name}"
        )

        # -----------------------------------------------------
        # Check working tree
        # -----------------------------------------------------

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

        # -----------------------------------------------------
        # Stage only files DevActive changed
        # -----------------------------------------------------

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

        # -----------------------------------------------------
        # Verify staged changes
        # -----------------------------------------------------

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

        if not staged_result["output"].strip():

            return (
                "Publishing stopped because DevActive "
                "did not produce any staged changes."
            )

        # -----------------------------------------------------
        # Extract issue references
        # -----------------------------------------------------

        issue_references = (
            self._extract_issue_references(
                message
            )
        )

        # -----------------------------------------------------
        # Build commit message
        # -----------------------------------------------------

        commit_message = (
            self._build_commit_message(
                summary
            )
        )

        print(
            f"[GitPublish] Commit message: "
            f"{commit_message}"
        )

        # -----------------------------------------------------
        # Commit
        # -----------------------------------------------------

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

        # -----------------------------------------------------
        # Push
        # -----------------------------------------------------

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

        # -----------------------------------------------------
        # Build PR title
        # -----------------------------------------------------

        pr_title = (
            self._build_pr_title(
                summary
            )
        )

        # -----------------------------------------------------
        # Build PR body
        # -----------------------------------------------------

        pr_body = (
            self._build_pr_body(
                message=message,
                summary=summary,
                validation_result=validation_result,
                diff=diff,
                issue_references=issue_references,
            )
        )

        # -----------------------------------------------------
        # Create PR
        # -----------------------------------------------------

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

        # -----------------------------------------------------
        # Extract PR URL
        # -----------------------------------------------------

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
            f"[GitPublish] Pull request created: "
            f"{pr_url}"
        )

        # -----------------------------------------------------
        # Final result
        # -----------------------------------------------------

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

        This implementation works on Windows and Unix-like
        systems.
        """

        try:

            if (
                __import__("os").name
                == "nt"
            ):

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
            f"[GitPublish] Creating branch: "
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

        Examples:

            close #123
            closes #123
            fix #45
            fixes #45
            resolve #99
            resolves #99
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

        Issue-closing references are included using GitHub's
        supported syntax.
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

        # -----------------------------------------------------
        # Changed files
        # -----------------------------------------------------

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

        # -----------------------------------------------------
        # Issue references
        # -----------------------------------------------------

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

        # -----------------------------------------------------
        # Footer
        # -----------------------------------------------------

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