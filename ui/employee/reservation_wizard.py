"""In-memory reservation workflow for the Reception Bookings page."""

from html import escape
from datetime import date, timedelta

from PySide6.QtCore import QDate, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QHBoxLayout, QScrollArea, QStackedWidget, QTextEdit, QVBoxLayout
from localization.widgets import QComboBox, QDialog, QFormLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QWidget

from localization import TEXT, tr, tooltip
from services.guest_service import GuestError, GuestService
from services.permissions import AuthorizationError
from services.reservation_service import (
    MAX_PARTY_SIZE, AdditionalOccupant, QuoteReviewRequired, ReservationDraft, ReservationError,
    ReservationService, ReservationStay, RoomUnavailableError, calendar_range_available,
)
from services.room_service import ROOM_CATEGORIES
from ui.employee.guest_registration import GuestRegistrationForm, read_birth_date
from ui.employee.reservation_calendar import ReservationCalendar
from ui.theme import themed


_STEPS = (
    "reservation_step_stay", "reservation_step_room", "reservation_step_guest",
    "reservation_step_party", "reservation_step_review",
)


def _category(value):
    return tr("room_category_" + value.lower())


def _label(text="", name=""):
    label = QLabel(text)
    label.setObjectName(name)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def _table(*keys):
    table = QTableWidget(0, len(keys) + 1)
    table.setHorizontalHeaderLabels(["", *(tr(key) for key in keys)])
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
    table.setColumnWidth(0, 36)
    table.verticalHeader().hide()
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.setMinimumHeight(170)
    return table


def _fill(table, rows):
    table.clearSelection()
    table.setCurrentItem(None)
    table.setRowCount(len(rows))
    for row, values in enumerate(rows):
        for column, value in enumerate(("○", *values)):
            item = QTableWidgetItem(str(value))
            if column == 0:
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            else:
                item.setToolTip(tooltip(value))
            table.setItem(row, column, item)


def _selected_row(table):
    rows = table.selectionModel().selectedRows()
    selected = rows[0].row() if rows else None
    for row in range(table.rowCount()):
        item = table.item(row, 0)
        if item is not None:
            item.setText("●" if row == selected else "○")
    return selected


def _amount(value):
    return f"{value:,.2f}".replace(",", "\u202f").replace(".", ",")


def _spin(minimum, maximum):
    widget = QSpinBox()
    widget.setRange(minimum, maximum)
    widget.setMinimumWidth(76)
    return widget


class OccupantEditor(QWidget):
    remove_requested = Signal(object)

    def __init__(self, kind):
        super().__init__()
        self.kind = kind
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.label = _label(tr("reservation_" + kind))
        self.label.setMinimumWidth(85)
        row.addWidget(self.label)
        self.first_name = QLineEdit()
        self.last_name = QLineEdit()
        for key, edit in (("guest_first_name", self.first_name), ("guest_last_name", self.last_name)):
            edit.setPlaceholderText(tr(key))
            edit.setAccessibleName(tr(key))
            row.addWidget(edit, 1)
        if kind == "adult":
            self.birth_date = QLineEdit()
            self.birth_date.setPlaceholderText(tr("guest_birth_date_format"))
            self.birth_date.setAccessibleName(tr("guest_birth_date"))
            row.addWidget(self.birth_date)
        else:
            self.age = _spin(-1, 17)
            self.age.setSpecialValueText(tr("reservation_child_age"))
            self.age.setAccessibleName(tr("reservation_child_age"))
            row.addWidget(self.age)
        remove = QPushButton(tr("reservation_remove"))
        remove.setAutoDefault(False)
        remove.clicked.connect(lambda: self.remove_requested.emit(self))
        row.addWidget(remove)

    def value(self, position):
        return AdditionalOccupant(
            position, self.kind, self.first_name.text(), self.last_name.text(),
            birth_date=read_birth_date(self.birth_date.text().strip()) if self.kind == "adult" else None,
            age_at_arrival=self.age.value() if self.kind == "child" else None,
        )


class ReservationWizard(QDialog):
    access_revoked = Signal()

    def __init__(self, actor, parent=None, *, service=None, guest_service=None):
        super().__init__(parent)
        self.actor = actor
        self.service = service if service is not None else ReservationService()
        self.guest_service = guest_service if guest_service is not None else GuestService()
        self.quote = self.selected_room = self.selected_guest = None
        self.reviewed_draft = self.confirmation = None
        self.rooms = self.guests = ()
        self.child_ages = []
        self.occupants = []
        self.busy = False
        self.calendar_loaded = False
        self.maximum_capacity = 0
        self.setObjectName("reservationWizard")
        self.setWindowTitle(tr("reservation_create"))
        self.resize(890, 680)
        root = QVBoxLayout(self)
        root.setContentsMargins(30, 24, 30, 22)
        root.setSpacing(14)
        self.progress = _label(name="reservationProgress")
        root.addWidget(self.progress, alignment=Qt.AlignmentFlag.AlignLeft)
        self.heading = _label(name="workspaceHeading")
        root.addWidget(self.heading)
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        for build in (self._stay_page, self._room_page, self._guest_page, self._party_page,
                      self._review_page):
            page = QWidget()
            layout = QVBoxLayout(page)
            layout.setContentsMargins(0, 4, 12, 4)
            layout.setSpacing(12)
            build(layout)
            layout.addStretch()
            scroll = QScrollArea()
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            self.stack.addWidget(scroll)
        self.message = _label(name="reservationMessage")
        root.addWidget(self.message)
        actions = QHBoxLayout()
        self.cancel_button = QPushButton(tr("guest_cancel"))
        self.cancel_button.clicked.connect(self.reject)
        actions.addWidget(self.cancel_button)
        actions.addStretch()
        self.back_button = QPushButton(tr("guest_previous"))
        self.back_button.clicked.connect(self.back)
        actions.addWidget(self.back_button)
        self.next_button = QPushButton()
        self.next_button.setObjectName("workspacePrimary")
        self.next_button.clicked.connect(self.advance)
        actions.addWidget(self.next_button)
        root.addLayout(actions)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
            button.setMinimumHeight(34)
        self.next_button.setMinimumWidth(118)
        self.setStyleSheet(themed("""
            QDialog#reservationWizard { background: @SURFACE@; }
            QDialog#reservationWizard QScrollArea, QDialog#reservationWizard QScrollArea > QWidget > QWidget
                { background: @SURFACE@; }
            QLabel#reservationProgress { border-radius: 10px; padding: 5px 12px;
                background: @SELECTED@; color: @TEXT@; }
            QLabel#reservationMessage { color: @ERROR@; }
            QLabel#reservationTotal { font-weight: 600; font-size: 16px; }
            QLabel#reservationSection { color: @TEXT@; font-weight: 600; font-size: 15px; }
            QCalendarWidget#reservationCalendar QToolButton {
                background: @SURFACE_2@; color: @TEXT@; padding: 5px;
            }
            QCalendarWidget#reservationCalendar QToolButton:hover { background: @HOVER@; }
            QCalendarWidget#reservationCalendar QAbstractItemView { background: @SURFACE_2@; }
            QDialog#reservationWizard QLineEdit, QDialog#reservationWizard QComboBox,
            QDialog#reservationWizard QDateEdit, QDialog#reservationWizard QSpinBox {
                min-height: 30px; padding-left: 8px;
            }
            QDialog#reservationWizard QTextEdit { background: @SURFACE_2@; border: 1px solid @BORDER@;
                border-radius: 4px; selection-background-color: @ACCENT@; }
            QDialog#reservationWizard QTextEdit:focus { border-color: @GOLD@; }
            QDialog#reservationWizard QCalendarWidget QWidget { background: @SURFACE_2@; }
        """))
        self._show_step(0)

    def showEvent(self, event):
        super().showEvent(event)
        if not self.calendar_loaded:
            self.refresh_calendar()

    def _form(self, layout):
        form = QFormLayout()
        form.setHorizontalSpacing(22)
        form.setVerticalSpacing(9)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        layout.addLayout(form)
        return form

    def _stay_page(self, layout):
        columns = QHBoxLayout()
        columns.setSpacing(26)
        dates = QVBoxLayout()
        dates.setSpacing(10)
        columns.addLayout(dates, 3)
        dates.addWidget(_label(tr("reservation_dates_hint"), "workspaceMuted"))
        self.calendar = ReservationCalendar()
        self.calendar.setObjectName("reservationCalendar")
        self.calendar.setMinimumHeight(300)
        self.calendar.currentPageChanged.connect(self.refresh_calendar)
        self.calendar.range_requested.connect(self._load_range)
        self.calendar.range_changed.connect(self._dates_changed)
        self.calendar.unavailable.connect(lambda: self._display_error("reservation_night_unavailable"))
        dates.addWidget(self.calendar)
        legend = QHBoxLayout()
        for key, color in (("available", "ACCENT"), ("limited", "GOLD"), ("unavailable", "MUTED")):
            marker = _label("●")
            marker.setStyleSheet(themed(f"color: @{color}@;"))
            legend.addWidget(marker)
            legend.addWidget(_label(tr("reservation_calendar_" + key), "workspaceMuted"))
        legend.addStretch()
        dates.addLayout(legend)
        date_summary = QHBoxLayout()
        self.date_summary = _label()
        date_summary.addWidget(self.date_summary, 1)
        reset = QPushButton(tr("reservation_reset_dates"))
        reset.clicked.connect(self.calendar.reset)
        date_summary.addWidget(reset)
        dates.addLayout(date_summary)
        fields = QVBoxLayout()
        fields.setSpacing(10)
        columns.addLayout(fields, 2)
        form = self._form(fields)
        self.category = QComboBox()
        self.category.setMinimumWidth(146)
        for category in ROOM_CATEGORIES:
            self.category.addItem(_category(category), category)
        self.category.currentIndexChanged.connect(self._category_changed)
        form.addRow(tr("room_category"), self.category)
        self.adults = _spin(1, MAX_PARTY_SIZE)
        self.adults.valueChanged.connect(self._criteria_changed)
        form.addRow(tr("reservation_adults"), self.adults)
        self.children = _spin(0, MAX_PARTY_SIZE - 1)
        self.children.valueChanged.connect(self._criteria_changed)
        form.addRow(tr("reservation_children"), self.children)
        self.capacity_note = _label(name="workspaceMuted")
        fields.addWidget(self.capacity_note)
        self.age_form = self._form(fields)
        layout.addLayout(columns)
        fields.addSpacing(8)
        fields.addWidget(_label(tr("reservation_combined_requests"), "reservationSection"))
        self.special = QTextEdit()
        self.special.setAcceptRichText(False)
        self.special.setFixedHeight(86)
        self.special.setAccessibleName(tr("reservation_combined_requests"))
        fields.addWidget(self.special)
        fields.addWidget(_label(tr("reservation_request_notice"), "workspaceMuted"))
        fields.addStretch()
        self._update_dates_label()

    def _update_dates_label(self):
        arrival = self.calendar.arrival
        departure = self.calendar.departure
        self.date_summary.setText(tr("reservation_dates_summary",
                                    arrival=arrival.strftime("%d.%m.%Y") if arrival else "—",
                                    departure=departure.strftime("%d.%m.%Y") if departure else "—"))

    def _dates_changed(self):
        self._clear_message()
        self._update_dates_label()
        self.invalidate_room()
        self._update_next()

    def refresh_calendar(self, *_):
        first = date(self.calendar.yearShown(), self.calendar.monthShown(), 1)
        start = first - timedelta(days=first.weekday())
        end = start + timedelta(days=min(42, (date.max - start).days))
        try:
            availability = self.service.calendar_availability(
                actor=self.actor, category=self.category.currentData(),
                party_size=self.adults.value() + self.children.value(), start=start, end=end,
            )
            self.calendar_loaded = True
            self.calendar.setMinimumDate(QDate(availability.today.year, availability.today.month, availability.today.day))
            if availability.maximum_capacity != self.maximum_capacity:
                self.maximum_capacity = availability.maximum_capacity
                previous_size = self.adults.value() + self.children.value()
                self._limit_party()
                if previous_size != self.adults.value() + self.children.value():
                    self.invalidate_room()
                    self.calendar.nights.clear()
                    self.refresh_calendar()
                    return
            self.capacity_note.setText(tr("reservation_capacity_max", count=self.maximum_capacity)
                                       if self.maximum_capacity else tr("reservation_no_capacity"))
            self.calendar.nights.update(availability.nights)
            self.calendar.updateCells()
            self._update_next()
        except AuthorizationError:
            self._revoke()
        except ReservationError as error:
            self.calendar_loaded = False
            self._display_error(error.code)

    def _load_range(self, arrival, departure):
        start = arrival
        while start < departure:
            if start in self.calendar.nights:
                start += timedelta(days=1)
                continue
            end = start + timedelta(days=min(42, (departure - start).days))
            try:
                result = self.service.calendar_availability(
                    actor=self.actor, category=self.category.currentData(),
                    party_size=self.adults.value() + self.children.value(), start=start, end=end,
                )
            except AuthorizationError:
                self._revoke()
                return
            except ReservationError as error:
                self._display_error(error.code)
                return
            self.calendar.nights.update(result.nights)
            # Stop querying as soon as a missing or blocked night rules out this range.
            if not calendar_range_available(self.calendar.nights, arrival, end):
                return
            start = end

    def _limit_party(self):
        limit = max(1, self.maximum_capacity)
        with QSignalBlocker(self.adults), QSignalBlocker(self.children):
            self.adults.setMaximum(limit)
            self.children.setMaximum(limit - self.adults.value())
            self.adults.setMaximum(limit - self.children.value())
        self._sync_child_ages(self.children.value())

    def _criteria_changed(self, *_):
        self._limit_party()
        self._category_changed()

    def _category_changed(self, *_):
        self._invalidate_criteria()
        self.refresh_calendar()

    def _invalidate_criteria(self):
        self.calendar.nights.clear()
        self.calendar.updateCells()
        self.invalidate_room()
        self._update_progress()
        self._update_next()

    def _sync_child_ages(self, count):
        while len(self.child_ages) < count:
            age = _spin(-1, 17)
            age.setMinimumWidth(146)
            age.setSpecialValueText(tr("reservation_child_age"))
            age.valueChanged.connect(self.invalidate_room)
            self.child_ages.append(age)
            self.age_form.addRow(tr("reservation_child_number", number=len(self.child_ages)), age)
        while len(self.child_ages) > count:
            self.age_form.removeRow(self.child_ages.pop())
        self.invalidate_room()
        self._update_next()

    def _room_page(self, layout):
        self.room_note = _label(name="workspaceMuted")
        layout.addWidget(self.room_note)
        self.room_table = _table("booking_room", "room_category", "room_capacity", "room_nightly_rate",
                                 "reservation_nights", "booking_total_price")
        self.room_table.itemSelectionChanged.connect(self._room_changed)
        layout.addWidget(self.room_table)
        refresh = QPushButton(tr("refresh"))
        refresh.clicked.connect(self.refresh_rooms)
        layout.addWidget(refresh, alignment=Qt.AlignmentFlag.AlignLeft)

    def _guest_page(self, layout):
        self.guest_mode = QComboBox()
        self.guest_mode.addItem(tr("reservation_existing_guest"))
        self.guest_mode.addItem(tr("guest_register"))
        layout.addWidget(self.guest_mode)
        self.guest_pages = QStackedWidget()
        self.guest_mode.currentIndexChanged.connect(self._guest_mode_changed)
        layout.addWidget(self.guest_pages)
        existing = QWidget()
        box = QVBoxLayout(existing)
        box.setContentsMargins(0, 0, 0, 0)
        search = QHBoxLayout()
        self.guest_search = QLineEdit()
        self.guest_search.setPlaceholderText(tr("guest_search_placeholder"))
        self.guest_search.returnPressed.connect(self.search_guests)
        search.addWidget(self.guest_search, 1)
        button = QPushButton(tr("search"))
        button.clicked.connect(self.search_guests)
        search.addWidget(button)
        self.more_guests = QPushButton(tr("reservation_more_guests"))
        self.more_guests.setEnabled(False)
        self.more_guests.clicked.connect(lambda: self.search_guests(more=True))
        search.addWidget(self.more_guests)
        box.addLayout(search)
        self.guest_table = _table("guest_name", "guest_phone", "guest_email")
        self.guest_table.itemSelectionChanged.connect(self.select_guest)
        box.addWidget(self.guest_table)
        self.guest_selection = _label(tr("reservation_guest_none"), "workspaceMuted")
        box.addWidget(self.guest_selection)
        self.guest_pages.addWidget(existing)
        new = QWidget()
        form = QVBoxLayout(new)
        form.setContentsMargins(0, 0, 0, 0)
        form.addWidget(_label(tr("reservation_guest_draft"), "workspaceMuted"))
        self.guest_validation = _label(name="workspaceMuted")
        form.addWidget(self.guest_validation)
        self.guest_form = GuestRegistrationForm()
        for field in self.guest_form.fields.values():
            field.textChanged.connect(self._update_next)
        form.addWidget(self.guest_form)
        form.addStretch()
        self.guest_pages.addWidget(new)
        self.guest_loaded = False
        self.guest_query = ""

    def _guest_mode_changed(self, index):
        self.guest_pages.setCurrentIndex(index)
        self._update_next()

    def _party_page(self, layout):
        self.party_note = _label(name="workspaceMuted")
        layout.addWidget(self.party_note)
        self.occupant_rows = QVBoxLayout()
        layout.addLayout(self.occupant_rows)
        actions = QHBoxLayout()
        self.add_buttons = {}
        for kind in ("adult", "child"):
            button = QPushButton(tr("reservation_add_" + kind))
            button.clicked.connect(lambda checked=False, value=kind: self.add_occupant(value))
            self.add_buttons[kind] = button
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)

    def _review_page(self, layout):
        self.review_form = self._form(layout)

    def _stay(self):
        return ReservationStay(self.calendar.arrival, self.calendar.departure,
                               self.category.currentData(), self.adults.value(), self.children.value(),
                               tuple(field.value() for field in self.child_ages))

    def invalidate_room(self, *_):
        self.selected_room = self.quote = self.reviewed_draft = None
        self.rooms = ()
        self.room_table.setRowCount(0)

    def _room_changed(self):
        self.selected_room = self.quote = self.reviewed_draft = None
        row = _selected_row(self.room_table)
        if row is not None and row < len(self.rooms):
            self.selected_room = self.rooms[row].room
        self._update_next()

    def _search_rooms(self):
        selected_id = self.selected_room.room_id if self.selected_room is not None else None
        rooms = self.service.search_rooms(actor=self.actor, stay=self._stay())
        self.invalidate_room()
        self.rooms = rooms
        _fill(self.room_table, [(entry.room.number, _category(entry.room.category), entry.room.capacity,
                                 _amount(entry.quote.nightly_rate), entry.quote.nights, _amount(entry.quote.total))
                                for entry in self.rooms])
        for row, entry in enumerate(rooms):
            if entry.room.room_id == selected_id:
                self.room_table.selectRow(row)
                break
        self.room_note.setText(tr("reservation_room_hint" if self.rooms else "reservation_no_rooms"))
        self._show_step(1)

    def refresh_rooms(self):
        try:
            self._search_rooms()
        except AuthorizationError:
            self._revoke()
        except ReservationError as error:
            self._display_error(error.code)

    def search_guests(self, *, more=False):
        self._clear_message()
        query = self.guest_query if more else self.guest_search.text()
        after = self.guests[-1].guest_id if more and self.guests else None
        try:
            guests, has_more = self.guest_service.list_guests(actor=self.actor, search=query, after_id=after)
        except AuthorizationError:
            self._revoke()
            return
        except GuestError as error:
            self._display_error(str(error))
            return
        self.guest_loaded = True
        self.guest_query = query
        self.guests = guests
        self.more_guests.setEnabled(has_more)
        with QSignalBlocker(self.guest_table):
            _fill(self.guest_table, [(guest.full_name, guest.phone, guest.email) for guest in guests])
        for row, guest in enumerate(guests):
            if self.selected_guest is not None and guest.guest_id == self.selected_guest.guest_id:
                self.guest_table.selectRow(row)
                break
        if not guests:
            self.message.setText(tr("guest_empty"))
            self.message.show()

    def select_guest(self, *_):
        row = _selected_row(self.guest_table)
        if row is not None and row < len(self.guests):
            self.selected_guest = self.guests[row]
            self.guest_selection.setText(tr("reservation_selected_guest", name=self.selected_guest.full_name,
                                            guest_id=self.selected_guest.guest_id))
        self._update_next()

    def _required(self, kind):
        return self.adults.value() - 1 if kind == "adult" else self.children.value()

    def add_occupant(self, kind):
        if sum(editor.kind == kind for editor in self.occupants) >= self._required(kind):
            return
        editor = OccupantEditor(kind)
        editor.remove_requested.connect(self.remove_occupant)
        self.occupants.append(editor)
        self.occupant_rows.addWidget(editor)
        if kind == "child":
            remaining = [field.value() for field in self.child_ages]
            for child in self.occupants[:-1]:
                if child.kind == "child" and child.age.value() in remaining:
                    remaining.remove(child.age.value())
            if remaining:
                editor.age.setValue(remaining[0])
        self._party_summary()

    def remove_occupant(self, editor):
        self.occupants.remove(editor)
        self.occupant_rows.removeWidget(editor)
        editor.hide()
        editor.deleteLater()
        self._party_summary()

    def _party_summary(self):
        adults = 1 + sum(editor.kind == "adult" for editor in self.occupants)
        children = len(self.occupants) + 1 - adults
        self.party_note.setText(tr("reservation_party_note", adults=adults, children=children,
                                  expected_adults=self.adults.value(), expected_children=self.children.value()))
        for kind, count in (("adult", adults - 1), ("child", children)):
            required = self._required(kind)
            self.add_buttons[kind].setVisible(required > 0)
            self.add_buttons[kind].setEnabled(count < required)

    def _lead_guest(self):
        if self.guest_mode.currentIndex() == 1:
            guest = self.guest_form.read()
            guest.validated_fields()
            return None, guest
        if self.selected_guest is None:
            raise ReservationError("invalid_guest_selection")
        return self.selected_guest.guest_id, None

    def _read_occupants(self):
        editors = self.occupants if self._has_companions() else ()
        if any(sum(editor.kind == kind for editor in editors) != self._required(kind)
               for kind in ("adult", "child")):
            raise ReservationError("occupant_count_mismatch")
        return tuple(editor.value(index) for index, editor in enumerate(editors, start=1))

    def _review(self):
        guest_id, new_guest = self._lead_guest()
        draft = ReservationDraft(
            self._stay(), self.selected_room.room_id, guest_id, new_guest, self._read_occupants(),
            special_requests=self.special.toPlainText(),
        )
        current = self.service.validate_draft(actor=self.actor, draft=draft)
        changed = current != self.quote
        self.quote, self.reviewed_draft = current, draft
        self._render_review()
        self._show_step(4)
        if changed:
            self._display_error("quote_review_required")

    def _render_review(self):
        draft, quote = self.reviewed_draft, self.quote
        lead = self.selected_guest.full_name if draft.new_guest is None else (
            f"{draft.new_guest.last_name} {draft.new_guest.first_name}"
        )
        while self.review_form.rowCount():
            self.review_form.removeRow(0)
        rows = [
            ("booking_check_in", draft.stay.check_in.strftime("%d.%m.%Y")),
            ("booking_check_out", draft.stay.check_out.strftime("%d.%m.%Y")),
            ("reservation_nights", quote.nights),
            ("booking_room", tr("label_separator", left=self.selected_room.number, right=_category(draft.stay.category))),
            ("room_capacity", self.selected_room.capacity),
            ("booking_guest", lead),
            ("booking_party", tr("booking_party_value", adults=draft.stay.adults, children=draft.stay.children)),
        ]
        for occupant in draft.occupants:
            detail = (occupant.birth_date.strftime("%d.%m.%Y") if occupant.birth_date else
                      tr("reservation_age_value", age=occupant.age_at_arrival))
            rows.append(("reservation_" + occupant.kind, tr("label_separator", left=f"{occupant.last_name} {occupant.first_name}", right=detail)))
        rows.extend((
            ("reservation_combined_requests", (draft.special_requests or "").strip()),
            ("room_nightly_rate", _amount(quote.nightly_rate)),
            ("booking_total_price", _amount(quote.total)),
        ))
        sections = {"booking_check_in": "reservation_step_stay", "booking_guest": "reservation_step_guest",
                    "reservation_combined_requests": "reservation_combined_requests", "room_nightly_rate": "reservation_price"}
        for key, value in rows:
            if key in sections:
                self.review_form.addRow(_label(tr(sections[key]), "reservationSection"))
            name = "reservationTotal" if key == "booking_total_price" else ""
            if key == "reservation_combined_requests":
                self.review_form.addRow(_label(str(value or "—")))
            else:
                self.review_form.addRow(_label(tr(key), "workspaceMuted"), _label(str(value or "—"), name))

    def _has_companions(self):
        return self.adults.value() > 1 or self.children.value() > 0

    def _update_next(self, *_):
        index = self.stack.currentIndex()
        enabled = True
        if index == 0:
            arrival, departure = self.calendar.arrival, self.calendar.departure
            enabled = bool(arrival and departure and calendar_range_available(self.calendar.nights, arrival, departure)
                           and all(field.value() >= 0 for field in self.child_ages))
        elif index == 1:
            enabled = self.selected_room is not None
        elif index == 2:
            try:
                self._lead_guest()
            except (GuestError, ReservationError) as error:
                enabled = False
                if self.guest_mode.currentIndex() == 1:
                    self.guest_validation.setText(tr(str(error)))
            else:
                self.guest_validation.clear()
        self.next_button.setEnabled(enabled and not self.busy and self.confirmation is None)

    def _update_progress(self):
        index = self.stack.currentIndex()
        has_companions = self._has_companions()
        step = index + 1 - int(index == 4 and not has_companions)
        self.progress.setText(tr("reservation_progress", step=step, total=4 + int(has_companions)))

    def _show_step(self, index):
        self._clear_message()
        self.stack.setCurrentIndex(index)
        self._update_progress()
        self.heading.setText(tr(_STEPS[index]))
        self.back_button.setVisible(index > 0)
        self.next_button.setText(tr({0: "reservation_search_rooms", 4: "reservation_confirm"}.get(index, "guest_next")))
        if index == 3:
            self._party_summary()
        self._update_next()

    def back(self):
        index = self.stack.currentIndex()
        if index > 0 and not self.busy:
            self._show_step(2 if index == 4 and not self._has_companions() else index - 1)

    def _room_conflict(self):
        self.invalidate_room()
        self._show_step(1)
        self.room_note.setText(tr("reservation_no_rooms"))
        try:
            self._search_rooms()
        except ReservationError:
            self.room_note.setText(tr("reservation_read_failed"))
        self._display_error("room_unavailable")

    def advance(self):
        if self.busy or not self.next_button.isEnabled():
            return
        self.busy = True
        self.next_button.setEnabled(False)
        self._clear_message()
        index = self.stack.currentIndex()
        try:
            if index == 0:
                self._search_rooms()
            elif index == 1:
                if self.selected_room is None:
                    raise ReservationError("reservation_select_room")
                self.quote = self.service.calculate_quote(actor=self.actor, stay=self._stay(),
                                                          room_id=self.selected_room.room_id)
                self._show_step(2)
                if not self.guest_loaded and self.guest_mode.currentIndex() == 0:
                    self.search_guests()
            elif index == 2:
                self._lead_guest()
                if self._has_companions():
                    self._show_step(3)
                else:
                    self._review()
            elif index == 3:
                self._review()
            elif index == 4:
                self.confirmation = self.service.confirm(actor=self.actor, draft=self.reviewed_draft,
                                                         reviewed_quote=self.quote)
                self.guest_form.fields["document_number"].clear()
                self.accept()
        except QuoteReviewRequired as error:
            self.quote = error.current_quote
            self._render_review()
            self._display_error(error.code)
        except RoomUnavailableError:
            try:
                self._room_conflict()
            except AuthorizationError:
                self._revoke()
        except AuthorizationError:
            self._revoke()
        except GuestError as error:
            self._display_error(str(error))
        except ReservationError as error:
            if index in (2, 3, 4) and (error.code.startswith(("guest_error_", "invalid_guest_"))
                                    or error.code == "guest_not_found"):
                self._show_step(2)
            elif index == 4 and self._has_companions() and (error.code.startswith(("occupant_", "invalid_occupant_", "invalid_adult_"))
                                      or error.code == "invalid_child_ages"):
                self._show_step(3)
            self._display_error(error.code)
        finally:
            self.busy = False
            self._update_next()

    def _display_error(self, code):
        self.message.setText(tr(code if code in TEXT else "reservation_read_failed"))
        self.message.show()

    def _clear_message(self):
        self.message.clear()
        self.message.hide()

    def _revoke(self):
        self.guest_form.fields["document_number"].clear()
        self.reject()
        self.access_revoked.emit()
