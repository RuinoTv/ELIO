"""Front desk workspace with shared booking reads and staged dashboard sections."""

from localization.widgets import QWidget

from services.permissions import Permission
from services.reception_service import verify_reception_access
from services.sessions import AuthenticatedUser
from ui.components.workspace_shell import WorkspaceShell
from ui.employee.guests_page import GuestsPage
from ui.employee.reservation_wizard import ReservationWizard
from ui.employee.rooms_page import RoomsPage
from ui.employee.reception_dashboard import ReceptionDashboardPage
from ui.employee.payments_page import PaymentsPage
from ui.owner.bookings_page import BookingsPage


class ReceptionWorkspace(WorkspaceShell):
    _SECTIONS = (
        ("dashboard", "nav_dashboard"),
        ("bookings", "nav_bookings"),
        ("guests", "nav_guests"),
        ("rooms", "nav_rooms"),
        ("payments", "nav_payments"),
    )

    def __init__(self, user: AuthenticatedUser) -> None:
        verify_reception_access(user)
        super().__init__(user, self._SECTIONS, role="employee", entry_permission=Permission.VIEW_BOOKINGS)
        self.add_page("dashboard", self._build_dashboard())
        bookings = BookingsPage(user, reservation_dialog=ReservationWizard)
        bookings.access_revoked.connect(self.access_revoked.emit)
        self.add_page("bookings", bookings)
        guests = GuestsPage(user)
        guests.access_revoked.connect(self.access_revoked.emit)
        self.add_page("guests", guests)
        rooms = RoomsPage(user)
        rooms.access_revoked.connect(self.access_revoked.emit)
        self.add_page("rooms", rooms)
        payments = PaymentsPage(user)
        payments.access_revoked.connect(self.access_revoked.emit)
        self.add_page("payments", payments)

    def _build_dashboard(self) -> QWidget:
        page = ReceptionDashboardPage(self.user)
        page.access_revoked.connect(self.access_revoked.emit)
        page.open_bookings_requested.connect(lambda: self._show_section("bookings"))
        return page

    def _load_section(self, section: str) -> None:
        if section in ("dashboard", "bookings", "guests", "rooms", "payments"):
            self._pages[section].reload()
