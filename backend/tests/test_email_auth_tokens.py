"""
Stage 2 token model and migration tests — no live database required.

Verifies new-user defaults, token table metadata, the single-head
migration chain, existing-user backfill, and that downgrade only removes
Stage 2 structures.
"""

from pathlib import Path

from app.database.models import Base, EmailAuthToken, User

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "alembic"
    / "versions"
    / "9c1e4a7f2b5d_add_email_auth_tokens.py"
)


def _make_user() -> User:
    return User(
        email="new@example.com",
        username="newuser",
        password_hash="hashed",
    )


def test_new_user_defaults_to_unverified():
    user = _make_user()

    # SQLAlchemy `default=` applies on INSERT (same convention as the
    # existing user_type/is_vip columns); the column defaults are what
    # make new rows unverified with auth_version 1.
    assert user.email_verified_at is None
    assert User.__table__.c.email_verified.default.arg is False
    assert User.__table__.c.auth_version.default.arg == 1


def test_token_model_metadata():
    table = EmailAuthToken.__table__

    assert table.name == "email_auth_tokens"
    assert set(table.columns.keys()) == {
        "id",
        "user_id",
        "purpose",
        "token_hash",
        "expires_at",
        "created_at",
        "consumed_at",
        "attempt_count",
        "last_attempt_at",
    }

    # Unique token hash prevents token reuse across purposes.
    unique_columns = {
        tuple(constraint.columns.keys())
        for constraint in table.constraints
        if constraint.__class__.__name__ == "UniqueConstraint"
    }
    assert ("token_hash",) in unique_columns

    # User relationship deletes tokens with the account.
    fk = next(iter(table.foreign_keys))
    assert fk.column.table.name == "users"
    assert fk.ondelete == "CASCADE"


def test_existing_knowledge_tables_preserved_in_metadata():
    assert set(Base.metadata.tables.keys()) >= {
        "users",
        "conversations",
        "messages",
        "engineering_experiences",
        "experience_attempts",
        "reusable_knowledge",
        "email_auth_tokens",
    }


def test_migration_chain_backfill_and_downgrade_scope():
    text = MIGRATION.read_text()

    assert 'down_revision' in text
    assert 'e7ade611699f' in text
    assert 'create_table' in text and 'email_auth_tokens' in text
    assert 'email_verified' in text
    assert 'auth_version' in text
    # Existing users keep access after upgrade.
    assert 'UPDATE users SET email_verified = true' in text
    # Downgrade removes only Stage 2 structures.
    assert 'drop_table("email_auth_tokens")' in text
    assert 'drop_column("users", "auth_version")' in text
    assert 'drop_column("users", "email_verified_at")' in text
    assert 'drop_column("users", "email_verified")' in text
    assert 'drop_table("users")' not in text
    assert 'engineering_experiences' not in text
    assert 'reusable_knowledge' not in text
