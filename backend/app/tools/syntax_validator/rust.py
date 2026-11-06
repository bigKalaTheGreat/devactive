from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from app.tools.syntax_validator.runner import (
    ExternalToolRunner,
)

from app.tools.syntax_validator.base import (
    SyntaxLanguageValidator,
)


class RustSyntaxValidator(
    SyntaxLanguageValidator
):
    """Validate Rust source using the Rust compiler."""

    @property
    def language(self) -> str:
        return "rust"

    @property
    def extensions(self) -> tuple[str, ...]:
        return (".rs",)

    def validate(
        self,
        path: Path,
        source: str,
    ) -> dict[str, Any]:
        """Validate Rust source without producing an executable."""

        rustc = ExternalToolRunner.find("rustc")

        if rustc is None:
            raise RuntimeError(
                "Rust syntax validation requires "
                "the Rust compiler (rustc)."
            )

        # Emit metadata into an isolated temp dir so validation never
        # drops .rmeta artifacts into the project or server directory.
        # --crate-type=lib: a bare .rs file is otherwise treated as a
        # binary crate and rejected for lacking `main`, which is a
        # build concern, not a syntax error.
        with tempfile.TemporaryDirectory(
            prefix="devactive-rust-"
        ) as temp_dir:
            result = ExternalToolRunner.run(
                rustc,
                [
                    "--crate-type=lib",
                    "--emit=metadata",
                    "-o",
                    str(Path(temp_dir) / "out.rmeta"),
                    str(path),
                ],
                timeout=20,
            )

        if result.returncode == 0:
            return {
                "valid": True,
                "language": self.language,
                "file": str(path),
                "error": None,
            }

        message = (
            result.stderr.strip()
            or result.stdout.strip()
            or "Rust compilation validation failed."
        )

        return {
            "valid": False,
            "language": self.language,
            "file": str(path),
            "error": {
                "type": "RustError",
                "message": message,
            },
        }