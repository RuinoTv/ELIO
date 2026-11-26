"""Guard localization keys used by the Owner Bookings page."""

from __future__ import annotations

import unittest

from localization.ru import TEXT


BOOKINGS_LOCALIZATION_KEYS = (
    "bookings_title",
    "bookings_subtitle",
    "booking_search_placeholder",
    "search",
    "booking_status_all",
    "refresh",
    "booking_open_details",
    "booking_id",
    "booking_guest",
    "booking_room",
    "booking_check_in",
    "booking_check_out",
    "booking_total_price",
    "booking_status",
    "bookings_empty",
    "bookings_load_error",
    "booking_details_title",
    "booking_details_error",
    "booking_not_found",
    "booking_no_payments",
    "booking_created",
    "guest_phone",
    "guest_email",
    "room_details",
    "room_nightly_rate",
    "room_category_economy",
    "room_category_business",
    "room_category_luxury",
    "booking_party",
    "booking_party_value",
    "booking_special_wishes",
    "booking_payments",
    "payment_date",
    "payment_amount",
    "payment_method",
    "payment_status",
    "payment_transaction",
    "payment_cash",
    "payment_card",
    "payment_online",
    "payment_pending",
    "payment_paid",
    "payment_refunded",
    "payment_unknown",
    "close",
    "status_reserved",
    "status_checked_in",
    "status_checked_out",
    "status_cancelled",
)


class BookingsLocalizationTests(unittest.TestCase):
    def test_every_bookings_ui_key_has_a_russian_translation(self) -> None:
        missing = sorted(set(BOOKINGS_LOCALIZATION_KEYS) - TEXT.keys())
        self.assertEqual(missing, [])

    def test_formatted_bookings_strings_have_expected_placeholders(self) -> None:
        self.assertEqual(
            TEXT["booking_details_title"].format(booking_id=123),
            "Бронирование № 123",
        )
        self.assertEqual(
            TEXT["booking_party_value"].format(adults=2, children=1),
            "Взрослые: 2; дети: 1",
        )
        self.assertIn(
            "№ 304",
            TEXT["room_details"].format(room="304", category="Бизнес", floor=3, capacity=2),
        )


if __name__ == "__main__":
    unittest.main()
