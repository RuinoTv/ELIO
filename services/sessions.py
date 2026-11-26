"""Process-local session identity shared by authentication and authorization."""

from dataclasses import dataclass, replace
from typing import Literal

UserRole = Literal["employee", "admin", "owner"]


@dataclass(frozen=True, slots=True)
class AuthenticatedUser:
    user_id: int
    username: str
    user_role: UserRole
    employee_id: int | None
    must_change_password: bool = False
    session_version: int = 0


# Keep the issued object and a separate copy of its claims. Equal copies of
# the object are not credentials, and a changed issued object fails validation.
_sessions: dict[int, tuple[AuthenticatedUser, AuthenticatedUser]] = {}


def _register_session(user: AuthenticatedUser) -> None:
    """Called by AuthService after successful authentication and commit."""
    _sessions[id(user)] = (user, replace(user))


def is_current_session(user: object) -> bool:
    entry = _sessions.get(id(user))
    return entry is not None and entry[0] is user and entry[1] == user


def invalidate_session(user: object) -> None:
    _sessions.pop(id(user), None)
