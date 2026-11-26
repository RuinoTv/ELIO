"""Live RU/KK UI checks with actual widgets, issued sessions, and zero database access."""

from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
import gc
import os
import unittest
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from localization import current_language, display_value, manager, set_language, tr
from services.booking_service import BookingPayment
from services.guest_service import GuestError, GuestSummary
from services.room_service import RoomBooking, RoomDetails, RoomSummary
from tests.session_fixtures import issue_session
from tests.test_booking_actions_ui import DETAILS
from tests.test_owner_cleaning import CHOICES as CLEANING_CHOICES, TASK
from tests.test_owner_shifts import CHOICES as SHIFT_CHOICES, ROW
from ui.employee.guest_registration import GuestRegistrationDialog
from ui.employee.reception_workspace import ReceptionWorkspace
from ui.employee.rooms_page import RoomDetailsDialog
from ui.login.login_window import LoginWindow
from ui.owner.bookings_page import BookingDetailsDialog
from ui.owner.cleaning_page import CleaningEditDialog, CleaningTaskDialog
from ui.owner.owner_dashboard import OwnerDashboardWidget
from ui.owner.shifts_page import ShiftEditDialog
from ui.employee.reservation_wizard import ReservationWizard
from services.reservation_service import AvailableRoom, CalendarAvailability, ReservationQuote
from tests.test_reservation_wizard import ROOM as WIZARD_ROOM


class BilingualUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(patch("psycopg.connect", side_effect=AssertionError("UI test attempted a database connection")))
        self._saved_preference = manager.settings.value("interface/language", None)
        self.addCleanup(self.restore_language)
        set_language("ru", persist=False)
        self.owner = issue_session(self, 1, "owner", "owner", None)
        self.reception = issue_session(self, 2, "reception", "employee", 17)

    def restore_language(self):
        set_language("ru", persist=False)
        if self._saved_preference is None:
            manager.settings.remove("interface/language")
        else:
            manager.settings.setValue("interface/language", self._saved_preference)
        manager.settings.sync()

    def keep(self, widget):
        self.addCleanup(widget.close)
        return widget

    def switch(self, language):
        set_language(language, persist=False)
        self.app.processEvents()

    def assert_label(self, widget, key, **values):
        self.assertIn(str(tr(key, **values)), [label.text() for label in widget.findChildren(QLabel)])

    def test_login_selector_updates_labels_errors_and_preserves_credentials(self):
        auth = Mock()
        login = self.keep(LoginWindow(auth))
        login.show()
        login.username_input.setText("presentation-owner")
        login.password_input.setText("retained-secret")
        login.error_label.setText(tr("session_access_revoked"))
        russian_sign_in = login.sign_in_button.text()
        self.assertEqual(login.language_selector.count(), 2)
        login.language_selector.setCurrentIndex(login.language_selector.findData("kk"))
        self.app.processEvents()
        self.assertEqual(current_language(), "kk")
        self.assertEqual(login.sign_in_button.text(), tr("sign_in"))
        self.assertNotEqual(login.sign_in_button.text(), russian_sign_in)
        self.assertEqual(login.error_label.text(), tr("session_access_revoked"))
        self.assertEqual(login.username_input.text(), "presentation-owner")
        self.assertEqual(login.password_input.text(), "retained-secret")
        self.assertEqual(login.password_input.placeholderText(), tr("password_placeholder"))
        auth.authenticate.assert_not_called()

    def test_open_login_and_owner_selectors_stay_synchronized(self):
        login = self.keep(LoginWindow(Mock()))
        shell = self.keep(OwnerDashboardWidget(self.owner))
        self.switch("kk")
        self.assertEqual(login.language_selector.currentData(), "kk")
        self.assertEqual(shell.language_selector.currentData(), "kk")
        login.language_selector.setCurrentIndex(login.language_selector.findData("ru"))
        self.assertEqual(shell.language_selector.currentData(), "ru")

    def test_owner_current_guests_page_updates_without_recreation_or_reload(self):
        shell = self.keep(OwnerDashboardWidget(self.owner))
        page = shell._pages["guests"]
        service = Mock()
        guest = GuestSummary(7, "Алия", "Омарова", "+7 700 123 45 67", "guest@example.test", date(2026, 1, 1))
        service.list_guests.return_value = ((guest,), True)
        page.service = service
        shell._show_section("guests")
        shell.show()
        page.search.setText("retained search")
        page.table.selectRow(0)
        original_pages = dict(shell._pages)
        original_header = page.table.horizontalHeaderItem(1).text()
        gc.collect()
        shell.language_selector.setCurrentIndex(shell.language_selector.findData("kk"))
        self.app.processEvents()
        self.assertEqual(shell._pages, original_pages)
        self.assertIs(shell.page_stack.currentWidget(), page)
        self.assertEqual(page.search.text(), "retained search")
        self.assertEqual(page.table.currentRow(), 0)
        self.assertEqual(page.table.item(0, 1).text(), guest.full_name)
        self.assertEqual(page.table.horizontalHeaderItem(1).text(), tr("guest_name"))
        self.assertNotEqual(page.table.horizontalHeaderItem(1).text(), original_header)
        self.assertEqual(shell.section_title.text(), tr("nav_guests"))
        for section, key in shell._SECTIONS:
            self.assertEqual(shell._nav_buttons[section].text(), tr(key))
        self.assertFalse(any(button.text() == tr("guest_register") for button in page.findChildren(QPushButton)))
        service.list_guests.assert_called_once()

    def test_reception_room_statuses_search_and_selection_survive_switch(self):
        with patch("ui.employee.reception_workspace.verify_reception_access"):
            shell = self.keep(ReceptionWorkspace(self.reception))
        page = shell._pages["rooms"]
        room = RoomSummary(5, "202", "Business", 2, 2, Decimal("10000"), "reserved")
        service = Mock()
        service.list_rooms.return_value = ((room,), False)
        page.service = service
        shell._show_section("rooms")
        shell.show()
        page.status_filter.setCurrentIndex(page.status_filter.findData("reserved"))
        page.search.setText("202")
        page.table.selectRow(0)
        calls_before = service.list_rooms.call_count
        original_page = page
        self.switch("kk")
        self.assertIs(shell.page_stack.currentWidget(), original_page)
        self.assertEqual(page.search.text(), "202")
        self.assertEqual(page.status_filter.currentData(), "reserved")
        self.assertEqual(page.table.currentRow(), 0)
        self.assertEqual(page.table.item(0, 5).text(), tr("room_status_reserved"))
        self.assertEqual(page.table.item(0, 1).text(), tr("room_category_business"))
        self.assertEqual(page.status_filter.itemText(page.status_filter.findData("reserved")), tr("room_status_reserved"))
        self.assertEqual(page.table.horizontalHeaderItem(0).text(), tr("room_number"))
        self.assertEqual(service.list_rooms.call_count, calls_before)
        for section, key in shell._SECTIONS:
            self.assertEqual(shell._nav_buttons[section].text(), tr(key))

    def test_registration_dialog_error_and_typed_fields_update_in_place(self):
        dialog = self.keep(GuestRegistrationDialog(self.reception, Mock()))
        dialog.show()
        dialog.fields["first_name"].setText("Алия")
        dialog.fields["document_number"].setText("private-entered-document")
        dialog.submit()
        self.assertEqual(dialog.error.text(), tr("guest_error_required"))
        self.switch("kk")
        self.assertEqual(dialog.windowTitle(), tr("guest_register"))
        self.assertEqual(dialog.submit_button.text(), tr("guest_register_submit"))
        self.assertEqual(dialog.error.text(), tr("guest_error_required"))
        self.assert_label(dialog, "guest_document")
        self.assertEqual(dialog.fields["first_name"].text(), "Алия")
        self.assertEqual(dialog.fields["document_number"].text(), "private-entered-document")

    def test_open_booking_details_translates_payment_headers_rows_and_status(self):
        payment = BookingPayment(3, datetime(2026, 11, 19, 12), Decimal("10"), "card", "paid", None)
        dialog = self.keep(BookingDetailsDialog(replace(DETAILS, payments=(payment,)), actor=self.owner))
        dialog.show()
        original_row = dialog.payments_table.item(0, 2)
        self.switch("kk")
        self.assertEqual(dialog.windowTitle(), tr("booking_details_title", booking_id=37))
        self.assertEqual(dialog.status_value.text(), tr("status_reserved"))
        self.assertEqual(dialog.payments_table.horizontalHeaderItem(2).text(), tr("payment_method"))
        self.assertEqual(dialog.payments_table.item(0, 2).text(), tr("payment_card"))
        self.assertEqual(dialog.payments_table.item(0, 3).text(), tr("payment_paid"))
        self.assertIs(dialog.payments_table.item(0, 2), original_row)

    def test_room_card_translates_history_and_retains_room_data(self):
        room = RoomSummary(5, "202", "Business", 2, 2, Decimal("10000"), "reserved")
        details = RoomDetails(room, None, "Stored description stays unchanged", (
            RoomBooking(37, date(2026, 11, 19), date(2026, 11, 20), "cancelled"),
        ))
        dialog = self.keep(RoomDetailsDialog(details))
        dialog.show()
        from PySide6.QtWidgets import QTableWidget
        table = dialog.findChild(QTableWidget)
        self.switch("kk")
        self.assertEqual(dialog.windowTitle(), tr("room_details_title", number="202"))
        self.assert_label(dialog, "room_details_title", number="202")
        self.assert_label(dialog, "room_category_business")
        self.assertEqual(table.horizontalHeaderItem(3).text(), tr("booking_status"))
        self.assertEqual(table.item(0, 3).text(), tr("status_cancelled"))

    def test_cleaning_forms_and_details_translate_without_changing_assignment(self):
        form = self.keep(CleaningEditDialog(self.owner, Mock(), CLEANING_CHOICES))
        details = self.keep(CleaningTaskDialog(TASK))
        form.notes.setPlainText("Original operator notes")
        form.kind.setCurrentIndex(form.kind.findData("checkout"))
        employee_id, room_id = form.employee.currentData(), form.room.currentData()
        form.show()
        details.show()
        self.switch("kk")
        self.assertEqual(form.windowTitle(), tr("owner_cleaning_create"))
        self.assertEqual(form.kind.currentData(), "checkout")
        self.assertEqual(form.kind.currentText(), tr("owner_cleaning_type_checkout"))
        self.assertEqual(form.employee.currentData(), employee_id)
        self.assertEqual(form.room.currentData(), room_id)
        self.assertEqual(form.room.currentText(), tr("label_separator", left="103", right=tr("room_status_cleaning")))
        self.assertEqual(form.notes.toPlainText(), "Original operator notes")
        self.assert_label(details, "owner_cleaning_status_scheduled")
        self.assert_label(details, "owner_cleaning_type_regular")

    def test_shift_form_localizes_positions_and_areas_but_preserves_internal_values(self):
        dialog = self.keep(ShiftEditDialog(self.owner, Mock(), SHIFT_CHOICES, shift=ROW))
        dialog.show()
        self.switch("kk")
        self.assertEqual(dialog.employee.currentData(), 12)
        self.assertEqual(dialog.area.currentData(), "Rooms / Housekeeping")
        self.assertEqual(dialog.area.currentText(), display_value("Rooms / Housekeeping"))
        self.assertEqual(dialog.employee.currentText(), tr("employee_choice", name="Test Employee", position=display_value("Housekeeper")))
        self.assertEqual(dialog.kind.currentData(), "night")
        self.assertEqual(dialog.kind.currentText(), tr("shift_type_night"))
        self.assertEqual(dialog.windowTitle(), tr("shift_edit"))
        self.assert_label(dialog, "shift_edit")
        self.assertEqual(dialog.notes.toPlainText(), "note")

    def test_repeated_language_switch_does_not_duplicate_registration_signal(self):
        service = Mock()
        service.register.return_value = 7
        dialog = self.keep(GuestRegistrationDialog(self.reception, service))
        values = ("Алия", "Омарова", "01.01.1990", "+77001234567", "guest@example.test", "document", "Казахстан", "Алматы")
        for field, value in zip(dialog.fields.values(), values, strict=True):
            field.setText(value)
        for language in ("kk", "ru", "kk", "ru", "kk"):
            self.switch(language)
        dialog.submit_button.click()
        service.register.assert_called_once()
        self.assertEqual(service.register.call_args.kwargs["guest"].first_name, "Алия")

    def test_reservation_wizard_keeps_dates_room_selection_and_translates_tooltips(self):
        from PySide6.QtCore import QDate
        service = Mock()
        today = QDate.currentDate().toPython()
        service.calendar_availability.side_effect = lambda *, start, end, **_: CalendarAvailability(
            today, 5, {start + timedelta(days=index): frozenset({WIZARD_ROOM.room_id})
                       for index in range((end - start).days) if start + timedelta(days=index) >= today},
        )

        def quote(*, stay, **_):
            nights = (stay.check_out - stay.check_in).days
            return ReservationQuote(stay, WIZARD_ROOM.room_id, nights, WIZARD_ROOM.nightly_rate,
                                    WIZARD_ROOM.nightly_rate * nights)

        service.calculate_quote.side_effect = quote
        service.search_rooms.side_effect = lambda *, stay, **_: (AvailableRoom(WIZARD_ROOM, quote(stay=stay)),)
        dialog = self.keep(ReservationWizard(self.reception, service=service, guest_service=Mock()))
        dialog.show()
        self.app.processEvents()
        dialog.calendar.select_date(QDate.currentDate())
        dialog.calendar.select_date(QDate.currentDate().addDays(1))
        dialog.next_button.click()
        self.assertEqual(dialog.stack.currentIndex(), 1)
        dialog.room_table.selectRow(0)
        selected = dialog.selected_room
        dates = dialog.calendar.arrival, dialog.calendar.departure
        calls_before = service.mock_calls[:]
        self.switch("kk")
        self.assertEqual((dialog.calendar.arrival, dialog.calendar.departure), dates)
        self.assertIs(dialog.selected_room, selected)
        self.assertEqual(dialog.room_table.currentRow(), 0)
        self.assertEqual(dialog.room_table.item(0, 2).text(), tr("room_category_economy"))
        self.assertIn(tr("room_category_economy"), dialog.room_table.item(0, 2).toolTip())
        self.assertEqual(dialog.heading.text(), tr("reservation_step_room"))
        self.assertEqual(dialog.calendar.locale().language().name, "Kazakh")
        self.assertEqual(service.mock_calls, calls_before)

    def test_every_owner_page_existing_headings_update(self):
        shell = self.keep(OwnerDashboardWidget(self.owner))
        headings = {
            "dashboard": "dashboard_title", "bookings": "bookings_title", "rooms": "room_directory",
            "guests": "guest_directory", "payments": "nav_payments", "employees": "employee_accounts_title",
            "reports": "nav_reports", "cleaning": "owner_cleaning_title", "shifts": "shift_title", "settings": "nav_settings",
        }
        page_ids = {key: id(page) for key, page in shell._pages.items()}
        self.switch("kk")
        for section, key in headings.items():
            with self.subTest(section=section):
                self.assert_label(shell._pages[section], key)
                self.assertEqual(id(shell._pages[section]), page_ids[section])

