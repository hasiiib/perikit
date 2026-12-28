"""Start with the computer, run only once, and show tray names on GNOME."""
from __future__ import annotations

import getpass
import os
import re
import shutil
import sys
import threading
import time
from multiprocessing.connection import Client, Listener
from pathlib import Path

from . import __version__, shell, storage

HIDDEN = "--hidden"                # starts in the tray without a window


# ----- start with the computer -----
def _autostart() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library/LaunchAgents/io.github.hasiiib.perikit.plist"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart/perikit.desktop"


def wait_for_tray(seconds: float = 40) -> bool:
    """Right after login, the Linux desktop may not have its tray yet, and Qt looks for it only once."""
    if not sys.platform.startswith("linux") or not shutil.which("busctl"):
        return True
    name, end = "org.kde.StatusNotifierWatcher", time.monotonic() + seconds
    while time.monotonic() < end:
        if (shell.output("busctl", "--user", "get-property", name, "/StatusNotifierWatcher", name,
                         "IsStatusNotifierHostRegistered") or "").split() == ["b", "true"]:
            return True
        time.sleep(1)
    return False


_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


def starts_with_computer() -> bool:
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN) as key:
                return bool(winreg.QueryValueEx(key, "Perikit")[0])
        except OSError:
            return False
    return _autostart().is_file()


def start_with_computer(on: bool) -> None:
    program = sys.executable
    if sys.platform == "win32":
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN) as key:
            if on:
                winreg.SetValueEx(key, "Perikit", 0, winreg.REG_SZ, f'"{program}" {HIDDEN}')
            elif starts_with_computer():
                winreg.DeleteValue(key, "Perikit")
        return
    path = _autostart()
    if not on:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        import plistlib
        path.write_bytes(plistlib.dumps({"Label": path.stem, "ProgramArguments": [program, HIDDEN], "RunAtLoad": True}))
    else:
        quoted = re.sub(r'(["`$\\])', r"\\\1", program).replace("%", "%%")
        path.write_text("[Desktop Entry]\nType=Application\nName=Perikit\nComment=Battery of wireless devices\n"
                        f'Exec="{quoted}" {HIDDEN}\nIcon=perikit\nTerminal=false\nX-GNOME-Autostart-enabled=true\n',
                        encoding="utf-8")


# ----- one running copy -----
def _address() -> str:
    if sys.platform == "win32":
        return rf"\\.\pipe\perikit-{getpass.getuser()}"
    return str(storage.DATA / "app.sock")


def _knock(message: str) -> str:
    try:
        with Client(_address()) as line:
            line.send_bytes(message.encode())
            return line.recv_bytes(100).decode() if line.poll(3) else ""
    except (OSError, EOFError, ValueError):
        return ""


def hand_over(quit_it: bool = False) -> bool:
    """Show the window of the copy that already runs. False: there is none, or it made room for this version."""
    token = os.environ.get("XDG_ACTIVATION_TOKEN", "")
    answer = _knock("quit" if quit_it else f"show {__version__} {token}")
    if answer != "bye":
        return answer == "ok"
    for _ in range(50):                # it is closing its devices
        if not _knock("ping"):
            break
        time.sleep(0.1)
    return False


class Door:
    """Waits for a second start of the app. `opened(token)` and `leave()` are called from its own thread."""

    def __init__(self, opened, leave):
        self._opened, self._leave, self._listener = opened, leave, None
        try:
            if sys.platform != "win32":
                Path(_address()).parent.mkdir(parents=True, exist_ok=True)
                Path(_address()).unlink(missing_ok=True)      # left behind by a crash; nobody answered it
            self._listener = Listener(_address())
        except (OSError, ValueError):
            return                     # the app also works without this
        threading.Thread(target=self._wait, daemon=True, name="door").start()

    def _wait(self) -> None:
        while (listener := self._listener) is not None:
            try:
                with listener.accept() as line:
                    if not line.poll(2):
                        continue
                    word, _, rest = line.recv_bytes(1000).decode(errors="replace").partition(" ")
                    version, _, token = rest.partition(" ")
                    other = word == "show" and version != __version__
                    line.send_bytes(b"pong" if word == "ping" else b"bye" if other or word == "quit" else b"ok")
                    if other or word == "quit":
                        self._leave()
                    elif word == "show":
                        self._opened(token if token.isprintable() else "")
            except (OSError, EOFError, ValueError):
                if self._listener is None:
                    return
                time.sleep(0.2)

    def close(self) -> None:
        listener, self._listener = self._listener, None
        if listener:
            listener.close()


# ----- names in the GNOME top bar -----
# GNOME draws tray icons without their tooltip. A small extension adds it, for Perikit's icons only.
HOVER = "perikit@hasiiib.github.io"
_SOURCE = Path(__file__).resolve().parent / "gnome"


def _extension() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "gnome-shell/extensions" / HOVER


def on_gnome() -> bool:
    return "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":") and bool(shutil.which("gsettings"))


def hover_names() -> bool:
    return (_extension() / "extension.js").is_file()


def show_hover_names(on: bool) -> None:
    """GNOME loads it at the next login."""
    if on:
        shutil.copytree(_SOURCE, _extension(), dirs_exist_ok=True)
    listed = re.findall(r"'([^']+)'", shell.output("gsettings", "get", "org.gnome.shell", "enabled-extensions") or "")
    wanted = [name for name in listed if name != HOVER] + ([HOVER] if on else [])
    if wanted != listed:
        shell.run("gsettings", "set", "org.gnome.shell", "enabled-extensions", str(wanted))
    if not on:
        shutil.rmtree(_extension(), ignore_errors=True)


def refresh_hover_names() -> None:
    """After an update, the extension of this version replaces the earlier one."""
    if hover_names() and (_extension() / "extension.js").read_bytes() != (_SOURCE / "extension.js").read_bytes():
        shutil.copytree(_SOURCE, _extension(), dirs_exist_ok=True)
