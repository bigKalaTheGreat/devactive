from passlib.context import CryptContext


password_context = CryptContext(
    schemes=["bcrypt"],
    deprecated="auto",
)


#: Minimum password length in characters, matching the frontend.
#: Length is counted in Unicode code points, not bytes.
MIN_PASSWORD_LENGTH = 8

#: Bcrypt operates on at most 72 bytes; longer inputs must be rejected,
#: never silently truncated.
MAX_PASSWORD_BYTES = 72


def validate_password(password: str) -> None:
    """Enforce the shared password policy.

    Requires at least ``MIN_PASSWORD_LENGTH`` characters, rejects
    empty and whitespace-only passwords, and preserves the bcrypt
    byte limit. Raises ``ValueError`` with a safe message that never
    includes the password itself.
    """
    if not isinstance(password, str) or not password.strip():
        raise ValueError("Invalid password")

    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(
            "Password must be at least 8 characters."
        )

    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError(
            "Password must be 72 bytes or less"
        )


def hash_password(password: str) -> str:
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError(
            "Password must be 72 bytes or less"
        )

    return password_context.hash(password)


def verify_password(
    plain_password: str,
    hashed_password: str
) -> bool:
    return password_context.verify(
        plain_password,
        hashed_password,
    )