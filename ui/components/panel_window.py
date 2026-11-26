"""Minimal role-aware placeholder window for authenticated users."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout
from localization.widgets import QLabel, QMainWindow, QPushButton, QWidget

from localization import tr
from services.auth_service import AuthenticatedUser
from services.permissions import AuthorizationError
from services.sessions import is_current_session
from ui.components.workspace_shell import WorkspaceShell
from ui.employee.reception_workspace import ReceptionWorkspace
from ui.owner.owner_dashboard import OwnerDashboardWidget
from ui.theme import themed


class PanelWindow(QMainWindow):
    sign_out_requested = Signal()
    access_revoked = Signal()

    def __init__(self, user: AuthenticatedUser) -> None:
        if not is_current_session(user):
            raise AuthorizationError("Workspace access denied")
        super().__init__()
        self.user = user
        panel_key = {
            "employee": "employee_panel",
            "admin": "admin_panel",
            "owner": "owner_panel",
        }[user.user_role]
        self.setWindowTitle(tr("panel_window_title", panel=tr(panel_key)))
        if user.user_role in ("owner", "employee"):
            if user.user_role == "employee":
                workspace = ReceptionWorkspace(user)
            else:
                workspace = OwnerDashboardWidget(user)
            self.resize(1440, 900)
            self.setMinimumSize(1100, 700)
            workspace.sign_out_requested.connect(self.sign_out_requested.emit)
            workspace.access_revoked.connect(self.access_revoked.emit)
            self.setCentralWidget(workspace)
            return

        self.resize(1000, 700)
        self.setMinimumSize(700, 500)

        root = QWidget(self)
        root.setObjectName("panelCanvas")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(54, 34, 54, 42)
        layout.setSpacing(0)

        header = QHBoxLayout()
        header.setSpacing(18)
        brand = QLabel(tr("wordmark"))
        brand.setObjectName("panelWordmark")
        sign_out = QPushButton(tr("sign_out"))
        sign_out.setObjectName("signOutButton")
        sign_out.setCursor(Qt.CursorShape.PointingHandCursor)
        sign_out.setFixedHeight(40)
        sign_out.clicked.connect(self.sign_out_requested.emit)
        header.addWidget(brand)
        header.addStretch(1)
        header.addWidget(sign_out)
        layout.addLayout(header)

        content = QVBoxLayout()
        content.setSpacing(0)
        content.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading = QLabel(tr(panel_key))
        heading.setObjectName("panelHeading")
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        welcome = QLabel(tr("panel_welcome", username=user.username))
        welcome.setObjectName("panelWelcome")
        welcome.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder = QLabel(tr("panel_placeholder"))
        placeholder.setObjectName("panelPlaceholder")
        placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder.setWordWrap(True)

        accent_row = QHBoxLayout()
        accent_row.addStretch(1)
        accent_rule = QWidget()
        accent_rule.setObjectName("panelAccentRule")
        accent_rule.setFixedSize(44, 1)
        accent_row.addWidget(accent_rule)
        accent_row.addStretch(1)

        content.addWidget(heading)
        content.addSpacing(10)
        content.addWidget(welcome)
        content.addSpacing(23)
        content.addLayout(accent_row)
        content.addSpacing(23)
        content.addWidget(placeholder)
        layout.addStretch(1)
        layout.addLayout(content)
        layout.addStretch(1)

        self.setCentralWidget(root)
        self.setStyleSheet(
            themed(
            """
            QMainWindow, QWidget#panelCanvas {
                background: @APP_BG@;
                color: @TEXT@;
                font-family: Inter, 'Segoe UI', sans-serif;
            }
            QLabel#panelWordmark {
                color: @TEXT@;
                font-size: 27px;
                font-weight: 600;
                letter-spacing: 7px;
            }
            QLabel#panelHeading { color: @TEXT@; font-size: 31px; font-weight: 500; }
            QLabel#panelWelcome { color: @SECONDARY_TEXT@; font-size: 14px; }
            QLabel#panelPlaceholder { color: @SECONDARY_TEXT@; font-size: 15px; }
            QWidget#panelAccentRule { background: @GOLD@; }
            QPushButton#signOutButton {
                padding: 0 16px;
                background: @SURFACE_2@;
                border: 1px solid @BORDER@;
                border-radius: 4px;
                color: @TEXT@;
                font-size: 12px;
            }
            QPushButton#signOutButton:hover {
                background: @HOVER@;
                border-color: @GOLD@;
            }
            QPushButton#signOutButton:pressed { background: @ACCENT@; }
            QPushButton#signOutButton:focus { border: 1px solid @GOLD@; }
            QPushButton#signOutButton:disabled {
                color: @DISABLED_TEXT@; background: @DISABLED_BG@; border-color: @BORDER@;
            }
            """
            )
        )

    def load_initial_page(self) -> None:
        dashboard = self.centralWidget()
        if isinstance(dashboard, WorkspaceShell):
            dashboard.load_initial_page()
