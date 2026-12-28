"""Finds widgets that open as a window of their own by accident.

A widget that is shown before it has a parent is a window for a moment. On GNOME the mouse then shows "busy", because
the desktop waits for a window that never appears.
"""
from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QMainWindow, QMenu, QPushButton, QWidget


class Strays(QObject):
    def __init__(self):
        super().__init__()
        self.found = []
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, item, event):
        if event.type() == QEvent.Type.Show and isinstance(item, QWidget) and item.isWindow() \
                and not isinstance(item, (QMainWindow, QDialog, QMenu)) and (
                isinstance(item, (QPushButton, QComboBox)) or type(item) is QWidget or not type(item).__name__.startswith(("Q", "Card", "DevicePage"))):
            self.found.append(f"{type(item).__name__} {getattr(item, 'text', str)()}")
        return False

    def check(self):
        QApplication.instance().removeEventFilter(self)
        assert not self.found, f"opened as windows: {self.found[:5]}"
