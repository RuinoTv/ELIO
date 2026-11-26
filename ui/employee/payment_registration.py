"""Payment amount/method form bound to the booking selected in Reception."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout
from localization.widgets import QComboBox, QDialog, QFormLayout, QLabel, QLineEdit, QPushButton

from localization import tr
from services.payment_service import PAYMENT_METHODS, PaymentError
from services.permissions import AuthorizationError
from ui.theme import themed


class PaymentRegistrationDialog(QDialog):
    access_revoked = Signal()

    def __init__(self, actor, booking_id, balance, service, parent=None):
        super().__init__(parent)
        self.actor = actor
        self.booking_id = booking_id
        self.service = service
        self.payment_id = None
        self._submitting = self._revoked = False
        self.setWindowTitle(tr("payment_register"))
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(16)
        title = QLabel(tr("booking_details_title", booking_id=booking_id))
        title.setObjectName("shellSection")
        layout.addWidget(title)
        if balance.remaining is None:
            text = tr("payment_balance_unknown")
        else:
            text = tr("payment_balance", amount=f"{balance.remaining:.2f}".replace(".", ","))
        note = QLabel(text)
        note.setObjectName("workspaceMuted")
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        form.setVerticalSpacing(12)
        self.amount = QLineEdit()
        self.amount.setPlaceholderText("0,00")
        self.amount.setMaxLength(64)
        self.amount.setMinimumHeight(34)
        self.amount.setAccessibleName(tr("payment_amount"))
        form.addRow(tr("payment_amount"), self.amount)
        self.method = QComboBox()
        self.method.setMinimumHeight(34)
        for method in PAYMENT_METHODS:
            self.method.addItem(tr("payment_" + method), method)
        self.method.setAccessibleName(tr("payment_method"))
        form.addRow(tr("payment_method"), self.method)
        layout.addLayout(form)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setStyleSheet(themed("color: @ERROR@;"))
        self.error.hide()
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        self.cancel_button = QPushButton(tr("guest_cancel"))
        self.cancel_button.clicked.connect(self.reject)
        actions.addWidget(self.cancel_button)
        actions.addStretch()
        self.submit_button = QPushButton(tr("payment_register_submit"))
        self.submit_button.setObjectName("workspacePrimary")
        self.submit_button.setDefault(True)
        self.submit_button.clicked.connect(self.submit)
        actions.addWidget(self.submit_button)
        layout.addLayout(actions)

    def submit(self):
        if self._submitting or self._revoked or self.payment_id is not None:
            return
        self._submitting = True
        self.submit_button.setEnabled(False)
        self.error.hide()
        try:
            self.payment_id = self.service.register(
                actor=self.actor, booking_id=self.booking_id, amount=self.amount.text(),
                method=self.method.currentData(),
            )
        except AuthorizationError:
            self._revoked = True
            self.reject()
            self.access_revoked.emit()
        except PaymentError as error:
            self.error.setText(tr(error.code))
            self.error.show()
        else:
            self.accept()
        finally:
            self._submitting = False
            self.submit_button.setEnabled(self.payment_id is None and not self._revoked)
