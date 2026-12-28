"""Run the system's own tools, also from the packaged app."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

from .transport import DeviceError


def environment() -> dict[str, str]:
    """The user's environment without the library path the packaged app adds for itself."""
    env = dict(os.environ)
    if getattr(sys, "frozen", False):
        before = env.pop("LD_LIBRARY_PATH_ORIG", None)
        env.pop("LD_LIBRARY_PATH", None)
        if before:
            env["LD_LIBRARY_PATH"] = before
    return env


def _hidden() -> dict:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


def output(*command: str, timeout: float = 5) -> str | None:
    """What a command prints, or None when it is missing or fails."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=timeout,
                              env=environment(), **_hidden())
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def run(*command: str, timeout: float = 10) -> str:
    text = output(*command, timeout=timeout)
    if text is None:
        raise DeviceError(f"The system refused this change ({command[0]}).")
    return text


def as_root(script: str, text: str = "") -> None:
    """Run a fixed shell script after the desktop's own password question. `text` is its input."""
    if not shutil.which("pkexec"):
        raise DeviceError("This change needs the administrator, and this system has no password dialog (polkit).")
    done = subprocess.run(["pkexec", "/bin/sh", "-c", script], input=text, capture_output=True, text=True,
                          errors="replace", env=environment())
    if done.returncode in (126, 127) and not done.stderr.startswith("sh:"):
        raise DeviceError("Nothing was changed: the password was not given.")
    if done.returncode:
        raise DeviceError("The system refused this change. " + done.stderr.strip()[-200:])
