"""Profile files and small app preferences on disk."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path

from . import packets as p
from .defaults import Factory
from .keyboard import State

FORMATS = ("perikit-profile", "ak680-max-profile")   # the second is what earlier versions wrote


def _folders() -> tuple[Path, Path]:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming") / "Perikit"
        return base, base
    if sys.platform == "darwin":
        base = Path.home() / "Library/Application Support/Perikit"
        return base, base
    return (Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "perikit",
            Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "perikit")


DATA, CONFIG = _folders()
BACKUPS = DATA / "backups"


def adopt_old_files() -> None:
    """Take over backups and names saved while the app was called AK680 controller."""
    for folder in (DATA, CONFIG):
        old = folder.with_name("ak680-controller")
        if old.is_dir() and not folder.exists():
            shutil.copytree(old, folder)


def device_file(name: str) -> Path:
    """Where settings of a device that forgets them, or cannot report them, are kept."""
    return DATA / "devices" / f"{name}.json"


def write_json(path: Path, data: object) -> None:
    """Replace the file in one step, so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=1)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


class OtherModel(ValueError):
    """The file was made by a different keyboard model."""


def export_state(path: Path, state: State, macros: dict[int, bytes]) -> None:
    write_json(path, {
        "format": FORMATS[0], "version": 1, "board": state.model.id, "model": state.model.name, "firmware": state.firmware,
        "layers": [b"".join(layer).hex() for layer in state.layers],
        "fn": b"".join(state.fn).hex(),
        "switches": {str(c): v for c, v in state.switches.items()},
        "dks": {str(s): a.hex() for s, a in state.dks.items()},
        "lighting": asdict(state.lighting),
        "pictures": [{str(s): bytes(c).hex() for s, c in picture.items()} for picture in state.pictures],
        "macros": {str(s): blob.hex() for s, blob in macros.items()},
    })


def import_state(path: Path, current: State) -> tuple[State, dict[int, bytes]]:
    """Read and fully check a profile file before anything is sent."""
    try:
        if path.stat().st_size > 1_000_000:
            raise ValueError("too large")
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["format"] not in FORMATS or data["version"] != 1:
            raise ValueError("wrong format")
        if data.get("board", 2255) != current.model.id:
            raise OtherModel(data.get("model", f"board {data['board']}"))
        layers = [_entries(text) for text in data["layers"]]
        columns = {int(c): [int(v) for v in values] for c, values in data["switches"].items()}
        if len(layers) != 4 or set(columns) != set(current.switches):
            raise ValueError("incomplete")
        for column, values in columns.items():
            if len(values) != p.SLOTS:
                raise ValueError("incomplete")
            for slot, value in enumerate(values[:126]):
                p.set_switch(column, slot, value)
        dks = {int(s): bytes.fromhex(a) for s, a in data["dks"].items()}
        for slot, actions in dks.items():
            p.set_dks_actions(slot, actions)
        light = data["lighting"]
        lighting = p.Lighting(**{**light, "rgb": tuple(light["rgb"])})
        p.set_lighting(lighting)
        macros = {int(s): bytes.fromhex(b) for s, b in data["macros"].items()}
        for slot, blob in macros.items():
            if len(blob) != p.MACRO_BYTES:
                raise ValueError("bad macro")
            if blob.strip(b"\xff\0"):
                p.set_macro(slot, blob)
        fn = _entries(data["fn"])
        pictures = [{int(s): tuple(bytes.fromhex(c)) for s, c in picture.items()}
                    for picture in data["pictures"]] if "pictures" in data else current.pictures
        if len(pictures) != len(current.pictures) or any(len(c) != 3 for pic in pictures for c in pic.values()):
            raise ValueError("bad picture")
        for picture in pictures:
            p.set_picture(0, picture)
    except OtherModel as exc:
        raise ValueError(f"This file is for another keyboard: {exc}.") from exc
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("This is not a valid profile file.") from exc
    return replace(current, lighting=lighting, layers=layers, fn=fn, switches=columns, dks=dks,
                   pictures=pictures), macros


def _entries(text: str) -> list[bytes]:
    raw = bytes.fromhex(text)
    if len(raw) != p.LAYER_BYTES:
        raise ValueError("incomplete")
    return p.split_entries(raw)


def first_seen(state: State, folder: Path | None = None) -> Factory:
    """Reset values for boards without a factory table: what this app saw first.

    The file is written once per board and Windows/Mac mode and never changed after that.
    """
    path = (folder or DATA / "first-seen") / f"{state.model.id}.json"
    system = str(int(state.options.mac))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        keys, fn = _entries(data["keys"]), {int(s): _entries(text) for s, text in data["fn"].items()}
        switches = {int(c): [int(v) for v in values] for c, values in data["switches"].items()}
        if set(switches) != set(state.switches) or any(len(v) != p.SLOTS for v in switches.values()):
            raise ValueError("incomplete")
    except FileNotFoundError:
        keys, fn = list(state.layers[0]), {}
        switches = {c: list(v) for c, v in state.switches.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"The saved first settings are damaged. Move {path} away and try again.") from exc
    if int(system) not in fn:
        fn[int(system)] = list(state.fn)
        write_json(path, {"keys": b"".join(keys).hex(), "fn": {str(s): b"".join(v).hex() for s, v in fn.items()},
                          "switches": {str(c): v for c, v in switches.items()}})
    return Factory(keys, fn, switches, known=False)


def remember(name: str, data: dict, folder: Path | None = None) -> dict:
    """The first state this app saw of a device, which is what Reset goes back to."""
    path = (folder or DATA / "first-seen") / f"{name}.json"
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(found, dict) and found.keys() >= data.keys():
            return found
    except FileNotFoundError:
        write_json(path, data)
    except (OSError, ValueError):
        pass
    return data


def backup_path(label: str) -> Path:
    return BACKUPS / f"{label}-{datetime.now():%Y%m%d-%H%M%S}.json"


class Preferences:
    """Macro names, device names and how the tray and the widget look."""

    def __init__(self, path: Path = CONFIG / "preferences.json"):
        self.path = path
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.data = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            self.data = {}

    def get(self, name: str, default):
        value = self.data.get(name, default)
        return value if isinstance(value, type(default)) else default

    def set(self, name: str, value) -> None:
        self.data[name] = value
        write_json(self.path, self.data)
