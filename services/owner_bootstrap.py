"""One-time creation of the initial independent ELIO Owner account."""

from __future__ import annotations

from collections.abc import Callable

import psycopg

from database.connection import get_connection
from database.queries import create_owner, lock_owner_bootstrap, owner_exists
from services.auth_service import AuthService, MIN_PASSWORD_LENGTH


class OwnerBootstrapError(Exception):
    """Base class for safe Owner bootstrap failures."""


class OwnerBootstrapValidationError(OwnerBootstrapError):
    """Raised when interactive account details fail validation."""


class OwnerAlreadyExistsError(OwnerBootstrapError):
    """Raised when an Owner account is already present."""


class OwnerBootstrapDatabaseError(OwnerBootstrapError):
    """Raised when PostgreSQL cannot complete the bootstrap transaction."""


def bootstrap_owner(
    *,
    username: str,
    password: str,
    password_confirmation: str,
    connection_factory: Callable = get_connection,
    password_hasher: Callable[[str], str] = AuthService.hash_password,
) -> int:
    """Create the first Owner and return its user ID.

    All database work runs in the connection context's transaction. A
    transaction-scoped advisory lock serializes concurrent bootstrap runs.
    """
    normalized_username = username.strip() if isinstance(username, str) else ""
    if not normalized_username:
        raise OwnerBootstrapValidationError("Owner username must not be empty")
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
        raise OwnerBootstrapValidationError("Password must contain at least 4 characters")
    if password != password_confirmation:
        raise OwnerBootstrapValidationError("Password confirmation does not match")

    # Hash before acquiring a database connection so the lock is held briefly.
    password_hash = password_hasher(password)
    try:
        with connection_factory() as connection:
            with connection.cursor() as cursor:
                lock_owner_bootstrap(cursor)
                if owner_exists(cursor):
                    raise OwnerAlreadyExistsError("An Owner account already exists")
                return create_owner(
                    cursor,
                    username=normalized_username,
                    password_hash=password_hash,
                )
    except OwnerBootstrapError:
        raise
    except psycopg.Error as exc:
        # Do not include database details, SQL parameters, or credentials.
        raise OwnerBootstrapDatabaseError("Could not create the Owner account") from exc
