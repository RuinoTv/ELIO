"""Offscreen checks of Owner navigation and authorization error handling."""

import os
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from localization import tr
from main import ApplicationController
from services.booking_service import BookingSummary
from services.dashboard_service import DashboardMetrics, OwnerDashboardData
from services.permissions import AuthorizationError, Permission, has_permission
from tests.session_fixtures import empty_reception_overview, issue_session
from ui.components.workspace_shell import WorkspaceShell
from ui.employee.reception_workspace import ReceptionWorkspace
from ui.owner.owner_dashboard import OwnerDashboardWidget


class SessionUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if QApplication.instance() is None:
            with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
                cls.app = QApplication([])
        else:
            cls.app = QApplication.instance()

    def setUp(self) -> None:
        self.controller = ApplicationController(self.app)
        self.owner = issue_session(self, 1, "owner", "owner", None)
        self.dashboard_data = OwnerDashboardData(
            DashboardMetrics(0, 0, 0, 0, 0, 0, 0, Decimal(0)), ()
        )
        self.addCleanup(self.controller.login_window.close)
        self.addCleanup(self.controller._on_sign_out)

    def sign_in(self) -> None:
        login = self.controller.login_window
        login.username_input.setText(self.owner.username)
        login.password_input.setText("test-password")
        with patch.object(self.controller.auth_service, "authenticate", return_value=self.owner):
            login._sign_in()

    def test_pending_session_cancel_never_opens_panel(self):
        pending = issue_session(self, 2, "front-desk", "employee", 17, pending=True)
        with patch("main.PasswordChangeDialog") as dialog, patch("main.PanelWindow") as panel:
            dialog.return_value.updated_user = None
            self.controller._on_authenticated(pending)
        dialog.return_value.exec.assert_called_once()
        panel.assert_not_called()
        self.assertIsNone(self.controller.authenticated_user)
        from services.sessions import is_current_session
        self.assertFalse(is_current_session(pending))

    def assert_returned_to_login(self, *, revoked: bool) -> None:
        self.assertIsNone(self.controller.authenticated_user)
        self.assertIsNone(self.controller.panel_window)
        self.assertFalse(has_permission(self.owner, Permission.VIEW_OWNER_DASHBOARD))
        login = self.controller.login_window
        self.assertTrue(login.isVisible())
        self.assertEqual(login.password_input.text(), "")
        self.assertEqual(login.error_label.text(), tr("session_access_revoked") if revoked else "")

    def test_initial_dashboard_denial_returns_to_login(self) -> None:
        with patch("services.dashboard_service.OwnerDashboardService.load",
                   side_effect=AuthorizationError("internal diagnostic")):
            self.sign_in()
        self.assert_returned_to_login(revoked=True)

    def test_booking_list_denial_returns_to_login(self) -> None:
        with patch("services.dashboard_service.OwnerDashboardService.load",
                   return_value=self.dashboard_data):
            self.sign_in()
        dashboard = self.controller.panel_window.centralWidget()
        with patch("services.booking_service.BookingService.list_bookings",
                   side_effect=AuthorizationError("internal diagnostic")):
            dashboard._show_section("bookings")
        self.assert_returned_to_login(revoked=True)

    def open_bookings(self):
        with patch("services.dashboard_service.OwnerDashboardService.load",
                   return_value=self.dashboard_data) as load:
            self.sign_in()
        load.assert_called_once_with(actor=self.owner)
        dashboard = self.controller.panel_window.centralWidget()
        rows = (BookingSummary(37, "Guest", None, "101", date(2026, 11, 14),
                               date(2026, 11, 15), Decimal("50"), "reserved", None),)
        with patch("services.booking_service.BookingService.list_bookings", return_value=rows) as read:
            dashboard._show_section("bookings")
        self.assertIs(read.call_args.kwargs["actor"], self.owner)
        page = dashboard.page_stack.currentWidget()
        page.table.selectRow(0)
        return page

    def test_booking_detail_denial_returns_to_login_without_opening_dialog(self) -> None:
        page = self.open_bookings()
        with (
            patch("services.booking_service.BookingService.get_booking_details",
                  side_effect=AuthorizationError("internal diagnostic")),
            patch("ui.owner.bookings_page.BookingDetailsDialog") as dialog,
        ):
            page.open_selected_booking()
        dialog.assert_not_called()
        self.assert_returned_to_login(revoked=True)

    def test_owner_booking_details_and_normal_sign_out(self) -> None:
        page = self.open_bookings()
        with (
            patch("services.booking_service.BookingService.get_booking_details",
                  return_value=object()) as read,
            patch("ui.owner.bookings_page.BookingDetailsDialog") as dialog,
        ):
            page.open_selected_booking()
        read.assert_called_once_with(actor=self.owner, booking_id=37)
        dialog.return_value.exec.assert_called_once()
        self.controller.panel_window.sign_out_requested.emit()
        self.assert_returned_to_login(revoked=False)

    def test_owner_keeps_all_navigation_in_one_window(self) -> None:
        with patch("services.dashboard_service.OwnerDashboardService.load",
                   return_value=self.dashboard_data):
            self.sign_in()
        panel = self.controller.panel_window
        shell = panel.centralWidget()
        self.assertIsInstance(shell, OwnerDashboardWidget)
        self.assertIsInstance(shell, WorkspaceShell)
        self.assertEqual(tuple(shell._nav_buttons), (
            "dashboard", "bookings", "rooms", "guests", "payments",
            "employees", "reports", "cleaning", "shifts", "settings",
        ))
        with patch("services.employee_accounts_service.EmployeeAccountsService.list_accounts", return_value=()):
            shell._show_section("employees")
        self.assertIs(self.controller.panel_window, panel)
        self.assertIs(shell.page_stack.currentWidget().window(), panel)

    def test_reception_uses_shared_shell_and_only_reception_navigation(self) -> None:
        self.owner = issue_session(self, 2, "reception", "employee", 17)
        with (
            patch("ui.employee.reception_workspace.verify_reception_access") as verify,
            patch("services.dashboard_service.OwnerDashboardService.load") as owner_load,
            patch("services.reception_dashboard_service.ReceptionDashboardService.load",
                  return_value=empty_reception_overview()),
        ):
            self.sign_in()
        verify.assert_called_once_with(self.owner)
        owner_load.assert_not_called()
        panel = self.controller.panel_window
        shell = panel.centralWidget()
        self.assertIsInstance(shell, ReceptionWorkspace)
        self.assertIsInstance(shell, WorkspaceShell)
        self.assertEqual(tuple(shell._nav_buttons), ("dashboard", "bookings", "guests", "rooms", "payments"))
        shell.toggle_sidebar()
        shell._animation.setCurrentTime(shell._animation.duration())
        self.assertEqual(shell.sidebar.width(), 76)
        with patch("services.booking_service.BookingService.list_bookings", return_value=()) as read:
            shell._show_section("bookings")
        self.assertIs(read.call_args.kwargs["actor"], self.owner)
        self.assertEqual(shell.sidebar.width(), 76)
        self.assertIs(self.controller.panel_window, panel)
        self.assertIs(shell.page_stack.currentWidget().window(), panel)
        self.controller.panel_window.sign_out_requested.emit()
        self.assert_returned_to_login(revoked=False)
        self.assertFalse(has_permission(self.owner, Permission.VIEW_BOOKINGS))

    def test_role_workspaces_reject_unauthorized_roles(self) -> None:
        admin = issue_session(self, 3, "admin", "admin", 18)
        employee = issue_session(self, 2, "reception", "employee", 17)
        for workspace, users in (
            (OwnerDashboardWidget, (admin, employee)),
            (ReceptionWorkspace, (admin, self.owner)),
        ):
            for user in users:
                with self.subTest(workspace=workspace, role=user.user_role):
                    with self.assertRaises(AuthorizationError):
                        workspace(user)

    def test_reception_denied_at_entry_returns_to_login(self) -> None:
        self.owner = issue_session(self, 2, "reception", "employee", 17)
        with patch("ui.employee.reception_workspace.verify_reception_access",
                   side_effect=AuthorizationError("employment changed")):
            self.sign_in()
        self.assert_returned_to_login(revoked=True)
        self.assertFalse(has_permission(self.owner, Permission.VIEW_BOOKINGS))
