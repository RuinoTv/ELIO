"""Read-only Owner application information, without configuration controls."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QVBoxLayout
from localization.widgets import QFormLayout, QLabel, QWidget

from localization import tr
from services.owner_settings_service import OwnerSettingsService, SettingsUnavailableError
from services.permissions import AuthorizationError


def _label(text="", name=""):
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setText(text)
    label.setObjectName(name)
    label.setWordWrap(True)
    return label


class OwnerSettingsPage(QWidget):
    access_revoked = Signal()

    def __init__(self, actor, service=None):
        super().__init__()
        self.actor = actor
        self.service = service if service is not None else OwnerSettingsService()
        root = QVBoxLayout(self)
        root.setContentsMargins(38, 30, 38, 24)
        root.setSpacing(22)
        root.addWidget(_label(tr("nav_settings"), "workspaceHeading"))
        self.content = QWidget()
        layout = QVBoxLayout(self.content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(26)
        self.values = {}
        for heading, keys in (
            ("settings_account", ("settings_username", "settings_role")),
            ("settings_interface", ("settings_language", "settings_theme")),
            ("settings_application", ("settings_name", "settings_about")),
        ):
            layout.addWidget(_label(tr(heading), "shellSection"))
            form = QFormLayout()
            form.setHorizontalSpacing(36)
            form.setVerticalSpacing(12)
            for key in keys:
                value = _label()
                self.values[key] = value
                form.addRow(_label(tr(key), "workspaceMuted"), value)
            layout.addLayout(form)
        root.addWidget(self.content)
        self.message = _label("", "workspaceMuted")
        root.addWidget(self.message)
        root.addStretch(1)
        self.content.hide()
        self.message.hide()

    def reload(self):
        # Clear account information before every synchronous authorization check.
        for label in self.values.values():
            label.clear()
        self.content.hide()
        self.message.hide()
        try:
            info = self.service.load(actor=self.actor)
        except AuthorizationError:
            self.access_revoked.emit()
            return
        except SettingsUnavailableError:
            # This error is meaningful: the account's current state could not be checked.
            self.message.setText(tr("settings_unavailable"))
            self.message.show()
            return
        values = (info.username, tr(info.role_key), tr(info.language_key), info.theme,
                  info.application_name, tr(info.description_key))
        for label, value in zip(self.values.values(), values, strict=True):
            label.setText(value)
        self.content.show()
