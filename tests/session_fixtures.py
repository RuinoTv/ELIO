"""Issue real application sessions using fake login rows."""

from unittest.mock import MagicMock, patch

from services.auth_service import AuthService


def empty_reception_overview():
    from datetime import date
    from services.reception_dashboard_service import ReceptionOverview
    return ReceptionOverview(date(2026, 11, 19), 0, 0, 0, 0, 0, ())


def issue_session(test, user_id, username, role, employee_id, *, pending=False, version=0):
    connection = MagicMock()
    connection.__enter__.return_value = connection
    auth = AuthService(connection_factory=lambda: connection)
    row = {
        "user_id": user_id,
        "username": username,
        "user_role": role,
        "employee_id": employee_id,
        "is_active": True,
        "must_change_password": pending,
        "session_version": version,
        "password_hash": "fixture",
    }
    with (
        patch("services.auth_service.find_user_by_username", return_value=row),
        patch.object(auth, "verify_password", return_value=True),
    ):
        user = auth.authenticate(username, "test-password")
    test.addCleanup(auth.logout, user)
    return user
