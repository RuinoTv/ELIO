"""Responsive, understated luxury login window."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout
from localization.widgets import QLabel, QLineEdit, QMainWindow, QPushButton, QWidget

from localization import tr
from localization.widgets import language_selector
from services.auth_service import (
    AuthService,
    AuthenticatedUser,
    InactiveAccountError,
    InvalidCredentialsError,
)
from ui.theme import themed


class LoginWindow(QMainWindow):
    authenticated = Signal(object)

    def __init__(self, auth_service: AuthService | None = None) -> None:
        super().__init__()
        self._auth_service = auth_service or AuthService()
        self.setWindowTitle(tr("app_title"))
        self.setMinimumSize(480, 560)
        self.resize(820, 700)
        self.setObjectName("loginWindow")

        root = QWidget(self)
        root.setObjectName("loginCanvas")
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(36, 28, 36, 28)
        root_layout.setSpacing(0)
        language_row = QHBoxLayout()
        language_row.addStretch()
        self.language_selector = language_selector()
        language_row.addWidget(self.language_selector)
        root_layout.addLayout(language_row)
        root_layout.addStretch(1)

        brand = QLabel(tr("wordmark"))
        brand.setObjectName("wordmark")
        brand.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle = QLabel(tr("subtitle"))
        subtitle.setObjectName("brandSubtitle")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root_layout.addWidget(brand)
        root_layout.addSpacing(8)
        root_layout.addWidget(subtitle)

        rule_row = QHBoxLayout()
        rule_row.setContentsMargins(0, 26, 0, 0)
        rule_row.addStretch(1)
        accent_rule = QWidget()
        accent_rule.setObjectName("accentRule")
        accent_rule.setFixedSize(46, 1)
        rule_row.addWidget(accent_rule)
        rule_row.addStretch(1)
        root_layout.addLayout(rule_row)
        root_layout.addSpacing(40)

        form = QWidget()
        form.setObjectName("loginForm")
        form.setMaximumWidth(410)
        form_layout = QVBoxLayout(form)
        form_layout.setContentsMargins(0, 0, 0, 0)
        form_layout.setSpacing(10)

        heading = QLabel(tr("welcome"))
        heading.setObjectName("loginHeading")
        form_layout.addWidget(heading)
        form_layout.addSpacing(18)

        username_label = QLabel(tr("username"))
        username_label.setObjectName("fieldLabel")
        self.username_input = QLineEdit()
        self.username_input.setObjectName("usernameInput")
        self.username_input.setAccessibleName(tr("username"))
        self.username_input.setPlaceholderText(tr("username_placeholder"))
        self.username_input.setClearButtonEnabled(True)
        form_layout.addWidget(username_label)
        form_layout.addWidget(self.username_input)

        password_label = QLabel(tr("password"))
        password_label.setObjectName("fieldLabel")
        self.password_input = QLineEdit()
        self.password_input.setObjectName("passwordInput")
        self.password_input.setAccessibleName(tr("password"))
        self.password_input.setPlaceholderText(tr("password_placeholder"))
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_input.returnPressed.connect(self._sign_in)
        self.visibility_button = QPushButton(tr("show_password"))
        self.visibility_button.setObjectName("visibilityButton")
        self.visibility_button.setCheckable(True)
        self.visibility_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.visibility_button.toggled.connect(self._toggle_password)

        password_row = QHBoxLayout()
        password_row.setSpacing(8)
        password_row.addWidget(self.password_input, 1)
        password_row.addWidget(self.visibility_button)
        form_layout.addWidget(password_label)
        form_layout.addLayout(password_row)

        self.error_label = QLabel()
        self.error_label.setObjectName("errorMessage")
        self.error_label.setWordWrap(True)
        self.error_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.error_label.setFixedHeight(34)
        form_layout.addWidget(self.error_label)

        self.sign_in_button = QPushButton(tr("sign_in"))
        self.sign_in_button.setObjectName("signInButton")
        self.sign_in_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sign_in_button.setDefault(True)
        self.sign_in_button.clicked.connect(self._sign_in)
        form_layout.addSpacing(3)
        form_layout.addWidget(self.sign_in_button)

        center = QHBoxLayout()
        center.addStretch(1)
        center.addWidget(form)
        center.addStretch(1)
        root_layout.addLayout(center)
        root_layout.addStretch(1)

        self.setCentralWidget(root)
        self.setStyleSheet(
            themed(
            """
            QMainWindow#loginWindow, QWidget#loginCanvas {
                background: @APP_BG@;
                color: @TEXT@;
                font-family: Inter, 'Segoe UI', sans-serif;
            }
            QLabel#wordmark {
                color: @TEXT@;
                font-size: 56px;
                font-weight: 600;
                letter-spacing: 14px;
            }
            QLabel#brandSubtitle {
                color: @GOLD@;
                font-size: 10px;
                letter-spacing: 3px;
            }
            QWidget#accentRule { background: @GOLD@; }
            QLabel#loginHeading { color: @TEXT@; font-size: 23px; font-weight: 500; }
            QLabel#fieldLabel { color: @SECONDARY_TEXT@; font-size: 12px; }
            QLineEdit {
                min-height: 46px;
                padding: 0 13px;
                background: @SURFACE_2@;
                border: 1px solid @BORDER@;
                border-radius: 4px;
                color: @TEXT@;
                font-size: 14px;
                selection-background-color: @ACCENT@;
                selection-color: @WHITE@;
            }
            QLineEdit:hover { border-color: @ACCENT@; }
            QLineEdit:focus { border: 1px solid @GOLD@; }
            QLineEdit::placeholder { color: @SECONDARY_TEXT@; }
            QPushButton#visibilityButton {
                min-width: 66px;
                min-height: 42px;
                padding: 0 3px;
                border: 0;
                background: transparent;
                color: @SECONDARY_TEXT@;
                font-size: 12px;
            }
            QPushButton#visibilityButton:hover { color: @GOLD@; }
            QPushButton#signInButton {
                min-height: 48px;
                background: @GOLD@;
                border: 1px solid @GOLD@;
                border-radius: 4px;
                color: @APP_BG@;
                font-size: 14px;
                font-weight: 600;
            }
            QPushButton#signInButton:hover { background: @WHITE@; border-color: @WHITE@; }
            QPushButton#signInButton:pressed { background: @ACCENT@; color: @WHITE@; }
            QPushButton#signInButton:focus { border: 1px solid @WHITE@; }
            QPushButton#signInButton:disabled {
                color: @DISABLED_TEXT@; background: @DISABLED_BG@; border-color: @BORDER@;
            }
            QLabel#errorMessage { color: @ERROR@; font-size: 12px; }
            """
            )
        )
        self.username_input.setFocus()

    def _toggle_password(self, visible: bool) -> None:
        self.password_input.setEchoMode(
            QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
        )
        self.visibility_button.setText(tr("hide_password") if visible else tr("show_password"))

    def _sign_in(self) -> None:
        username = self.username_input.text().strip()
        password = self.password_input.text()
        if not username or not password:
            self.error_label.setText(tr("required_fields"))
            return

        self.sign_in_button.setEnabled(False)
        self.error_label.clear()
        try:
            user: AuthenticatedUser = self._auth_service.authenticate(username, password)
        except InvalidCredentialsError:
            self.error_label.setText(tr("invalid_credentials"))
        except InactiveAccountError:
            self.error_label.setText(tr("inactive_account"))
        except Exception:
            self.error_label.setText(tr("service_error"))
        else:
            self.authenticated.emit(user)
        finally:
            self.sign_in_button.setEnabled(True)
