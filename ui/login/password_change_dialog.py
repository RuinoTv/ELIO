"""Required password change before Reception opens."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout
from localization.widgets import QDialog, QFormLayout, QLabel, QLineEdit, QPushButton

from localization import tr
from services.auth_service import AccountProvisioningError, AuthenticationError, InvalidCredentialsError
from services.permissions import AuthorizationError


class PasswordChangeDialog(QDialog):
    access_revoked = Signal()

    def __init__(self, auth, user, parent=None):
        super().__init__(parent)
        self.auth = auth
        self.user = user
        self.updated_user = None
        self.setWindowTitle(tr("password_change_title"))
        self.setMinimumWidth(510)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        note = QLabel(tr("password_change_hint"))
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        self.temporary, self.new, self.confirmation = (
            QLineEdit() for _ in range(3)
        )
        for key, field in (
            ("employee_account_temporary", self.temporary), ("password_change_new", self.new),
            ("password_change_confirm", self.confirmation),
        ):
            field.setEchoMode(QLineEdit.EchoMode.Password)
            field.setMinimumHeight(34)
            form.addRow(tr(key), field)
        layout.addLayout(form)
        self.error = QLabel()
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = QPushButton(tr("guest_cancel"))
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.save = QPushButton(tr("password_change_save"))
        self.save.setObjectName("workspacePrimary")
        self.save.setDefault(True)
        self.save.clicked.connect(self.submit)
        actions.addWidget(self.save)
        layout.addLayout(actions)

    def submit(self):
        if not self.save.isEnabled() or self.updated_user is not None:
            return
        if self.new.text() != self.confirmation.text():
            self.error.setText(tr("password_change_mismatch"))
            return
        self.save.setEnabled(False)
        try:
            self.updated_user = self.auth.change_temporary_password(
                actor=self.user, temporary_password=self.temporary.text(), new_password=self.new.text()
            )
        except AuthorizationError:
            self.reject()
            self.access_revoked.emit()
        except InvalidCredentialsError:
            self.error.setText(tr("password_change_invalid"))
        except AccountProvisioningError as error:
            self.error.setText(tr(str(error)))
        except AuthenticationError:
            self.error.setText(tr("employee_account_db_error"))
        else:
            self.accept()
        finally:
            self.save.setEnabled(self.updated_user is None)

    def done(self, result):
        for field in (self.temporary, self.new, self.confirmation):
            field.clear()
        super().done(result)
