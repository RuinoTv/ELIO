"""ELIO Luxury Hotel desktop application entry point."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from localization import tr
from services.auth_service import AuthenticatedUser, AuthService
from services.permissions import AuthorizationError
from services.reception_service import ReceptionUnavailableError
from ui.components.panel_window import PanelWindow
from ui.login.login_window import LoginWindow
from ui.login.password_change_dialog import PasswordChangeDialog
from ui.theme import apply_theme


class ApplicationController:
    """Own the authenticated session and switch between login and role panels."""

    def __init__(self, app: QApplication) -> None:
        self.app = app
        self.auth_service = AuthService()
        self.authenticated_user: AuthenticatedUser | None = None
        self.login_window = LoginWindow(self.auth_service)
        self.panel_window: PanelWindow | None = None
        self.login_window.authenticated.connect(self._on_authenticated)

    def start(self) -> None:
        self.login_window.show()

    def _on_authenticated(self, user: AuthenticatedUser) -> None:
        self.authenticated_user = user
        if user.must_change_password:
            self.login_window.password_input.clear()
            dialog = PasswordChangeDialog(self.auth_service, user, self.login_window)
            dialog.access_revoked.connect(self._on_access_revoked)
            dialog.exec()
            updated = dialog.updated_user
            dialog.deleteLater()
            if updated is None:
                if self.authenticated_user is not None:
                    self._on_sign_out()
                return
            user = updated
            self.authenticated_user = user
        try:
            self.panel_window = PanelWindow(user)
        except AuthorizationError:
            self._on_access_revoked()
            return
        except ReceptionUnavailableError:
            self._on_sign_out()
            self.login_window.error_label.setText(tr("reception_access_unavailable"))
            return
        self.panel_window.sign_out_requested.connect(self._on_sign_out)
        self.panel_window.access_revoked.connect(self._on_access_revoked)
        self.panel_window.show()
        self.login_window.hide()
        self.panel_window.load_initial_page()

    def _on_access_revoked(self) -> None:
        self._on_sign_out()
        self.login_window.error_label.setText(tr("session_access_revoked"))

    def _on_sign_out(self) -> None:
        panel = self.panel_window
        self.panel_window = None
        if self.authenticated_user is not None:
            self.auth_service.logout(self.authenticated_user)
        self.authenticated_user = None
        self.login_window.password_input.clear()
        self.login_window.error_label.clear()
        self.login_window.show()
        self.login_window.raise_()
        self.login_window.activateWindow()
        if panel is not None:
            panel.close()
            panel.deleteLater()


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("ELIO Luxury Hotel")
    apply_theme(app)
    controller = ApplicationController(app)
    controller.start()
    app._elio_controller = controller  # Keep all windows and the session alive.
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
