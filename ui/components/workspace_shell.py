"""Persistent navigation and top bar for authenticated workspaces."""

from PySide6.QtCore import QEasingCurve, QDateTime, QLocale, QSize, Qt, QTimer, QVariantAnimation, Signal, Slot
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QButtonGroup, QGridLayout, QHBoxLayout, QSizePolicy, QStackedWidget, QVBoxLayout
from localization.widgets import QComboBox, QLabel, QPushButton, QToolButton, QWidget

from localization import tr, language_changed, current_language
from localization.widgets import language_selector
from services.permissions import AuthorizationError, has_permission
from services.sessions import is_current_session
from ui.theme import COLORS


# Line art on a 24 px grid, keyed by navigation route.
_ICON_LINES = {
    "reports": (((4, 3), (20, 3), (20, 21), (4, 21), (4, 3)),
                ((8, 17), (8, 12)), ((12, 17), (12, 8)), ((16, 17), (16, 10))),
    "dashboard": (((3, 13), (9, 13), (9, 21), (3, 21), (3, 13)),
                  ((12, 5), (21, 5), (21, 21), (12, 21), (12, 5))),
    "bookings": (((4, 5), (20, 5), (20, 21), (4, 21), (4, 5)),
                 ((4, 10), (20, 10)), ((8, 3), (8, 7)), ((16, 3), (16, 7))),
    "rooms": (((3, 7), (3, 21)), ((3, 16), (21, 16), (21, 21)),
              ((3, 11), (19, 11), (21, 13), (21, 16)), ((8, 11), (8, 16))),
    "payments": (((3, 6), (21, 6), (21, 18), (3, 18), (3, 6)),
                 ((3, 10), (21, 10)), ((6, 15), (10, 15))),
    "cleaning": (((12, 3), (14, 9), (21, 12), (14, 14), (12, 21),
                  (10, 14), (3, 12), (10, 9), (12, 3)),),
    "shifts": (((12, 6), (12, 12), (16, 14)),),
    "settings": (((4, 7), (20, 7)), ((4, 17), (20, 17)),
                 ((9, 4), (9, 10)), ((15, 14), (15, 20))),
}


def _navigation_icon(section: str, active: bool) -> QIcon:
    pixmap = QPixmap(48, 48)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(COLORS["GOLD" if active else "SECONDARY_TEXT"]), 1.5))
    for line in _ICON_LINES.get(section, ()):
        for start, end in zip(line, line[1:]):
            painter.drawLine(*start, *end)
    if section in ("guests", "employees"):
        painter.drawEllipse(9, 4, 6, 6)
        painter.drawArc(5, 13, 14, 12, 0, 180 * 16)
    elif section == "shifts":
        painter.drawEllipse(3, 3, 18, 18)
    painter.end()
    return QIcon(pixmap)


class WorkspaceShell(QWidget):
    sign_out_requested = Signal()
    access_revoked = Signal()
    EXPANDED_WIDTH = 245
    COLLAPSED_WIDTH = 76

    def __init__(self, user, sections, *, role, entry_permission) -> None:
        if not has_permission(user, entry_permission) or user.user_role != role:
            raise AuthorizationError("Workspace access denied")
        super().__init__()
        self.user = user
        self._title_keys = dict(sections)
        self._pages = {}
        self._nav_buttons = {}
        self._section = "dashboard"
        self._collapsed = False
        self.setObjectName("workspaceShell")
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.sidebar = self._build_sidebar()
        root.addWidget(self.sidebar)

        content = QVBoxLayout()
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(0)
        content.addWidget(self._build_top_bar())
        self.page_stack = QStackedWidget()
        self.page_stack.setObjectName("workspacePages")
        content.addWidget(self.page_stack, 1)
        root.addLayout(content, 1)

        self._animation = QVariantAnimation(self)
        self._animation.valueChanged.connect(self.sidebar.setFixedWidth)
        self._animation.setDuration(220)
        self._animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._update_clock)
        self._timer.start(1000)
        self._update_clock()
        self._refresh_navigation()
        language_changed.connect(self._language_changed)

    @Slot(str)
    def _language_changed(self, language):
        self._refresh_navigation()
        self._update_clock()

    def _build_sidebar(self) -> QWidget:
        sidebar = QWidget()
        sidebar.setObjectName("workspaceSidebar")
        sidebar.setFixedWidth(self.EXPANDED_WIDTH)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(12, 18, 12, 16)
        layout.setSpacing(5)
        brand = QLabel(tr("wordmark"), alignment=Qt.AlignmentFlag.AlignCenter)
        brand.setObjectName("shellBrand")
        caption = QLabel(tr("hotel_brand_caption"), alignment=Qt.AlignmentFlag.AlignCenter)
        caption.setObjectName("shellBrandCaption")
        layout.addWidget(brand)
        layout.addWidget(caption)
        self.sidebar_toggle = QToolButton()
        self.sidebar_toggle.setObjectName("sidebarToggle")
        self.sidebar_toggle.setFixedWidth(34)
        self.sidebar_toggle.clicked.connect(self.toggle_sidebar)
        layout.addWidget(self.sidebar_toggle, alignment=Qt.AlignmentFlag.AlignRight)
        layout.addSpacing(12)
        self._nav_group = QButtonGroup(self)
        for section, title_key in self._title_keys.items():
            button = QToolButton()
            button.setObjectName("shellNav")
            button.setFixedHeight(44)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setIconSize(QSize(22, 22))
            button.setCheckable(True)
            button.setAccessibleName(tr(title_key))
            button.clicked.connect(lambda _checked, route=section: self._show_section(route))
            self._nav_group.addButton(button)
            self._nav_buttons[section] = button
            layout.addWidget(button)
        layout.addStretch()
        return sidebar

    def _build_top_bar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("workspaceTopBar")
        layout = QGridLayout(bar)
        layout.setContentsMargins(30, 12, 24, 12)
        layout.setColumnStretch(0, 1)
        layout.setColumnStretch(2, 1)
        self.section_title = QLabel()
        self.section_title.setObjectName("shellSection")
        self.clock_label = QLabel()
        self.clock_label.setObjectName("shellClock")
        layout.addWidget(self.section_title, 0, 0)
        layout.addWidget(self.clock_label, 0, 1, Qt.AlignmentFlag.AlignCenter)

        controls = QHBoxLayout()
        controls.setSpacing(12)
        self.language_selector = language_selector()
        profile = QLabel()
        profile.setObjectName("shellProfile")
        profile.setTextFormat(Qt.TextFormat.PlainText)
        profile.setText(self.user.username)
        sign_out = QPushButton(tr("sign_out"))
        sign_out.clicked.connect(self.sign_out_requested.emit)
        controls.addWidget(self.language_selector)
        controls.addWidget(profile)
        controls.addWidget(sign_out)
        layout.addLayout(controls, 0, 2, Qt.AlignmentFlag.AlignRight)
        return bar

    def _update_clock(self) -> None:
        locale = QLocale(self.language_selector.currentData())
        self.clock_label.setText(locale.toString(QDateTime.currentDateTime(), tr("shell_clock_format")))

    def toggle_sidebar(self) -> None:
        self._collapsed = not self._collapsed
        self._animation.stop()
        self._animation.setStartValue(self.sidebar.width())
        self._animation.setEndValue(self.COLLAPSED_WIDTH if self._collapsed else self.EXPANDED_WIDTH)
        self._refresh_navigation()
        self._animation.start()

    def _refresh_navigation(self) -> None:
        toggle_label = tr("shell_expand" if self._collapsed else "shell_collapse")
        self.sidebar_toggle.setAccessibleName(toggle_label)
        self.sidebar_toggle.setToolTip(toggle_label)
        self.sidebar_toggle.setText("›" if self._collapsed else "‹")
        self.section_title.setText(tr(self._title_keys[self._section]))
        for section, button in self._nav_buttons.items():
            title = tr(self._title_keys[section])
            active = section == self._section
            button.setChecked(active)
            button.setIcon(_navigation_icon(section, active))
            button.setText(title)
            button.setToolTip(title if self._collapsed else "")
            button.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonIconOnly if self._collapsed
                else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
            )

    def add_page(self, section: str, page: QWidget) -> None:
        self._pages[section] = page
        self.page_stack.addWidget(page)

    def load_initial_page(self) -> None:
        self._show_section("dashboard")

    def _show_section(self, section: str) -> None:
        if not is_current_session(self.user):
            self.access_revoked.emit()
            return
        if section not in self._pages:
            return
        self._section = section
        self.page_stack.setCurrentWidget(self._pages[section])
        self._refresh_navigation()
        self._load_section(section)

    def _load_section(self, section: str) -> None:
        pass

    @staticmethod
    def placeholder_page(title_key: str) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(38, 30, 38, 30)
        title = QLabel(tr(title_key))
        title.setObjectName("workspaceHeading")
        note = QLabel(tr("section_under_development"))
        note.setObjectName("workspaceMuted")
        layout.addWidget(title)
        layout.addWidget(note)
        layout.addStretch()
        return page
