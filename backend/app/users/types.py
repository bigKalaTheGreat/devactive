from datetime import datetime

from app.database.models import User


class BaseUser:
    """Base class for all application user types."""

    def __init__(self, user: User):
        self.user = user

    @property
    def id(self):
        return self.user.id

    @property
    def email(self):
        return self.user.email

    @property
    def username(self):
        return self.user.username

    @property
    def is_vip(self):
        return self.user.is_vip

    def has_access(self, feature: str) -> bool:
        """Currently all users can access all features."""
        return True

    def update(self, **kwargs):
        """Update attributes on the underlying User model."""
        for key, value in kwargs.items():
            if hasattr(self.user, key):
                setattr(self.user, key, value)

        return self.user


class NormalUser(BaseUser):
    """Normal application user."""

    def has_access(self, feature: str) -> bool:
        return True


class VIPUser(BaseUser):
    """VIP application user."""

    def has_access(self, feature: str) -> bool:
        return True

    def activate_vip(
        self,
        expires_at: datetime | None = None,
    ):
        self.user.user_type = "vip"
        self.user.is_vip = True
        self.user.vip_expires_at = expires_at

        return self.user

    def deactivate_vip(self):
        self.user.user_type = "normal"
        self.user.is_vip = False
        self.user.vip_expires_at = None

        return self.user


def get_user_type(user: User) -> BaseUser:
    """Return the correct application class for a database user."""

    if user.is_vip or user.user_type == "vip":
        return VIPUser(user)

    return NormalUser(user)


