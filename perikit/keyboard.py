"""High-level keyboard operations. Every write is read back before it counts."""
from __future__ import annotations

import time
from dataclasses import dataclass, field, replace

from . import packets as p
from .defaults import Factory
from .models import UNKNOWN, Model, lookup
from .transport import CONTROL, DeviceError, Link, RelayLink, find, open_device

SETTLE = 0.10       # the board saves to flash after a commit
VERIFY_TRIES = 8
MACRO_SETTLE = 1.5


@dataclass
class State:
    """Everything the UI shows for the active profile. Travel is in 0.01 mm on every model."""

    firmware: str = ""
    profile: int = 0
    rate: int | None = 1000        # None: this model has no such setting
    options: p.Options = field(default_factory=p.Options)
    lighting: p.Lighting = field(default_factory=p.Lighting)
    layers: list[list[bytes]] = field(default_factory=list)   # base + 3 sub-layers
    fn: list[bytes] = field(default_factory=list)
    switches: dict[int, list[int]] = field(default_factory=dict)
    dks: dict[int, bytes] = field(default_factory=dict)       # slot -> four action bytes
    pictures: list[dict[int, tuple[int, int, int]]] = field(default_factory=list)  # lit keys only
    model: Model = field(default_factory=Model)
    factory: Factory = field(default_factory=Factory)
    edge: p.Lighting | None = None
    debounce: int | None = None    # ms
    sleep: tuple[int, ...] | None = None   # seconds: Bluetooth, 2.4 GHz, then deep sleep of both
    battery: int | None = None     # known when connected through the receiver


def connect(link: Link, path: str = "") -> "Keyboard":
    """Ask the board who it is and pick the command set it speaks."""
    UNKNOWN.pop(path, None)
    reply = link.ask(p.packet(p.GET_ID))
    if reply[0] != p.GET_ID and link.__class__ is Link:
        relay = RelayLink(link.device, link._sleep)
        if relay.status():             # a wireless receiver; the keyboard is behind it
            link, reply = relay, relay.ask(p.packet(p.GET_ID))
    if reply[0] != p.GET_ID:
        raise DeviceError("This keyboard did not say which model it is. Unplug it, plug it in and try again.")
    board = int.from_bytes(reply[1:5], "little")
    model = lookup(board)
    if model is None:
        UNKNOWN[path] = board
        raise DeviceError(f"This keyboard is not in the model list yet (board {board}).")
    return (Classic if model.classic else Keyboard)(link, model, reply[8] << 8 | reply[7])


class Keyboard:
    """The newer command set ("gen2")."""

    SET_PROFILE, GET_PROFILE = p.SET_PROFILE, p.GET_PROFILE
    SET_DEBOUNCE, GET_DEBOUNCE, DEBOUNCE_AT = 0x06, 0x86, 1
    SET_SLEEP, GET_SLEEP, SLEEP_AT = 0x11, 0x91, 8
    SET_MACRO = p.SET_MACRO
    SLOWEST = 4

    def __init__(self, link: Link, model: Model, revision: int = 0):
        self.link, self.model, self.revision = link, model, revision
        self._macro_ready = 0.0
        self.live = False    # it waits for colours from the computer now
        if not model.tested:  # a board with other commands answers with an old reply
            for opcode in self._probes():
                if link.ask(p.packet(opcode))[0] != opcode:
                    raise DeviceError(f"{model.name} speaks a different protocol; it is not supported yet.")

    def _probes(self) -> tuple[int, ...]:
        return p.GET_PROFILE, p.GET_RATE

    @classmethod
    def open(cls, address: str | None = None) -> "Keyboard":
        path = find(address).get(CONTROL)
        if not path:
            raise DeviceError("No supported keyboard found. Connect it with the USB cable.")
        link = Link(open_device(path))
        try:
            return connect(link, path)
        except Exception:
            link.close()
            raise

    @property
    def wireless(self) -> bool:
        return isinstance(self.link, RelayLink)

    def close(self) -> None:
        self.link.close()

    @property
    def firmware(self) -> str:
        return f"{self.revision >> 8:x}.{self.revision & 0xFF:02x}"

    @property
    def counts_per_mm(self) -> int:
        """Travel resolution depends on the firmware generation. The app itself uses 100."""
        return 200 if self.revision >= 0x500 else 100 if self.revision >= 0x300 else 10

    # ----- helpers -----
    def _to_raw(self, column: int, value: int) -> int:
        if column not in p.WIDE_COLUMNS or self.counts_per_mm == 100:
            return value
        return max(1, round(value * self.counts_per_mm / 100)) if value else 0

    def _from_raw(self, column: int, value: int) -> int:
        if column not in p.WIDE_COLUMNS or self.counts_per_mm == 100:
            return value
        return round(value * 100 / self.counts_per_mm)

    def _echo(self, opcode: int, reply: bytes) -> bytes:
        if reply[0] != opcode:
            raise DeviceError("The keyboard sent an unexpected answer. Try again.")
        return reply

    def _confirm(self, what: str, read, wanted) -> None:
        """Poll until the stored value equals what was written."""
        for _ in range(VERIFY_TRIES):
            self.link.wait(SETTLE)
            if read() == wanted:
                return
        raise DeviceError(f"The keyboard did not keep the new {what}.")

    # ----- profile, rate, options -----
    def profile(self) -> int:
        value = self._echo(self.GET_PROFILE, self.link.ask(p.packet(self.GET_PROFILE)))[1]
        if value >= self.model.profiles:
            raise DeviceError(f"The keyboard reported an unknown profile ({value}).")
        return value

    def set_profile(self, index: int) -> None:
        p._check("Profile", index, 0, self.model.profiles - 1)
        self.link.send(p.packet(self.SET_PROFILE, index))
        self._confirm("profile", self.profile, index)

    def rate(self) -> int | None:
        reply = self._echo(p.GET_RATE, self.link.ask(p.packet(p.GET_RATE)))
        return p.RATES.get(reply[2], 125)

    def set_rate(self, hz: int) -> None:
        self.link.send(p.set_rate(hz))
        self._confirm("polling rate", self.rate, hz)

    def options(self) -> p.Options:
        return p.parse_options(self._echo(p.GET_OPTIONS, self.link.ask(p.packet(p.GET_OPTIONS))))

    def set_options(self, options: p.Options) -> None:
        self.link.send(p.set_options(options))
        self._confirm("option", self.options, options)

    # ----- keys -----
    def layer(self, profile: int, sublayer: int = 0) -> list[bytes]:
        raw = b"".join(self.link.ask(p.get_keys(profile, page, sublayer)) for page in range(8))
        return p.split_entries(raw)

    def fn_layer(self, system: int, profile: int) -> list[bytes]:
        raw = b"".join(self.link.ask(p.get_fn(system, profile, page)) for page in range(8))
        return p.split_entries(raw)

    def _key_page(self, profile: int, sublayer: int, page: int) -> list[bytes]:
        return p.split_entries(self.link.ask(p.get_keys(profile, page, sublayer)))

    def set_keys(self, profile: int, changes: dict[int, bytes], sublayer: int = 0) -> None:
        """Write several assignments, saved once at the end."""
        items = sorted(changes.items())
        for i, (slot, entry) in enumerate(items):
            self.link.send(p.set_key(profile, slot, entry, sublayer, commit=i == len(items) - 1))
        for page in sorted({slot // 16 for slot in changes}):
            wanted = {s % 16: bytes(e) for s, e in items if s // 16 == page}

            def read(page=page, wanted=wanted):
                got = self._key_page(profile, sublayer, page)
                return {i: got[i] for i in wanted}
            self._confirm("key assignment", read, wanted)

    def set_fn_keys(self, system: int, profile: int, changes: dict[int, bytes]) -> None:
        for slot, entry in sorted(changes.items()):
            self.link.send(p.set_fn(system, profile, slot, entry), settle=SETTLE)
        for page in sorted({slot // 16 for slot in changes}):
            wanted = {s % 16: bytes(e) for s, e in changes.items() if s // 16 == page}

            def read(page=page, wanted=wanted):
                got = p.split_entries(self.link.ask(p.get_fn(system, profile, page)))
                return {i: got[i] for i in wanted}
            self._confirm("Fn assignment", read, wanted)

    # ----- switches -----
    def column(self, column: int) -> list[int]:
        return [self._from_raw(column, v) for v in self._raw_column(column)]

    def _raw_column(self, column: int) -> list[int]:
        pages = 4 if column in p.WIDE_COLUMNS else 2
        raw = b"".join(self.link.ask(p.get_switch(column, page)) for page in range(pages))
        return p.decode_column(column, raw)

    def dks_actions(self, slot: int) -> bytes:
        return self.link.ask(p.get_dks_actions(slot))[:4]

    def set_switches(self, changes: dict[int, dict[int, int]],
                     dks: dict[int, bytes] | None = None) -> None:
        """changes is {column: {slot: value}}; everything is saved in one commit."""
        changes = {c: {s: self._to_raw(c, v) for s, v in values.items()} for c, values in changes.items()}
        writes = [(c, s, v) for c, values in changes.items() for s, v in sorted(values.items())]
        actions = sorted((dks or {}).items())
        total = len(writes) + len(actions)
        for i, (slot, value) in enumerate(actions):
            self.link.send(p.set_dks_actions(slot, value, commit=i == total - 1))
        for i, (column, slot, value) in enumerate(writes, len(actions)):
            self.link.send(p.set_switch(column, slot, value, commit=i == total - 1))
        for column, values in changes.items():
            if values:
                def read(column=column, values=values):
                    now = self._raw_column(column)
                    return {s: now[s] for s in values}
                self._confirm("switch setting", read, dict(values))
        for slot, value in actions:
            self._confirm("key action", lambda s=slot: self.dks_actions(s), bytes(value))

    # ----- lighting -----
    def lighting(self) -> p.Lighting:
        return p.parse_lighting(self._echo(p.GET_LED, self.link.ask(p.get_lighting())),
                                self.model.swapped_light, self.SLOWEST)

    def set_lighting(self, light: p.Lighting) -> None:
        report = p.set_lighting(light, self.model.swapped_light, self.SLOWEST)
        self.link.send(report)
        wanted = report[1:8]
        self._confirm("lighting", lambda: self.link.ask(p.get_lighting())[1:8], wanted)

    def picture(self, slot: int) -> dict[int, tuple[int, int, int]]:
        """The lit keys of one stored picture."""
        raw = b"".join(self.link.ask(p.get_picture(slot, page)) for page in range(6))
        return {i: tuple(raw[i * 3 : i * 3 + 3]) for i in range(p.PICTURE_SLOTS)
                if any(raw[i * 3 : i * 3 + 3])}

    def set_picture(self, slot: int, colours: dict[int, tuple[int, int, int]]) -> None:
        """Upload per-key colours. Pages are spaced out because each upload hits flash."""
        for report in p.set_picture(slot, colours):
            self.link.send(report, settle=0.03)
        self.link.wait(0.4)
        self._confirm("key colours", lambda: self.picture(slot),
                      {k: tuple(c) for k, c in colours.items() if any(c)})

    def pictures(self) -> list[dict[int, tuple[int, int, int]]]:
        return [self.picture(i) for i in range(p.PICTURES)]

    def edge(self) -> p.Lighting:
        return p.parse_edge(self._echo(p.GET_EDGE, self.link.ask(p.packet(p.GET_EDGE, wide_checksum=True))),
                            self.model.swapped_light)

    def set_edge(self, light: p.Lighting) -> None:
        self.link.send(p.set_edge(light, self.model.swapped_light))
        self._confirm("edge light", self.edge, p.parse_edge(p.set_edge(light, self.model.swapped_light),
                                                            self.model.swapped_light))

    # ----- key response and power -----
    def debounce(self) -> int:
        return self._echo(self.GET_DEBOUNCE, self.link.ask(p.packet(self.GET_DEBOUNCE)))[self.DEBOUNCE_AT]

    def set_debounce(self, milliseconds: int) -> None:
        p._check("Debounce", milliseconds, 1, 10)
        self.link.send(p.packet(self.SET_DEBOUNCE, *[0] * (self.DEBOUNCE_AT - 1), milliseconds))
        self._confirm("debounce time", self.debounce, milliseconds)

    def sleep(self) -> tuple[int, ...]:
        reply = self._echo(self.GET_SLEEP, self.link.ask(p.packet(self.GET_SLEEP)))
        return p.parse_sleep(reply[self.SLEEP_AT:])

    def set_sleep(self, seconds: tuple[int, ...]) -> None:
        self.link.send(p.sleep_packet(self.SET_SLEEP, seconds))
        self._confirm("sleep time", self.sleep, tuple(seconds))

    # ----- macros -----
    def macro(self, slot: int) -> bytes:
        return b"".join(self.link.ask(p.get_macro(slot, page, not self.model.tested)) for page in range(4))

    def set_macro(self, slot: int, blob: bytes) -> None:
        """Save one macro. The board commits it late and stalls if polled meanwhile."""
        reports = p.set_macro(slot, blob, self.SET_MACRO)
        pause = self._macro_ready - time.monotonic()
        if pause > 0:
            self.link.wait(pause)
        for report in reports:
            self.link.send(report, settle=0.03)
        self.link.wait(MACRO_SETTLE)
        self._macro_ready = time.monotonic() + MACRO_SETTLE
        size = len(reports) * 56
        if self.macro(slot)[:size] != blob[:size].ljust(size, b"\0"):
            raise DeviceError("The keyboard did not keep the macro.")

    # ----- whole state -----
    def load(self, pictures: list | None = None) -> State:
        """Read the active profile. Pictures are shared by all profiles and slow, so they can be passed in."""
        options = self.options()
        profile = self.profile()
        model = self.model
        magnetic = model.switches
        blank = [bytes(4)] * p.SLOTS
        columns = sorted(p.WIDE_COLUMNS | p.BYTE_COLUMNS) if magnetic else ()
        switches = {c: self.column(c) for c in columns}
        dks_slots = [s for s, m in enumerate(switches[p.MODE][:126]) if m & 0x0F == p.DKS] if magnetic else []
        return State(
            firmware=self.firmware, profile=profile, rate=self.rate(), options=options,
            lighting=self.lighting(),
            layers=[self.layer(profile, s) if magnetic or s == 0 else list(blank) for s in range(4)],
            fn=self.fn_layer(int(options.mac), options.fn_profile), switches=switches,
            dks={s: self.dks_actions(s) for s in dks_slots},
            pictures=pictures if pictures is not None else self.pictures(),
            model=model,
            edge=self.edge() if model.edge_light else None,
            debounce=self.debounce() if model.debounce else None,
            sleep=self.sleep() if model.sleep else None,
            battery=self.link.battery if self.wireless else None,
        )

    def write_state(self, target: State, current: State) -> int:
        """Make the active profile match target; only differences are sent."""
        count = 0
        for sub, (new, old) in enumerate(zip(target.layers, current.layers)):
            diff = {s: e for s, (e, o) in enumerate(zip(new, old)) if e != o and s < 126}
            if diff:
                self.set_keys(current.profile, diff, sub)
                count += len(diff)
        diff = {s: e for s, (e, o) in enumerate(zip(target.fn, current.fn)) if e != o and s < 126}
        if diff:
            self.set_fn_keys(int(current.options.mac), current.options.fn_profile, diff)
            count += len(diff)
        columns = {}
        for column, new in target.switches.items():
            old = current.switches[column]
            values = {s: v for s, v in enumerate(new[:126]) if v != old[s]}
            if values:
                columns[column] = values
                count += len(values)
        actions = {s: a for s, a in target.dks.items() if current.dks.get(s) != a}
        if columns or actions:
            self.set_switches(columns, actions)
        for i, (new, old) in enumerate(zip(target.pictures, current.pictures)):
            if new != old:
                self.set_picture(i, new)
                count += 1
        if target.lighting != current.lighting:
            self.set_lighting(target.lighting)
            count += 1
        return count + len(actions)

    def factory_state(self, current: State) -> State:
        """Factory keys, Fn layer and switch settings for the active profile."""
        factory = current.factory
        blank = [bytes(4)] * p.SLOTS
        return replace(
            current, layers=[list(factory.keys)] + [list(blank) for _ in range(3)],
            fn=list(factory.fn.get(int(current.options.mac), current.fn)),
            switches={c: list(factory.switches[c]) for c in current.switches}, dks={})

    def copy_profile(self, source: State, index: int, before_write) -> None:
        """Copy keys and switches to another profile, then return to the source profile."""
        self.set_profile(index)
        try:
            current = self.load(source.pictures)
            before_write(current)
            self.write_state(replace(source, lighting=current.lighting), current)
        finally:
            self.set_profile(source.profile)


class Classic(Keyboard):
    """The older command set ("yc500"): Akko, Epomaker, AJAZZ AK820 MAX and others."""

    SET_PROFILE, GET_PROFILE = 0x05, 0x85
    SET_DEBOUNCE, GET_DEBOUNCE, DEBOUNCE_AT = 0x11, 0x91, 2
    SET_SLEEP, GET_SLEEP, SLEEP_AT = 0x12, 0x92, 1
    SET_OPTIONS, GET_OPTIONS = 0x06, 0x86
    SET_KEY, GET_KEYS, SET_FN, GET_FN = 0x13, 0x89, 0x15, 0x90
    SET_ALL_KEYS, SET_ALL_FN = 0x09, 0x10
    SET_MACRO = 0x16
    SLOWEST = 5
    _MAC = 2

    def __init__(self, link: Link, model: Model, revision: int = 0):
        super().__init__(link, model, revision)
        reply = link.ask(p.packet(0x80))
        self.revision = reply[2] << 8 | reply[1] if reply[0] == 0x80 else revision
        self._bulk = model.bulk_keys

    def _probes(self):
        return self.GET_PROFILE, self.GET_OPTIONS

    def _table(self, profile: int) -> int:
        """Magnetic boards keep four key tables per profile; the first is the normal one."""
        return profile * 4 if self.model.magnetic else profile

    def profile(self) -> int:
        value = self._echo(self.GET_PROFILE, self.link.ask(p.packet(self.GET_PROFILE)))[1]
        value = value // 4 if self.model.magnetic else value
        if value >= self.model.profiles:
            raise DeviceError(f"The keyboard reported an unknown profile ({value}).")
        return value

    def set_profile(self, index: int) -> None:
        p._check("Profile", index, 0, self.model.profiles - 1)
        self.link.send(p.packet(self.SET_PROFILE, self._table(index)))
        self._confirm("profile", self.profile, index)

    def rate(self) -> None:
        return None

    def set_rate(self, hz: int) -> None:
        raise DeviceError("The polling rate of this keyboard cannot be changed.")

    def _flags(self) -> bytes:
        return self._echo(self.GET_OPTIONS, self.link.ask(p.packet(self.GET_OPTIONS)))[2:5]

    def options(self) -> p.Options:
        # Here every profile has its own Fn layer instead of numbered Fn sets.
        return p.Options(mac=bool(self._flags()[0] & self._MAC), fn_profile=self.profile())

    def set_options(self, options: p.Options) -> None:
        flags, fn_matrix, power = self._flags()   # everything else in there stays as it is
        flags = flags & ~self._MAC | (self._MAC if options.mac else 0)
        self.link.send(p.packet(self.SET_OPTIONS, 0, flags, fn_matrix, power))
        self._confirm("option", lambda: self.options().mac, options.mac)

    # ----- keys -----
    def _pages(self, opcode: int, profile: int) -> list[bytes]:
        return p.split_entries(b"".join(self.link.ask(p.packet(opcode, profile, page)) for page in range(8)))

    def layer(self, profile: int, sublayer: int = 0) -> list[bytes]:
        return self._pages(self.GET_KEYS, self._table(profile) + sublayer)

    def fn_layer(self, system: int, profile: int) -> list[bytes]:
        return self._pages(self.GET_FN, profile)

    def set_keys(self, profile: int, changes: dict[int, bytes], sublayer: int = 0) -> None:
        self._write_keys(self.SET_KEY, self.SET_ALL_KEYS, self._table(profile) + sublayer, changes,
                         lambda: self.layer(profile, sublayer), "key assignment")

    def set_fn_keys(self, system: int, profile: int, changes: dict[int, bytes]) -> None:
        self._write_keys(self.SET_FN, self.SET_ALL_FN, profile, changes,
                         lambda: self.fn_layer(system, profile), "Fn assignment")

    def _write_keys(self, one: int, whole: int, table: int, changes, read, what: str) -> None:
        wanted = {slot: bytes(entry) for slot, entry in changes.items()}

        def kept():
            now = read()
            return {slot: now[slot] for slot in wanted}
        if not self._bulk:
            for slot, entry in sorted(wanted.items()):
                self.link.send(p.packet(one, table, slot, data=p._entry(entry)), settle=SETTLE)
            try:
                return self._confirm(what, kept, wanted)
            except DeviceError:
                if self.model.magnetic:
                    raise
                self._bulk = True        # some firmware only takes the whole table
        full = read()
        for slot, entry in wanted.items():
            full[slot] = entry
        raw = b"".join(full)
        for page in range(9):
            self.link.send(p.packet(whole, table, 0xF8, 1, page, data=raw[page * 56 : page * 56 + 56]), settle=0.03)
        self._confirm(what, kept, wanted)

    # ----- colours: this firmware keeps one picture and cannot send it back -----
    def pictures(self) -> list[dict[int, tuple[int, int, int]]]:
        return [{}]

    def set_picture(self, slot: int, colours: dict[int, tuple[int, int, int]]) -> None:
        blob = bytearray(p.SLOTS * 3)
        for key, rgb in colours.items():
            blob[key * 3 : key * 3 + 3] = bytes(rgb)
        for page in range(7):
            data = bytes(blob[page * 56 : page * 56 + 56])
            self.link.send(p.packet(p.SET_PICTURE, 0, len(blob) & 0xFF, len(blob) >> 8, page, data=data), settle=0.1)
        self.link.wait(2)     # quick uploads one after another make this firmware hang
