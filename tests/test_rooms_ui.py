from datetime import date
from decimal import Decimal
import os
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QTableWidget, QTextBrowser

from localization import tr
from main import ApplicationController
from services.permissions import AuthorizationError
from services.room_service import BOOKING_LIMIT, RoomBooking, RoomDetails, RoomSummary
from tests.session_fixtures import empty_reception_overview, issue_session
from ui.employee.rooms_page import RoomDetailsDialog, RoomsPage
from ui.theme import apply_theme


class RoomsUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication.instance() or QApplication([])

    def test_search_status_sort_paging_and_details(self):
        actor = issue_session(self, 2, "reception", "employee", 17)
        service = Mock()
        room = RoomSummary(5, "202", "Business", 2, 2, Decimal("10000.00"), "reserved")
        service.list_rooms.return_value = ((room,), True)
        service.get_details.return_value = RoomDetails(room, None, None, ())
        page = RoomsPage(actor, service)
        page.search.setText(tr("room_category_business"))
        page.status_filter.setCurrentIndex(page.status_filter.findData("reserved"))
        self.assertEqual(service.list_rooms.call_args.kwargs["category_matches"], ("Business",))
        self.assertEqual(service.list_rooms.call_args.kwargs["status"], "reserved")
        page._sort_from_header(4)
        page._sort_from_header(4)
        page.next.click()
        self.assertEqual(service.list_rooms.call_args.kwargs["page"], 1)
        self.assertEqual(service.list_rooms.call_args.kwargs["sort_by"], "price")
        self.assertTrue(service.list_rooms.call_args.kwargs["descending"])
        self.assertEqual(page.table.horizontalHeader().sortIndicatorOrder(), Qt.SortOrder.DescendingOrder)
        page.table.selectRow(0)
        with patch("ui.employee.rooms_page.RoomDetailsDialog") as dialog:
            page.open_details()
            dialog.return_value.exec.assert_called_once()
        service.get_details.assert_called_once_with(actor=actor, room_id=5)

    def test_rooms_navigation_revocation_returns_to_login(self):
        actor = issue_session(self, 2, "reception", "employee", 17)
        controller = ApplicationController(self.app)
        self.addCleanup(controller.login_window.close)
        with (
            patch("ui.employee.reception_workspace.verify_reception_access"),
            patch("services.reception_dashboard_service.ReceptionDashboardService.load",
                  return_value=empty_reception_overview()),
        ):
            controller._on_authenticated(actor)
        shell = controller.panel_window.centralWidget()
        with patch("services.room_service.RoomService.list_rooms", side_effect=AuthorizationError):
            shell._show_section("rooms")
        self.assertIsNone(controller.panel_window)
        self.assertIsNone(controller.authenticated_user)
        self.assertEqual(controller.login_window.error_label.text(), tr("session_access_revoked"))

    def room_details_dialog(self, *, booking_count=BOOKING_LIMIT, description=None):
        stylesheet = self.app.styleSheet()
        self.addCleanup(self.app.setStyleSheet, stylesheet)
        apply_theme(self.app)
        room = RoomSummary(5, "202", "Business", 2, 2, Decimal("10000.00"), "reserved")
        bookings = tuple(
            RoomBooking(index, date(2026, 1, 4), date(2026, 1, 6), "reserved")
            for index in range(1, booking_count + 1)
        )
        dialog = RoomDetailsDialog(RoomDetails(room, date(2026, 1, 1), description, bookings))
        self.addCleanup(dialog.close)
        dialog.show()
        self.app.processEvents()
        return dialog

    def test_room_card_with_description_shows_four_rows_and_scrolls_to_last_booking(self):
        description = "Номер с рабочим столом и видом на город. " * 20
        dialog = self.room_details_dialog(description=description)
        self.assertEqual((dialog.width(), dialog.height()), (780, 560))
        title = tr("room_related_bookings", count=BOOKING_LIMIT)
        self.assertTrue(any(label.text() == title for label in dialog.findChildren(QLabel)))
        table = dialog.findChild(QTableWidget)
        self.assertEqual(table.rowCount(), BOOKING_LIMIT)
        self.assertEqual(
            [table.horizontalHeaderItem(column).text() for column in range(table.columnCount())],
            [tr(key) for key in ("booking_id", "booking_check_in", "booking_check_out", "booking_status")],
        )
        self.assertGreaterEqual(table.viewport().height(), 4 * table.rowHeight(0))
        self.assertTrue(table.verticalScrollBar().isVisible())
        last = table.item(BOOKING_LIMIT - 1, 0)
        table.scrollToBottom()
        self.app.processEvents()
        self.assertEqual(table.verticalScrollBar().value(), table.verticalScrollBar().maximum())
        self.assertTrue(table.viewport().rect().contains(table.visualItemRect(last)))

        original_height = table.viewport().height()
        dialog.resize(900, 700)
        self.app.processEvents()
        self.assertGreaterEqual(table.viewport().height(), original_height + 100)
        dialog.resize(650, 480)
        self.app.processEvents()
        self.assertGreaterEqual(table.viewport().height(), 4 * table.rowHeight(0))
        for label in dialog.findChildren(QLabel):
            self.assertTrue(label.isVisible())
            self.assertTrue(dialog.rect().contains(label.geometry()))
        browser = dialog.findChild(QTextBrowser)
        self.assertTrue(browser.isVisible())
        self.assertEqual(browser.toPlainText(), description)
        browser.verticalScrollBar().setValue(browser.verticalScrollBar().maximum())
        self.assertGreater(browser.verticalScrollBar().value(), 0)
        close = next(button for button in dialog.findChildren(QPushButton) if button.text() == tr("close"))
        self.assertTrue(dialog.rect().contains(close.geometry()))
        close.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_room_card_without_description_shows_at_least_five_history_rows(self):
        dialog = self.room_details_dialog()
        table = dialog.findChild(QTableWidget)
        self.assertEqual((dialog.width(), dialog.height()), (780, 560))
        self.assertGreaterEqual(table.viewport().height(), 5 * table.rowHeight(0))
        self.assertIsNone(dialog.findChild(QTextBrowser))

    def test_room_card_without_bookings_has_accessible_empty_state(self):
        dialog = self.room_details_dialog(booking_count=0, description="Описание номера.")
        self.assertIsNone(dialog.findChild(QTableWidget))
        empty = next(label for label in dialog.findChildren(QLabel) if label.text() == tr("room_no_bookings"))
        self.assertTrue(empty.isVisible())
        self.assertTrue(dialog.rect().contains(empty.geometry()))
        self.assertEqual(dialog.findChild(QTextBrowser).toPlainText(), "Описание номера.")
        close = next(button for button in dialog.findChildren(QPushButton) if button.text() == tr("close"))
        close.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
