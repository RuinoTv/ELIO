"""Authorization for entering the Reception workspace."""

import psycopg

from database.connection import get_connection
from services.permissions import AuthorizationError, Permission, has_permission, require_permission
from services.sessions import AuthenticatedUser


class ReceptionUnavailableError(Exception):
    """The application could not verify Reception access."""


def require_reception_session(actor: AuthenticatedUser, permission: Permission) -> None:
    """Reject non-Reception sessions before opening a connection."""
    if not has_permission(actor, permission) or actor.user_role != "employee":
        raise AuthorizationError("Reception workspace access denied")


def verify_reception_access(actor: AuthenticatedUser) -> None:
    require_reception_session(actor, Permission.VIEW_BOOKINGS)
    try:
        with get_connection() as connection, connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            require_permission(actor, Permission.VIEW_BOOKINGS, cursor=cursor)
    except psycopg.Error as exc:
        raise ReceptionUnavailableError("Reception is temporarily unavailable") from exc
