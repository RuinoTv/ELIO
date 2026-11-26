"""Guest registration form for the Reception workspace."""

from datetime import date
import re

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout
from localization.widgets import QDialog, QFormLayout, QLabel, QLineEdit, QPushButton, QWidget

from localization import tr
from services.guest_service import GuestError, GuestRegistration
from services.permissions import AuthorizationError
from ui.theme import themed


def read_birth_date(text: str) -> date:
    if not re.fullmatch(r"[0-9]{2}\.[0-9]{2}\.[0-9]{4}", text):
        raise GuestError("guest_error_date_format")
    day, month, year = map(int, text.split("."))
    try:
        return date(year, month, day)
    except ValueError:
        raise GuestError("guest_error_date_format") from None


class GuestRegistrationForm(QWidget):
    _FIELDS = (
        ("first_name", "guest_first_name"),
        ("last_name", "guest_last_name"),
        ("birth_date", "guest_birth_date"),
        ("phone", "guest_phone"),
        ("email", "guest_email"),
        ("document_number", "guest_document"),
        ("citizenship", "guest_citizenship"),
        ("city", "guest_city"),
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(20)
        form.setVerticalSpacing(10)
        self.fields = {}
        for name, title_key in self._FIELDS:
            field = QLineEdit()
            field.setMinimumHeight(34)
            field.setAccessibleName(tr(title_key))
            form.addRow(tr(title_key), field)
            self.fields[name] = field
        self.fields["phone"].setPlaceholderText(tr("guest_phone_format"))
        self.fields["birth_date"].setPlaceholderText(tr("guest_birth_date_format"))
        self.fields["document_number"].setEchoMode(QLineEdit.EchoMode.Password)

    def read(self) -> GuestRegistration:
        values = {name: field.text().strip() for name, field in self.fields.items()}
        if not all(values.values()):
            raise GuestError("guest_error_required")
        values["birth_date"] = read_birth_date(values["birth_date"])
        return GuestRegistration(**values)


class GuestRegistrationDialog(QDialog):
    access_revoked = Signal()

    def __init__(self, actor, service, parent=None):
        super().__init__(parent)
        self.actor = actor
        self.service = service
        self.guest_id = None
        self._submitting = False
        self._revoked = False
        self.setObjectName("guestRegistration")
        self.setWindowTitle(tr("guest_register"))
        self.setMinimumWidth(540)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(16)
        title = QLabel(tr("guest_register"))
        title.setObjectName("workspaceHeading")
        layout.addWidget(title)
        note = QLabel(tr("guest_registration_note"))
        note.setObjectName("workspaceMuted")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.form = GuestRegistrationForm()
        self.fields = self.form.fields
        layout.addWidget(self.form)
        self.error = QLabel()
        self.error.setObjectName("guestFormError")
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        self.setStyleSheet(themed("QLabel#guestFormError { color: @ERROR@; }"
                                  "QDialog#guestRegistration QLineEdit { padding: 0 8px; }"))
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = QPushButton(tr("guest_cancel"))
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.submit_button = QPushButton(tr("guest_register_submit"))
        self.submit_button.setObjectName("workspacePrimary")
        self.submit_button.setDefault(True)
        self.submit_button.clicked.connect(self.submit)
        actions.addWidget(self.submit_button)
        layout.addLayout(actions)

    def submit(self):
        if self._submitting or self._revoked or self.guest_id is not None:
            return
        self._submitting = True
        self.submit_button.setEnabled(False)
        self.error.hide()
        try:
            self.guest_id = self.service.register(actor=self.actor, guest=self.form.read())
        except AuthorizationError:
            self._revoked = True
            self.fields["document_number"].clear()
            self.reject()
            self.access_revoked.emit()
        except GuestError as error:
            self.error.setText(tr(str(error)))
            self.error.show()
        else:
            self.fields["document_number"].clear()
            self.accept()
        finally:
            self._submitting = False
            if self.guest_id is None and not self._revoked:
                self.submit_button.setEnabled(True)
