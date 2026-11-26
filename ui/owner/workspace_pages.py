"""Read-only Owner views using the existing room and payment widgets."""

from PySide6.QtCore import Qt

from localization import tr
from ui.employee.payments_page import PaymentsPage
from ui.employee.rooms_page import RoomsPage


class OwnerRoomsPage(RoomsPage):
    def _load(self, page):
        self.message.setText(tr("owner_section_loading"))
        self.message.repaint()
        self.table.setEnabled(False)
        self.setCursor(Qt.CursorShape.WaitCursor)
        try:
            super()._load(page)
        finally:
            self.table.setEnabled(True)
            self.unsetCursor()


class OwnerPaymentsPage(PaymentsPage):
    def _load(self, page):
        self.message.setText(tr("owner_section_loading"))
        self.message.repaint()
        self.table.setEnabled(False)
        self.setCursor(Qt.CursorShape.WaitCursor)
        try:
            super()._load(page)
        finally:
            self.table.setEnabled(True)
            self.unsetCursor()
