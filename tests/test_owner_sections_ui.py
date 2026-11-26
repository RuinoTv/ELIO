"""Owner viewing sections reuse widgets without exposing Reception write actions."""

from datetime import date, datetime
from decimal import Decimal
import os
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication

from localization import tr
from services.owner_workspace_service import OwnerWorkspaceService
from services.payment_service import PaymentError, PaymentSummary
from services.permissions import AuthorizationError
from services.room_service import RoomDataError, RoomDetails, RoomSummary
from tests.session_fixtures import issue_session
from tests.test_booking_actions_ui import DETAILS
from ui.owner.bookings_page import BookingDetailsDialog
from ui.owner.owner_dashboard import OwnerDashboardWidget
from ui.owner.workspace_pages import OwnerPaymentsPage, OwnerRoomsPage


ROOM = RoomSummary(5, "202", "Business", 2, 2, Decimal("10000"), "cleaning")
PAYMENT = PaymentSummary(81, 37, "Test", "Guest", Decimal("100"), "card", "paid", datetime(2026, 11, 19, 15, 45))


class OwnerSectionsUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.owner = issue_session(self, 1, "owner", "owner", None)
        self.service = Mock()

    def rooms(self):
        page = OwnerRoomsPage(self.owner, self.service)
        self.addCleanup(page.close)
        return page

    def payments(self, bookings=None):
        page = OwnerPaymentsPage(self.owner, self.service, bookings)
        self.addCleanup(page.close)
        return page

    def test_owner_navigation_uses_authorized_services_and_refreshes_both_pages(self):
        shell = OwnerDashboardWidget(self.owner)
        self.addCleanup(shell.close)
        self.assertIsInstance(shell._pages["rooms"], OwnerRoomsPage)
        self.assertIsInstance(shell._pages["payments"], OwnerPaymentsPage)
        reads = shell._pages["rooms"].service
        self.assertIsInstance(reads, OwnerWorkspaceService)
        self.assertIs(shell._pages["payments"].service, reads)
        with patch.object(reads, "list_rooms", return_value=((ROOM,), False)) as rooms:
            shell._show_section("rooms")
            rooms.assert_called_once_with(
                actor=self.owner, search="", status=None, sort_by="number", descending=False,
                page=0, category_matches=(),
            )
        with patch.object(reads, "list_payments", return_value=((PAYMENT,), False)) as payments:
            shell._show_section("payments")
            payments.assert_called_once_with(actor=self.owner, status=None, page=0)

    def test_rooms_support_filter_details_loading_and_no_cleaning_action(self):
        page = self.rooms()
        self.assertIsNone(page.cleaning_button)

        def load(**kwargs):
            self.assertEqual(page.message.text(), tr("owner_section_loading"))
            self.assertFalse(page.table.isEnabled())
            return (ROOM,), True

        self.service.list_rooms.side_effect = load
        page.reload()
        self.assertTrue(page.table.isEnabled())
        self.assertEqual(page.table.item(0, 0).text(), "202")
        page.status_filter.setCurrentIndex(page.status_filter.findData("cleaning"))
        self.assertEqual(self.service.list_rooms.call_args.kwargs["status"], "cleaning")
        page.table.selectRow(0)
        self.service.get_details.return_value = RoomDetails(ROOM, date(2026, 11, 18), "Description", ())
        with patch("ui.employee.rooms_page.RoomDetailsDialog") as dialog:
            page.open_details()
            dialog.return_value.exec.assert_called_once()
        self.service.get_details.assert_called_once_with(actor=self.owner, room_id=5)
        self.service.complete_cleaning.assert_not_called()

    def test_rooms_empty_error_and_revoked_access(self):
        page = self.rooms()
        self.service.list_rooms.return_value = ((), False)
        page.reload()
        self.assertEqual(page.message.text(), tr("room_empty"))
        self.service.list_rooms.side_effect = RoomDataError("private")
        page.reload()
        self.assertEqual(page.message.text(), tr("room_load_error"))
        self.assertTrue(page.table.isEnabled())
        revoked = Mock()
        page.access_revoked.connect(revoked)
        self.service.list_rooms.side_effect = AuthorizationError()
        page.reload()
        revoked.assert_called_once()

    def test_payment_filters_pagination_and_owner_booking_details_remain_read_only(self):
        booking_service = Mock()
        booking_service.get_booking_details.return_value = DETAILS
        page = self.payments(booking_service)

        def load(**kwargs):
            self.assertEqual(page.message.text(), tr("owner_section_loading"))
            self.assertFalse(page.table.isEnabled())
            return (PAYMENT,), True

        self.service.list_payments.side_effect = load
        page.reload()
        self.assertEqual(page.table.item(0, 0).text(), "81")
        self.assertEqual(page.table.item(0, 1).text(), "37")
        self.assertEqual(page.table.item(0, 3).text(), "100,00")
        self.assertEqual(page.table.item(0, 6).text(), "19.11.2026 15:45")
        page.next.click()
        self.assertEqual(self.service.list_payments.call_args.kwargs["page"], 1)
        page.status.setCurrentIndex(page.status.findData("paid"))
        self.assertEqual(self.service.list_payments.call_args.kwargs, {"actor": self.owner, "status": "paid", "page": 0})
        page.table.selectRow(0)
        with patch("ui.employee.payments_page.BookingDetailsDialog") as dialog:
            page.open_booking()
            self.assertIs(dialog.call_args.kwargs["actor"], self.owner)
            self.assertIs(dialog.call_args.kwargs["booking_service"], booking_service)
            dialog.return_value.exec.assert_called_once()
        booking_service.get_booking_details.assert_called_once_with(actor=self.owner, booking_id=37)
        details = BookingDetailsDialog(DETAILS, actor=self.owner)
        self.addCleanup(details.close)
        self.assertIsNone(details.payment_button)
        self.assertIsNone(details.check_in_button)
        self.assertIsNone(details.check_out_button)

    def test_payments_empty_database_error_and_revoked_access(self):
        page = self.payments()
        self.service.list_payments.return_value = ((), False)
        page.reload()
        self.assertEqual(page.message.text(), tr("payments_empty"))
        self.service.list_payments.side_effect = PaymentError("payment_error_load")
        page.reload()
        self.assertEqual(page.message.text(), tr("payment_error_load"))
        self.assertTrue(page.table.isEnabled())
        revoked = Mock()
        page.access_revoked.connect(revoked)
        self.service.list_payments.side_effect = AuthorizationError()
        page.reload()
        revoked.assert_called_once()

    def test_shell_forwards_access_revocation_from_new_sections(self):
        for section in ("rooms", "payments"):
            shell = OwnerDashboardWidget(self.owner)
            self.addCleanup(shell.close)
            revoked = Mock()
            shell.access_revoked.connect(revoked)
            shell._pages[section].access_revoked.emit()
            revoked.assert_called_once()
