"""Stage 1 — Ground-Truth Verification foundation.

This package owns the persistence contract for verification tasks,
ground-truth acceptance criteria (with provenance), and verification
checks (how a criterion is evaluated).

Stage 1 deliberately stops at persistence + APIs. Later stages add
check execution, scoring, correction loops, memos, and human review.
See backend/docs/verification-stage1.md.
"""

from app.verification.service import verification_service

__all__ = ["verification_service"]
