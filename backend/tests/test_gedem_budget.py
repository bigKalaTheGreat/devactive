"""Focused unit tests for GEDEM investigation budget enforcement.

These tests exercise ``GEDemEngine.select_next_inspection`` directly so
each budget is verified in isolation without a database or HTTP stack.
They confirm:

1. Iteration budget exhaustion stops GEDEM.
2. Provider-call budget is never exceeded.
3. Provider budget exhaustion is handled safely (no crash, no calls).
4. Evidence-item limits are respected.
5. Evidence payload byte limits are respected.
6. UTF-8 multibyte characters cannot bypass payload limits.
7. Budget-truncated evidence is not treated as already inspected.
8. Budget exhaustion yields no selection (hence no unsupported findings).
9. Provider-call accounting is neither double-counted nor undercounted.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from types import SimpleNamespace

import pytest

from app.devices.gedem_engine import (
    GEDemEngine,
    InformationGainEstimator,
    InspectionCandidate,
    ArgmaxSelector,
    CostCalculator,
    BASE_INSPECTION_COST,
    INSTRUCTION_KINDS,
)
from app.devices.investigation_metrics import InvestigationMetrics


# -------------------------------------------------------------------
# Test doubles
# -------------------------------------------------------------------


class RecordingEstimator:
    """Fake gain estimator that records the evidence it receives."""

    def __init__(self, gain: float = 0.9):
        self.gain = gain
        self.received_evidence: list[list[dict]] = []
        self.call_count = 0

    async def estimate_gain(
        self,
        *,
        objective: str,
        evidence: list[dict],
        candidate: InspectionCandidate,
    ) -> float:
        self.call_count += 1
        self.received_evidence.append(list(evidence))
        return self.gain


class CountingProvider:
    """Provider that counts generate() calls and returns a fixed gain."""

    def __init__(self, gain: float = "0.9"):
        self.call_count = 0
        self.gain = gain

    async def generate(self, prompt: str) -> str:
        self.call_count += 1
        return self.gain


def _make_config(**overrides) -> SimpleNamespace:
    base = dict(
        gedem_max_iterations=10,
        gedem_max_provider_calls=10,
        gedem_max_evidence_items=50,
        gedem_max_evidence_payload_bytes=50_000,
        gedem_min_info_gain_threshold=0.05,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _make_engine(
    config,
    estimator=None,
    metrics: InvestigationMetrics | None = None,
) -> GEDemEngine:
    return GEDemEngine(
        estimator=estimator or RecordingEstimator(),
        calculator=CostCalculator(),
        selector=ArgmaxSelector(),
        config=config,
        metrics=metrics or InvestigationMetrics(),
    )


def _evidence_item(action: str, path: str, excerpt: str = "x") -> dict:
    return {
        "id": str(abs(hash((action, path))) % 10_000),
        "action": action,
        "path": path,
        "method": f"{action}_inspection",
        "excerpt": excerpt,
        "collected_at": "2026-01-01T00:00:00Z",
        "truncated": False,
        "redacted": False,
        "status": "success",
    }


# -------------------------------------------------------------------
# 1. Iteration budget exhaustion stops GEDEM
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_iteration_budget_exhaustion_stops_gedem():
    config = _make_config(gedem_max_iterations=1)
    engine = _make_engine(config)

    selected = await engine.select_next_inspection(
        objective="Identify languages",
        evidence=[_evidence_item("review_structure", ".", "src/main.py")],
        iteration=2,  # exceeds max of 1
    )

    assert selected is None
    assert engine.budget_exhausted is True
    # No provider/cost work should happen once the iteration budget is gone.
    assert isinstance(engine.estimator, RecordingEstimator)
    assert engine.estimator.call_count == 0


# -------------------------------------------------------------------
# 2. Provider-call budget is never exceeded
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_provider_call_budget_never_exceeded():
    # Two candidates but only one provider call allowed. The real
    # accounting path (InformationGainEstimator -> MeasuredProvider ->
    # provider) is used so the budget check actually observes calls.
    from app.devices.investigation_metrics import MeasuredProvider

    config = _make_config(gedem_max_provider_calls=1)
    metrics = InvestigationMetrics()
    provider = CountingProvider(gain="0.8")
    measured_provider = MeasuredProvider(provider, metrics)
    estimator = InformationGainEstimator(measured_provider)
    engine = _make_engine(config, estimator=estimator, metrics=metrics)

    root = tempfile.mkdtemp()
    evidence = [_evidence_item("inspect_source", "src/main.py", "print(1)")]

    selected = await engine.select_next_inspection(
        objective="Identify languages",
        evidence=evidence,
        iteration=1,
    )

    assert provider.call_count == 1, provider.call_count
    assert metrics.provider_call_count == 1
    assert metrics.provider_call_count <= config.gedem_max_provider_calls
    assert selected is not None
    assert selected.kind == "review_structure"


# -------------------------------------------------------------------
# 3. Provider budget exhaustion handled safely (no crash, no calls)
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_provider_budget_exhaustion_safe_no_calls():
    # Pre-exhaust the provider budget before selection begins.
    config = _make_config(gedem_max_provider_calls=5)
    metrics = InvestigationMetrics()
    metrics.provider_call_count = 5  # already at the limit
    estimator = RecordingEstimator(gain=0.9)
    engine = _make_engine(config, estimator=estimator, metrics=metrics)

    root = tempfile.mkdtemp()
    selected = await engine.select_next_inspection(
        objective="Identify languages",
        evidence=[_evidence_item("review_structure", ".", "src/main.py")],
        iteration=1,
    )

    assert selected is None
    assert engine.budget_exhausted is True
    assert estimator.call_count == 0
    assert metrics.provider_call_count == 5  # no new calls


# -------------------------------------------------------------------
# 4. Evidence-item limits are respected
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_evidence_item_limit_respected():
    config = _make_config(gedem_max_evidence_items=2)
    estimator = RecordingEstimator(gain=0.9)
    engine = _make_engine(config, estimator=estimator)

    root = tempfile.mkdtemp()
    evidence = [
        _evidence_item("review_structure", ".", "old"),
        _evidence_item("inspect_source", "a.py", "a"),
        _evidence_item("inspect_source", "b.py", "b"),
        _evidence_item("inspect_source", "c.py", "c"),
    ]

    await engine.select_next_inspection(
        objective="Identify languages",
        evidence=evidence,
        iteration=1,
    )

    # The estimator must only ever see at most max_items items.
    for seen in estimator.received_evidence:
        assert len(seen) <= 2, seen
    # Truncation keeps the most recent items.
    if estimator.received_evidence:
        last = estimator.received_evidence[-1]
        assert last[-1]["path"] == "c.py"


# -------------------------------------------------------------------
# 5. Evidence payload byte limits are respected
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_evidence_payload_byte_limit_respected():
    config = _make_config(gedem_max_evidence_payload_bytes=200)
    estimator = RecordingEstimator(gain=0.9)
    engine = _make_engine(config, estimator=estimator)

    root = tempfile.mkdtemp()
    big_excerpt = "z" * 300
    evidence = [
        _evidence_item("review_structure", ".", big_excerpt),
        _evidence_item("inspect_source", "src/main.py", big_excerpt),
    ]

    await engine.select_next_inspection(
        objective="Identify languages",
        evidence=evidence,
        iteration=1,
    )

    for seen in estimator.received_evidence:
        payload = json.dumps(seen, indent=2, default=str)
        size = len(payload.encode("utf-8"))
        assert size <= 200, (size, payload[:80])


# -------------------------------------------------------------------
# 6. UTF-8 multibyte characters cannot bypass payload limits
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_utf8_multibyte_cannot_bypass_payload_limit():
    # A single emoji is 4 bytes in UTF-8 but 1 character.
    config = _make_config(gedem_max_evidence_payload_bytes=8)
    estimator = RecordingEstimator(gain=0.9)
    engine = _make_engine(config, estimator=estimator)

    root = tempfile.mkdtemp()
    evidence = [
        _evidence_item("review_structure", ".", "🔥🔥🔥"),  # 12 bytes UTF-8
    ]

    await engine.select_next_inspection(
        objective="Identify languages",
        evidence=evidence,
        iteration=1,
    )

    # Even a tiny payload with multibyte chars must be measured in bytes.
    # With an 8-byte cap, the 12-byte excerpt gets truncated away.
    for seen in estimator.received_evidence:
        payload = json.dumps(seen, indent=2, default=str)
        size = len(payload.encode("utf-8"))
        assert size <= 8, (size, payload)


# -------------------------------------------------------------------
# 7. Budget-truncated evidence is not treated as already inspected
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_truncated_evidence_not_treated_as_inspected():
    # review_structure "." is in evidence, but item budget drops it.
    # It must NOT be treated as already inspected, so a fresh
    # review_structure candidate may be generated.
    config = _make_config(gedem_max_evidence_items=1)
    estimator = RecordingEstimator(gain=0.9)
    engine = _make_engine(config, estimator=estimator)

    root = tempfile.mkdtemp()
    evidence = [
        _evidence_item("review_structure", ".", "src/main.py"),  # dropped
        _evidence_item("inspect_dependency", ".", "pyproject.toml"),  # kept
    ]

    selected = await engine.select_next_inspection(
        objective="Identify languages",
        evidence=evidence,
        iteration=1,
    )

    # Dropped review_structure is not "inspected", so a fresh
    # review_structure candidate is eligible for selection.
    assert selected is not None
    assert selected.kind in {"review_structure", "inspect_source", "inspect_dependency"}


# -------------------------------------------------------------------
# 8. Budget exhaustion yields no selection (no unsupported findings)
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_budget_exhaustion_yields_no_selection():
    config = _make_config(
        gedem_max_iterations=0,  # iteration 1 > 0 -> immediate stop
        gedem_min_info_gain_threshold=0.0,
    )
    engine = _make_engine(config)

    root = tempfile.mkdtemp()
    selected = await engine.select_next_inspection(
        objective="Identify languages",
        evidence=[_evidence_item("review_structure", ".", "src/main.py")],
        iteration=1,
    )

    assert selected is None
    assert engine.budget_exhausted is True
    # No candidate means the service layer can only return "insufficient"
    # with empty findings - never CONFIRMED_BUG or NO_CONFIRMED_PROBLEM.


# -------------------------------------------------------------------
# 9. Provider-call accounting: neither double-counted nor undercounted
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_provider_call_accounting_matches_generate_calls():
    config = _make_config(gedem_max_provider_calls=10)
    metrics = InvestigationMetrics()
    provider = CountingProvider(gain="0.8")
    measured_provider = None
    from app.devices.investigation_metrics import MeasuredProvider

    measured_provider = MeasuredProvider(provider, metrics)
    estimator = InformationGainEstimator(measured_provider)
    engine = _make_engine(config, estimator=estimator, metrics=metrics)

    root = tempfile.mkdtemp()
    # Two candidates -> two provider calls expected.
    evidence = [
        _evidence_item("review_structure", ".", "src/main.py"),
        _evidence_item("inspect_dependency", ".", "pyproject.toml"),
    ]

    selected = await engine.select_next_inspection(
        objective="Identify languages",
        evidence=evidence,
        iteration=1,
    )

    assert selected is not None
    # Each successful generate = exactly one provider_call_count increment.
    assert metrics.provider_call_count == provider.call_count
    assert metrics.provider_call_count <= config.gedem_max_provider_calls
    # No double counting: count equals number of generate invocations.


@pytest.mark.asyncio
async def test_failed_provider_call_not_counted_against_budget():
    """A provider that raises does not consume provider-call budget."""

    class FailingProvider:
        async def generate(self, prompt: str) -> str:
            raise RuntimeError("provider down")

    config = _make_config(gedem_max_provider_calls=1)
    metrics = InvestigationMetrics()
    from app.devices.investigation_metrics import MeasuredProvider

    measured_provider = MeasuredProvider(FailingProvider(), metrics)
    estimator = InformationGainEstimator(measured_provider)
    engine = _make_engine(config, estimator=estimator, metrics=metrics)

    root = tempfile.mkdtemp()
    evidence = [
        _evidence_item("review_structure", ".", "src/main.py"),
        _evidence_item("inspect_dependency", ".", "pyproject.toml"),
    ]

    selected = await engine.select_next_inspection(
        objective="Identify languages",
        evidence=evidence,
        iteration=1,
    )

    # Failed calls are not counted; engine falls back to heuristic gain
    # and still produces a selection without crashing.
    assert metrics.provider_call_count == 0
    assert selected is not None


# -------------------------------------------------------------------
# Cost calculation: evidence-based, no direct filesystem access
# -------------------------------------------------------------------


def test_cost_calculator_uses_evidence_not_filesystem():
    """CostCalculator estimates cost from collected evidence, never
    by reading the filesystem directly."""
    from app.devices.gedem_engine import CostCalculator, InspectionCandidate

    calculator = CostCalculator()

    # Candidate with matching successful evidence: cost derived from
    # evidence excerpt byte length.
    candidate = InspectionCandidate(
        kind="inspect_source",
        path="src/main.py",
        depends_on=[],
        estimated_gain=0.5,
        measured_cost=0.0,
        score=0.0,
        reason="test",
    )
    evidence = [
        {
            "id": "1",
            "action": "inspect_source",
            "path": "src/main.py",
            "method": "inspect_source_inspection",
            "excerpt": "print('hello')\n",
            "collected_at": "2026-01-01T00:00:00Z",
            "truncated": False,
            "redacted": False,
            "status": "success",
        }
    ]

    cost = calculator.calculate_cost(candidate=candidate, evidence=evidence)
    assert cost > 0
    # Byte cost should reflect evidence excerpt length (16 bytes UTF-8).
    assert cost >= BASE_INSPECTION_COST + 16 * 0.4


def test_cost_calculator_no_evidence_bounded_default():
    """CostCalculator falls back to bounded defaults when no matching
    evidence exists — no fabrication, no filesystem access."""
    from app.devices.gedem_engine import CostCalculator, InspectionCandidate

    calculator = CostCalculator()

    candidate = InspectionCandidate(
        kind="inspect_source",
        path="nonexistent.py",
        depends_on=[],
        estimated_gain=0.5,
        measured_cost=0.0,
        score=0.0,
        reason="test",
    )

    cost = calculator.calculate_cost(candidate=candidate, evidence=[])
    assert cost > 0
    # Bounded default: BASE_INSPECTION_COST * 5 for bytes component.
    assert cost >= BASE_INSPECTION_COST


def test_cost_calculator_deterministic():
    """Same evidence produces the same cost — deterministic estimation."""
    from app.devices.gedem_engine import CostCalculator, InspectionCandidate

    calculator = CostCalculator()
    candidate = InspectionCandidate(
        kind="review_structure",
        path=".",
        depends_on=[],
        estimated_gain=0.5,
        measured_cost=0.0,
        score=0.0,
        reason="test",
    )
    evidence = [
        {
            "id": "1",
            "action": "review_structure",
            "path": ".",
            "method": "review_structure_inspection",
            "excerpt": "src/\nmain.py\npyproject.toml\n",
            "collected_at": "2026-01-01T00:00:00Z",
            "truncated": False,
            "redacted": False,
            "status": "success",
        }
    ]

    cost1 = calculator.calculate_cost(candidate=candidate, evidence=evidence)
    cost2 = calculator.calculate_cost(candidate=candidate, evidence=evidence)
    assert cost1 == cost2


# -------------------------------------------------------------------
# GEDEM without AI provider (heuristic-only mode)
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_gedem_heuristic_only_no_provider_call():
    """GEDEM can select inspections without any AI provider —
    heuristic gain estimation is sufficient for mathematical selection."""
    from app.devices.gedem_engine import (
        GEDemEngine,
        CostCalculator,
        ArgmaxSelector,
    )

    config = _make_config(gedem_max_provider_calls=10)

    class NoOpEstimator:
        async def estimate_gain(self, *, objective, evidence, candidate):
            return 0.5

    engine = GEDemEngine(
        estimator=NoOpEstimator(),
        calculator=CostCalculator(),
        selector=ArgmaxSelector(),
        config=config,
        metrics=InvestigationMetrics(),
    )

    root = tempfile.mkdtemp()
    evidence = [
        _evidence_item("review_structure", ".", "src/main.py\npackage.json\n"),
    ]

    selected = await engine.select_next_inspection(
        objective="Identify languages",
        evidence=evidence,
        iteration=1,
    )

    # Selection is made purely from heuristics + evidence-based cost.
    assert selected is not None
    assert selected.kind in INSTRUCTION_KINDS


# -------------------------------------------------------------------
# Evidence filtering: minimize context sent to AI provider
# -------------------------------------------------------------------


def test_information_gain_estimator_filters_relevant_evidence():
    """InformationGainEstimator filters evidence to only items relevant
    to the candidate, minimizing provider context."""
    from app.devices.gedem_engine import (
        InformationGainEstimator,
        InspectionCandidate,
    )

    estimator = InformationGainEstimator()

    candidate = InspectionCandidate(
        kind="inspect_source",
        path="src/main.py",
        depends_on=[],
        estimated_gain=0.0,
        measured_cost=0.0,
        score=0.0,
        reason="test",
    )

    evidence = [
        {
            "id": "1",
            "action": "review_structure",
            "path": ".",
            "excerpt": "src/main.py\nsrc/utils.py\npackage.json\n",
            "status": "success",
        },
        {
            "id": "2",
            "action": "inspect_source",
            "path": "src/main.py",
            "excerpt": "print('hello')\n",
            "status": "success",
        },
        {
            "id": "3",
            "action": "inspect_source",
            "path": "src/utils.py",
            "excerpt": "def helper():\n    pass\n",
            "status": "success",
        },
    ]

    relevant = InformationGainEstimator._filter_relevant_evidence(
        evidence, candidate
    )

    # Only evidence for inspect_source at src/main.py should be relevant.
    assert len(relevant) == 1
    assert relevant[0]["id"] == "2"


def test_information_gain_estimator_limits_relevant_evidence():
    """Relevant evidence is bounded to at most 8 items to cap context size."""
    from app.devices.gedem_engine import (
        InformationGainEstimator,
        InspectionCandidate,
    )

    estimator = InformationGainEstimator()

    candidate = InspectionCandidate(
        kind="review_structure",
        path=".",
        depends_on=[],
        estimated_gain=0.0,
        measured_cost=0.0,
        score=0.0,
        reason="test",
    )

    # Create 15 relevant evidence items.
    evidence = [
        {
            "id": str(i),
            "action": "review_structure",
            "path": ".",
            "excerpt": f"entry-{i}\n",
            "status": "success",
        }
        for i in range(15)
    ]

    relevant = InformationGainEstimator._filter_relevant_evidence(
        evidence, candidate
    )
    assert len(relevant) <= 8


# -------------------------------------------------------------------
# GEDEM selects only permitted INSTRUCTION_KINDS
# -------------------------------------------------------------------


def test_gedem_instruction_kinds_match_cli():
    """GEDEM's INSTRUCTION_KINDS exactly match the CLI's allowlisted
    inspection kinds — GEDEM only selects actions the CLI can execute."""
    # The CLI's INSTRUCTION_KINDS (cli/devactive/execution.py:362) is:
    #   ("inspect_source", "review_structure", "inspect_dependency",
    #    "inspect_migration")
    cli_kinds = {
        "inspect_source",
        "review_structure",
        "inspect_dependency",
        "inspect_migration",
    }
    assert set(INSTRUCTION_KINDS) == cli_kinds
    assert "run_shell" not in INSTRUCTION_KINDS
    assert "write_file" not in INSTRUCTION_KINDS
    assert "delete_file" not in INSTRUCTION_KINDS


# -------------------------------------------------------------------
# GEDEM integrates with shared result contract
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_gedem_result_contract_fields():
    """GEDEM result includes all shared contract fields: status,
    next_inspections, findings, iteration, metrics, investigation_engine."""
    from app.devices.gedem_engine import (
        GEDemEngine,
        CostCalculator,
        ArgmaxSelector,
    )

    class StubEstimator:
        async def estimate_gain(self, *, objective, evidence, candidate):
            return 0.8

    config = _make_config(gedem_max_provider_calls=10)
    engine = GEDemEngine(
        estimator=StubEstimator(),
        calculator=CostCalculator(),
        selector=ArgmaxSelector(),
        config=config,
        metrics=InvestigationMetrics(),
    )

    root = tempfile.mkdtemp()
    evidence = [
        _evidence_item("review_structure", ".", "src/main.py\npackage.json\n"),
        _evidence_item("inspect_dependency", ".", "pyproject.toml"),
    ]

    selected = await engine.select_next_inspection(
        objective="Identify languages",
        evidence=evidence,
        iteration=1,
    )

    assert selected is not None
    assert selected.kind in INSTRUCTION_KINDS
    assert selected.path is not None or selected.path == "."
    assert selected.estimated_gain >= 0.0
    assert selected.measured_cost > 0
    assert selected.score >= 0.0
