from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
import os
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QDate, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QPushButton

from localization import tr
from services.guest_service import GuestSummary
from services.reservation_service import (
    AvailableRoom, CalendarAvailability, QuoteReviewRequired, ReservationConfirmation, ReservationDataError,
    ReservationQuote, ReservationValidationError, RoomUnavailableError,
)
from services.room_service import RoomSummary
from tests.session_fixtures import issue_session
from ui.employee.reception_workspace import ReceptionWorkspace
from ui.employee.reservation_wizard import ReservationWizard
from ui.owner.bookings_page import BookingsPage
from ui.theme import apply_theme


GUEST = GuestSummary(7, "Алия", "Омарова", "+7 700 123 45 67", "guest@example.test", date(2026, 1, 1))
ROOM = RoomSummary(3, "103", "Economy", 1, 5, Decimal("15000"), "available")


class ReservationWizardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.actor = issue_session(self, 2, "reception", "employee", 17)
        self.service = Mock()
        self.guests = Mock()
        self.guests.list_guests.return_value = ((GUEST,), False)
        self.dialog = ReservationWizard(self.actor, service=self.service, guest_service=self.guests)
        self.addCleanup(self.dialog.close)
        self.service.search_rooms.side_effect = lambda *, stay, **_: (AvailableRoom(ROOM, self.quote(stay)),)
        self.service.calculate_quote.side_effect = lambda *, stay, **_: self.quote(stay)
        self.service.validate_draft.side_effect = lambda *, draft, **_: self.quote(draft.stay)
        self.today = QDate.currentDate().toPython()
        self.capacity = 5
        self.service.calendar_availability.side_effect = self.availability
        self.dialog.refresh_calendar()

    def availability(self, *, start, end, **_):
        return CalendarAvailability(self.today, self.capacity, {
            start + timedelta(days=offset): frozenset({ROOM.room_id})
            for offset in range((end - start).days) if start + timedelta(days=offset) >= self.today
        })

    def select_nights(self, nights=1):
        self.dialog.calendar.select_date(QDate.currentDate())
        self.dialog.calendar.select_date(QDate.currentDate().addDays(nights))

    @staticmethod
    def quote(stay):
        nights = (stay.check_out - stay.check_in).days
        return ReservationQuote(stay, ROOM.room_id, nights, ROOM.nightly_rate, ROOM.nightly_rate * nights)

    def choose_room(self):
        self.select_nights()
        self.dialog.next_button.click()
        self.assertEqual(self.dialog.stack.currentIndex(), 1)
        self.dialog.room_table.selectRow(0)
        self.dialog.next_button.click()
        self.assertEqual(self.dialog.stack.currentIndex(), 2)

    def choose_existing_guest(self):
        self.dialog.guest_table.selectRow(0)
        self.assertEqual(self.dialog.guest_table.item(0, 0).text(), "●")
        self.dialog.next_button.click()

    def reach_review(self):
        self.choose_room()
        self.dialog.special.setPlainText("Поздний заезд")
        self.choose_existing_guest()
        self.assertEqual(self.dialog.stack.currentIndex(), 4)
        self.assertEqual(self.dialog.progress.text(), tr("reservation_progress", step=4, total=4))
        draft = self.service.validate_draft.call_args.kwargs["draft"]
        self.assertEqual(draft.special_requests, "Поздний заезд")
        self.assertIsNone(draft.preferences.requested_services)

    def test_reception_bookings_button_opens_wizard_and_refreshes_after_success(self):
        with patch("ui.employee.reception_workspace.verify_reception_access"):
            workspace = ReceptionWorkspace(self.actor)
        self.addCleanup(workspace.close)
        page = workspace._pages["bookings"]
        self.assertIs(page._reservation_dialog, ReservationWizard)
        button = next(button for button in page.findChildren(QPushButton)
                      if button.text() == tr("reservation_create"))
        with patch.object(ReservationWizard, "exec", return_value=QDialog.DialogCode.Rejected) as modal:
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        modal.assert_called_once()
        owner = issue_session(self, 1, "owner", "owner", None)
        owner_page = BookingsPage(owner, reservation_dialog=ReservationWizard)
        self.addCleanup(owner_page.close)
        self.assertFalse(any(button.text() == tr("reservation_create") for button in owner_page.findChildren(QPushButton)))
        factory = Mock()
        factory.return_value.exec.return_value = QDialog.DialogCode.Accepted
        factory.return_value.confirmation.booking_id = 42
        with patch.object(page, "_reservation_dialog", factory), patch.object(page, "reload") as refresh:
            page.open_reservation()
        refresh.assert_called_once()
        self.assertEqual(page.reservation_notice.text(), tr("reservation_success", booking_id=42))

    def test_room_selection_and_quote_invalidation(self):
        self.select_nights()
        self.dialog.next_button.click()
        self.assertFalse(self.dialog.next_button.isEnabled())
        self.assertEqual(self.dialog.room_table.item(0, 0).text(), "○")
        self.service.calculate_quote.assert_not_called()
        self.dialog.room_table.selectRow(0)
        self.assertEqual(self.dialog.room_table.item(0, 0).text(), "●")
        self.assertTrue(self.dialog.next_button.isEnabled())
        self.dialog.next_button.click()
        self.assertIsNotNone(self.dialog.quote)
        self.dialog.back()
        self.dialog.back()
        self.dialog.next_button.click()
        self.assertEqual(self.dialog.room_table.item(0, 0).text(), "●")
        self.dialog.back()
        self.select_nights(2)
        self.assertIsNone(self.dialog.quote)
        self.assertIsNone(self.dialog.selected_room)
        self.assertEqual(self.dialog.room_table.rowCount(), 0)
        self.dialog.next_button.click()
        self.assertEqual(self.service.search_rooms.call_count, 3)
        self.assertEqual(self.dialog.room_table.selectionModel().selectedRows(), [])
        self.assertFalse(self.dialog.next_button.isEnabled())

    def test_stay_validation_preserves_dynamic_child_ages(self):
        self.dialog.children.setValue(2)
        self.dialog.child_ages[0].setValue(8)
        self.dialog.child_ages[1].setValue(17)
        self.dialog.children.setValue(1)
        self.assertEqual([field.value() for field in self.dialog.child_ages], [8])
        self.service.search_rooms.side_effect = ReservationValidationError("invalid_check_out")
        self.select_nights()
        self.dialog.next_button.click()
        self.assertEqual(self.dialog.stack.currentIndex(), 0)
        self.assertEqual(self.dialog.message.text(), tr("invalid_check_out"))
        self.assertEqual(self.dialog.child_ages[0].value(), 8)

    def test_calendar_rejects_blocked_nights_and_allows_checkout_on_blocked_boundary(self):
        calendar = self.dialog.calendar
        day = QDate.currentDate()
        calendar.nights.update({
            self.today: frozenset({1, 2}),
            self.today + timedelta(days=1): frozenset({1}),
            self.today + timedelta(days=2): frozenset(),
        })
        self.assertEqual([calendar.cell_state(day.addDays(i).toPython()) for i in range(3)],
                         ["available", "limited", "unavailable"])
        calendar.select_date(day.addDays(-1))
        calendar.select_date(day.addDays(2))
        self.assertIsNone(calendar.arrival)
        calendar.select_date(day)
        calendar.select_date(day.addDays(3))
        self.assertIsNone(calendar.departure)
        calendar.select_date(day.addDays(2))
        self.assertEqual(calendar.departure, day.addDays(2).toPython())
        self.assertEqual([calendar.range_state(day.addDays(i).toPython()) for i in range(3)],
                         ["endpoint", "interior", "endpoint"])
        calendar.showNextMonth()
        self.assertEqual(calendar.range_state(day.addDays(1).toPython()), "interior")
        calendar.reset()
        self.assertIsNone(calendar.range_state(self.today))
        self.assertFalse(self.dialog.next_button.isEnabled())

    def test_calendar_requires_same_room_across_all_nights(self):
        self.dialog.calendar.nights.update({
            self.today: frozenset({1}), self.today + timedelta(days=1): frozenset({2}),
        })
        self.select_nights(2)
        self.assertIsNone(self.dialog.calendar.departure)
        self.assertFalse(self.dialog.next_button.isEnabled())

    def test_capacity_constrains_counters_and_refreshes_availability(self):
        self.capacity = 4
        self.dialog.category.setCurrentIndex(1)
        self.dialog.adults.setValue(2)
        self.dialog.children.setValue(3)
        self.assertEqual(self.dialog.children.value(), 2)
        self.assertEqual(self.dialog.adults.maximum(), 2)
        self.assertEqual(self.service.calendar_availability.call_args.kwargs["party_size"], 4)
        self.assertIn("4", self.dialog.capacity_note.text())

    def test_companion_buttons_match_party_and_progress(self):
        for adults, children in ((2, 0), (1, 2), (3, 1)):
            with self.subTest(adults=adults, children=children):
                self.dialog.children.setValue(0)
                self.dialog.adults.setValue(adults)
                self.dialog.children.setValue(children)
                self.dialog._show_step(3)
                self.assertEqual(self.dialog.add_buttons["adult"].isHidden(), adults == 1)
                self.assertEqual(self.dialog.add_buttons["child"].isHidden(), children == 0)
                self.assertEqual(self.dialog.progress.text(), tr("reservation_progress", step=4, total=5))
                self.dialog._show_step(0)

    def test_companions_can_be_added_removed_and_retained(self):
        self.dialog.adults.setValue(2)
        self.dialog.children.setValue(1)
        self.dialog.child_ages[0].setValue(4)
        self.choose_room()
        self.choose_existing_guest()
        self.dialog.add_occupant("adult")
        self.dialog.add_occupant("child")
        self.dialog.add_occupant("adult")
        self.assertEqual(len(self.dialog.occupants), 2)
        self.assertFalse(self.dialog.add_buttons["adult"].isEnabled())
        adult, child = self.dialog.occupants
        self.dialog.next_button.click()
        self.assertEqual(self.dialog.message.text(), tr("guest_error_date_format"))
        adult.first_name.setText("Алексей")
        adult.last_name.setText("Омаров")
        adult.birth_date.setText("01.01.1980")
        child.first_name.setText("Айша")
        child.age.setValue(4)
        self.dialog.remove_occupant(child)
        self.dialog.next_button.click()
        self.assertEqual(self.dialog.message.text(), tr("occupant_count_mismatch"))
        self.dialog.back()
        self.assertEqual(self.dialog.selected_guest.guest_id, GUEST.guest_id)
        self.dialog.next_button.click()
        self.assertEqual(adult.first_name.text(), "Алексей")

    def test_new_guest_is_validated_and_held_in_memory(self):
        self.choose_room()
        self.dialog.guest_mode.setCurrentIndex(1)
        self.assertFalse(self.dialog.next_button.isEnabled())
        self.assertEqual(self.dialog.guest_validation.text(), tr("guest_error_required"))
        values = ("Алия", "Омарова", "01.01.1990", "+77001234567", "guest@example.test",
                  "document", "Казахстан", "Алматы")
        for field, value in zip(self.dialog.guest_form.fields.values(), values, strict=True):
            field.setText(value)
        self.assertTrue(self.dialog.next_button.isEnabled())
        self.dialog.next_button.click()
        draft = self.service.validate_draft.call_args.kwargs["draft"]
        self.assertIsNone(draft.guest_id)
        self.assertEqual(draft.new_guest.first_name, "Алия")
        self.guests.register.assert_not_called()
        self.service.confirm.assert_not_called()

    def test_room_conflict_preserves_guest_and_requests(self):
        self.reach_review()
        self.service.confirm.side_effect = RoomUnavailableError()
        self.dialog.next_button.click()
        self.assertEqual(self.dialog.stack.currentIndex(), 1)
        self.assertEqual(self.dialog.message.text(), tr("room_unavailable"))
        self.assertIsNone(self.dialog.selected_room)
        self.assertEqual(self.dialog.special.toPlainText(), "Поздний заезд")
        self.assertEqual(self.dialog.selected_guest.guest_id, 7)
        self.assertEqual(self.service.search_rooms.call_count, 2)

    def test_quote_change_requires_a_second_click_and_success_is_returned(self):
        self.reach_review()
        new_quote = replace(self.dialog.quote, total=Decimal("16000"), nightly_rate=Decimal("16000"))
        confirmed = ReservationConfirmation(42, 7, new_quote)
        self.service.confirm.side_effect = [QuoteReviewRequired(new_quote), confirmed]
        self.dialog.next_button.click()
        self.assertEqual(self.dialog.stack.currentIndex(), 4)
        self.assertIsNone(self.dialog.confirmation)
        self.assertEqual(self.dialog.message.text(), tr("quote_review_required"))
        self.dialog.next_button.click()
        self.dialog.advance()
        self.assertEqual(self.dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(self.dialog.confirmation, confirmed)
        self.assertEqual(self.service.confirm.call_args.kwargs["reviewed_quote"], new_quote)
        self.assertEqual(self.service.confirm.call_args.kwargs["draft"].guest_id, 7)
        self.assertEqual(self.service.confirm.call_count, 2)

    def test_missing_migration_stays_on_review_with_a_clear_error(self):
        self.reach_review()
        self.service.confirm.side_effect = ReservationDataError("reservation_schema_unavailable")
        self.dialog.next_button.click()
        self.assertEqual(self.dialog.stack.currentIndex(), 4)
        self.assertIsNone(self.dialog.confirmation)
        self.assertEqual(self.dialog.message.text(), tr("reservation_schema_unavailable"))
        self.assertTrue(self.dialog.next_button.isEnabled())

    def test_themed_review_fits_a_desktop_dialog(self):
        stylesheet = self.app.styleSheet()
        self.addCleanup(self.app.setStyleSheet, stylesheet)
        apply_theme(self.app)
        self.dialog.resize(890, 680)
        self.dialog.show()
        self.reach_review()
        self.app.processEvents()
        self.assertEqual(self.dialog.width(), 890)
        self.assertTrue(self.dialog.progress.isVisible())
        self.assertTrue(self.dialog.next_button.isVisible())
        self.assertEqual(self.dialog.stack.currentWidget().horizontalScrollBar().maximum(), 0)
