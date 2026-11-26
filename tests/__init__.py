"""Test-only local preference isolation; never read or change the user's language."""
import tempfile
from PySide6.QtCore import QSettings

_preferences = tempfile.TemporaryDirectory(prefix="elio-test-preferences-")
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, _preferences.name)
