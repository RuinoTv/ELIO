"""Shared Emerald Luxury color tokens and application-wide widget styling."""

from __future__ import annotations

from typing import Final

COLORS: Final = {
    "APP_BG": "#142C27",
    "SURFACE": "#1B4037",
    "SURFACE_2": "#22483D",
    "HOVER": "#294F43",
    "SELECTED": "#294F43",
    "ACCENT": "#36715C",
    "TEXT": "#F4F1E8",
    "SECONDARY_TEXT": "#C5D0C9",
    "GOLD": "#D0B77E",
    "WHITE": "#FFFFFF",
    "BORDER": "#48645A",
    "DISABLED_BG": "#344B43",
    "DISABLED_TEXT": "#9EAEA6",
    "MUTED": "#9EAEA6",
    "ERROR": "#F0A69B",
}


def themed(stylesheet: str) -> str:
    """Replace shared palette tokens in a Qt stylesheet fragment."""
    for token, color in COLORS.items():
        stylesheet = stylesheet.replace(f"@{token}@", color)
    return stylesheet


def apply_theme(application) -> None:
    """Install the shared dark theme for widgets without component overrides."""
    application.setStyleSheet(
        themed(
            """
            QWidget {
                color: @TEXT@;
                font-family: 'Segoe UI';
            }
            QMainWindow, QDialog, QMessageBox { background-color: @APP_BG@; color: @TEXT@; }
            QWidget#workspaceShell, QStackedWidget#workspacePages { background: @SURFACE@; }
            QWidget#workspaceSidebar { background: @APP_BG@; }
            QWidget#workspaceTopBar { background: @SURFACE_2@; border-bottom: 1px solid @BORDER@; }
            QLabel#shellBrand { color: @GOLD@; font-size: 25px; font-weight: 600; }
            QLabel#shellBrandCaption { color: @SECONDARY_TEXT@; font-size: 8px; }
            QLabel#shellSection { font-size: 19px; font-weight: 600; }
            QLabel#shellClock, QLabel#shellProfile { color: @SECONDARY_TEXT@; font-size: 13px; }
            QLabel#workspaceHeading { font-size: 27px; font-weight: 500; }
            QLabel#workspaceMuted { color: @MUTED@; font-size: 13px; }
            QWidget#receptionWorkflow { background: @SURFACE_2@; border-top: 1px solid @BORDER@; }
            QPushButton#workspacePrimary { background: @ACCENT@; font-weight: 600; padding: 9px 14px; }
            QPushButton#workspacePrimary:hover { background: @SELECTED@; border-color: @GOLD@; }
            QToolButton#shellNav, QToolButton#sidebarToggle {
                background: transparent; border: 1px solid transparent; border-radius: 4px;
                color: @SECONDARY_TEXT@; padding: 0 10px;
            }
            QToolButton#sidebarToggle { min-height: 26px; font-size: 22px; }
            QToolButton#shellNav:hover, QToolButton#sidebarToggle:hover { background: @HOVER@; }
            QToolButton#shellNav:checked { background: @SELECTED@; color: @TEXT@; }
            QToolButton#shellNav:focus, QToolButton#sidebarToggle:focus { border-color: @GOLD@; }
            QComboBox:disabled { color: @SECONDARY_TEXT@; padding: 5px 8px; }
            QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QDateTimeEdit {
                background-color: @SURFACE_2@; color: @TEXT@;
                border: 1px solid @BORDER@; border-radius: 4px;
                selection-background-color: @ACCENT@; selection-color: @WHITE@;
            }
            QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
            QDateEdit:focus, QDateTimeEdit:focus { border: 1px solid @GOLD@; }
            QComboBox QAbstractItemView, QAbstractItemView {
                background-color: @SURFACE@; color: @TEXT@;
                selection-background-color: @ACCENT@; selection-color: @WHITE@;
                outline: 0;
            }
            QAbstractItemView::item:hover { background-color: @HOVER@; color: @WHITE@; }
            QPushButton {
                background-color: @SURFACE@; color: @TEXT@;
                border: 1px solid @ACCENT@; border-radius: 4px; padding: 5px 10px;
            }
            QPushButton:hover { background-color: @HOVER@; color: @WHITE@; }
            QPushButton:pressed { background-color: @ACCENT@; color: @WHITE@; }
            QPushButton:focus { border: 1px solid @GOLD@; }
            QPushButton:disabled {
                background-color: @DISABLED_BG@; color: @DISABLED_TEXT@;
                border-color: @BORDER@;
            }
            QTableWidget, QTableView, QTreeWidget, QTreeView, QListWidget, QListView {
                background-color: @SURFACE_2@; alternate-background-color: @SURFACE@;
                color: @TEXT@; border: 0; gridline-color: @BORDER@;
                selection-background-color: @ACCENT@; selection-color: @WHITE@;
            }
            QHeaderView::section {
                background-color: @SURFACE@; color: @GOLD@;
                border: 0; border-bottom: 1px solid @ACCENT@; padding: 8px;
            }
            QScrollBar:vertical, QScrollBar:horizontal {
                background: @APP_BG@; border: 0; margin: 0;
            }
            QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
                background: @ACCENT@; border-radius: 3px; min-height: 24px; min-width: 24px;
            }
            QScrollBar::handle:hover { background: @HOVER@; }
            QScrollBar::add-line, QScrollBar::sub-line { background: transparent; border: 0; }
            QToolTip {
                background-color: @SURFACE@; color: @TEXT@;
                border: 1px solid @GOLD@; padding: 4px;
            }
            """
        )
    )
