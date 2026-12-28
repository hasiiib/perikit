"""Start the app."""
import sys

import shiboken6
from PySide6.QtCore import QEvent, QObject, Signal
from PySide6.QtWidgets import QApplication

from perikit import __version__, desktop, storage, updates


class Calls(QObject):
    """Carries a second start of the app from its thread to the window."""

    opened = Signal(str)
    left = Signal()


class App(QApplication):
    ending = Signal()              # Cmd+Q, or the computer shuts down
    front = Signal()

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.Quit:
            self.ending.emit()
        elif event.type() == QEvent.Type.ApplicationActivate:
            self.front.emit()
        return super().event(event)


def main() -> int:
    if "--version" in sys.argv:
        print(__version__)
        return 0
    if "--widget" in sys.argv:         # the battery card, started by the app itself
        from perikit.ui.widget import run_card
        return run_card()
    if "--quit" in sys.argv:
        desktop.hand_over(quit_it=True)
        return 0
    if desktop.hand_over():            # it runs already, perhaps only in the tray
        return 0
    hidden = desktop.HIDDEN in sys.argv and desktop.wait_for_tray()
    app = App(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Perikit")
    app.setApplicationVersion(__version__)
    app.setDesktopFileName("perikit")
    app.setStyle("Fusion")
    try:
        storage.adopt_old_files()
    except OSError:
        pass                       # the old copy stays where it is
    try:
        updates.clean()
        desktop.refresh_hover_names()
    except OSError:
        pass
    from perikit.ui.window import MainWindow
    window = MainWindow()
    window.start()
    hidden = hidden and window.tray.active
    app.ending.connect(window.ending)
    app.commitDataRequest.connect(window.ending)
    if sys.platform == "darwin":   # a click on the Dock icon
        app.front.connect(lambda: window.isVisible() or window.wake())
    window._pace(hidden)
    if not hidden:
        window.show()
    calls = Calls()
    calls.opened.connect(window.wake)
    calls.left.connect(window.quit)
    door = desktop.Door(calls.opened.emit, calls.left.emit)
    code = app.exec()
    door.close()
    shiboken6.delete(window)       # before the application goes, so nothing is left for it to delete
    return code


if __name__ == "__main__":
    sys.exit(main())
