"""The ⓘ window: version, updates, asking for a model, and credits."""
from __future__ import annotations

import platform
from urllib.parse import quote

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialog, QLineEdit, QTextEdit, QVBoxLayout

from .. import CONTACT, HOME_PAGE, __version__, updates
from ..storage import Preferences
from .session import Worker
from .widgets import button, label, panel, restyle, row

DAY_MS = 24 * 3600 * 1000
CREDITS = ("Perikit stands on the work of these projects: sharkfin, VIA and the QMK keyboard definitions, Vial, "
           "ak820-rs, Solaar, OpenRazer and Keymotion. It is not affiliated with any keyboard or mouse maker.")


class Updater(QObject):
    """Checks once at the start and then daily, unless the user turned that off."""

    changed = Signal()
    quit_wanted = Signal()

    def __init__(self, preferences: Preferences, check=updates.latest):
        super().__init__()
        self.preferences, self._check = preferences, check
        self.release: updates.Release | None = None
        self.text, self.kind = "", ""
        self.working = False
        self._worker = Worker("updates")
        self._timer = QTimer(self, interval=DAY_MS)
        self._timer.timeout.connect(self._automatic)

    @property
    def automatic(self) -> bool:
        return self.preferences.get("auto_update", True)

    def set_automatic(self, on: bool) -> None:
        self.preferences.set("auto_update", bool(on))

    def start(self) -> None:
        self._timer.start()
        self._automatic()

    def close(self) -> None:
        self._timer.stop()
        self._worker._pool.shutdown(wait=False, cancel_futures=True)

    def _automatic(self) -> None:
        if self.automatic:
            self.check(quiet=True)

    def _say(self, text: str, kind: str = "") -> None:
        self.text, self.kind = text, kind
        self.changed.emit()

    def check(self, quiet: bool = False) -> None:
        if self.working:
            return
        self.working = True
        self._say("" if quiet else "Checking…")

        def done(release):
            self.working, self.release = False, release
            self._say(f"Version {release.version} is available." if release else "" if quiet else
                      "You have the newest version.", "good")

        def failed(error):
            self.working = False
            self._say("" if quiet else error, "bad")       # being offline is no news
        self._worker._submit(self._check, done, failed)

    @property
    def can_install(self) -> bool:
        return bool(self.release and self.release.url and self.release.sha256 and updates.packaged())

    def update(self) -> None:
        """Download and start the installer, or show the page when this copy was not installed."""
        if not self.release or self.working:
            return
        if not self.can_install:
            QDesktopServices.openUrl(QUrl(self.release.page))
            return
        self.working, release = True, self.release
        self._say(f"Downloading version {release.version}…")

        def done(path):
            updates.install(path)
            self.quit_wanted.emit()

        def failed(error):
            self.working = False
            self._say(error, "bad")
        self._worker._submit(lambda: updates.download(release), done, failed)


class AboutDialog(QDialog):
    ask = Signal()

    def __init__(self, updater: Updater, parent=None):
        super().__init__(parent)
        self.updater = updater
        self.setWindowTitle("About Perikit")
        self.setFixedWidth(480)
        self.auto = QCheckBox("Look for new versions automatically")
        self.auto.setChecked(updater.automatic)
        self.auto.clicked.connect(updater.set_automatic)
        self.status = label("", "status", True)
        self.check = button("Check now", lambda: updater.check())
        self.install = button("Update now", updater.update, "primary")
        links = row(button("Website", lambda: QDesktopServices.openUrl(QUrl(HOME_PAGE)), "action"),
                    button("License (GPL-3.0)", lambda: QDesktopServices.openUrl(
                        QUrl(f"{HOME_PAGE}/blob/main/LICENSE")), "action"), None)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(label("Perikit", "start"))
        layout.addWidget(label(f"Version {__version__} · set up any keyboard and mouse in one place", "muted"))
        layout.addWidget(panel(label("Updates", "heading"), self.auto, self.status, row(self.check, self.install, None)))
        layout.addWidget(panel(
            label("Is your model missing?", "heading"),
            label("Send its details, and it can be added in a later version.", "muted", True),
            row(button("Ask for a model…", self.ask.emit), None)))
        layout.addWidget(label(CREDITS, "muted", True))
        layout.addLayout(links)
        updater.changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        updater = self.updater
        self.status.setText(updater.text)
        self.status.setVisible(bool(updater.text))
        restyle(self.status, kind=updater.kind)
        self.check.setEnabled(not updater.working)
        self.install.setVisible(bool(updater.release))
        self.install.setEnabled(not updater.working)
        self.install.setText("Update now" if updater.can_install else "Open the download page")


class AskDialog(QDialog):
    """Prepares a mail with everything needed to add a model. The user sends it from their own mail program."""

    def __init__(self, found, parent=None, device=None, names=None):
        super().__init__(parent)
        self.setWindowTitle("Ask for a model")
        self.setFixedWidth(480)
        self.device = QComboBox()
        for d in found:
            self.device.addItem((names or {}).get(d.key, d.name), d)
        self.device.addItem("Another device", None)
        if device in found:
            self.device.setCurrentIndex(found.index(device))
        self.model = QLineEdit(placeholderText="Brand and model, for example AJAZZ AK680 MAX")
        self.wish = QTextEdit()
        self.wish.setPlaceholderText("What should Perikit do with it?")
        self.wish.setFixedHeight(90)
        self.done_text = label("", "status", True)
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.addWidget(label("Ask for a model", "start"))
        layout.addWidget(label(f"This opens a mail to {CONTACT}. You can read and change it before you send it.",
                               "muted", True))
        for text, field in (("Device", self.device), ("Model", self.model), ("Wish", self.wish)):
            layout.addWidget(label(text))
            layout.addWidget(field)
        layout.addLayout(row(button("Copy text", self._copy), None, button("Close", self.reject),
                             button("Write mail", self._mail, "primary")))
        layout.addWidget(self.done_text)

    def body(self) -> str:
        d = self.device.currentData()
        lines = [f"Model: {self.model.text().strip() or (self.device.currentText() if d else '')}", f"Wish: {self.wish.toPlainText().strip()}", ""]
        if d:
            lines += [f"Device: {d.name} ({d.kind}, {d.link})", f"USB id: {d.vendor:04x}:{d.product:04x}"]
        return "\n".join([*lines, f"Perikit {__version__} on {platform.system()} {platform.release()}"])

    def url(self) -> str:
        model = self.model.text().strip() or self.device.currentText()
        return f"mailto:{CONTACT}?subject={quote(f'Perikit: please add {model}')}&body={quote(self.body())}"

    def _mail(self) -> None:
        if QDesktopServices.openUrl(QUrl(self.url())):
            self.accept()
        else:
            self._copy()

    def _copy(self) -> None:
        QApplication.clipboard().setText(self.body())
        self.done_text.setText(f"Copied. Paste it into a mail to {CONTACT}.")
