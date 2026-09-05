from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .base import DependencyAuditorBase
from .manifests import Manifest


class RubyDependencyAuditor(DependencyAuditorBase):
    """
    Audits Ruby dependencies declared through Bundler.

    Supported manifests:
        - Gemfile
        - Gemfile.lock

    The directory containing Gemfile defines the Ruby project boundary.

    The auditor is read-only.
    """

    ecosystem = "ruby"

    SOURCE_EXTENSIONS = {
        ".rb",
    }

    IGNORED_DIRECTORIES = {
        ".git",
        ".bundle",
        ".idea",
        ".vscode",
        "vendor",
        "node_modules",
        "tmp",
        "log",
        "coverage",
        "build",
        "dist",
        "bin",
        "target",
        ".cache",
    }

    RUBY_STANDARD_LIBRARIES = {
        "abbrev",
        "base64",
        "benchmark",
        "bigdecimal",
        "cgi",
        "csv",
        "date",
        "delegate",
        "digest",
        "drb",
        "erb",
        "etc",
        "fcntl",
        "fiddle",
        "fileutils",
        "find",
        "forwardable",
        "getoptlong",
        "io",
        "ipaddr",
        "irb",
        "json",
        "logger",
        "matrix",
        "monitor",
        "mutex_m",
        "net/http",
        "net/https",
        "open-uri",
        "optparse",
        "ostruct",
        "pathname",
        "pp",
        "prettyprint",
        "pstore",
        "psych",
        "rake",
        "rdoc",
        "readline",
        "resolv",
        "securerandom",
        "set",
        "shellwords",
        "singleton",
        "socket",
        "stringio",
        "strscan",
        "tempfile",
        "time",
        "timeout",
        "tmpdir",
        "tsort",
        "uri",
        "weakref",
        "yaml",
        "zlib",
    }

    def audit(self) -> dict[str, Any]:
        """
        Audit every Bundler project discovered by ManifestDiscovery.
        """

        gemfile_manifests = [
            manifest
            for manifest in self.manifests
            if manifest.name == "Gemfile"
        ]

        if not gemfile_manifests:
            return self.result(
                status="SKIPPED",
                success=True,
                summary="No Gemfile manifest was found.",
                projects=[],
            )

        projects: list[dict[str, Any]] = []
        problems: list[dict[str, Any]] = []

        for manifest in gemfile_manifests:
            project_result = self._audit_project(
                manifest
            )

            projects.append(project_result)

            problems.extend(
                project_result.get("problems", [])
            )

        if problems:
            status = "ISSUES_FOUND"
            success = False
            summary = (
                "Ruby dependency audit found "
                f"{len(problems)} potential issue(s)."
            )
        else:
            status = "PASS"
            success = True
            summary = (
                "Ruby dependency audit completed successfully "
                f"for {len(projects)} project(s)."
            )

        return self.result(
            status=status,
            success=success,
            summary=summary,
            problems=problems,
            projects=projects,
        )

    def _audit_project(
        self,
        manifest: Manifest,
    ) -> dict[str, Any]:
        """
        Audit one Bundler project.

        The directory containing Gemfile is the project root.
        """

        project_root = manifest.path.parent

        declared = self._collect_declared_dependencies(
            manifest.path
        )

        requires = self._collect_ruby_requires(
            project_root
        )

        external_requires = {
            requirement
            for requirement in requires
            if not self._is_standard_library(
                requirement
            )
            and not self._is_local_require(
                requirement,
                project_root,
            )
        }

        missing_declarations: list[dict[str, Any]] = []

        for requirement in sorted(
            external_requires
        ):
            gem = self._resolve_gem(
                requirement,
                declared,
            )

            if gem is None:
                missing_declarations.append(
                    {
                        "require": requirement,
                    }
                )

        project_problems = [
            {
                "type": "undeclared_dependency",
                **item,
            }
            for item in missing_declarations
        ]

        return {
            "project": manifest.name,
            "project_root": str(project_root),
            "project_file": str(manifest.path),
            "declared_dependencies": sorted(declared),
            "source_requires": sorted(requires),
            "external_requires": sorted(
                external_requires
            ),
            "missing_declarations": missing_declarations,
            "problems": project_problems,
        }

    def _collect_declared_dependencies(
        self,
        gemfile: Path,
    ) -> set[str]:
        """
        Parse gem declarations from Gemfile.

        Supported forms include:

            gem "sinatra"
            gem 'sinatra'
            gem("sinatra")
        """

        try:
            source = gemfile.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except OSError:
            return set()

        declared: set[str] = set()

        pattern = re.compile(
            r"""^\s*gem\s*\(?\s*["']([^"']+)["']""",
            re.MULTILINE,
        )

        for match in pattern.finditer(source):
            gem = self._normalize_gem_name(
                match.group(1)
            )

            if gem:
                declared.add(gem)

        return declared

    def _collect_ruby_requires(
        self,
        project_root: Path,
    ) -> set[str]:
        """
        Collect require and require_relative statements from Ruby
        source files.
        """

        requires: set[str] = set()

        for path in self._walk_source_files(
            project_root
        ):
            try:
                source = path.read_text(
                    encoding="utf-8-sig",
                    errors="ignore",
                )
            except OSError:
                continue

            requires.update(
                self._extract_requires(source)
            )

        return requires

    def _walk_source_files(
        self,
        project_root: Path,
    ):
        for current_root, directories, files in __import__(
            "os"
        ).walk(project_root):

            directories[:] = [
                directory
                for directory in directories
                if directory
                not in self.IGNORED_DIRECTORIES
            ]

            current_path = Path(current_root)

            for filename in files:
                path = current_path / filename

                if path.suffix.lower() in self.SOURCE_EXTENSIONS:
                    yield path

    @staticmethod
    def _extract_requires(
        source: str,
    ) -> set[str]:
        """
        Extract Ruby require statements.

        Examples:

            require "sinatra"
            require 'redis'
            require_relative "../lib/helper"

        """

        requires: set[str] = set()

        require_pattern = re.compile(
            r"""^\s*require\s+["']([^"']+)["']""",
            re.MULTILINE,
        )

        require_relative_pattern = re.compile(
            r"""^\s*require_relative\s+["']([^"']+)["']""",
            re.MULTILINE,
        )

        for match in require_pattern.finditer(
            source
        ):
            requires.add(
                match.group(1).strip()
            )

        for match in require_relative_pattern.finditer(
            source
        ):
            requires.add(
                f"require_relative:{match.group(1).strip()}"
            )

        return requires

    def _is_standard_library(
        self,
        requirement: str,
    ) -> bool:
        """
        Determine whether a require belongs to Ruby's standard library.
        """

        normalized = requirement.strip()

        if normalized in self.RUBY_STANDARD_LIBRARIES:
            return True

        first_component = normalized.split("/", 1)[0]

        return first_component in {
            library.split("/", 1)[0]
            for library in self.RUBY_STANDARD_LIBRARIES
        }

    @staticmethod
    def _is_local_require(
        requirement: str,
        project_root: Path,
    ) -> bool:
        """
        require_relative is always treated as a local project import.
        """

        if requirement.startswith(
            "require_relative:"
        ):
            return True

        return False

    def _resolve_gem(
        self,
        requirement: str,
        declared: set[str],
    ) -> str | None:
        """
        Resolve a Ruby require name to a declared gem.

        The most reliable generic rule is a direct gem-name match.

        Common cases where the require path differs from the gem name
        are handled through explicit mappings.
        """

        normalized_requirement = (
            requirement.strip().lower()
        )

        normalized_declared = {
            self._normalize_gem_name(
                gem
            )
            for gem in declared
        }

        if normalized_requirement in normalized_declared:
            return normalized_requirement

        mappings = {
            "sinatra/base": "sinatra",
            "sinatra": "sinatra",
            "rails": "rails",
            "active_record": "activerecord",
            "active_support": "activesupport",
            "action_controller": "actionpack",
            "action_view": "actionview",
            "action_mailer": "actionmailer",
            "redis": "redis",
            "sidekiq": "sidekiq",
            "devise": "devise",
            "faraday": "faraday",
            "nokogiri": "nokogiri",
            "rack": "rack",
            "rspec": "rspec",
            "rspec/core": "rspec-core",
            "rspec/mocks": "rspec-mocks",
            "rspec/expectations": "rspec-expectations",
        }

        for prefix, gem_name in mappings.items():
            if (
                normalized_requirement == prefix
                or normalized_requirement.startswith(
                    prefix + "/"
                )
            ):
                if gem_name in normalized_declared:
                    return gem_name

                return None

        # Conservative fallback:
        #
        # require "foo/bar"
        # may correspond to gem "foo".
        #
        # Only accept this when the gem is actually declared.
        root_name = normalized_requirement.split(
            "/",
            1,
        )[0]

        if root_name in normalized_declared:
            return root_name

        return None

    @staticmethod
    def _normalize_gem_name(
        gem: str,
    ) -> str:
        return gem.strip().lower()