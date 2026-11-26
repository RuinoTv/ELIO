"""Read-only Owner guest directory using the existing guest viewing widgets."""

from PySide6.QtCore import Qt

from localization import tr
from services.owner_workspace_service import OwnerGuestService
from ui.employee.guests_page import GuestsPage


class OwnerGuestsPage(GuestsPage):
    def __init__(self, actor, service=None):
        super().__init__(actor, service if service is not None else OwnerGuestService(), allow_registration=False)

    def _load(self, search, cursors):
        self.message.setText(tr("owner_section_loading"))
        self.message.repaint()
        self.table.setEnabled(False)
        self.setCursor(Qt.CursorShape.WaitCursor)
        try:
            return super()._load(search, cursors)
        finally:
            self.table.setEnabled(True)
            self.unsetCursor()
