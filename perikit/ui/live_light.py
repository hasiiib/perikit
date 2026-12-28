"""Light played by the computer: which light plays what, and the panel to choose it."""
from __future__ import annotations

from dataclasses import asdict, replace

from PySide6.QtCore import QObject, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from .. import lamps, live, packets as p, senses, system
from ..keyboard import Classic
from ..transport import AccessError, DeviceError
from .session import Session, Worker
from .widgets import ColourRow, FlowLayout, ValueSlider, button, label, panel, restyle, row

LAPTOP = "laptop"
# Without colours only the strength is left, so only these make sense.
PLAIN = {"screen", "pulse", "clock", "breathe", "candle", "heart", "storm"}


class LaptopLight(live.Light):
    def __init__(self, lamp: lamps.Lamp):
        self.lamp = lamp

    def show(self, rgb):
        self.lamp.show(rgb)


class BoardLight(live.Light):
    """A keyboard that shows what it is told without storing it."""

    bars = True

    def __init__(self, board):
        self.board = board

    def show(self, rgb):
        self.board.link.stream(p.show_colour(rgb))

    def show_bars(self, levels):
        self.board.link.stream(p.show_bars(levels, self.board.wireless))


class GrabbedScreen(QObject):
    """The screen where any program may read it: Windows, macOS and X11. Lives on the window's thread."""

    problem = ""

    def __init__(self):
        super().__init__()
        self.colour, self.ready = (0.0, 0.0, 0.0), False
        self._timer = QTimer(self, interval=125)
        self._timer.timeout.connect(self._look)

    def start(self) -> None:
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        self.ready = False

    def _look(self) -> None:
        screen = QGuiApplication.primaryScreen()
        picture = screen.grabWindow(0) if screen else None
        if picture is None or picture.isNull():
            self.problem = ("Allow Perikit in System Settings › Privacy & Security › Screen Recording, then start it again."
                            if senses.sys.platform == "darwin" else "The screen cannot be read here.")
            return
        small = picture.scaled(senses.WIDE * 4, senses.HIGH * 4).toImage().scaled(
            senses.WIDE, senses.HIGH, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
        ).convertToFormat(QImage.Format.Format_RGB888)
        raw, line = bytes(small.constBits()), small.bytesPerLine()
        self.colour = senses.screen_colour(b"".join(raw[y * line : y * line + senses.WIDE * 3] for y in range(senses.HIGH)))
        self.problem, self.ready = "", True


class LiveLights(Worker):
    """Starts and stops live light on the laptop and on the connected keyboard, and puts their own light back."""

    changed = Signal()
    message = Signal(str, str)
    _screen = Signal(bool)

    def __init__(self, session: Session, player: live.Player | None = None, laptop=lamps.shared):
        super().__init__("light")
        self.session, self.preferences = session, session.preferences
        self._laptop = laptop
        self._grab: GrabbedScreen | None = None
        self._screen.connect(self._grabbing)
        self.player = player or live.Player(self._open_screen)
        self.player.away_after = self.preferences.get("live_away", 0)
        self._lamp: LaptopLight | None = None
        self._board: BoardLight | None = None
        self._mode = 0                         # what the keyboard waits for now
        self.denied = False
        session.adopt, session.before_drop = self._adopt, self._lost
        session.own_light, session.light_back = self._paused, self._board_ready
        session.loaded.connect(self._board_ready)

    # ----- what is chosen -----
    @property
    def board_key(self) -> str:
        state = self.session.state
        return f"board-{state.model.id}" if state else ""

    def possible(self) -> bool:
        """The connected keyboard takes colours from the computer."""
        return self.session._board is not None and not isinstance(self.session._board, Classic)

    def keys(self) -> list[str]:
        """The lights here. The laptop's counts once it was used."""
        out = [self.board_key] if self.session.state and self.possible() else []
        return out + ([LAPTOP] if self._lamp or self.look(LAPTOP).effect or self.preferences.get("live", {}).get(LAPTOP) else [])

    def look(self, key: str) -> live.Look:
        return live.Look.load(self.preferences.get("live", {}).get(key))

    def set(self, key: str, **values) -> None:
        self._store(key, replace(self.look(key), **values))
        if key == LAPTOP and values.get("effect"):
            self._submit(self._visible, lambda _r: None, lambda _e: None)
        if self.preferences.get("live_together", False):
            for other in self.keys():
                if other != key:
                    self._store(other, self.look(key))
        self.changed.emit()

    def _visible(self) -> None:
        """An effect nobody can see looks like a fault, so a light that is off goes on."""
        lamp = self._laptop()
        if lamp and lamp.colour and not lamp.level():
            lamp.set_level(max(1, lamp.top - 1))

    def _store(self, key: str, look: live.Look) -> None:
        self.preferences.set("live", {**self.preferences.get("live", {}), key: look.save()})
        self._apply(key)

    def together(self, on: bool, key: str) -> None:
        self.preferences.set("live_together", on)
        if on:
            self.set(key)

    def set_away(self, minutes: int) -> None:
        self.player.away_after = minutes
        self.preferences.set("live_away", minutes)

    def stop(self, key: str) -> None:
        """The user chose one of the device's own effects."""
        if self.look(key).effect:
            self._store(key, replace(self.look(key), effect=""))
            self.changed.emit()

    def _forget(self, key: str, problem: str) -> None:
        self.preferences.set("live", {**self.preferences.get("live", {}), key: replace(self.look(key), effect="").save()})
        self.message.emit(problem, "bad")
        self.changed.emit()

    # ----- doing it -----
    def start(self) -> None:
        if self.look(LAPTOP).effect:
            self._apply(LAPTOP)

    def _apply(self, key: str) -> None:
        if key == LAPTOP:
            self._apply_laptop()
        elif key == self.board_key:
            self._apply_board()

    def _apply_laptop(self) -> None:
        look = self.look(LAPTOP)
        if not look.effect:
            self.player.drop(LAPTOP)
            light, self._lamp = self._lamp, None
            if light:
                self._submit(light.lamp.restore, lambda _r: None, lambda error: self.message.emit(error, "bad"))
            return
        if self._lamp:
            self.player.play(LAPTOP, self._lamp, look)
            return

        def work():
            lamp = self._laptop()
            if lamp is None:
                raise DeviceError("The light of this laptop cannot be controlled.")
            if lamp.colour and not lamps.writable():
                raise AccessError("Linux does not let this app change the colour of the light yet.")
            return LaptopLight(lamp)

        def done(light):
            self._lamp = light
            self.changed.emit()
            now = self.look(LAPTOP)
            if now.effect:
                self.player.play(LAPTOP, light, now)
        def failed(error):
            if self.denied:                    # the panel offers to allow it, and then it starts
                self.changed.emit()
            else:
                self._forget(LAPTOP, error)
        self._submit(work, done, failed)

    def _adopt(self, state) -> None:
        """A keyboard that was left waiting for the computer: remember its real light instead."""
        if state.lighting.mode in p.LIVE_MODES:
            kept = self.preferences.get("live_before", {}).get(f"board-{state.model.id}")
            try:
                state.lighting = p.Lighting(**{**kept, "rgb": tuple(kept["rgb"])})
                p.set_lighting(state.lighting)
            except (TypeError, KeyError, ValueError):
                state.lighting = p.Lighting(1, 2, min(2, state.model.brightness), 0, False, (255, 255, 255))

    def _lost(self, board) -> None:
        if self._board and self._board.board is board:
            self._end_board()

    def _end_board(self) -> None:
        for key in [k for k in self.preferences.get("live", {}) if k != LAPTOP]:
            self.player.drop(key)
        self._board, self._mode = None, 0

    def _board_ready(self) -> None:
        self._end_board()
        self._apply_board()

    def _apply_board(self) -> None:
        state, board, key = self.session.state, self.session._board, self.board_key
        if state is None or board is None or not self.possible():
            return
        look, own = self.look(key), state.lighting
        if not look.effect:
            playing = self._board is not None
            self._end_board()
            if playing or board.live:
                self._send(board, own, 0)
            return
        mode = p.MUSIC_BARS if look.effect == live.BARS else p.FROM_SCREEN
        level = max(1, round(state.model.brightness * (look.strength / 100 if mode == p.MUSIC_BARS else 1)))
        if self._board and self._mode == (mode, level):
            self.player.play(key, self._board, look)
            return
        self.player.drop(key)
        self.preferences.set("live_before", {**self.preferences.get("live_before", {}), key: asdict(own)})
        self._send(board, p.Lighting(mode, 2, level, 0, False, own.rgb), (mode, level))

    def _send(self, board, light: p.Lighting, mode) -> None:
        key = self.board_key

        def work():
            board.set_lighting(light)
            board.live = bool(mode)

        def done(_result):
            if not mode or self.session._board is not board:
                return
            look = self.look(key)
            if not look.effect:                # switched off while the keyboard was still being told to wait
                self._send(board, self.session.state.lighting, 0)
            elif (p.MUSIC_BARS if look.effect == live.BARS else p.FROM_SCREEN) == light.mode:
                self._board, self._mode = BoardLight(board), mode
                self.player.play(key, self._board, look)
                self.changed.emit()

        def failed(error):
            if mode and self.session._board is board:
                self._forget(key, error)
                self._send(board, self.session.state.lighting, 0)
        self.session._submit(work, done, failed)

    def _paused(self, work):
        """For work that must find the keyboard with its own light, such as a change of the profile."""
        board = self.session._board
        light = self.session.state.lighting if self.session.state and board and board.live else None
        self._end_board()

        def job(keyboard):
            if light:
                keyboard.set_lighting(light)
                keyboard.live = False
            return work(keyboard)
        return job

    # ----- senses -----
    def _open_screen(self):
        """Called on the player's thread."""
        if senses.LINUX and QGuiApplication.platformName() == "wayland":
            return senses.PortalScreen(self.preferences.get("screen_token", ""), self._keep_token)
        return _Remote(self)

    def _keep_token(self, token: str) -> None:
        QTimer.singleShot(0, self, lambda: self.preferences.set("screen_token", token))

    def _grabbing(self, on: bool) -> None:
        if on and self._grab is None:
            self._grab = GrabbedScreen()
        if self._grab:
            self._grab.start() if on else self._grab.stop()

    def close(self) -> None:
        """Before the session closes: the keyboard gets its own light back."""
        self.player.close()
        board, state = self.session._board, self.session.state
        self._board = None
        if board and state and board.live:
            self._submit_quietly(self.session, lambda: board.set_lighting(state.lighting))
        if self._lamp:
            self._submit_quietly(self, self._lamp.lamp.restore)
        self._pool.shutdown(wait=True)
        if self._grab:
            self._grab.stop()

    @staticmethod
    def _submit_quietly(worker: Worker, work) -> None:
        def job():
            try:
                work()
            except (DeviceError, OSError):
                pass                           # unplugged just now
        worker._pool.submit(job)


class _Remote:
    """Lets the player's thread use the grabber that lives on the window's thread."""

    def __init__(self, lights: LiveLights):
        self._lights = lights

    def start(self) -> None:
        self._lights._screen.emit(True)

    def stop(self) -> None:
        self._lights._screen.emit(False)

    def __getattr__(self, name):
        grab = self._lights._grab
        return getattr(grab, name) if grab else {"colour": (0.0, 0.0, 0.0), "ready": False, "problem": ""}[name]


class Glow(QWidget):
    """Shows the colour that is on the keyboard at this moment."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(14)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("The light now")
        self.rgb = (0, 0, 0)

    def set_colour(self, rgb) -> None:
        if rgb != self.rgb:
            self.rgb = rgb
            self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QColor("#343944"))
        painter.setBrush(QColor(*self.rgb))
        painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 6, 6)
        painter.end()


class LivePanel(QWidget):
    """The effects on the left, their settings on the right."""

    allowed = Signal()

    def __init__(self, lights: LiveLights, key, bars: bool = False, plain: bool = False, note: str = ""):
        super().__init__()
        self.setObjectName("page")
        self.lights, self._key = lights, key
        self.effects = {}
        left = []
        senses_here = {name: senses.can(name) for name in ("sound", "heat", "charge")}
        for group in (live.FOLLOW, live.PLAY):
            host, flow = QWidget(), FlowLayout()
            host.setLayout(flow)
            if group == live.FOLLOW:
                self.off = button("Off", lambda: self._set(effect=""), "action", "Back to the light the device has by itself")
                self.off.setCheckable(True)
                flow.addWidget(self.off)
            for effect in live.EFFECTS:
                if effect.group != group or effect.key == live.BARS and not bars or plain and effect.key not in PLAIN \
                        or not senses_here.get(effect.sense, True):
                    continue
                item = button(effect.name, lambda k=effect.key: self._set(effect=k), "action", effect.tip)
                item.setCheckable(True)
                self.effects[effect.key] = item
                flow.addWidget(item)
            left += [label(group, "heading"), host]
        self.tip = label("", "muted", True)
        self.glow = Glow()
        self.colour, self.second = ColourRow(), ColourRow()
        self.colour.picked.connect(lambda rgb: self._set(colour=rgb))
        self.second.picked.connect(lambda rgb: self._set(second=rgb))
        self.speed = ValueSlider("Speed", 1, 10, str)
        self.sense = ValueSlider("Sensitivity", 1, 10, str)
        self.strength = ValueSlider("Strength", 10, 100, lambda v: f"{v}%", 5)
        for name in ("speed", "sense", "strength"):
            getattr(self, name).committed.connect(lambda value, name=name: self._set(**{name: value}))
        self.away = ValueSlider("Switch off when nobody is here, after", 0, 30, lambda v: f"{v} min" if v else "Never")
        self.away.committed.connect(lights.set_away)
        self.both = QCheckBox("Same light on the laptop and the keyboard")
        self.both.clicked.connect(lambda on: lights.together(on, self._key()))
        self.state = label("", "muted", True)
        self.again = button("Try again", self._again)
        self.allow = button("Allow access…", self._allow, "primary", "Asks for your password once")
        first, second = panel(*left, None), panel(
            label("Settings", "heading"), self.tip, self.glow, self.state, row(self.allow, self.again, None), self.colour, self.second,
            self.speed, self.sense, self.strength, self.away, self.both, label(note, "muted", True) if note else None, None)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(first, 1)
        layout.addWidget(second, 1)
        self._timer = QTimer(self, interval=60)
        self._timer.timeout.connect(self._tick)
        lights.changed.connect(self.refresh)
        self.refresh()

    def showEvent(self, event) -> None:
        self._timer.start()
        self.refresh()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _set(self, **values) -> None:
        self.lights.set(self._key(), **values)

    def refresh(self) -> None:
        look = self.lights.look(self._key())
        effect = live.BY_KEY.get(look.effect)
        self.off.setChecked(effect is None)
        for key, item in self.effects.items():
            item.setChecked(key == look.effect)
        self.tip.setText(effect.tip + "." if effect else "Choose an effect. It plays as long as Perikit runs, also in the tray, "
                                                         "and your own light comes back afterwards.")
        uses = effect.uses if effect else ()
        for name in ("colour", "second", "speed", "sense"):
            getattr(self, name).setVisible(name in uses)
        for part in (self.glow, self.strength, self.away):
            part.setVisible(effect is not None)
        self.colour.set_colour(look.colour)
        self.second.set_colour(look.second)
        for name in ("speed", "sense", "strength"):
            getattr(self, name).set_value(getattr(look, name))
        self.away.set_value(self.lights.player.away_after)
        self.both.setVisible(len(self.lights.keys()) > 1)
        self.both.setChecked(self.lights.preferences.get("live_together", False))
        self._tick()

    def _tick(self) -> None:
        key, player = self._key(), self.lights.player
        self.glow.set_colour(player.shown.get(key, (0, 0, 0)))
        problem = player.problem(key)
        waiting = not problem and player.waiting(key)
        text = problem or ("Your desktop asks which screen to share. Choose one and allow it." if waiting else "")
        if text != self.state.text() or not text:
            self.state.setText(text)
            restyle(self.state, kind="bad" if problem else "")
        self.state.setVisible(bool(text))
        self.again.setVisible(bool(problem))
        self.allow.setVisible(key == LAPTOP and self.lights.denied)

    def _again(self) -> None:
        self.lights.player.again()
        key = self._key()
        self.lights.player.failed.pop(key, None)
        self.lights._apply(key)

    def _allow(self) -> None:
        def done(_result):
            self.lights.denied = False
            lamps.forget()
            self.lights._apply(LAPTOP)
            self.refresh()
            self.allowed.emit()
        self.lights._submit(system.allow_lights, done, lambda error: self.lights.message.emit(error, "bad"))
