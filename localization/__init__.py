"""Central RU/KK translations, local preference and live presentation bindings."""
import weakref
import shiboken6
from PySide6.QtCore import QObject, QSettings, Signal, QLocale, QTranslator, QEvent, QLibraryInfo
from PySide6.QtWidgets import QApplication, QMessageBox, QInputDialog
from localization.ru import TEXT


class LocalizedText(str):
    """Keep the translation expression through existing str(value) UI helpers."""
    def __new__(cls, expression):
        obj = super().__new__(cls, _resolve(expression))
        obj.expression = expression
        return obj

    def __str__(self):
        return self

    def __add__(self, other):
        return LocalizedText(("join", (self, other)))

    def __radd__(self, other):
        return LocalizedText(("join", (other, self)))


def _catalog(language):
    if language == "kk":
        from localization.kk import TEXT as kazakh
        return kazakh
    return TEXT


def _value(value):
    return _resolve(value.expression) if isinstance(value, LocalizedText) else value


def _resolve(expression):
    kind, value = expression
    if kind == "tooltip":
        from html import escape
        return "<p>" + escape(_value(value)) + "</p>"
    if kind == "join":
        return "".join(_value(part) for part in value)
    key, arguments = value
    return _catalog(current_language())[key].format(**{k: _value(v) for k, v in arguments.items()})


class _IdentityBindings:
    """Weak storage also supporting Qt items, which are not hashable."""
    def __init__(self):
        self.entries = {}

    def setdefault(self, target, default):
        key = id(target)
        if key not in self.entries:
            self.entries[key] = (weakref.ref(target, lambda _ref: self.entries.pop(key, None)), default)
        return self.entries[key][1]

    def get(self, target, default=None):
        entry = self.entries.get(id(target))
        return entry[1] if entry else default

    def __getitem__(self, target):
        return self.entries[id(target)][1]

    def items(self):
        return [(ref(), slots) for ref, slots in self.entries.values() if ref() is not None]


class LanguageManager(QObject):
    changed = Signal(str)

    def __init__(self):
        super().__init__()
        self.settings = QSettings(QSettings.defaultFormat(), QSettings.Scope.UserScope, "ELIO", "LuxuryHotel")
        self.language = self._valid(self.settings.value("interface/language", "ru"))
        self.bindings = _IdentityBindings()
        self.rendered = {}
        self._app = None
        self._translator = None
        self._native = None

    @staticmethod
    def _valid(value):
        return value if value in ("ru", "kk") else "ru"

    def bind(self, target, method, text, args=()):
        slots = self.bindings.setdefault(target, {})
        key = (method, args)
        if isinstance(text, LocalizedText):
            slots[key] = text.expression
        else:
            slots.pop(key, None)

    def attach(self):
        app = QApplication.instance()
        if app is not None and app is not self._app:
            self._app = app
            self._translator = _QtTranslator(app)
            self._native = QTranslator(app)
            self._native.load("qtbase_" + self.language, QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
            app.installTranslator(self._native)
            app.installTranslator(self._translator)

    def bind_native_dialog(self, watched):
        if isinstance(watched, (QMessageBox, QInputDialog)):
            fields = (("labelText", "setLabelText"), ("windowTitle", "setWindowTitle")) if isinstance(watched, QInputDialog) else (
                ("text", "setText"), ("windowTitle", "setWindowTitle"), ("informativeText", "setInformativeText"))
            for getter, setter in fields:
                expression = self.rendered.get(getattr(watched, getter)())
                if expression is not None:
                    self.bindings.setdefault(watched, {})[(setter, ())] = expression

    def set_language(self, language, *, persist=True):
        language = self._valid(language)
        if persist:
            self.settings.setValue("interface/language", language)
            self.settings.sync()
        self.attach()
        if language == self.language:
            return
        if self._app:
            for widget in self._app.allWidgets():
                self.bind_native_dialog(widget)
        self.language = language
        QLocale.setDefault(QLocale(language + "_KZ"))
        if self._app:
            self._app.removeTranslator(self._native)
            self._native.load("qtbase_" + language, QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
            self._app.installTranslator(self._native)
            self._app.removeTranslator(self._translator)
            self._app.installTranslator(self._translator)
        for target, bindings in list(self.bindings.items()):
            if not shiboken6.isValid(target):
                continue
            blocked = target.blockSignals(True) if hasattr(target, "blockSignals") else None
            try:
                for (method, args), expression in list(bindings.items()):
                    getattr(target, method)(*args, LocalizedText(expression))
            finally:
                if blocked is not None:
                    target.blockSignals(blocked)
        app = QApplication.instance()
        if app:
            for widget in app.allWidgets():
                if shiboken6.isValid(widget):
                    widget.setLocale(QLocale(language + "_KZ"))
                    QApplication.sendEvent(widget, QEvent(QEvent.Type.LanguageChange))
                    widget.update()
        self.changed.emit(language)


class _QtTranslator(QTranslator):
    def isEmpty(self):
        return False

    def translate(self, context, sourceText, disambiguation=None, n=-1):
        key = {"&Yes": "qt_yes", "Yes": "qt_yes", "&No": "qt_no", "No": "qt_no",
               "Cancel": "qt_cancel", "OK": "qt_ok", "Close": "close"}.get(sourceText)
        return str(tr(key)) if key else ""


manager = LanguageManager()
language_changed = manager.changed
QLocale.setDefault(QLocale(manager.language + "_KZ"))


def current_language():
    return manager.language


def set_language(language, *, persist=True):
    manager.set_language(language, persist=persist)


def tr(key: str, **values: object) -> str:
    result = LocalizedText(("key", (key, values)))
    manager.rendered[str.__str__(result)] = result.expression
    if len(manager.rendered) > 2048:
        manager.rendered.pop(next(iter(manager.rendered)))
    return result


_DISPLAY_KEYS = {
    "Manager": "position_manager", "Administrator": "position_administrator",
    "Receptionist": "position_receptionist", "Housekeeper": "position_housekeeper",
    "Housekeeping Supervisor": "position_housekeeping_supervisor",
    "Security Guard": "position_security_guard", "Maintenance Worker": "position_maintenance_worker",
    "Reception": "area_reception", "Rooms / Housekeeping": "area_housekeeping",
    "Administration": "area_administration", "Management": "area_management",
    "Maintenance": "area_maintenance", "Security": "area_security",
}


def display_value(value):
    key = _DISPLAY_KEYS.get(value)
    return tr(key) if key else value


def tooltip(value):
    if isinstance(value, LocalizedText):
        return LocalizedText(("tooltip", value))
    from html import escape
    return "<p>" + escape(str(value)) + "</p>"


__all__ = ["TEXT", "tr", "current_language", "set_language", "language_changed", "display_value"]
