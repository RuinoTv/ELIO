from dataclasses import replace
from datetime import date
from decimal import Decimal
import unittest
from unittest.mock import MagicMock, patch

import psycopg

from services import reservation_service as reservations
from services.auth_service import AuthService
from services.guest_service import GuestRegistration
from services.permissions import AuthorizationError, Permission, RECEPTION_PERMISSIONS, ROLE_PERMISSIONS
from tests.session_fixtures import issue_session


TODAY = date(2026, 11, 14)
STAY = reservations.ReservationStay(TODAY, date(2026, 11, 17), "Economy", 1, 0)
ROOM = (10, "101", "Economy", 1, 3, Decimal("23.45"), "available")
GUEST = GuestRegistration(" Test ", "Guest", date(1980, 1, 1), "+77001234567",
                          "lead@example.test", "document", "Kazakhstan", "Almaty")
ACTIVE = ("employee", 17, True, "Receptionist", "active", False, 0)
PARTY = (
    reservations.AdditionalOccupant(1, "adult", "Test", "Adult", TODAY.replace(year=2000)),
    reservations.AdditionalOccupant(2, "child", "Test", "Child", age_at_arrival=0),
)


class ReservationServiceTests(unittest.TestCase):
    def setUp(self):
        self.actor = self.issue()
        self.connection = MagicMock()
        self.connection.__enter__.return_value = self.connection
        self.cursor = self.connection.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.return_value = ACTIVE
        self.connect = MagicMock(return_value=self.connection)
        self.service = reservations.ReservationService(self.connect)
        self.draft = reservations.ReservationDraft(STAY, ROOM[0], guest_id=7)
        self.quote = reservations.ReservationQuote(STAY, ROOM[0], 3, ROOM[5], Decimal("70.35"))
        self.start_mock("lock_employee_for_account")
        self.schema = self.start_mock("lock_reservation_schema", True)
        self.start_mock("reservation_stay_date", TODAY)
        self.list_rooms = self.start_mock("list_reservation_rooms", [ROOM])
        self.room = self.start_mock("get_reservation_room", ROOM)
        self.overlap = self.start_mock("reservation_room_has_overlap", False)
        self.guest = self.start_mock("get_guest_details", (7,))
        self.checks = self.start_mock("reservation_guest_checks", (True, False, False, False))
        self.insert_guest = self.start_mock("insert_guest", 18)
        self.insert_booking = self.start_mock("insert_reservation", 21)
        self.insert_occupant = self.start_mock("insert_reservation_occupant")
        self.insert_preferences = self.start_mock("insert_reservation_preferences")

    def issue(self, **kwargs):
        return issue_session(self, 2, "reception", "employee", 17, **kwargs)

    def start_mock(self, name, result=None):
        return self.enterContext(patch.object(reservations, name, return_value=result))

    def confirm(self, draft=None, actor=None, quote=None):
        return self.service.confirm(actor=self.actor if actor is None else actor,
                                    draft=draft or self.draft, reviewed_quote=quote or self.quote)

    def test_search_and_quote_use_actual_data_without_inserting_guest(self):
        rooms = self.service.search_rooms(actor=self.actor, stay=STAY)
        self.assertEqual(rooms, (reservations.AvailableRoom(reservations.RoomSummary(*ROOM), self.quote),))
        self.list_rooms.assert_called_once_with(
            self.cursor, category="Economy", party_size=1, statuses=("available",),
            check_in=STAY.check_in, check_out=STAY.check_out,
        )
        self.assertEqual(self.service.calculate_quote(actor=self.actor, stay=STAY, room_id=10), self.quote)
        self.insert_guest.assert_not_called()
        self.insert_booking.assert_not_called()

    def test_invalid_search_inputs(self):
        for changes, code in (
            ({"check_in": TODAY.replace(day=13)}, "invalid_check_in"),
            ({"check_in": None}, "invalid_check_in"),
            ({"check_out": TODAY}, "invalid_check_out"),
            ({"adults": 0}, "invalid_party_size"),
            ({"adults": 6}, "invalid_party_size"),
            ({"category": "Suite"}, "invalid_category"),
            ({"children": 1}, "invalid_child_ages"),
            ({"children": 1, "child_ages": (-1,)}, "invalid_child_ages"),
            ({"children": 1, "child_ages": (18,)}, "invalid_child_ages"),
            ({"children": 1, "child_ages": (True,)}, "invalid_child_ages"),
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(
                reservations.ReservationValidationError, code
            ):
                self.service.search_rooms(actor=self.actor, stay=replace(STAY, **changes))
        self.list_rooms.assert_not_called()

    def test_capacity_and_operational_status_are_rechecked(self):
        with self.assertRaisesRegex(reservations.ReservationValidationError, "room_capacity_exceeded"):
            self.service.calculate_quote(actor=self.actor, stay=replace(STAY, adults=4), room_id=10)
        for status in ("maintenance", "occupied", "cleaning", "reserved"):
            with self.subTest(status=status), self.assertRaises(reservations.RoomUnavailableError):
                self.room.return_value = (*ROOM[:-1], status)
                self.confirm()
        self.insert_booking.assert_not_called()

    def test_occupants_must_match_reviewed_party(self):
        draft = replace(self.draft, stay=replace(STAY, adults=2, children=1, child_ages=(0,)),
                        occupants=PARTY)
        for occupants, code in (
            ((PARTY[0],), "occupant_count_mismatch"),
            ((replace(PARTY[0], birth_date=None), PARTY[1]), "invalid_adult_birth_date"),
            ((replace(PARTY[0], birth_date=TODAY), PARTY[1]), "invalid_adult_birth_date"),
            ((replace(PARTY[0], last_name=" "), PARTY[1]), "invalid_occupant_name"),
            ((PARTY[0], replace(PARTY[1], position=1)), "invalid_occupant_positions"),
            ((PARTY[0], replace(PARTY[1], position=3)), "invalid_occupant_positions"),
            ((PARTY[0], replace(PARTY[1], age_at_arrival=17)), "occupant_age_mismatch"),
        ):
            with self.subTest(code=code), self.assertRaisesRegex(reservations.ReservationValidationError, code):
                self.service.validate_draft(actor=self.actor, draft=replace(draft, occupants=occupants))
        self.service.validate_draft(actor=self.actor, draft=draft)
        self.insert_booking.assert_not_called()

    def test_guest_selection_is_exact(self):
        self.guest.return_value = None
        with self.assertRaisesRegex(reservations.ReservationValidationError, "guest_not_found"):
            self.confirm()
        self.guest.assert_called_once_with(self.cursor, 7)
        with self.assertRaisesRegex(reservations.ReservationValidationError, "invalid_guest_selection"):
            self.confirm(replace(self.draft, new_guest=GUEST))
        self.insert_guest.assert_not_called()

    def test_new_guest_validation_and_duplicate_detection(self):
        draft = replace(self.draft, guest_id=None, new_guest=GUEST)
        for flags, code in (
            ((False, False, False, False), "guest_error_birth_date"),
            ((True, True, False, False), "guest_error_duplicate_phone"),
            ((True, False, True, False), "guest_error_duplicate_email"),
            ((True, False, False, True), "guest_error_duplicate_document"),
        ):
            self.checks.return_value = flags
            with self.subTest(code=code), self.assertRaisesRegex(reservations.ReservationValidationError, code):
                self.confirm(draft)
        with self.assertRaisesRegex(reservations.ReservationValidationError, "guest_error_phone"):
            self.confirm(replace(draft, new_guest=replace(GUEST, phone="bad")))
        self.checks.return_value = (True, False, False, False)
        self.service.validate_draft(actor=self.actor, draft=draft)
        self.assertEqual(self.checks.call_args.kwargs["phone"], "+7 700 123 45 67")
        self.insert_guest.assert_not_called()

    def test_existing_guest_confirmation_commits_without_optional_writes(self):
        result = self.confirm()
        self.assertEqual(result, reservations.ReservationConfirmation(21, 7, self.quote))
        self.room.assert_called_once_with(self.cursor, 10, lock=True)
        self.assertIn("FOR SHARE OF u", self.cursor.execute.call_args.args[0])
        self.insert_guest.assert_not_called()
        self.insert_occupant.assert_not_called()
        self.insert_preferences.assert_not_called()
        self.connection.__exit__.assert_called_once_with(None, None, None)

    def test_successful_confirmation_with_occupants_and_preferences(self):
        stay = replace(STAY, adults=2, children=1, child_ages=(0,))
        prefs = reservations.ReservationPreferences("twin", " Near window ", False, " Cot ")
        draft = replace(self.draft, stay=stay, guest_id=None, new_guest=GUEST, occupants=PARTY,
                        preferences=prefs, special_requests=" Late arrival ")
        result = self.confirm(draft, quote=replace(self.quote, stay=stay))
        self.assertEqual(result.guest_id, 18)
        self.assertEqual(self.insert_booking.call_args.kwargs["special_requests"], "Late arrival")
        self.assertEqual([call.kwargs["position"] for call in self.insert_occupant.call_args_list], [1, 2])
        self.insert_preferences.assert_called_once_with(
            self.cursor, 21, bed_preference="twin", sleeping_arrangement="Near window",
            child_separate_sleeping_place=False, requested_services="Cot",
        )

    def test_quote_is_invalidated_by_rate_dates_room_or_occupancy(self):
        substitutions = (
            (self.draft, replace(self.quote, nightly_rate=Decimal("22.85"))),
            (self.draft, replace(self.quote, stay=replace(STAY, check_out=TODAY.replace(day=18)))),
            (self.draft, replace(self.quote, room_id=11)),
            (self.draft, replace(self.quote, stay=replace(STAY, adults=2))),
        )
        for draft, quote in substitutions:
            with self.assertRaises(reservations.QuoteReviewRequired) as error:
                self.confirm(draft, quote=quote)
            self.assertEqual(error.exception.current_quote, self.quote)
        self.insert_booking.assert_not_called()

    def test_room_becomes_unavailable_and_absent_migration_fails_closed(self):
        self.overlap.return_value = True
        with self.assertRaises(reservations.RoomUnavailableError):
            self.confirm()
        self.schema.return_value = False
        with self.assertRaisesRegex(reservations.ReservationDataError, "reservation_schema_unavailable"):
            self.confirm()
        self.insert_booking.assert_not_called()

    def test_invalid_preferences(self):
        for prefs in (reservations.ReservationPreferences("queen"),
                      reservations.ReservationPreferences(requested_services="x" * 1001),
                      reservations.ReservationPreferences(child_separate_sleeping_place=1)):
            with self.assertRaises(reservations.ReservationValidationError):
                self.confirm(replace(self.draft, preferences=prefs))
        self.insert_booking.assert_not_called()

    def test_database_exclusion_error_is_translated_after_rollback(self):
        self.insert_booking.side_effect = psycopg.errors.ExclusionViolation("private diagnostics")
        with self.assertRaisesRegex(reservations.RoomUnavailableError, "^room_unavailable$"):
            self.confirm()
        self.assertIs(self.connection.__exit__.call_args.args[0], psycopg.errors.ExclusionViolation)

    def test_forged_invalid_revoked_pending_and_unpermitted_sessions(self):
        revoked = self.issue()
        AuthService.logout(revoked)
        for actor in (object(), replace(self.actor), revoked, self.issue(pending=True)):
            with self.assertRaises(AuthorizationError):
                self.confirm(actor=actor)
        with patch.dict(ROLE_PERMISSIONS, employee=RECEPTION_PERMISSIONS - {Permission.CREATE_BOOKINGS}):
            with self.assertRaises(AuthorizationError):
                self.confirm()
        self.connect.assert_not_called()

    def test_database_rejects_stale_employee_and_account_claims(self):
        for state in (
            ("employee", 17, False, "Receptionist", "active", False, 0),
            ("employee", 17, True, "Receptionist", "on_leave", False, 0),
            ("employee", 17, True, "Manager", "active", False, 0),
            ("employee", 17, True, "Receptionist", "active", True, 0),
            ("employee", 17, True, "Receptionist", "active", False, 1),
        ):
            self.cursor.fetchone.return_value = state
            with self.subTest(state=state), self.assertRaises(AuthorizationError):
                self.confirm(actor=self.issue())
        self.insert_booking.assert_not_called()
