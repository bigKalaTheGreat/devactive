"""Focused unit tests for Milestone 3 Source of Truth verification
integration and candidate path validation.

These are pure-function / fake-session tests that do not require a live
PostgreSQL instance. Database-backed persistence of the new models and
endpoints is exercised only where a fake session suffices; full DB-backed
integration requires an explicitly authorized safe PostgreSQL instance.
"""

from types import SimpleNamespace

from app.database.models import ProjectSourceOfTruth
from app.verification.evaluation import _apply_source_of_truth_requirement


def _entry(
    entry_id,
    normalized_path,
    status="approved",
    review_required=False,
    content_hash=None,
    version=1,
):
    if content_hash is None:
        content_hash = "hash-" + str(entry_id)
    return SimpleNamespace(
        id=entry_id,
        normalized_path=normalized_path,
        status=status,
        review_required=review_required,
        content_hash=content_hash,
        version=version,
        approved_by_user_id=9,
        approved_by_username="owner",
        approved_at=None,
        scope="requirements",
    )


def _sot(**entries):
    by_id = {}
    by_path = {}
    for entry in entries.values():
        by_id[entry.id] = entry
        by_path[entry.normalized_path] = entry
    return by_id, by_path


def test_apply_sot_requirement_no_sot_ref_returns_none():
    criterion = {"id": 1}
    decided = {"outcome": "pass", "evidence_refs": []}
    by_id, by_path = _sot()
    assert _apply_source_of_truth_requirement(
        criterion, decided, by_id, by_path
    ) is None


def test_apply_sot_requirement_satisfied_annotates_decision():
    entry = _entry(1, "REQUIREMENTS.md")
    by_id, by_path = _sot(e1=entry)
    criterion = {
        "id": 1,
        "source_of_truth_entry_id": 1,
        "source_of_truth_content_hash": "hash-1",
    }
    decided = {"outcome": "pass", "evidence_refs": []}
    result = _apply_source_of_truth_requirement(
        criterion, decided, by_id, by_path
    )
    assert result is not None
    assert result["outcome"] == "pass"
    assert result["source_of_truth_entry_id"] == 1
    assert result["source_of_truth_content_hash"] == "hash-1"
    assert result["source_of_truth_version"] == 1
    assert any(
        ref.get("kind") == "source_of_truth"
        and ref.get("entry_id") == 1
        for ref in result["evidence_refs"]
    )


def test_apply_sot_requirement_unavailable_escalates_to_review():
    by_id, by_path = _sot()
    criterion = {
        "id": 1,
        "source_of_truth_entry_id": 99,
    }
    decided = {"outcome": "pass", "evidence_refs": []}
    result = _apply_source_of_truth_requirement(
        criterion, decided, by_id, by_path
    )
    assert result is not None
    assert result["outcome"] == "needs_human_review"
    assert result["reason"] == "source_of_truth_entry_unavailable"


def test_apply_sot_requirement_not_current_escalates_to_review():
    entry = _entry(
        1, "REQUIREMENTS.md", status="review_required", review_required=True
    )
    by_id, by_path = _sot(e1=entry)
    criterion = {"id": 1, "source_of_truth_entry_id": 1}
    decided = {"outcome": "pass", "evidence_refs": []}
    result = _apply_source_of_truth_requirement(
        criterion, decided, by_id, by_path
    )
    assert result is not None
    assert result["outcome"] == "needs_human_review"
    assert result["reason"] == "source_of_truth_entry_not_current"


def test_apply_sot_requirement_revoked_escalates_to_review():
    entry = _entry(1, "REQUIREMENTS.md", status="revoked")
    by_id, by_path = _sot(e1=entry)
    criterion = {"id": 1, "source_of_truth_path": "REQUIREMENTS.md"}
    decided = {"outcome": "pass", "evidence_refs": []}
    result = _apply_source_of_truth_requirement(
        criterion, decided, by_id, by_path
    )
    assert result is not None
    assert result["outcome"] == "needs_human_review"
    assert result["reason"] == "source_of_truth_entry_not_current"


def test_apply_sot_requirement_content_conflict_escalates_to_review():
    entry = _entry(1, "REQUIREMENTS.md", content_hash="approved-hash")
    by_id, by_path = _sot(e1=entry)
    criterion = {
        "id": 1,
        "source_of_truth_path": "REQUIREMENTS.md",
        "source_of_truth_content_hash": "different-hash",
    }
    decided = {"outcome": "pass", "evidence_refs": []}
    result = _apply_source_of_truth_requirement(
        criterion, decided, by_id, by_path
    )
    assert result is not None
    assert result["outcome"] == "needs_human_review"
    assert result["reason"] == "source_of_truth_content_conflict"


def test_apply_sot_requirement_demonstrated_fail_not_masked():
    entry = _entry(1, "REQUIREMENTS.md")
    by_id, by_path = _sot(e1=entry)
    criterion = {"id": 1, "source_of_truth_entry_id": 1}
    decided = {
        "outcome": "fail",
        "supporting_check_ids": [5],
        "evidence_refs": [],
    }
    result = _apply_source_of_truth_requirement(
        criterion, decided, by_id, by_path
    )
    # Authority is satisfied: fail is preserved (not masked), annotated.
    assert result is not None
    assert result["outcome"] == "fail"
    assert result["supporting_check_ids"] == [5]
    assert result["source_of_truth_entry_id"] == 1


def test_project_source_of_truth_model_fields():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:")
    ProjectSourceOfTruth.__table__.create(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    entry = ProjectSourceOfTruth(
        project_id=1,
        user_id=2,
        file_path="REQUIREMENTS.md",
        normalized_path="REQUIREMENTS.md",
        scope="requirements",
        content_hash="a" * 64,
        status="approved",
        version=1,
    )
    session.add(entry)
    session.flush()

    assert entry.status == "approved"
    assert entry.version == 1
    assert entry.review_required is False

    session.rollback()
    engine.dispose()


def test_evaluation_model_has_source_of_truth_basis():
    from app.verification.models import Evaluation

    fields = {c.name for c in Evaluation.__table__.columns}
    assert "source_of_truth_basis" in fields
    assert "source_of_truth_entry_ids" in fields
