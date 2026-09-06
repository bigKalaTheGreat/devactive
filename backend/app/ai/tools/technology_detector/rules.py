from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TechnologyRule:
    """
    Describes observable evidence for detecting a technology.

    A rule can detect:
        - languages
        - frameworks
        - libraries
        - tools
    """

    name: str
    category: str
    ecosystems: tuple[str, ...]
    dependency_names: tuple[str, ...] = ()
    file_names: tuple[str, ...] = ()
    file_extensions: tuple[str, ...] = ()


RULES = (
    # ============================================================
    # JavaScript / TypeScript / Node.js
    # ============================================================

    TechnologyRule(
        name="JavaScript",
        category="language",
        ecosystems=("node",),
        file_extensions=(
            ".js",
            ".jsx",
            ".mjs",
            ".cjs",
        ),
    ),

    TechnologyRule(
        name="TypeScript",
        category="language",
        ecosystems=("node",),
        dependency_names=("typescript",),
        file_names=("tsconfig.json",),
        file_extensions=(
            ".ts",
            ".tsx",
        ),
    ),

    TechnologyRule(
        name="React",
        category="framework",
        ecosystems=("node",),
        dependency_names=(
            "react",
            "react-dom",
        ),
    ),

    TechnologyRule(
        name="Next.js",
        category="framework",
        ecosystems=("node",),
        dependency_names=("next",),
    ),

    TechnologyRule(
        name="Vue",
        category="framework",
        ecosystems=("node",),
        dependency_names=("vue",),
    ),

    TechnologyRule(
        name="Angular",
        category="framework",
        ecosystems=("node",),
        dependency_names=("@angular/core",),
    ),

    TechnologyRule(
        name="Svelte",
        category="framework",
        ecosystems=("node",),
        dependency_names=("svelte",),
    ),

    TechnologyRule(
        name="Express",
        category="framework",
        ecosystems=("node",),
        dependency_names=("express",),
    ),

    TechnologyRule(
        name="NestJS",
        category="framework",
        ecosystems=("node",),
        dependency_names=("@nestjs/core",),
    ),

    TechnologyRule(
        name="Vite",
        category="tool",
        ecosystems=("node",),
        dependency_names=("vite",),
    ),

    TechnologyRule(
        name="Tailwind CSS",
        category="tool",
        ecosystems=("node",),
        dependency_names=("tailwindcss",),
    ),

    # ============================================================
    # Python
    # ============================================================

    TechnologyRule(
        name="Python",
        category="language",
        ecosystems=("python",),
        file_extensions=(".py",),
    ),

    TechnologyRule(
        name="FastAPI",
        category="framework",
        ecosystems=("python",),
        dependency_names=("fastapi",),
    ),

    TechnologyRule(
        name="Django",
        category="framework",
        ecosystems=("python",),
        dependency_names=("django",),
    ),

    TechnologyRule(
        name="Flask",
        category="framework",
        ecosystems=("python",),
        dependency_names=("flask",),
    ),

    TechnologyRule(
        name="SQLAlchemy",
        category="library",
        ecosystems=("python",),
        dependency_names=("sqlalchemy",),
    ),

    # ============================================================
    # Go
    # ============================================================

    TechnologyRule(
        name="Go",
        category="language",
        ecosystems=("go",),
        file_extensions=(".go",),
    ),

    TechnologyRule(
        name="Gin",
        category="framework",
        ecosystems=("go",),
        dependency_names=(
            "github.com/gin-gonic/gin",
        ),
    ),

    # ============================================================
    # Rust
    # ============================================================

    TechnologyRule(
        name="Rust",
        category="language",
        ecosystems=("rust",),
        file_extensions=(".rs",),
    ),

    # ============================================================
    # JVM
    # ============================================================

    TechnologyRule(
        name="Java",
        category="language",
        ecosystems=("jvm",),
        file_extensions=(".java",),
    ),

    TechnologyRule(
        name="Kotlin",
        category="language",
        ecosystems=("jvm",),
        file_extensions=(
            ".kt",
            ".kts",
        ),
    ),

    TechnologyRule(
        name="Spring",
        category="framework",
        ecosystems=("jvm",),
        dependency_names=(
            "org.springframework",
            "org.springframework.boot",
        ),
    ),

    # ============================================================
    # .NET
    # ============================================================

    TechnologyRule(
        name="C#",
        category="language",
        ecosystems=("dotnet",),
        file_extensions=(".cs",),
    ),

    TechnologyRule(
        name="F#",
        category="language",
        ecosystems=("dotnet",),
        file_extensions=(
            ".fs",
            ".fsx",
        ),
    ),

    TechnologyRule(
        name="ASP.NET",
        category="framework",
        ecosystems=("dotnet",),
        dependency_names=(
            "Microsoft.AspNetCore",
        ),
    ),

    # ============================================================
    # PHP
    # ============================================================

    TechnologyRule(
        name="PHP",
        category="language",
        ecosystems=("php",),
        file_extensions=(".php",),
    ),

    TechnologyRule(
        name="Laravel",
        category="framework",
        ecosystems=("php",),
        dependency_names=(
            "laravel/framework",
        ),
    ),

    # ============================================================
    # Ruby
    # ============================================================

    TechnologyRule(
        name="Ruby",
        category="language",
        ecosystems=("ruby",),
        file_extensions=(".rb",),
    ),

    TechnologyRule(
        name="Rails",
        category="framework",
        ecosystems=("ruby",),
        dependency_names=("rails",),
    ),

    # ============================================================
    # Elixir
    # ============================================================

    TechnologyRule(
        name="Elixir",
        category="language",
        ecosystems=("elixir",),
        file_extensions=(
            ".ex",
            ".exs",
        ),
    ),

    TechnologyRule(
        name="Phoenix",
        category="framework",
        ecosystems=("elixir",),
        dependency_names=("phoenix",),
    ),

    # ============================================================
    # Dart / Flutter
    # ============================================================

    TechnologyRule(
        name="Dart",
        category="language",
        ecosystems=("dart",),
        file_extensions=(".dart",),
    ),

    TechnologyRule(
        name="Flutter",
        category="framework",
        ecosystems=("dart",),
        dependency_names=("flutter",),
    ),

    # ============================================================
    # Swift
    # ============================================================

    TechnologyRule(
        name="Swift",
        category="language",
        ecosystems=("swift",),
        file_extensions=(".swift",),
    ),

    # ============================================================
    # C / C++
    # ============================================================

    TechnologyRule(
        name="C",
        category="language",
        ecosystems=("cpp",),
        file_extensions=(
            ".c",
            ".h",
        ),
    ),

    TechnologyRule(
        name="C++",
        category="language",
        ecosystems=("cpp",),
        file_extensions=(
            ".cc",
            ".cpp",
            ".cxx",
            ".hh",
            ".hpp",
            ".hxx",
        ),
    ),
)