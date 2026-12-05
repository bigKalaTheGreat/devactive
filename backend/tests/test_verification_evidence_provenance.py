"""Independent evidence provenance regression tests (no DB, no network).

Proves that device-submitted check results cannot masquerade as
independently verified evidence: a device-submitted "pass" never
establishes PASS, only backend_observed results can produce PASS,
missing independent evidence cannot pass a mandatory criterion, and
evidence provenance survives in the evaluation output.
"""

from types import SimpleNamespace

import pytest

from app.verification.evaluation import evaluate_criterion
from app.verification.policy import (
    EXECUTABLE_METHODS,
    METHOD_CAPABILITIES,
    REQUIREMENT_CAPABILITY,
)


def _result(check_id, status, source=None, run_id=1, task_id=1, criterion_id=1):
    return SimpleNamespace(
        id=check_id,
        check_id=check_id,
        run_id=run_id,
        task_id=task_id,
        criterion_id=criterion_id,
        status=status,
        evidence={"method": "file_presence", "source": source},
        source=source,
    )


def _criterion(criterion_id=1, requirement_class="existence", is_mandatory=True):
    return {
        "id": criterion_id,
        "requirement_class": requirement_class,
        "is_mandatory": is_mandatory,
    }


def _check(check_id=1, criterion_id=1, method="file_presence"):
    return {
        "id": check_id,
        "criterion_id": criterion_id,
        "method": method,
    }


def test_device_submitted_pass_cannot_establish_pass():
    """A device_submitted "pass" is a claim, not independent proof."""
    criterion = _criterion()
    checks = [_check(1)]
    results = [_result(1, "pass", source="device_submitted")]
    decided = evaluate_criterion(
        criterion, checks, results, run_id=1, task_id=1
    )
    assert decided["outcome"] != "pass"
    assert "pass" not in decided["supporting_check_ids"]


def test_device_submitted_claims_cannot_masquerade_as_independent_evidence():
    """Multiple device_submitted passes still cannot produce PASS."""
    criterion = _criterion()
    checks = [_check(1), _check(2)]
    results = [
        _result(1, "pass", source="device_submitted"),
        _result(2, "pass", source="device_submitted"),
    ]
    decided = evaluate_criterion(
        criterion, checks, results, run_id=1, task_id=1
    )
    assert decided["outcome"] != "pass"
    assert decided["supporting_check_ids"] == []


def test_backend_observed_pass_can_establish_pass():
    """Trusted backend evidence can still produce PASS normally."""
    criterion = _criterion()
    checks = [_check(1)]
    results = [_result(1, "pass", source="backend_observed")]
    decided = evaluate_criterion(
        criterion, checks, results, run_id=1, task_id=1
    )
    assert decided["outcome"] == "pass"
    assert decided["supporting_check_ids"] == [1]


def test_mixed_device_and_backend_evidence_pass_requires_backend():
    """A device pass plus a backend pass still passes (independent evidence
    exists)."""
    criterion = _criterion()
    checks = [_check(1), _check(2)]
    results = [
        _result(1, "pass", source="device_submitted"),
        _result(2, "pass", source="backend_observed"),
    ]
    decided = evaluate_criterion(
        criterion, checks, results, run_id=1, task_id=1
    )
    assert decided["outcome"] == "pass"
    assert decided["supporting_check_ids"] == [2]


def test_legacy_none_source_cannot_establish_pass():
    """Legacy results with source=None are treated conservatively."""
    criterion = _criterion()
    checks = [_check(1)]
    results = [_result(1, "pass", source=None)]
    decided = evaluate_criterion(
        criterion, checks, results, run_id=1, task_id=1
    )
    assert decided["outcome"] != "pass"


def test_device_submitted_fail_still_counts_as_fail():
    """Device-submitted fail claims still count as fail (no false PASS
    risk; the focus is preventing false positives)."""
    criterion = _criterion()
    checks = [_check(1)]
    results = [_result(1, "fail", source="device_submitted")]
    decided = evaluate_criterion(
        criterion, checks, results, run_id=1, task_id=1
    )
    assert decided["outcome"] == "fail"


def test_missing_independent_evidence_blocks_mandatory_criterion():
    """A mandatory criterion with only device_submitted results cannot pass."""
    criterion = _criterion(is_mandatory=True)
    checks = [_check(1)]
    results = [_result(1, "pass", source="device_submitted")]
    decided = evaluate_criterion(
        criterion, checks, results, run_id=1, task_id=1
    )
    assert decided["outcome"] in ("blocked", "incomplete")
    assert decided["outcome"] != "pass"


def test_evidence_refs_include_source_provenance():
    """Evidence provenance is recorded in evidence_refs for serialization."""
    criterion = _criterion()
    checks = [_check(1)]
    results = [_result(1, "pass", source="device_submitted")]
    decided = evaluate_criterion(
        criterion, checks, results, run_id=1, task_id=1
    )
    refs = decided["evidence_refs"]
    assert len(refs) == 1
    assert refs[0]["source"] == "device_submitted"


def test_executable_method_registry_consistent():
    """The capability/method registry is internally consistent: every
    executable method declares at least one capability."""
    for method in EXECUTABLE_METHODS:
        caps = METHOD_CAPABILITIES.get(method, frozenset())
        assert caps, f"executable method {method!r} declares no capability"


def test_requirement_capability_maps_to_methods():
    """Every requirement class maps to a capability that some method can
    establish."""
    for req_class, capability in REQUIREMENT_CAPABILITY.items():
        found = any(
            capability in METHOD_CAPABILITIES.get(m, frozenset())
            for m in METHOD_CAPABILITIES
        )
        assert found, f"requirement class {req_class!r} capability {capability!r} is unmatched"
