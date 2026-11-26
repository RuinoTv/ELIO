"""Single calendar for selecting the nights of a Reception stay."""

from PySide6.QtCore import QDate, QLocale, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPen
from localization.widgets import QCalendarWidget
from localization import current_language

from services.reservation_service import calendar_range_available
from ui.theme import COLORS


class ReservationCalendar(QCalendarWidget):
    range_changed = Signal()
    range_requested = Signal(object, object)
    unavailable = Signal()

    def __init__(self):
        super().__init__()
        self.arrival = self.departure = None
        self.nights = {}
        self.setMinimumDate(QDate.currentDate())
        self.setLocale(QLocale(current_language() + "_KZ"))
        self.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.clicked.connect(self.select_date)

    def reset(self):
        self.arrival = self.departure = None
        self.updateCells()
        self.range_changed.emit()

    def select_date(self, day):
        if not day.isValid() or day < self.minimumDate():
            self.unavailable.emit()
            return
        night = day.toPython()
        if self.arrival is None or self.departure is not None:
            if not self.nights.get(night):
                self.unavailable.emit()
                return
            self.arrival, self.departure = night, None
        else:
            if self.arrival < night and not calendar_range_available(self.nights, self.arrival, night):
                self.range_requested.emit(self.arrival, night)
            if not calendar_range_available(self.nights, self.arrival, night):
                self.unavailable.emit()
                return
            self.departure = night
        self.updateCells()
        self.range_changed.emit()

    def cell_state(self, night):
        rooms = self.nights.get(night)
        if rooms is None:
            return None
        return "unavailable" if not rooms else "limited" if len(rooms) == 1 else "available"

    def range_state(self, night):
        if night in (self.arrival, self.departure):
            return "endpoint"
        if self.departure is not None and self.arrival < night < self.departure:
            return "interior"
        return None

    def paintCell(self, painter, rect, day):
        night = day.toPython()
        painter.save()
        state = self.cell_state(night)
        selected = self.range_state(night)
        color = {
            "available": COLORS["ACCENT"], "limited": COLORS["GOLD"],
            "unavailable": COLORS["MUTED"], None: COLORS["DISABLED_TEXT"],
        }[state]
        bounds = QRectF(rect).adjusted(2, 2, -2, -2)
        if selected:
            painter.setBrush(QColor(COLORS["ACCENT" if selected == "endpoint" else "SELECTED"]))
            painter.setPen(QPen(QColor(COLORS["GOLD"]), 1) if selected == "endpoint" else Qt.PenStyle.NoPen)
            painter.drawRoundedRect(bounds, 4, 4)
        elif self.hasFocus() and self.selectedDate() == day:
            painter.setPen(QColor(COLORS["BORDER"]))
            painter.drawRoundedRect(bounds, 4, 4)
        text = COLORS["TEXT"] if selected or state in ("available", "limited") else COLORS["MUTED"]
        painter.setPen(QColor(text))
        painter.drawText(bounds.adjusted(0, -4, 0, 0), Qt.AlignmentFlag.AlignCenter, str(day.day()))
        if state:
            painter.setPen(QColor(color))
            painter.drawText(bounds.adjusted(0, 0, -4, -1),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
                             str(len(self.nights[night])))
        painter.restore()
