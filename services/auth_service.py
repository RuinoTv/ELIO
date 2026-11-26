"""Password handling and ELIO account authentication."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import replace
from typing import Callable

import psycopg

from database.connection import get_connection
from database.queries import (
    create_user as insert_user,
    complete_password_change,
    employee_account_exists,
    find_user_by_username,
    lock_employee_for_account,
    lock_pending_password,
    update_last_login,
    username_exists,
)
from services.permissions import AuthorizationError, Permission, has_permission, require_permission
from services.sessions import (
    AuthenticatedUser, UserRole, _register_session, invalidate_session, is_current_session,
)

PBKDF2_ITERATIONS = 600_000
SALT_BYTES = 16
MIN_PASSWORD_LENGTH = 4
_HASH_SCHEME = "pbkdf2_sha256"
_USERNAME_PATTERN = re.compile(r"^[^\s\x00]{3,50}$")


class AuthenticationError(Exception):
    """Base class for safe, user-facing authentication errors."""


class InvalidCredentialsError(AuthenticationError):
    """Raised when the submitted credentials do not match an account."""


class InactiveAccountError(AuthenticationError):
    """Raised when the matching account has been disabled."""


class AccountProvisioningError(AuthenticationError):
    """Raised when requested account details fail validation."""


class AuthService:
    """Authenticate users and provision accounts through PostgreSQL."""

    def __init__(self, connection_factory: Callable = get_connection) -> None:
        self._connection_factory = connection_factory

    @staticmethod
    def hash_password(password: str) -> str:
        """Return a salted PBKDF2-HMAC-SHA256 password hash."""
        if not isinstance(password, str) or not password:
            raise ValueError("Password must not be empty")
        salt = secrets.token_bytes(SALT_BYTES)
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS
        )
        return f"{_HASH_SCHEME}${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"

    @staticmethod
    def verify_password(password: str, stored_hash: str) -> bool:
        """Check a password hash without leaking comparison timing."""
        try:
            scheme, iteration_text, salt_hex, digest_hex = stored_hash.split("$")
            iterations = int(iteration_text)
            salt = bytes.fromhex(salt_hex)
            expected = bytes.fromhex(digest_hex)
            if (
                scheme != _HASH_SCHEME
                or iterations != PBKDF2_ITERATIONS
                or len(salt) != SALT_BYTES
                or len(expected) != hashlib.sha256().digest_size
                or not isinstance(password, str)
            ):
                return False
            actual = hashlib.pbkdf2_hmac(
                "sha256", password.encode("utf-8"), salt, iterations
            )
            return hmac.compare_digest(actual, expected)
        except (AttributeError, TypeError, ValueError, UnicodeError):
            return False

    def authenticate(self, username: str, password: str) -> AuthenticatedUser:
        """Authenticate a username and update its successful-login timestamp."""
        if not isinstance(username, str) or not username.strip() or not isinstance(password, str):
            raise InvalidCredentialsError("Invalid username or password")

        try:
            with self._connection_factory() as connection:
                with connection.cursor() as cursor:
                    row = find_user_by_username(cursor, username.strip())
                    if row is None or not self.verify_password(password, row["password_hash"]):
                        raise InvalidCredentialsError("Invalid username or password")
                    if not row["is_active"]:
                        raise InactiveAccountError("Account is inactive")
                    update_last_login(cursor, row["user_id"])
                    user = AuthenticatedUser(
                        user_id=row["user_id"],
                        username=row["username"],
                        user_role=row["user_role"],
                        employee_id=row["employee_id"],
                        must_change_password=row["must_change_password"],
                        session_version=row["session_version"],
                    )
            _register_session(user)
            return user
        except AuthenticationError:
            raise
        except psycopg.Error as exc:
            raise AuthenticationError("Authentication service is unavailable") from exc

    @staticmethod
    def logout(user: AuthenticatedUser) -> None:
        invalidate_session(user)

    def change_temporary_password(
        self, *, actor: AuthenticatedUser, temporary_password: str, new_password: str,
    ) -> AuthenticatedUser:
        if (not is_current_session(actor) or not actor.must_change_password
                or actor.user_role != "employee" or actor.employee_id is None):
            raise AuthorizationError("Password change session is invalid")
        if not isinstance(new_password, str) or not MIN_PASSWORD_LENGTH <= len(new_password) <= 1024:
            raise AccountProvisioningError("password_change_length")
        if new_password == temporary_password:
            raise AccountProvisioningError("password_change_different")
        try:
            with self._connection_factory() as connection, connection.cursor() as cursor:
                profile = lock_employee_for_account(cursor, actor.employee_id)
                if not is_active_receptionist(profile):
                    invalidate_session(actor)
                    raise AuthorizationError("Employee is no longer eligible")
                stored = lock_pending_password(cursor, actor.user_id, actor.employee_id, actor.session_version)
                if stored is None or not is_current_session(actor):
                    invalidate_session(actor)
                    raise AuthorizationError("Password change session is invalid")
                if not self.verify_password(temporary_password, stored):
                    raise InvalidCredentialsError("Temporary password is incorrect")
                version = complete_password_change(cursor, actor.user_id, self.hash_password(new_password))
            user = replace(actor, must_change_password=False, session_version=version)
            invalidate_session(actor)
            _register_session(user)
            return user
        except psycopg.Error:
            raise AuthenticationError("Password change is unavailable") from None

    def create_account(
        self,
        *,
        actor: AuthenticatedUser,
        username: str,
        password: str,
        user_role: UserRole,
        employee_id: int | None = None,
    ) -> int:
        """Provision an employee-linked account for an authenticated Owner only."""
        if not has_permission(actor, Permission.MANAGE_EMPLOYEE_ACCOUNTS):
            raise AuthorizationError("The current account is not authorized for this operation")
        if not isinstance(username, str) or not _USERNAME_PATTERN.fullmatch(username):
            raise AccountProvisioningError("Username must be 3–50 characters without spaces")
        if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
            raise AccountProvisioningError("Password must contain at least 4 characters")
        if len(password) > 1024:
            raise AccountProvisioningError("Password must not exceed 1024 characters")
        if user_role != "employee":
            raise AccountProvisioningError("Unsupported user role")
        if employee_id is None:
            raise AccountProvisioningError("An employee account requires an employee")

        # PBKDF2 is intentionally performed before opening the transaction, so
        # the employee row lock is held only for the database checks and insert.
        password_hash = self.hash_password(password)

        try:
            with self._connection_factory() as connection:
                with connection.cursor() as cursor:
                    require_permission(
                        actor, Permission.MANAGE_EMPLOYEE_ACCOUNTS, cursor=cursor, lock_account=True
                    )
                    profile = lock_employee_for_account(cursor, employee_id)
                    if profile is None:
                        raise AccountProvisioningError("Employee does not exist")
                    if not is_active_receptionist(profile):
                        raise AccountProvisioningError(
                            "Only active Receptionists may receive employee accounts"
                        )
                    if employee_account_exists(cursor, employee_id):
                        raise AccountProvisioningError("Employee already has an account")
                    if username_exists(cursor, username):
                        raise AccountProvisioningError("Username already exists")
                    return insert_user(
                        cursor,
                        username=username,
                        password_hash=password_hash,
                        user_role=user_role,
                        employee_id=employee_id,
                    )
        except AccountProvisioningError:
            raise
        except psycopg.errors.UniqueViolation:
            raise AccountProvisioningError("Username or employee already has an account") from None
        except psycopg.Error:
            raise AuthenticationError("Account service is unavailable") from None


def is_active_receptionist(profile) -> bool:
    return (profile is not None and profile["dolzhnost"] == "Receptionist"
            and profile["status_sotrudnika"] == "active")
