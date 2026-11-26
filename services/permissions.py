"""Central permission definitions and service-layer authorization checks."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from database.queries import get_account_access_state
from services.sessions import invalidate_session, is_current_session


class Permission(StrEnum):
    VIEW_ROOMS = "view_rooms"
    COMPLETE_CLEANING = "complete_cleaning"
    VIEW_BOOKINGS = "view_bookings"
    CREATE_BOOKINGS = "create_bookings"
    EDIT_BOOKINGS = "edit_bookings"
    CANCEL_BOOKINGS = "cancel_bookings"
    CHECK_IN = "check_in"
    CHECK_OUT = "check_out"
    VIEW_GUEST_INFORMATION = "view_guest_information"
    REGISTER_GUESTS = "register_guests"
    VIEW_PAYMENTS = "view_payments"
    ACCEPT_PAYMENTS = "accept_payments"
    RECORD_PAYMENTS = "record_payments"
    REFUND_PAYMENTS = "refund_payments"
    DELETE_RECORDS = "delete_records"
    VIEW_EMPLOYEE_SALARIES = "view_employee_salaries"
    MANAGE_EMPLOYEE_ACCOUNTS = "manage_employee_accounts"
    ACCESS_OWNER_SETTINGS = "access_owner_settings"
    VIEW_OWNER_DASHBOARD = "view_owner_dashboard"


class AuthorizationError(Exception):
    """Raised when a session is not permitted to perform an operation."""


RECEPTION_PERMISSIONS = frozenset(
    {
        Permission.VIEW_ROOMS,
        Permission.COMPLETE_CLEANING,
        Permission.VIEW_BOOKINGS,
        Permission.CREATE_BOOKINGS,
        Permission.EDIT_BOOKINGS,
        Permission.CANCEL_BOOKINGS,
        Permission.CHECK_IN,
        Permission.CHECK_OUT,
        Permission.VIEW_GUEST_INFORMATION,
        Permission.REGISTER_GUESTS,
        Permission.VIEW_PAYMENTS,
        Permission.ACCEPT_PAYMENTS,
        Permission.RECORD_PAYMENTS,
    }
)

OWNER_PERMISSIONS = frozenset(Permission)

# Admin access remains closed until its duties and permissions are defined.
ROLE_PERMISSIONS = {
    "owner": OWNER_PERMISSIONS,
    "employee": RECEPTION_PERMISSIONS,
    "admin": frozenset(),
}


def has_permission(user: Any, permission: Permission) -> bool:
    """Check the issued session and its role grant without querying account state."""
    try:
        permission = Permission(permission)
    except (TypeError, ValueError):
        return False
    return (
        is_current_session(user)
        and not user.must_change_password
        and permission in ROLE_PERMISSIONS.get(user.user_role, ())
    )


def require_permission(
    user: Any,
    permission: Permission,
    *,
    cursor: Any,
    lock_account: bool = False,
) -> None:
    """Check current account state and permissions in the caller's transaction."""
    require_permissions(user, (permission,), cursor=cursor, lock_account=lock_account)


def require_permissions(
    user: Any,
    permissions: tuple[Permission, ...] | frozenset[Permission],
    *,
    cursor: Any,
    lock_account: bool = False,
) -> None:
    """Require all requested permissions, checking employee status against PostgreSQL."""
    if not permissions or any(not has_permission(user, permission) for permission in permissions):
        raise AuthorizationError("The current account is not authorized for this operation")

    state = get_account_access_state(cursor, user.user_id, lock_account=lock_account)
    if not is_current_session(user):
        raise AuthorizationError("The current session is no longer authorized")
    if (
        state is None
        or state["is_active"] is not True
        or state["user_role"] != user.user_role
        or state["employee_id"] != user.employee_id
        or state["must_change_password"] is not False
        or state["session_version"] != user.session_version
    ):
        invalidate_session(user)
        raise AuthorizationError("The current account is no longer authorized")

    if user.user_role == "owner" and user.employee_id is not None:
        invalidate_session(user)
        raise AuthorizationError("Owner account has an invalid employee association")
    if user.user_role == "employee" and (
        user.employee_id is None
        or state["dolzhnost"] != "Receptionist"
        or state["status_sotrudnika"] != "active"
    ):
        invalidate_session(user)
        raise AuthorizationError("Only active Receptionists may use Reception permissions")

