"""What the operating system can change for any keyboard, mouse or touchpad.

This is how a laptop's own keyboard, or a device no other driver knows, still gets
key changes, backlight, typing speed and pointer settings. The device itself is not
written to, so these changes belong to this computer.
"""
from __future__ import annotations

import json
import os
import plistlib
import re
import sys
import time
from dataclasses import replace
from pathlib import Path

from . import actions, lamps, layout, shapes, shell
from .devices import Device
from .driver import LIGHTING, Control, Driver, Keymap
from .keycodes import LINUX_NAME, MEDIA, PC_SCAN
from .layout import GAP, UNIT, Place
from .transport import DeviceError

SHARED, MICE = "All keyboards on this computer", "All mice on this computer"
KEYS = tuple(usage for usage in PC_SCAN if usage < 104 or usage >= 224)      # what a drawing can hold
BUTTONS = ("Left", "Right", "Middle", "Back", "Forward")
HOLD = bytes(4)                                # a disabled key


def keyboard_places(keys=None) -> list[Place]:
    """A drawing whose slots are HID usages. Keys without one, such as Fn, get a number below zero."""
    return [Place(k.usage or -1 - i, layout.label(k.entry), k.x, k.y, k.w, k.h)
            for i, k in enumerate(keys or shapes.standard("full"))]


def mouse_places(there=range(5)) -> list[Place]:
    return [Place(i, BUTTONS[i], at * 2.2 * UNIT, 0, 2.1 * UNIT - GAP, 2.4 * UNIT) for at, i in enumerate(there)]


class System(Driver):
    """Shared part; the subclasses know one operating system each."""

    save_together = True
    remaps: tuple[str, ...] = ("keyboard",)
    note = "These changes are kept on this computer, not in the device."
    skip: frozenset[int] = frozenset()         # keys this system cannot reassign
    drawn_by: str | None = None                              # what the drawing was chosen by, if a keyboard has none of its own
    skipped: tuple[str, ...] = ()              # settings the device has itself
    lamp: lamps.Lamp | None = None             # the light under a laptop's own keyboard
    light_denied, light_note = False, ""

    def __init__(self, device: Device):
        super().__init__()
        self.device = device
        self.name, self.kind, self.link = device.name, device.kind, device.link
        self.battery, self.charging = device.battery, device.charging

    def load(self) -> None:
        self.controls, self.values = [], {}
        if self.kind in self.remaps:
            keyboard = self.kind == "keyboard"
            if keyboard:
                keys, self.drawn_by = shapes.for_device(self.device)
                self.places = keyboard_places(keys)
                # Every key counts, also one the drawing leaves out: it may have been changed before.
                own = {usage: actions.key(usage) for usage in KEYS if usage not in self.skip}
                if any(place.slot == 50 for place in self.places):       # systems treat both keys beside Enter as one
                    own[50] = actions.key(49)
            else:
                self.places = mouse_places(self._buttons())
                own = {p.slot: bytes([1, 0, 0xF0 + p.slot, 0]) for p in self.places}
            self.own = own
            self.layers = [Keymap("Keys" if keyboard else "Buttons", {**own, **{s: e for s, e in self._stored().items() if s in own}}, own)]
            self.actions = self._groups(keyboard)
            if keyboard:
                self.note += " Does the drawing look different from your keyboard? Choose Layout."
        self._load_settings()
        self.controls = [c for c in self.controls if c.key not in self.skipped]

    def _groups(self, keyboard: bool) -> dict:
        off = [("Disabled", HOLD)]
        if not keyboard:
            return {"Buttons": actions.GROUPS["Mouse"][:5] + off}
        out = {g: [(n, e) for n, e in actions.GROUPS[g] if e != actions.FN]
               for g in ("Letters & numbers", "Symbols", "Editing", "Modifiers", "F-keys", "Numpad", "Media")}
        out["Media"] = [(n, e) for n, e in out["Media"] if self._target(e)]
        out["Off"] = off
        return out

    def set_keys(self, layer: int, changes: dict[int, bytes]) -> None:
        keymap = self.layers[0]
        wanted = {**keymap.keys, **{s: bytes(e) for s, e in changes.items()}}
        if self.kind == "mouse" and not any(e == bytes([1, 0, 0xF0, 0]) for e in wanted.values()):
            raise DeviceError("Keep one button for the left click, or the mouse becomes hard to use.")
        for entry in wanted.values():
            if any(entry) and not self._target(entry):
                raise DeviceError("The system cannot give a key this action.")
        self._store({s: e for s, e in wanted.items() if e != keymap.own[s]})
        keymap.keys = wanted

    # ----- the light of a laptop's own keyboard -----
    def _load_light(self) -> None:
        if self.link != "Built in" or self.kind != "keyboard":
            return
        try:
            lamp = self.lamp = lamps.shared()
        except DeviceError:
            self.light_denied = True           # found, but this user may not open it yet
            return
        if lamp is None:
            return
        saved, group = lamp.saved, "Backlight"
        self.values["backlight"] = lamp.level()
        self.controls.append(Control("backlight", "Brightness", "range", group, LIGHTING, 0, lamp.top))
        if lamp.modes:
            self.values |= {"rgb_mode": saved["mode"], "rgb_speed": saved["speed"], "rgb_colour": tuple(saved["colour"]),
                            "rgb_second": tuple(saved["second"])}
            if len(lamp.modes) > 1:
                self.controls.append(Control(
                    "rgb_mode", "Effect", "choice", group, LIGHTING, options=lamp.modes,
                    hint="The keyboard cannot report its effect, so nothing is marked until you choose one"))
            self.controls.append(Control("rgb_colour", "Colour", "colour", group, LIGHTING))
            if lamp.two_colours:
                self.controls.append(Control("rgb_second", "Second colour", "colour", group, LIGHTING))
            if len(lamp.modes) > 1:
                self.controls.append(Control("rgb_speed", "Speed", "range", group, LIGHTING, 0, 2))
        if lamp.states:
            for name, text in lamps.STATES:
                self.values[f"lit_{name}"] = saved[name]
                self.controls.append(Control(
                    f"lit_{name}", text, "toggle", "Light the keyboard", LIGHTING, hint="" if name != lamps.STATES[-1][0] else
                    "The laptop cannot report these four. They are sent together when you change one"))
        if not lamp.tested:
            self.light_note = "The light of this laptop is supported by its protocol, not tested on this model."

    def visible(self, control):
        lamp, mode = self.lamp, self.values.get("rgb_mode")
        if lamp is None or not control.key.startswith("rgb_"):
            return True
        return {"rgb_speed": mode not in (None, lamps.STATIC), "rgb_colour": mode not in lamp.no_colour,
                "rgb_second": mode in lamp.two_colours}.get(control.key, True)

    def _set_light(self, key: str, value) -> bool:
        """False if this is not about the light."""
        lamp = self.lamp
        if lamp is None or not (key == "backlight" or key.startswith(("rgb_", "lit_"))):
            return False
        if key == "backlight":
            lamp.set_level(value)
            return True
        name, before = key[4:], dict(lamp.saved)
        lamp.saved[name] = list(value) if isinstance(value, tuple) else value
        if key.startswith("rgb_") and lamp.saved["mode"] is None:
            lamp.saved["mode"] = self.values["rgb_mode"] = lamps.STATIC
        try:
            lamp.set_states() if key.startswith("lit_") else lamp.apply()
        except Exception:
            lamp.saved = before
            raise
        lamp.keep()
        return True

    # What each system fills in.
    def _buttons(self) -> list[int]:
        """The buttons this mouse has, of the five in BUTTONS."""
        return list(range(len(BUTTONS)))

    def _target(self, entry: bytes):
        """The system's own code for an action, or nothing if it has none."""

    def _stored(self) -> dict[int, bytes]:
        return {}

    def _store(self, changed: dict[int, bytes]) -> None:
        raise NotImplementedError

    def _load_settings(self) -> None:
        pass


def _usage(entry: bytes) -> int:
    return entry[2] if entry[0] == 0 and not entry[1] and not entry[3] else 0


def _media(entry: bytes) -> int:
    return entry[2] | entry[3] << 8 if entry[0] == 3 else 0


# ----- Linux -----
HWDB = Path("/etc/udev/hwdb.d/90-perikit.hwdb")
HEAD = "# Key changes made with Perikit. The app rewrites this file.\n"
# Without the reload, udev overlooks a second change within three seconds.
WRITE_HWDB = f"""set -e
umask 022
mkdir -p {HWDB.parent}
cat > {HWDB}
systemd-hwdb update
udevadm control --reload
udevadm trigger --subsystem-match=input --action=change --settle"""
RULES, OWN_RULES = Path("/etc/udev/rules.d/70-perikit.rules"), Path("/etc/udev/rules.d/71-perikit-devices.rules")
_MOUSE_NAMES = ("btn_left", "btn_right", "btn_middle", "btn_side", "btn_extra")
_ENTRY_OF = {**{name: actions.key(usage) for usage, name in LINUX_NAME.items()},
             **{name: bytes([3, 0, usage & 0xFF, usage >> 8]) for usage, (name, _) in MEDIA.items()},
             **{name: bytes([1, 0, 0xF0 + i, 0]) for i, name in enumerate(_MOUSE_NAMES)}, "unknown": HOLD}
_PERCENT = dict(low=-100, high=100, step=5, unit="%")
_SCHEMAS = {"keyboard": "org.gnome.desktop.peripherals.keyboard", "mouse": "org.gnome.desktop.peripherals.mouse",
            "touchpad": "org.gnome.desktop.peripherals.touchpad"}
_ACCELERATION = (("Automatic", "default"), ("Off", "flat"), ("On", "adaptive"))
_GNOME = {
    "keyboard": (
        Control("repeat", "Repeat a key while it is held", "toggle", SHARED),
        Control("delay", "Wait before repeating", "range", SHARED, low=100, high=1500, step=20, unit=" ms"),
        Control("repeat-interval", "Time between repeats", "range", SHARED, low=5, high=200, step=5, unit=" ms")),
    "mouse": (
        Control("speed", "Pointer speed", "range", MICE, **_PERCENT),
        Control("accel-profile", "Acceleration", "choice", MICE, options=_ACCELERATION),
        Control("natural-scroll", "Reverse the wheel", "toggle", MICE),
        Control("left-handed", "Swap left and right buttons", "toggle", MICE),
        Control("middle-click-emulation", "Left + right button is a middle click", "toggle", MICE),
        Control("double-click", "Double-click time", "range", MICE, low=100, high=1000, step=20, unit=" ms")),
    "touchpad": (
        Control("send-events", "Touchpad", "choice", "Touchpad",
                options=(("On", "enabled"), ("Off with a mouse", "disabled-on-external-mouse"), ("Off", "disabled"))),
        Control("speed", "Pointer speed", "range", "Touchpad", **_PERCENT),
        Control("tap-to-click", "Tap to click", "toggle", "Touchpad"),
        Control("natural-scroll", "Content follows the fingers", "toggle", "Touchpad"),
        Control("two-finger-scrolling-enabled", "Scroll with two fingers", "toggle", "Touchpad"),
        Control("disable-while-typing", "Ignore touches while typing", "toggle", "Touchpad"),
        Control("tap-and-drag", "Tap and drag", "toggle", "Touchpad"),
        Control("click-method", "Right click by pressing", "choice", "Touchpad",
                options=(("Automatic", "default"), ("With two fingers", "fingers"), ("In the corner", "areas"),
                         ("Never", "none")))),
}


def inputs(device: Device, what: str) -> list[int]:
    """What the kernel says about each input of a device, as numbers whose bits have a meaning."""
    out = []
    for event in Path("/sys/class/input").glob("event*/device"):
        try:
            if [int((event / "id" / part).read_text(), 16) for part in ("vendor", "product")] == [device.vendor, device.product]:
                words = (event / what).read_text().split()
                out.append(sum(int(word, 16) << 64 * i for i, word in enumerate(reversed(words))))
        except (OSError, ValueError):
            continue                           # unplugged just now
    return out


class Linux(System):
    remaps = ("keyboard", "mouse")
    skip = frozenset({72})                     # Pause has no single scan code

    @property
    def _match(self) -> str:
        d = self.device
        return f"evdev:input:b{d.bus:04X}v{d.vendor:04X}p{d.product:04X}*"

    def _scan(self, slot: int) -> str:
        if self.kind == "mouse":
            return f"{0x90001 + slot:x}"
        if self.device.bus == 0x11:            # keys with an E0 prefix have the high bit set instead
            code = PC_SCAN[slot]
            return f"{code & 0xFF | (0x80 if code > 0xFF else 0):x}"
        return f"{0x70000 + slot:x}"

    def _buttons(self):
        """A button that was changed before may be missing from the kernel's list, so it counts too."""
        flags = inputs(self.device, "capabilities/key")
        kept = self._sections().get(self._match, {})
        has = [i for i in range(len(BUTTONS)) if any(bits >> 0x110 + i & 1 for bits in flags) or self._scan(i) in kept]
        return has if len(has) > 1 else super()._buttons()

    def _target(self, entry):
        if entry[0] == 1 and self.kind == "mouse" and 0xF0 <= entry[2] <= 0xF4:
            return _MOUSE_NAMES[entry[2] - 0xF0]
        if _media(entry):
            return MEDIA.get(_media(entry), ("",))[0]
        return LINUX_NAME.get(_usage(entry), "")

    @staticmethod
    def _sections() -> dict[str, dict[str, str]]:
        """The file as {device: {scan code: key name}}."""
        out: dict[str, dict[str, str]] = {}
        try:
            text = HWDB.read_text(encoding="utf-8")
        except OSError:
            return out
        for line in text.splitlines():
            if line.startswith("evdev:"):
                here = out.setdefault(line.strip(), {})
            elif found := re.fullmatch(r" KEYBOARD_KEY_([0-9a-f]+)=(\w+)", line.rstrip()):
                here[found[1]] = found[2]
        return out

    def _stored(self):
        kept = self._sections().get(self._match, {})
        return {slot: _ENTRY_OF[kept[scan]] for slot in self.own
                if (scan := self._scan(slot)) in kept and kept[scan] in _ENTRY_OF}

    def _store(self, changed):
        sections = self._sections()
        before = sections.get(self._match, {})
        now = {self._scan(s): self._target(e) or "unknown" for s, e in changed.items()}
        own = {self._scan(s): self._target(e) for s, e in self.layers[0].own.items()}
        # The kernel keeps a change until told otherwise, so a key set back stays listed as itself.
        sections[self._match] = {**{scan: own[scan] for scan in before if scan in own}, **now}
        shell.as_root(WRITE_HWDB, HEAD + "".join(
            f"\n{match}\n" + "".join(f" KEYBOARD_KEY_{scan}={name}\n" for scan, name in sorted(keys.items()))
            for match, keys in sections.items() if keys))
        if self._sections().get(self._match) != sections[self._match]:
            raise DeviceError("The system did not keep the new keys.")

    # ----- settings -----
    def _load_settings(self):
        self._load_light()
        self._schema = _SCHEMAS[self.kind]
        listed = shell.output("gsettings", "list-recursively", self._schema) if self._gnome() else None
        known = dict(line.split(" ", 2)[1:] for line in (listed or "").splitlines() if line.count(" ") >= 2)
        lacks = set()
        if self.kind == "touchpad" and (flags := inputs(self.device, "properties")) and not any(bits & 4 for bits in flags):
            lacks.add("click-method")          # it has buttons of its own
        for control in _GNOME[self.kind]:
            if control.key in known and control.key not in lacks:
                self.values[control.key] = self._parse(known[control.key], control)
                self.controls.append(control)

    @staticmethod
    def _gnome() -> bool:
        desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
        return any(name in desktop for name in ("GNOME", "UNITY", "BUDGIE", "PANTHEON"))

    @staticmethod
    def _parse(text: str, control: Control):
        text = text.split()[-1].strip("'")
        if control.kind == "toggle":
            return text == "true"
        if control.kind == "range":
            return round(float(text) * 100) if control.unit == "%" else int(text)
        return text

    def set_value(self, key, value):
        if not self._set_light(key, value):
            control = next(c for c in self.controls if c.key == key)
            text = str(value).lower() if control.kind == "toggle" else f"{value / 100:.2f}" if control.unit == "%" else str(value)
            shell.run("gsettings", "set", self._schema, key, text)
            if self._parse(shell.run("gsettings", "get", self._schema, key), control) != value:
                raise DeviceError("The system did not keep the new setting.")
        self.values[key] = value


def allow(device: Device) -> None:
    """Let the logged-in user open this device's settings interface, now and later."""
    line = (f'SUBSYSTEM=="hidraw", ATTRS{{idVendor}}=="{device.vendor:04x}", ATTRS{{idProduct}}=="{device.product:04x}", '
            'TAG+="uaccess"')
    try:
        own = OWN_RULES.read_text(encoding="utf-8").splitlines()
    except OSError:
        own = ["# Devices allowed one by one in Perikit."]
    if line not in own:
        own.append(line)
    _write_rules(own)


def allow_lights() -> None:
    """The packaged rules cover the light of laptops."""
    try:
        _write_rules(OWN_RULES.read_text(encoding="utf-8").splitlines())
    except OSError:
        _write_rules(["# Devices allowed one by one in Perikit."])


def _write_rules(own: list[str]) -> None:
    packaged = Path(__file__).with_name("devices.rules").read_text(encoding="utf-8")
    shell.as_root(f"""set -e
umask 022
input=$(cat)
printf '%s\\n' "${{input%%=====*}}" > {RULES}
printf '%s\\n' "${{input#*=====}}" > {OWN_RULES}
udevadm control --reload
udevadm trigger --subsystem-match=hidraw --subsystem-match=leds --settle""", packaged.rstrip() + "=====" + "\n".join(own))


# ----- Windows -----
_SCAN_KEY = r"SYSTEM\CurrentControlSet\Control\Keyboard Layout"


def pack_scancodes(changes: dict[int, int]) -> bytes:
    """Windows' "Scancode Map": {pressed code: resulting code}."""
    body = b"".join(new.to_bytes(2, "little") + old.to_bytes(2, "little") for old, new in sorted(changes.items()))
    return bytes(8) + (len(changes) + 1).to_bytes(4, "little") + body + bytes(4)


def unpack_scancodes(raw: bytes) -> dict[int, int]:
    count = int.from_bytes(raw[8:12], "little") - 1
    words = [int.from_bytes(raw[i : i + 2], "little") for i in range(12, 12 + max(0, count) * 4, 2)]
    return dict(zip(words[1::2], words[::2]))


class Windows(System):
    note = "Key changes apply to every keyboard of this computer and start after the next restart."
    skip = frozenset({72})

    def _target(self, entry):
        if _media(entry):
            return MEDIA.get(_media(entry), ("", 0))[1]
        return PC_SCAN.get(_usage(entry), 0)

    @staticmethod
    def _current() -> dict[int, int]:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _SCAN_KEY) as key:
                return unpack_scancodes(winreg.QueryValueEx(key, "Scancode Map")[0])
        except OSError:
            return {}

    def _stored(self):
        back = {scan: actions.key(usage) for usage, scan in PC_SCAN.items()}
        back |= {scan: bytes([3, 0, usage & 0xFF, usage >> 8]) for usage, (_, scan) in MEDIA.items() if scan}
        now = self._current()
        return {slot: back.get(now[PC_SCAN[slot]], HOLD) for slot in self.own if PC_SCAN[slot] in now}

    def _store(self, changed):
        import ctypes
        ours = {PC_SCAN[slot] for slot in self.own}
        wanted = {old: new for old, new in self._current().items() if old not in ours}
        wanted |= {PC_SCAN[s]: self._target(e) or 0 for s, e in changed.items()}
        call = (f'add "HKLM\\{_SCAN_KEY}" /v "Scancode Map" /t REG_BINARY /d {pack_scancodes(wanted).hex()} /f' if wanted
                else f'delete "HKLM\\{_SCAN_KEY}" /v "Scancode Map" /f')
        if ctypes.windll.shell32.ShellExecuteW(None, "runas", "reg.exe", call, None, 0) <= 32:
            raise DeviceError("Nothing was changed: Windows did not get the permission.")
        for _ in range(50):
            if self._current() == wanted:
                return
            time.sleep(0.1)
        raise DeviceError("Windows did not keep the new keys.")

    # name -> (control, read action, write action); the values travel as Windows defines them
    def _load_settings(self):
        import ctypes
        self._user = ctypes.windll.user32
        self._load_light()
        if self.kind == "keyboard":
            self._add(Control("delay", "Wait before repeating", "choice", SHARED,
                              options=(("Short", 0), ("Medium", 1), ("Long", 2), ("Longest", 3))), self._number(0x16))
            self._add(Control("speed", "Repeat speed", "range", SHARED, low=0, high=31), self._number(0x0A))
            return
        self._add(Control("speed", "Pointer speed", "range", MICE, low=1, high=20), self._number(0x70))
        curve = (ctypes.c_int * 3)()
        self._user.SystemParametersInfoW(0x03, 0, curve, 0)
        self._add(Control("precision", "Pointer acceleration", "toggle", MICE), bool(curve[2]))
        self._add(Control("lines", "Lines per wheel step", "range", MICE, low=1, high=20), self._number(0x68))
        self._add(Control("swap", "Swap left and right buttons", "toggle", MICE), bool(self._user.GetSystemMetrics(23)))
        self._add(Control("double", "Double-click time", "range", MICE, low=200, high=900, step=20, unit=" ms"),
                  self._user.GetDoubleClickTime())

    def _add(self, control: Control, value) -> None:
        self.controls.append(control)
        self.values[control.key] = value

    def _number(self, action: int) -> int:
        import ctypes
        out = ctypes.c_int()
        self._user.SystemParametersInfoW(action, 0, ctypes.byref(out), 0)
        return out.value

    def set_value(self, key, value):
        import ctypes
        if self._set_light(key, value):
            self.values[key] = value
            return
        action, number, pointer = {
            "delay": (0x17, value, None), "lines": (0x69, value, None), "swap": (0x21, int(value), None),
            "double": (0x20, value, None),
            "speed": (0x0B, value, None) if self.kind == "keyboard" else (0x71, 0, ctypes.c_void_p(int(value))),
            "precision": (0x04, 0, (ctypes.c_int * 3)(*((6, 10, 1) if value else (0, 0, 0))))}[key]
        if not self._user.SystemParametersInfoW(action, number, pointer, 3):   # 3: save and tell every program
            raise DeviceError("Windows did not accept this setting.")
        self.values[key] = value


# ----- macOS -----
AGENT = Path.home() / "Library/LaunchAgents/io.github.hasiiib.perikit.keys.plist"


class Mac(System):
    note = "Key changes are kept on this Mac and come back at every login."
    _DEFAULTS = {
        "keyboard": (("InitialKeyRepeat", Control("InitialKeyRepeat", "Wait before repeating", "range", SHARED, low=15, high=120, step=5), 25),
                     ("KeyRepeat", Control("KeyRepeat", "Time between repeats", "range", SHARED, low=2, high=120, step=2), 6)),
        "mouse": (("com.apple.mouse.scaling", Control("com.apple.mouse.scaling", "Pointer speed", "range", MICE, low=0, high=30), 10),),
        "touchpad": (("com.apple.trackpad.scaling", Control("com.apple.trackpad.scaling", "Pointer speed", "range", "Touchpad", low=0, high=30), 10),),
    }

    def _target(self, entry):
        if _media(entry):
            return 0xC00000000 | _media(entry)
        return 0x700000000 | _usage(entry) if _usage(entry) else 0

    @property
    def _matching(self) -> str:
        return json.dumps({"VendorID": self.device.vendor, "ProductID": self.device.product})

    def _commands(self) -> list[list[str]]:
        try:
            return plistlib.loads(AGENT.read_bytes())["Commands"]
        except (OSError, ValueError, KeyError, plistlib.InvalidFileException):
            return []

    def _stored(self):
        for command in self._commands():
            if command[3] == self._matching:
                out = {}
                for item in json.loads(command[5])["UserKeyMapping"]:
                    target = item["HIDKeyboardModifierMappingDst"]
                    page, usage = target >> 32, target & 0xFFFF
                    out[item["HIDKeyboardModifierMappingSrc"] & 0xFF] = (
                        bytes([3, 0, usage & 0xFF, usage >> 8]) if page == 0xC else actions.key(usage) if usage else HOLD)
                return out
        return {}

    def _store(self, changed):
        mapping = json.dumps({"UserKeyMapping": [
            {"HIDKeyboardModifierMappingSrc": 0x700000000 | s, "HIDKeyboardModifierMappingDst": self._target(e) or 0x700000000}
            for s, e in sorted(changed.items())]})
        command = ["/usr/bin/hidutil", "property", "--matching", self._matching, "--set", mapping]
        shell.run(*command)
        others = [c for c in self._commands() if c[3] != self._matching] + ([command] if changed else [])
        AGENT.parent.mkdir(parents=True, exist_ok=True)
        script = "\n".join(" ".join("'" + part.replace("'", "'\\''") + "'" for part in c) for c in others)
        AGENT.write_bytes(plistlib.dumps({"Label": AGENT.stem, "ProgramArguments": ["/bin/sh", "-c", script or "true"],
                                          "RunAtLoad": True, "Commands": others}))

    def _load_settings(self):
        for name, control, usual in self._DEFAULTS[self.kind]:
            text = shell.output("defaults", "read", "-g", name)
            scale = 10 if name.endswith("scaling") else 1
            self.values[name] = max(control.low, min(control.high, round(float(text) * scale))) if text else usual
            self.controls.append(control)
        if self.kind != "keyboard":
            text = shell.output("defaults", "read", "-g", "com.apple.swipescrolldirection")
            self.values["com.apple.swipescrolldirection"] = (text or "1").strip() == "1"
            self.controls.append(Control("com.apple.swipescrolldirection", "Natural scrolling", "toggle", "Mouse and touchpad"))
        self.note += " Settings start after the next login."

    def set_value(self, key, value):
        kind, text = (("-bool", str(value).lower()) if isinstance(value, bool) else
                      ("-float", str(value / 10)) if key.endswith("scaling") else ("-int", str(value)))
        shell.run("defaults", "write", "-g", key, kind, text)
        self.values[key] = value


def open_system(device: Device, settings_only: bool = False, skip: tuple[str, ...] = ()) -> System:
    driver = (Linux if sys.platform.startswith("linux") else Windows if sys.platform == "win32" else Mac)(device)
    driver.skipped = skip
    if settings_only:
        driver.remaps = ()
    return driver


REVERSED = "natural-scroll"                    # not offered for a mouse that can turn its wheel around by itself


class Together:
    """A device's own driver, joined by what the computer adds. The page shows them as one device."""

    PC = "computer:"

    def __init__(self, own: Driver, device: Device):
        self._own, self._device, self._computer = own, device, None

    def __getattr__(self, name):               # everything else is the device's own
        return getattr(self._own, name)

    def load(self) -> None:
        self._own.load()
        device = replace(self._device, kind=self._own.kind)
        skip = (REVERSED,) if any(c.key == "wheel_reverse" for c in self._own.controls) else ()
        computer = open_system(device, bool(self._own.places), skip)
        try:
            computer.load()
        except (DeviceError, OSError, ValueError):
            return                             # the device's own settings do not depend on it
        self._computer = computer
        if not self._own.places:               # its keys are changed by the computer, if at all
            for name in ("places", "layers", "actions", "note", "save_together", "combos", "set_keys"):
                setattr(self, name, getattr(computer, name))

    @property
    def controls(self) -> list[Control]:
        extra = self._computer.controls if self._computer else []
        return self._own.controls + [replace(c, key=self.PC + c.key) for c in extra]

    @property
    def values(self) -> dict[str, object]:
        extra = self._computer.values if self._computer else {}
        return {**self._own.values, **{self.PC + key: value for key, value in extra.items()}}

    def visible(self, control: Control) -> bool:
        return control.key.startswith(self.PC) or self._own.visible(control)

    def set_value(self, key: str, value) -> None:
        if key.startswith(self.PC):
            self._computer.set_value(key.removeprefix(self.PC), value)
        else:
            self._own.set_value(key, value)
