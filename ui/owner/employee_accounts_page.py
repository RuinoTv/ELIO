"""Owner directory and account actions."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHeaderView, QHBoxLayout, QInputDialog, QMessageBox, QVBoxLayout
from localization.widgets import QDialog, QLabel, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QWidget

from localization import tr
from services.employee_accounts_service import EmployeeAccountError, EmployeeAccountsService
from services.permissions import AuthorizationError


class EmployeeAccountsPage(QWidget):
    access_revoked = Signal()

    def __init__(self, actor, service=None):
        super().__init__()
        self.actor = actor
        self.service = service if service is not None else EmployeeAccountsService()
        self._accounts = ()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(38, 30, 38, 24)
        layout.setSpacing(14)
        title = QLabel(tr("employee_accounts_title"))
        title.setObjectName("workspaceHeading")
        layout.addWidget(title)
        buttons = QHBoxLayout()
        self.create_button = self._button(buttons, "employee_account_create", self.create_account)
        self.disable_button = self._button(buttons, "employee_account_disable", lambda: self.set_active(False))
        self.enable_button = self._button(buttons, "employee_account_enable", lambda: self.set_active(True))
        self.reset_button = self._button(buttons, "employee_account_reset", self.reset_password)
        buttons.addStretch()
        self._button(buttons, "refresh", self.reload)
        layout.addLayout(buttons)
        columns = ("employee_id", "employee_name", "employee_position", "employee_employment",
                   "username", "employee_account_status", "employee_account_created",
                   "employee_account_last_login")
        self.table = QTableWidget(0, len(columns))
        self.table.setHorizontalHeaderLabels([tr(key) for key in columns])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._update_actions)
        layout.addWidget(self.table, 1)
        self.message = QLabel()
        self.message.setObjectName("workspaceMuted")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self._update_actions()

    def _button(self, layout, key, action):
        button = QPushButton(tr(key))
        button.clicked.connect(action)
        layout.addWidget(button)
        return button

    def _selected(self):
        index = self.table.currentRow()
        if self.table.selectedItems() and 0 <= index < len(self._accounts):
            return self._accounts[index]
        return None

    def _update_actions(self):
        row = self._selected()
        employee_account = bool(row and row.role == "employee")
        self.create_button.setEnabled(bool(row and row.eligible and row.username is None))
        self.disable_button.setEnabled(employee_account and row.active is True)
        self.enable_button.setEnabled(employee_account and row.active is False and row.eligible)
        self.reset_button.setEnabled(employee_account and row.eligible)

    def reload(self):
        self._accounts = ()
        self.table.clearSelection()
        self.table.setRowCount(0)
        self._update_actions()
        try:
            self._accounts = self.service.list_accounts(actor=self.actor)
        except AuthorizationError:
            self.access_revoked.emit()
            return
        except EmployeeAccountError as error:
            self.message.setText(tr(str(error)))
            return
        self.table.setRowCount(len(self._accounts))
        for index, row in enumerate(self._accounts):
            status = "employee_account_none"
            if row.username is not None:
                if not row.active:
                    status = "employee_account_disabled"
                elif row.password_change_pending:
                    status = "employee_account_pending"
                else:
                    status = "employee_account_active"
            values = (
                str(row.employee_id), f"{row.last_name} {row.first_name}",
                tr(f"employee_position_{row.position.lower().replace(' ', '_')}"),
                tr(f"employee_employment_{row.employment_status}"), row.username or "—", tr(status),
                row.created_at.astimezone().strftime("%d.%m.%Y %H:%M") if row.created_at else "—",
                row.last_login.astimezone().strftime("%d.%m.%Y %H:%M") if row.last_login else "—",
            )
            for column, value in enumerate(values):
                self.table.setItem(index, column, QTableWidgetItem(value))
        self.message.setText("" if self._accounts else tr("employee_account_empty"))

    def create_account(self):
        row = self._selected()
        if row is None or not row.eligible or row.username is not None:
            return
        username, accepted = QInputDialog.getText(
            self, tr("employee_account_create"), tr("employee_account_username_rule")
        )
        if accepted:
            self._perform(lambda: self.service.create(actor=self.actor, employee_id=row.employee_id,
                                                      username=username), username.strip())

    def set_active(self, active):
        row = self._selected()
        if row is not None and self._confirm("employee_account_enable" if active else "employee_account_disable"):
            self._perform(lambda: self.service.set_active(actor=self.actor, employee_id=row.employee_id,
                                                          active=active))

    def reset_password(self):
        row = self._selected()
        if row is not None and self._confirm("employee_account_reset"):
            self._perform(lambda: self.service.reset_password(actor=self.actor, employee_id=row.employee_id),
                          row.username)

    def _confirm(self, key):
        return QMessageBox.question(self, tr("employee_accounts_title"), tr("confirmation_question", action=tr(key)),
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def _perform(self, operation, username=None):
        try:
            temporary = operation()
        except AuthorizationError:
            self.access_revoked.emit()
            return
        except EmployeeAccountError as error:
            self.message.setText(tr(str(error)))
            return
        if temporary is not None:
            self._show_temporary(username, temporary.password)
        self.reload()

    def _show_temporary(self, username, password):
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("employee_account_temporary"))
        dialog.setMinimumWidth(460)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 22, 24, 22)
        name = QLabel(username)
        name.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(name)
        note = QLabel(tr("employee_account_delivery"))
        note.setWordWrap(True)
        layout.addWidget(note)
        secret = QLineEdit(password)
        secret.setReadOnly(True)
        secret.setMinimumHeight(34)
        layout.addWidget(secret)
        self._button(layout, "close", dialog.accept)
        dialog.exec()
        secret.clear()
        dialog.deleteLater()
