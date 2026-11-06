"""Verification policy version (Stage 2.5B).

Identifies the verification rules and snapshot context recorded with
each run. It is a stable context label, not a scoring engine: Stage 3
will define scoring and decisions separately and will version its own
policy. Bump this only when evaluation semantics change.
"""

VERIFICATION_POLICY_VERSION = "2.5B.1"

# -------------------------------------------------------------------
# Stage 3B evaluation policy registry (eval-1)
# -------------------------------------------------------------------
# Code-owned, immutable, versioned. A semantic change requires a new
# policy version; request-supplied thresholds or overrides are never
# accepted. Every Evaluation stores the full policy snapshot used so
# history stays reproducible after the registry evolves.

EVALUATION_POLICY_VERSION = "eval-1"

# Approved requirement taxonomy. Assigned explicitly by the approver
# before a criterion becomes approved; never inferred by parsing.
REQUIREMENT_TAXONOMY = (
    "existence",
    "syntax",
    "behavior",
    "contract",
    "persistence",
    "documentation",
    "judgment",
)

# Method -> evidence capabilities it can establish in eval-1.
# Declaring a capability does NOT make a method executable: methods
# the Stage 2 runner cannot execute stay non-executable and can never
# produce a machine PASS, regardless of their declared capability.
METHOD_CAPABILITIES: dict[str, frozenset[str]] = {
    "file_presence": frozenset({"existence"}),
    "static_analysis": frozenset({"syntax"}),
    "human_judgment": frozenset({"judgment"}),
    "manual": frozenset({"judgment"}),
    "documentation_check": frozenset({"judgment"}),
    "test": frozenset({"functional"}),
    "build": frozenset({"functional"}),
    "runtime_check": frozenset({"functional"}),
    "api_check": frozenset({"api"}),
    "db_check": frozenset({"persistence"}),
}

# Methods the Stage 2 runner can actually execute. Every other
# declared method returns BLOCKED (execution withheld) and can never
# yield a machine PASS or FAIL in eval-1.
EXECUTABLE_METHODS = frozenset(
    {
        "file_presence",
        "static_analysis",
        "human_judgment",
        "manual",
        "documentation_check",
    }
)

# Requirement class -> capability required to establish it.
REQUIREMENT_CAPABILITY = {
    "existence": "existence",
    "syntax": "syntax",
    "behavior": "functional",
    "contract": "api",
    "persistence": "persistence",
    "documentation": "judgment",
    "judgment": "judgment",
}

# Criterion outcome precedence (highest first):
# FAIL > BLOCKED-required-capable > NEEDS_HUMAN_REVIEW >
# PASS-capable > INCOMPLETE.
CRITERION_OUTCOMES = (
    "pass",
    "fail",
    "blocked",
    "needs_human_review",
    "incomplete",
)

# -------------------------------------------------------------------
# Stage 3C aggregation constants (part of the eval-1 policy)
# -------------------------------------------------------------------
# Overall verification threshold and minimum coverage. Client input
# can never change these: only a new registered policy version can.
EVALUATION_THRESHOLD = 0.95
EVALUATION_MIN_COVERAGE = 1.0

# Weight used when a snapshot criterion definition carries NULL.
# Zero is a real weight (kept); negative weights are rejected at
# write time and never reach evaluation.
DEFAULT_CRITERION_WEIGHT = 1.0

# Only this authority can ever be eligible for authoritative
# evaluation. Every other authority is excluded, never scored.
ELIGIBLE_AUTHORITIES = frozenset({"authoritative"})

# Criterion outcome -> score contribution. Unresolved outcomes
# (blocked, needs_human_review, incomplete) have no score and stay
# out of the numerator and denominator alike.
OUTCOME_SCORES = {"pass": 1.0, "fail": 0.0}

# Canonical overall decisions. No alternative vocabulary exists.
OVERALL_DECISIONS = (
    "VERIFIED",
    "PARTIALLY VERIFIED",
    "UNVERIFIED",
    "FAILED",
)

# Distinct exclusion reasons, reported per criterion. Excluded rows
# are never scored, never passed, and never enter coverage.
EXCLUSION_REASONS = (
    "proposed",
    "superseded",
    "agent_sourced",
    "non_authoritative",
    "legacy_unprovenanced",
    "unclassified",
)


def validate_requirement_class(value: str | None) -> str:
    """Reject unknown requirement classifications.

    Returns the validated value. ``None``/empty values are rejected —
    callers that accept unclassified proposed criteria check for
    ``None`` before calling this.
    """
    if value not in REQUIREMENT_TAXONOMY:
        raise ValueError(
            f"Unknown requirement_class {value!r}. Must be one of: "
            + ", ".join(REQUIREMENT_TAXONOMY)
            + "."
        )
    return value


def get_evaluation_policy(version: str) -> dict:
    """Return an immutable snapshot of the named evaluation policy.

    Raises ``ValueError`` for unknown versions. The returned dict is
    a fresh deep copy safe to persist with an Evaluation.
    """
    if version != EVALUATION_POLICY_VERSION:
        raise ValueError(
            f"Unknown evaluation policy version {version!r}. "
            f"Available: {EVALUATION_POLICY_VERSION}."
        )
    return {
        "policy_version": EVALUATION_POLICY_VERSION,
        "requirement_taxonomy": list(REQUIREMENT_TAXONOMY),
        "method_capabilities": {
            method: sorted(caps)
            for method, caps in METHOD_CAPABILITIES.items()
        },
        "executable_methods": sorted(EXECUTABLE_METHODS),
        "requirement_capability": dict(REQUIREMENT_CAPABILITY),
        "criterion_outcome_precedence": [
            "fail",
            "blocked_required_capable",
            "needs_human_review",
            "pass_capable",
            "incomplete",
        ],
        "verification_threshold": EVALUATION_THRESHOLD,
        "minimum_coverage": EVALUATION_MIN_COVERAGE,
        "default_criterion_weight": DEFAULT_CRITERION_WEIGHT,
        "eligible_authorities": sorted(ELIGIBLE_AUTHORITIES),
        "outcome_scores": dict(OUTCOME_SCORES),
        "overall_decisions": list(OVERALL_DECISIONS),
        "exclusion_reasons": list(EXCLUSION_REASONS),
        "mandatory_behavior": {
            "fail_precedes_score": True,
            "unresolved_prevents_pass": True,
            "zero_weight_keeps_gate": True,
        },
        "rules": {
            "documentation_always_needs_human_review": True,
            "judgment_always_needs_human_review": True,
            "non_executable_methods_never_pass": True,
            "missing_result_is_integrity_violation": True,
            "no_live_row_fallback": True,
            "excluded_never_scored": True,
            "null_score_never_verified": True,
        },
    }
