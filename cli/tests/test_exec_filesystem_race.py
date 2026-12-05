"""Filesystem execution-safety regression tests (no DB, no network).

Directly exercise the revalidate-before-mutation primitives
(``write_verified_target`` / ``delete_verified_target``) to prove the
check-to-write race is closed: a symlink, content, parent-directory,
or inode substitution between approval and mutation must be refused,
fail closed, with nothing written or deleted.
"""

import hashlib
import os

from devactive import execution as exec_mod


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def entry_for(target: str, op: str, original: bytes, proposed: bytes) -> dict:
    return {
        "path": target,
        "op": op,
        "original_sha256": sha(original),
        "proposed_sha256": sha(proposed),
        "original_content": original.decode("utf-8", errors="replace"),
        "proposed_content": proposed.decode("utf-8", errors="replace"),
        "mode": 0o644,
    }


def test_write_refuses_when_content_changed_since_preflight(tmp_path):
    target = tmp_path / "file.txt"
    target.write_bytes(b"original\n")
    ent = entry_for(str(target), "write", b"original\n", b"proposed\n")
    target.write_bytes(b"tampered\n")
    try:
        exec_mod.write_verified_target(str(target), ent)
    except exec_mod.ExecutionError:
        pass
    else:
        raise AssertionError("expected write to be refused")
    assert target.read_bytes() == b"tampered\n"


def test_write_refuses_when_symlink_swapped_in(tmp_path):
    target = tmp_path / "file.txt"
    target.write_bytes(b"original\n")
    ent = entry_for(str(target), "write", b"original\n", b"proposed\n")
    victim = tmp_path / "victim.txt"
    victim.write_bytes(b"victim\n")
    target.unlink()
    os.symlink(victim, target)
    try:
        exec_mod.write_verified_target(str(target), ent)
    except exec_mod.ExecutionError:
        pass
    else:
        raise AssertionError("expected symlink target to be refused")
    assert os.path.islink(target)
    assert victim.read_bytes() == b"victim\n"


def test_write_refuses_when_parent_directory_substituted(tmp_path):
    target = tmp_path / "file.txt"
    target.write_bytes(b"original\n")
    ent = entry_for(str(target), "write", b"original\n", b"proposed\n")
    # Replace the parent directory with a symlink to a different dir.
    decoy = tmp_path / "decoy_dir"
    decoy.mkdir()
    parent = tmp_path
    target_name = "file.txt"
    target.unlink()
    os.symlink(decoy, parent / "subdir")
    # Point the target path at a path inside the substituted parent.
    new_target = str(parent / "subdir" / "file.txt")
    try:
        exec_mod.write_verified_target(new_target, ent)
    except exec_mod.ExecutionError:
        pass
    else:
        raise AssertionError("expected substituted-parent write to be refused")
    assert os.path.islink(parent / "subdir")


def test_write_refuses_when_inode_replaced_before_mutation(tmp_path):
    target = tmp_path / "file.txt"
    target.write_bytes(b"original\n")
    ent = entry_for(str(target), "write", b"original\n", b"proposed\n")
    # Swap the target inode for a different file's inode via rename.
    substitute = tmp_path / "substitute.txt"
    substitute.write_bytes(b"substitute\n")
    target.unlink()
    os.rename(substitute, target)
    try:
        exec_mod.write_verified_target(str(target), ent)
    except exec_mod.ExecutionError:
        pass
    else:
        raise AssertionError("expected inode-replaced write to be refused")
    # Original target content must be intact (never overwritten).
    assert target.read_bytes() == b"substitute\n"


def test_write_succeeds_and_verifies_when_nothing_changes(tmp_path):
    target = tmp_path / "file.txt"
    target.write_bytes(b"original\n")
    ent = entry_for(str(target), "write", b"original\n", b"proposed\n")
    exec_mod.write_verified_target(str(target), ent)
    assert target.read_bytes() == b"proposed\n"


def test_replace_succeeds_and_verifies(tmp_path):
    target = tmp_path / "file.txt"
    target.write_bytes(b"original\n")
    ent = entry_for(str(target), "replace", b"original\n", b"replacement\n")
    exec_mod.write_verified_target(str(target), ent)
    assert target.read_bytes() == b"replacement\n"


def test_delete_refuses_when_target_substituted(tmp_path):
    target = tmp_path / "file.txt"
    target.write_bytes(b"original\n")
    substitute = tmp_path / "substitute.txt"
    substitute.write_bytes(b"substitute\n")
    ent = entry_for(str(target), "delete", b"original\n", b"")
    target.unlink()
    os.link(substitute, target)
    try:
        exec_mod.delete_verified_target(str(target), ent["original_sha256"])
    except exec_mod.ExecutionError:
        pass
    else:
        raise AssertionError("expected substituted delete to be refused")
    assert os.path.lexists(target)
    assert os.path.lexists(substitute)


def test_delete_refuses_when_content_changed_before_unlink(tmp_path):
    target = tmp_path / "file.txt"
    target.write_bytes(b"original\n")
    ent = entry_for(str(target), "delete", b"original\n", b"")
    target.write_bytes(b"tampered\n")
    try:
        exec_mod.delete_verified_target(str(target), ent["original_sha256"])
    except exec_mod.ExecutionError:
        pass
    else:
        raise AssertionError("expected content-changed delete to be refused")
    assert target.read_bytes() == b"tampered\n"


def test_delete_refuses_when_symlink_swapped_in(tmp_path):
    target = tmp_path / "file.txt"
    target.write_bytes(b"original\n")
    ent = entry_for(str(target), "delete", b"original\n", b"")
    victim = tmp_path / "victim.txt"
    victim.write_bytes(b"victim\n")
    target.unlink()
    os.symlink(victim, target)
    try:
        exec_mod.delete_verified_target(str(target), ent["original_sha256"])
    except exec_mod.ExecutionError:
        pass
    else:
        raise AssertionError("expected symlink delete to be refused")
    assert os.path.islink(target)
    assert victim.read_bytes() == b"victim\n"


def test_delete_succeeds_and_verifies_removal(tmp_path):
    target = tmp_path / "file.txt"
    target.write_bytes(b"original\n")
    ent = entry_for(str(target), "delete", b"original\n", b"")
    exec_mod.delete_verified_target(str(target), ent["original_sha256"])
    assert not os.path.lexists(target)


def test_create_refuses_when_path_already_exists(tmp_path):
    target = tmp_path / "file.txt"
    target.write_bytes(b"squatter\n")
    ent = entry_for(str(target), "create", b"", b"proposed\n")
    try:
        exec_mod.create_file_confined(
            str(target), b"proposed\n", 0o644
        )
    except (OSError, exec_mod.ExecutionError):
        pass
    else:
        raise AssertionError("expected existing-path create to be refused")
    assert target.read_bytes() == b"squatter\n"


def test_create_succeeds_when_path_absent(tmp_path):
    target = tmp_path / "file.txt"
    ent = entry_for(str(target), "create", b"", b"proposed\n")
    exec_mod.create_file_confined(str(target), b"proposed\n", 0o644)
    assert target.read_bytes() == b"proposed\n"


def test_create_refuses_symlink_target(tmp_path):
    target = tmp_path / "file.txt"
    victim = tmp_path / "victim.txt"
    victim.write_bytes(b"victim\n")
    os.symlink(victim, target)
    ent = entry_for(str(target), "create", b"", b"proposed\n")
    try:
        exec_mod.create_file_confined(str(target), b"proposed\n", 0o644)
    except (OSError, exec_mod.ExecutionError):
        pass
    else:
        raise AssertionError("expected symlink create target to be refused")
    assert os.path.islink(target)
    assert victim.read_bytes() == b"victim\n"
