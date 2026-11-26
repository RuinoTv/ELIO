"""Authorized Reception payment registration using the existing PostgreSQL schema."""

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from datetime import datetime

import psycopg

from database.connection import get_connection
from database.queries import (
    get_booking_payment_totals, get_payment_booking_total, insert_booking_payment,
    list_payment_rows, lock_employee_for_account,
)
from services.permissions import Permission, require_permissions
from services.reception_service import require_reception_session
from services.sessions import AuthenticatedUser


PAYMENT_METHODS = ("cash", "card", "online")
PAYMENT_STATUSES = ("pending", "paid", "refunded")
PAYMENT_PAGE_SIZE = 30


class PaymentError(Exception):
    """A safe localization key without database diagnostics or personal information."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class PaymentBalance:
    total: Decimal
    paid: Decimal
    remaining: Decimal | None


@dataclass(frozen=True, slots=True)
class PaymentSummary:
    payment_id: int
    booking_id: int
    first_name: str
    last_name: str
    amount: Decimal
    method: str
    status: str
    payment_date: datetime


def _amount(value) -> Decimal:
    if type(value) not in (str, int, Decimal):
        raise PaymentError("payment_error_amount")
    try:
        if isinstance(value, str):
            if len(value) > 64:
                raise PaymentError("payment_error_amount")
            value = value.strip().replace(",", ".")
        amount = Decimal(value)
        if not amount.is_finite() or not Decimal("0") < amount < Decimal("10000000000"):
            raise PaymentError("payment_error_amount")
        cents = amount.quantize(Decimal("0.01"))
        if cents != amount:
            raise PaymentError("payment_error_amount")
        return cents
    except (InvalidOperation, ValueError):
        raise PaymentError("payment_error_amount") from None


class PaymentService:
    def __init__(self, connection_factory: Callable = get_connection) -> None:
        self._connect = connection_factory

    @contextmanager
    def _authorized(self, actor: AuthenticatedUser, *, write=False, permissions=None):
        if permissions is None:
            permissions = (Permission.ACCEPT_PAYMENTS, Permission.RECORD_PAYMENTS,
                           Permission.VIEW_PAYMENTS, Permission.VIEW_BOOKINGS)
        require_reception_session(actor, permissions[0])
        try:
            with self._connect() as connection, connection.cursor() as cursor:
                if write:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
                    lock_employee_for_account(cursor, actor.employee_id, shared=True)
                else:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                require_permissions(
                    actor, permissions,
                    cursor=cursor, lock_account=write,
                )
                yield cursor
        except psycopg.Error:
            raise PaymentError("payment_error_save" if write else "payment_error_load") from None

    @staticmethod
    def _balance(cursor, booking_id: int, *, lock=False) -> PaymentBalance:
        if type(booking_id) is not int or not 1 <= booking_id <= 2_147_483_647:
            raise PaymentError("payment_error_booking")
        total = get_payment_booking_total(cursor, booking_id, lock=lock)
        if total is None:
            raise PaymentError("payment_error_booking")
        paid, has_refunds = get_booking_payment_totals(cursor, booking_id)
        total, paid = Decimal(total), Decimal(paid)
        # The schema has no original-payment reference or partial-refund ledger.
        remaining = None if has_refunds else max(Decimal("0"), total - paid)
        return PaymentBalance(total, paid, remaining)

    def get_balance(self, *, actor: AuthenticatedUser, booking_id: int) -> PaymentBalance:
        with self._authorized(actor) as cursor:
            return self._balance(cursor, booking_id)

    def list_payments(self, *, actor: AuthenticatedUser, status: str | None = None, page: int = 0):
        if status is not None and status not in PAYMENT_STATUSES:
            raise PaymentError("payment_error_filter")
        if type(page) is not int or page < 0:
            raise PaymentError("payment_error_filter")
        with self._authorized(
            actor, permissions=(Permission.VIEW_PAYMENTS, Permission.VIEW_BOOKINGS, Permission.VIEW_GUEST_INFORMATION),
        ) as cursor:
            rows = list_payment_rows(cursor, status=status, limit=PAYMENT_PAGE_SIZE + 1, offset=page * PAYMENT_PAGE_SIZE)
        return tuple(PaymentSummary(*row) for row in rows[:PAYMENT_PAGE_SIZE]), len(rows) > PAYMENT_PAGE_SIZE

    def register(self, *, actor: AuthenticatedUser, booking_id: int, amount, method: str) -> int:
        require_reception_session(actor, Permission.ACCEPT_PAYMENTS)
        amount = _amount(amount)
        if method not in PAYMENT_METHODS:
            raise PaymentError("payment_error_method")
        with self._authorized(actor, write=True) as cursor:
            # Serialize receipts for this booking and recalculate after acquiring its lock.
            balance = self._balance(cursor, booking_id, lock=True)
            if balance.remaining is not None and amount > balance.remaining:
                raise PaymentError("payment_error_balance")
            require_reception_session(actor, Permission.ACCEPT_PAYMENTS)
            return insert_booking_payment(cursor, booking_id=booking_id, amount=amount, method=method)
