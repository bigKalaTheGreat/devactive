"""Focused tests for bulk Source of Truth change detection.

These exercise ``VerificationService.sync_source_of_truth_change_detection``
against a fake async session, without a live PostgreSQL instance. They
verify that the backend independently determines the sync status from the
stored approved hash and submitted evidence, never trusting a
client-supplied status, and that only affected approved entries are
marked for review.
"""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.verification.service import VerificationService


def _entry(
    entry_id,
    normalized_path,
    content_hash,
    status="approved",
    review_required=False,
    version=1,
    content_snapshot=None,
):
    return SimpleNamespace(
        id=entry_id,
        project_id=1,
        user_id=1,
        normalized_path=normalized_path,
        content_hash=content_hash,
        status=status,
        review_required=review_required,
        changed_at=None,
        version=version,
        content_snapshot=content_snapshot,
    )


class FakeScalarResult:
    def __init__(self, values):
        self._values = list(values)

    def all(self):
        return list(self._values)


class FakeResult:
    def __init__(self, values):
        self._values = list(values)

    def scalars(self):
        return FakeScalarResult(self._values)


class FakeSession:
    def __init__(self, entries):
        self.entries = list(entries)
        self.flushed = 0

    async def execute(self, _statement):
        # Mimic the service's WHERE status == "approved" query.
        approved = [e for e in self.entries if e.status == "approved"]
        return FakeResult(approved)

    async def flush(self):
        self.flushed += 1

    async def commit(self):
        self.committed = getattr(self, "committed", 0) + 1


def _sha(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


def _project():
    return SimpleNamespace(id=1, name="proj")


async def _get_owned_project(db, user_id, project_id):
    return _project()


async def _get_owned_none(db, user_id, project_id):
    return None


@pytest.mark.asyncio
async def test_sync_unchanged_stays_approved(monkeypatch):
    keep = b"stable content\n"
    entries = [_entry(1, "keep.md", _sha(keep))]
    session = FakeSession(entries)

    monkeypatch.setattr(
        "app.devices.service.get_owned_project",
        _get_owned_project,
    )

    summary = await VerificationService().sync_source_of_truth_change_detection(
        session,
        project_id=1,
        user_id=1,
        reported_hashes={"keep.md": _sha(keep)},
    )

    assert summary["approved_current"] == 1
    assert summary["review_required"] == 0
    assert summary["missing"] == 0
    assert summary["unavailable"] == 0
    assert entries[0].status == "approved"
    assert entries[0].review_required is False
    assert session.flushed == 1


@pytest.mark.asyncio
async def test_sync_changed_becomes_review_required(monkeypatch):
    original = b"version one\n"
    current = b"version two\n"
    entries = [_entry(1, "alt.md", _sha(original))]
    session = FakeSession(entries)

    monkeypatch.setattr(
        "app.devices.service.get_owned_project",
        _get_owned_project,
    )

    summary = await VerificationService().sync_source_of_truth_change_detection(
        session,
        project_id=1,
        user_id=1,
        reported_hashes={"alt.md": _sha(current)},
    )

    # The backend independently compares the submitted current hash to the
    # stored approved hash: hash differs -> review_required.
    assert summary["review_required"] == 1
    assert summary["approved_current"] == 0
    assert entries[0].status == "review_required"
    assert entries[0].review_required is True
    assert entries[0].changed_at is not None


@pytest.mark.asyncio
async def test_sync_missing_becomes_review_required(monkeypatch):
    entries = [_entry(1, "gone.md", _sha(b"anything"))]
    session = FakeSession(entries)

    monkeypatch.setattr(
        "app.devices.service.get_owned_project",
        _get_owned_project,
    )

    summary = await VerificationService().sync_source_of_truth_change_detection(
        session,
        project_id=1,
        user_id=1,
        reported_hashes={},
        reported_missing=["gone.md"],
    )

    assert summary["missing"] == 1
    assert summary["approved_current"] == 0
    assert entries[0].status == "review_required"
    assert entries[0].review_required is True


@pytest.mark.asyncio
async def test_sync_unavailable_preserves_approval(monkeypatch):
    entries = [_entry(1, "unavail.md", _sha(b"content"))]
    session = FakeSession(entries)

    monkeypatch.setattr(
        "app.devices.service.get_owned_project",
        _get_owned_project,
    )

    summary = await VerificationService().sync_source_of_truth_change_detection(
        session,
        project_id=1,
        user_id=1,
        reported_hashes={},
        reported_unavailable=["unavail.md"],
    )

    # Unavailable preserves the existing approval status (status stays
    # "approved") but requires fresh review, so the Evaluation Engine
    # cannot mistake an unavailable file for confirmed current authority.
    # It is counted separately and is not treated as unchanged.
    assert summary["unavailable"] == 1
    assert summary["approved_current"] == 0
    assert entries[0].status == "approved"
    assert entries[0].review_required is True


@pytest.mark.asyncio
async def test_sync_client_cannot_forge_status(monkeypatch):
    # Client reports the file as "current" via reported_hashes, but the
    # submitted hash does not match the approved hash. The backend must
    # still mark it changed (review_required), not unchanged.
    approved = b"approved content\n"
    forged = b"forged content\n"
    entries = [_entry(1, "forge.md", _sha(approved))]
    session = FakeSession(entries)

    monkeypatch.setattr(
        "app.devices.service.get_owned_project",
        _get_owned_project,
    )

    summary = await VerificationService().sync_source_of_truth_change_detection(
        session,
        project_id=1,
        user_id=1,
        reported_hashes={"forge.md": _sha(forged)},
    )

    assert summary["review_required"] == 1
    assert summary["approved_current"] == 0
    assert entries[0].status == "review_required"


@pytest.mark.asyncio
async def test_sync_matching_hash_stays_approved(monkeypatch):
    # When the submitted current hash matches the stored approved hash,
    # the entry stays approved. The backend trusts the hash comparison,
    # not any client-supplied status.
    approved = b"content\n"
    entries = [_entry(1, "match.md", _sha(approved))]
    session = FakeSession(entries)

    monkeypatch.setattr(
        "app.devices.service.get_owned_project",
        _get_owned_project,
    )

    summary = await VerificationService().sync_source_of_truth_change_detection(
        session,
        project_id=1,
        user_id=1,
        reported_hashes={"match.md": _sha(approved)},
    )

    assert summary["approved_current"] == 1
    assert entries[0].status == "approved"


@pytest.mark.asyncio
async def test_sync_duplicate_is_idempotent(monkeypatch):
    keep = b"stable\n"
    entries = [_entry(1, "keep.md", _sha(keep), version=3)]
    session = FakeSession(entries)

    monkeypatch.setattr(
        "app.devices.service.get_owned_project",
        _get_owned_project,
    )

    service = VerificationService()
    first = await service.sync_source_of_truth_change_detection(
        session,
        project_id=1,
        user_id=1,
        reported_hashes={"keep.md": _sha(keep)},
    )
    second = await service.sync_source_of_truth_change_detection(
        session,
        project_id=1,
        user_id=1,
        reported_hashes={"keep.md": _sha(keep)},
    )

    assert first == second
    # No version change or unnecessary state transition on repeat.
    assert entries[0].version == 3
    assert entries[0].status == "approved"
    assert session.flushed == 2


@pytest.mark.asyncio
async def test_sync_revoked_and_superseded_ignored(monkeypatch):
    entries = [
        _entry(1, "live.md", _sha(b"live"), status="approved"),
        _entry(2, "revoked.md", _sha(b"x"), status="revoked"),
        _entry(3, "superseded.md", _sha(b"x"), status="revoked"),
    ]
    session = FakeSession(entries)

    monkeypatch.setattr(
        "app.devices.service.get_owned_project",
        _get_owned_project,
    )

    summary = await VerificationService().sync_source_of_truth_change_detection(
        session,
        project_id=1,
        user_id=1,
        reported_hashes={"live.md": _sha(b"live")},
    )

    # Only the approved entry is considered; revoked/superseded rows are
    # not touched and remain out of the approval set.
    assert summary["approved_current"] == 1
    assert summary["review_required"] == 0
    assert entries[0].status == "approved"
    assert entries[1].status == "revoked"
    assert entries[2].status == "revoked"


@pytest.mark.asyncio
async def test_sync_unauthorized_project_raises(monkeypatch):
    session = FakeSession([])

    monkeypatch.setattr(
        "app.devices.service.get_owned_project",
        _get_owned_none,
    )

    with pytest.raises(ValueError):
        await VerificationService().sync_source_of_truth_change_detection(
            session,
            project_id=999,
            user_id=1,
            reported_hashes={},
        )


@pytest.mark.asyncio
async def test_sync_not_reported_marked_review_required(monkeypatch):
    # An approved entry not reported at all stays approved in the store
    # (historical approval and provenance preserved) but its currency is
    # unconfirmed: review_required is set so the Evaluation Engine cannot
    # mistake it for confirmed current authority. It is counted as
    # not_reported, never as approved_current / confirmed current.
    entries = [_entry(1, "unreported.md", _sha(b"content"))]
    session = FakeSession(entries)

    monkeypatch.setattr(
        "app.devices.service.get_owned_project",
        _get_owned_project,
    )

    summary = await VerificationService().sync_source_of_truth_change_detection(
        session,
        project_id=1,
        user_id=1,
        reported_hashes={},
    )

    assert summary["not_reported"] == 1
    assert summary["approved_current"] == 0
    assert summary["review_required"] == 0  # not_reported is distinct from review_required count
    assert entries[0].status == "approved"
    assert entries[0].review_required is True
    assert entries[0].changed_at is not None


@pytest.mark.asyncio
async def test_sync_historical_snapshot_preserved(monkeypatch):
    # Synchronization must never overwrite content_hash, content_snapshot,
    # version, or approval provenance.
    approved_hash = _sha(b"original\n")
    entries = [
        _entry(
            1,
            "arch.md",
            approved_hash,
            content_snapshot="original snapshot",
            version=2,
        )
    ]
    entries[0].approved_by_user_id = 7
    entries[0].approved_by_username = "owner"
    entries[0].approved_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    entries[0].approval_basis = "owner review"
    session = FakeSession(entries)

    monkeypatch.setattr(
        "app.devices.service.get_owned_project",
        _get_owned_project,
    )

    await VerificationService().sync_source_of_truth_change_detection(
        session,
        project_id=1,
        user_id=1,
        reported_hashes={"arch.md": _sha(b"original\n")},
    )

    assert entries[0].content_hash == approved_hash
    assert entries[0].content_snapshot == "original snapshot"
    assert entries[0].version == 2
    assert entries[0].approved_by_user_id == 7
    assert entries[0].approved_by_username == "owner"
    assert entries[0].approval_basis == "owner review"
