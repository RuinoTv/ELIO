"""Catalogue parity, persistent preferences and state-preserving Qt bindings."""
import ast
import os
from pathlib import Path
import string
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock

from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox
from localization import tr, set_language, current_language, tooltip
from localization.ru import TEXT as RU
from localization.kk import TEXT as KK
from localization.widgets import QLabel, QComboBox, QTableWidget, QTableWidgetItem, QLineEdit, QSpinBox, language_selector


class LocalizationRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        set_language("ru", persist=False)
        self.addCleanup(set_language, "ru", persist=False)

    def test_catalogues_have_identical_keys_and_format_fields(self):
        self.assertEqual(set(RU), set(KK))
        formatter = string.Formatter()
        for key in RU:
            with self.subTest(key=key):
                self.assertTrue(KK[key].strip())
                self.assertEqual({field for _, field, _, _ in formatter.parse(RU[key]) if field is not None},
                                 {field for _, field, _, _ in formatter.parse(KK[key]) if field is not None})
        for name in ("ru", "kk"):
            tree = ast.parse((Path(__file__).resolve().parents[1] / "localization" / (name + ".py")).read_text(encoding="utf-8"))
            node = next(node.value for node in tree.body if isinstance(node, ast.Assign))
            keys = [node.value for node in node.keys]
            self.assertEqual(len(keys), len(set(keys)))

    def test_unknown_language_falls_back_to_russian(self):
        set_language("kk", persist=False)
        self.assertEqual(tr("nav_guests"), KK["nav_guests"])
        set_language("unknown", persist=False)
        self.assertEqual(current_language(), "ru")
        self.assertEqual(tr("nav_guests"), RU["nav_guests"])

    def test_binding_translates_only_marked_presentation_and_preserves_input(self):
        title, raw = QLabel(tr("nav_guests")), QLabel(RU["nav_guests"])
        edit = QLineEdit()
        edit.setText("Введённый текст / енгізілген мәтін")
        edit.setPlaceholderText(tr("guest_search_placeholder"))
        set_language("kk", persist=False)
        self.assertEqual(title.text(), KK["nav_guests"])
        self.assertEqual(raw.text(), RU["nav_guests"])
        self.assertEqual(edit.text(), "Введённый текст / енгізілген мәтін")
        self.assertEqual(edit.placeholderText(), KK["guest_search_placeholder"])
        title.setText("user data")
        set_language("ru", persist=False)
        self.assertEqual(title.text(), "user data")

    def test_table_headers_status_cells_tooltips_and_itemdata_update(self):
        table = QTableWidget(1, 2)
        table.setHorizontalHeaderLabels([tr("booking_guest"), tr("booking_status")])
        table.setItem(0, 0, QTableWidgetItem("Имя из базы"))
        status = QTableWidgetItem(str(tr("status_cancelled")))
        status.setToolTip(tooltip(tr("status_cancelled")))
        table.setItem(0, 1, status)
        table.selectRow(0)
        combo = QComboBox()
        combo.addItem(tr("status_reserved"), "reserved")
        combo.addItem(tr("status_cancelled"), "cancelled")
        combo.setCurrentIndex(1)
        changed = Mock()
        combo.currentIndexChanged.connect(changed)
        for language in ("kk", "ru", "kk"):
            set_language(language, persist=False)
        self.assertEqual(table.horizontalHeaderItem(0).text(), KK["booking_guest"])
        self.assertEqual(status.text(), KK["status_cancelled"])
        self.assertIn(KK["status_cancelled"], status.toolTip())
        self.assertEqual(table.item(0, 0).text(), "Имя из базы")
        self.assertEqual(combo.currentData(), "cancelled")
        self.assertEqual(combo.currentText(), KK["status_cancelled"])
        self.assertEqual(table.currentRow(), 0)
        changed.assert_not_called()

    def test_dynamic_messages_nested_values_and_special_value_text(self):
        label = QLabel(tr("room_details", room="101", category=tr("room_category_business"), floor=2, capacity=3))
        spin = QSpinBox()
        spin.setSpecialValueText(tr("reservation_child_age"))
        error = QLabel(tr("guest_registered_success", guest_id=42))
        set_language("kk", persist=False)
        self.assertIn(KK["room_category_business"], label.text())
        self.assertIn("101", label.text())
        self.assertEqual(spin.specialValueText(), KK["reservation_child_age"])
        self.assertEqual(error.text(), KK["guest_registered_success"].format(guest_id=42))
        error.clear()
        set_language("ru", persist=False)
        self.assertEqual(error.text(), "")

    def test_selector_has_exact_languages_and_no_duplicate_callbacks(self):
        selector, other = language_selector(), language_selector()
        self.assertEqual([selector.itemData(i) for i in range(selector.count())], ["ru", "kk"])
        changed = Mock()
        other.currentIndexChanged.connect(changed)
        # Avoid altering the real preference: tests use an isolated QSettings directory.
        selector.setCurrentIndex(1)
        self.assertEqual(current_language(), "kk")
        self.assertEqual(other.currentData(), "kk")
        changed.assert_not_called()

    def test_native_input_and_confirmation_dialogs_update_while_open(self):
        prompt = QInputDialog()
        self.addCleanup(prompt.close)
        prompt.setWindowTitle(tr("employee_account_create"))
        prompt.setLabelText(tr("employee_account_username_rule"))
        prompt.setTextValue("retained username")
        prompt.show()
        box = QMessageBox()
        self.addCleanup(box.close)
        box.setWindowTitle(tr("cleaning_complete"))
        box.setText(tr("cleaning_confirm", room="103"))
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.show()
        self.app.processEvents()
        set_language("kk", persist=False)
        self.assertEqual(prompt.windowTitle(), KK["employee_account_create"])
        self.assertEqual(prompt.labelText(), KK["employee_account_username_rule"])
        self.assertEqual(prompt.textValue(), "retained username")
        self.assertEqual(box.text(), KK["cleaning_confirm"].format(room="103"))
        self.assertEqual(box.windowTitle(), KK["cleaning_complete"])
        self.assertIn(KK["qt_yes"], box.button(QMessageBox.StandardButton.Yes).text().replace("&", ""))

    def test_restart_persistence_default_and_unknown_preference(self):
        with tempfile.TemporaryDirectory(prefix="elio-language-restart-") as directory:
            prefix = """import sys
from PySide6.QtCore import QSettings
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat,QSettings.Scope.UserScope,sys.argv[1])
"""
            def execute(code):
                env = os.environ | {"PYTHONIOENCODING": "utf-8", "DB_NAME": "RRRT_reservation_service_test"}
                result = subprocess.run([sys.executable, "-B", "-c", prefix + code, directory],
                                        cwd=Path(__file__).resolve().parents[1], env=env,
                                        capture_output=True, text=True, encoding="utf-8", check=True)
                return result.stdout.strip()
            self.assertEqual(execute("from localization import current_language; print(current_language())"), "ru")
            execute("from localization import set_language; set_language('kk')")
            self.assertEqual(execute("from localization import current_language; print(current_language())"), "kk")
            execute("s=QSettings(QSettings.defaultFormat(),QSettings.Scope.UserScope,'ELIO','LuxuryHotel'); s.setValue('interface/language','unsupported'); s.sync()")
            self.assertEqual(execute("from localization import current_language; print(current_language())"), "ru")
