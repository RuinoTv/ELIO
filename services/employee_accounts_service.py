"""Owner operations for employee accounts."""

import secrets
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime

import psycopg

from database.connection import get_connection
from database.queries import (
    list_employee_accounts, lock_employee_for_account, reset_employee_password,
    set_employee_account_active,
)
from services.auth_service import (
    AccountProvisioningError, AuthService, AuthenticationError, is_active_receptionist,
)
from services.permissions import AuthorizationError, Permission, require_permission


class EmployeeAccountError(Exception):
    """Safe localization key for account management errors."""


@dataclass(frozen=True, slots=True)
class EmployeeAccount:
    employee_id: int
    first_name: str
    last_name: str
    position: str
    employment_status: str
    username: str | None
    role: str | None
    active: bool | None
    password_change_pending: bool | None
    created_at: datetime | None
    last_login: datetime | None

    @property
    def eligible(self) -> bool:
        return self.position == "Receptionist" and self.employment_status == "active"


@dataclass(frozen=True, slots=True)
class TemporaryCredential:
    password: str = field(repr=False)


class EmployeeAccountsService:
    def __init__(self, connection_factory=get_connection):
        self._connect = connection_factory
        self._auth = AuthService(connection_factory)

    @contextmanager
    def _authorized(self, actor, *, write=False):
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                if not write:
                    cursor.execute("SET TRANSACTION READ ONLY")
                require_permission(actor, Permission.MANAGE_EMPLOYEE_ACCOUNTS,
                                   cursor=cursor, lock_account=write)
                yield cursor
        except psycopg.Error:
            raise EmployeeAccountError("employee_account_db_error") from None

    def list_accounts(self, *, actor) -> tuple[EmployeeAccount, ...]:
        with self._authorized(actor) as cursor:
            return tuple(EmployeeAccount(*row) for row in list_employee_accounts(cursor))

    def create(self, *, actor, employee_id: int, username: str) -> TemporaryCredential:
        temporary = TemporaryCredential(secrets.token_urlsafe(24))
        try:
            self._auth.create_account(actor=actor, employee_id=employee_id, username=username.strip(),
                                      password=temporary.password, user_role="employee")
        except AccountProvisioningError as error:
            key = {
                "Username must be 3–50 characters without spaces": "employee_account_username_rule",
                "Employee does not exist": "employee_account_ineligible",
                "Only active Receptionists may receive employee accounts": "employee_account_ineligible",
            }.get(str(error), "employee_account_duplicate")
            raise EmployeeAccountError(key) from None
        except AuthenticationError:
            raise EmployeeAccountError("employee_account_db_error") from None
        return temporary

    def set_active(self, *, actor, employee_id: int, active: bool) -> None:
        with self._authorized(actor, write=True) as cursor:
            if active and not is_active_receptionist(lock_employee_for_account(cursor, employee_id)):
                raise EmployeeAccountError("employee_account_ineligible")
            if not set_employee_account_active(cursor, employee_id, active):
                raise EmployeeAccountError("employee_account_stale")

    def reset_password(self, *, actor, employee_id: int) -> TemporaryCredential:
        temporary = TemporaryCredential(secrets.token_urlsafe(24))
        with self._authorized(actor, write=True) as cursor:
            if not is_active_receptionist(lock_employee_for_account(cursor, employee_id)):
                raise EmployeeAccountError("employee_account_ineligible")
            if not reset_employee_password(cursor, employee_id, self._auth.hash_password(temporary.password)):
                raise EmployeeAccountError("employee_account_stale")
        return temporary
