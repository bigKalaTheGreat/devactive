"""Verification policy version (Stage 2.5B).

Identifies the verification rules and snapshot context recorded with
each run. It is a stable context label, not a scoring engine: Stage 3
will define scoring and decisions separately and will version its own
policy. Bump this only when evaluation semantics change.
"""

VERIFICATION_POLICY_VERSION = "2.5B.1"
