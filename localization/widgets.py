"""Qt adapters binding only explicitly translated presentation strings.

User input, raw database values and itemData are never translated by guessing
their contents. Switching updates existing objects instead of rebuilding pages.
"""
from PySide6 import QtWidgets as Qt
from PySide6.QtCore import QLocale
from localization import LocalizedText, manager, current_language, set_language, tr


class _Common:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        manager.attach()
        self.setLocale(QLocale(current_language() + "_KZ"))

    def setWindowTitle(self, text):
        manager.bind(self, "setWindowTitle", text)
        super().setWindowTitle(text)

    def setToolTip(self, text):
        manager.bind(self, "setToolTip", text)
        super().setToolTip(text)

    def setAccessibleName(self, text):
        manager.bind(self, "setAccessibleName", text)
        super().setAccessibleName(text)

    def setPlaceholderText(self, text):
        manager.bind(self, "setPlaceholderText", text)
        super().setPlaceholderText(text)

    def setSpecialValueText(self, text):
        manager.bind(self, "setSpecialValueText", text)
        super().setSpecialValueText(text)


class _Text(_Common):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        text = args[0] if args and isinstance(args[0], str) else kwargs.get("text")
        if isinstance(text, LocalizedText):
            manager.bind(self, "setText", text)

    def setText(self, text):
        manager.bind(self, "setText", text)
        super().setText(text)

    def clear(self):
        manager.bind(self, "setText", "")
        super().clear()


for _name in ("QLabel", "QPushButton", "QToolButton", "QCheckBox", "QRadioButton"):
    globals()[_name] = type(_name, (_Text, getattr(Qt, _name)), {"__module__": __name__})
for _name in ("QWidget", "QMainWindow", "QDialog", "QLineEdit", "QPlainTextEdit", "QTextBrowser",
              "QSpinBox", "QDoubleSpinBox", "QDateEdit", "QTimeEdit", "QCalendarWidget", "QGroupBox"):
    globals()[_name] = type(_name, (_Common, getattr(Qt, _name)), {"__module__": __name__})


class QComboBox(_Common, Qt.QComboBox):
    def addItem(self, *args, **kwargs):
        super().addItem(*args, **kwargs)
        text = args[0] if args and isinstance(args[0], str) else (args[1] if len(args) > 1 else kwargs.get("text"))
        manager.bind(self, "setItemText", text, (self.count() - 1,))

    def setItemText(self, index, text):
        manager.bind(self, "setItemText", text, (index,))
        super().setItemText(index, text)

    def clear(self):
        for key in list(manager.bindings.get(self, {})):
            if key[0] == "setItemText":
                manager.bindings[self].pop(key)
        super().clear()


class QTableWidgetItem(Qt.QTableWidgetItem):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if args and isinstance(args[0], LocalizedText):
            manager.bind(self, "setText", args[0])

    def setText(self, text):
        manager.bind(self, "setText", text)
        super().setText(text)

    def setToolTip(self, text):
        manager.bind(self, "setToolTip", text)
        super().setToolTip(text)


class QTableWidget(_Common, Qt.QTableWidget):
    def setHorizontalHeaderLabels(self, labels):
        for index, text in enumerate(labels):
            self.setHorizontalHeaderItem(index, QTableWidgetItem(text))


class QFormLayout(Qt.QFormLayout):
    def addRow(self, *args):
        if len(args) == 2 and isinstance(args[0], LocalizedText):
            args = (QLabel(args[0]), args[1])
        super().addRow(*args)


def language_selector(parent=None):
    combo = QComboBox(parent)
    combo.setAccessibleName(tr("shell_language"))
    combo.setToolTip(tr("shell_language_available"))
    combo.addItem("Русский", "ru")
    combo.addItem("Қазақша", "kk")
    combo.setCurrentIndex(combo.findData(current_language()))
    combo.currentIndexChanged.connect(lambda _: set_language(combo.currentData()))
    import weakref
    reference = weakref.ref(combo)
    def changed(language):
        import shiboken6
        target = reference()
        if target is not None and shiboken6.isValid(target):
            blocked = target.blockSignals(True)
            target.setCurrentIndex(target.findData(language))
            target.blockSignals(blocked)
    manager.changed.connect(changed)
    return combo
