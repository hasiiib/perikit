"""Light that the computer plays: it follows the screen, the music or the processor, or runs its own effects.

An effect is a function of time and of what the computer senses. One thread works out
the colours and hands them to the lights, which show them without storing anything.
"""
from __future__ import annotations

import colorsys
import math
import random
import threading
import time
from dataclasses import asdict, dataclass, fields
from functools import lru_cache

from .senses import BANDS, Computer, PortalScreen, Sound
from .transport import DeviceError

Rgb = tuple[int, int, int]
FOLLOW, PLAY = "Follows your computer", "Animated"
SCREEN, SOUND, HEAT, LOAD, CHARGE = "screen", "sound", "heat", "load", "charge"
BARS = "bars"


@dataclass(frozen=True)
class Effect:
    key: str
    name: str
    group: str
    tip: str
    uses: tuple[str, ...] = ()     # colour, second, speed, sense
    sense: str = ""
    pace: float = 0.04             # seconds between two colours


EFFECTS = (
    Effect("screen", "Match the screen", FOLLOW, "The light takes the colours of what is on the screen", ("sense",), SCREEN, 0.05),
    Effect("pulse", "Sound pulse", FOLLOW, "Your colour gets brighter with the music", ("colour", "sense"), SOUND),
    Effect("tones", "Sound colours", FOLLOW, "Bass is red, voices are green, high notes are blue", ("sense",), SOUND),
    Effect("beat", "Colour on the beat", FOLLOW, "A new colour at every beat", ("sense",), SOUND),
    Effect(BARS, "Sound bars", FOLLOW, "The keys show the music as moving bars", ("sense",), SOUND),
    Effect("heat", "Temperature", FOLLOW, "Blue while the processor is cool, red when it is hot", (), HEAT, 0.1),
    Effect("load", "Processor load", FOLLOW, "Green when idle, red when busy", (), LOAD, 0.1),
    Effect("charge", "Battery level", FOLLOW, "Green when full, red when nearly empty", (), CHARGE, 0.25),
    Effect("clock", "Time of day", FOLLOW, "Cool white by day, warm and dim at night", (), "", 1.0),
    Effect("steady", "Steady", PLAY, "One colour", ("colour",), "", 0.5),
    Effect("breathe", "Breathing", PLAY, "Fades between two colours through dark", ("colour", "second", "speed")),
    Effect("blend", "Two colours", PLAY, "Goes from one colour to the other and back", ("colour", "second", "speed")),
    Effect("rainbow", "Rainbow", PLAY, "All colours, one after the other", ("speed",)),
    Effect("aurora", "Aurora", PLAY, "Slow green, teal and violet", ("speed",)),
    Effect("ocean", "Ocean", PLAY, "Waves in blue and turquoise", ("speed",)),
    Effect("sunset", "Sunset", PLAY, "Orange, pink and purple", ("speed",)),
    Effect("fire", "Fire", PLAY, "Restless flames", ("speed",)),
    Effect("candle", "Candle", PLAY, "A calm, warm flicker", ("speed",)),
    Effect("heart", "Heartbeat", PLAY, "Two beats and a pause", ("colour", "speed")),
    Effect("police", "Police", PLAY, "Red and blue in turn", ("speed",)),
    Effect("storm", "Thunderstorm", PLAY, "Dark blue with lightning now and then", ("speed",)),
    Effect("neon", "Neon city", PLAY, "Pink, cyan and violet", ("speed",)),
    Effect("disco", "Disco", PLAY, "A random colour at every step", ("speed",)),
)
BY_KEY = {e.key: e for e in EFFECTS}


@dataclass(frozen=True)
class Look:
    """What the user chose for one light."""

    effect: str = ""               # empty: the device's own light
    colour: Rgb = (255, 85, 40)
    second: Rgb = (40, 90, 255)
    speed: int = 5                 # 1 to 10
    sense: int = 5                 # 1 to 10
    strength: int = 100            # percent

    @classmethod
    def load(cls, data) -> "Look":
        """From the preferences file, which people may have edited."""
        data, out = data if isinstance(data, dict) else {}, cls()
        clean = {}
        for item in fields(cls):
            value, usual = data.get(item.name), getattr(out, item.name)
            if isinstance(usual, tuple):
                if isinstance(value, (list, tuple)) and len(value) == 3 and all(isinstance(c, int) and 0 <= c <= 255 for c in value):
                    clean[item.name] = tuple(value)
            elif isinstance(value, type(usual)) and (not isinstance(value, int) or 0 <= value <= 100):
                clean[item.name] = value
        if clean.get("effect", "") not in BY_KEY:
            clean["effect"] = ""
        return cls(**clean)

    def save(self) -> dict:
        return asdict(self)


# ----- colours -----
def hsv(h: float, s: float = 1.0, v: float = 1.0) -> Rgb:
    return tuple(round(c * 255) for c in colorsys.hsv_to_rgb(h % 1, min(1, max(0, s)), min(1, max(0, v))))


def mix(a: Rgb, b: Rgb, share: float) -> Rgb:
    share = min(1.0, max(0.0, share))
    return tuple(round(x + (y - x) * share) for x, y in zip(a, b))


def dim(rgb: Rgb, share: float) -> Rgb:
    return mix((0, 0, 0), rgb, share)


def _smooth(x: float) -> float:
    return x * x * (3 - 2 * x)


def _path(colours, at: float) -> Rgb:
    """A closed walk through some colours; `at` counts them."""
    i = math.floor(at)
    return mix(colours[i % len(colours)], colours[(i + 1) % len(colours)], _smooth(at - i))


@lru_cache(maxsize=512)
def _chance(step: int, salt: int = 0) -> float:
    return random.Random(step * 7919 + salt).random()


def _flicker(t: float, salt: int) -> float:
    i = math.floor(t)
    return _chance(i, salt) + (_chance(i + 1, salt) - _chance(i, salt)) * _smooth(t - i)


CALM = 5.5                         # changes a second; faster flicker can harm people with epilepsy
AURORA = ((0, 255, 120), (0, 210, 190), (60, 90, 255), (150, 40, 255), (0, 230, 150))
SUNSET = ((255, 110, 0), (255, 50, 40), (255, 40, 120), (130, 30, 200), (255, 60, 70))
NEON = ((255, 0, 140), (0, 230, 255), (140, 0, 255))


def played(look: Look, t: float) -> Rgb:
    """The animated effects at second `t`."""
    pace = 0.25 * 1.32 ** (look.speed - 1)      # 5 is about once, 10 three times a second
    x = t * pace
    match look.effect:
        case "breathe":
            wave = (1 - math.cos(2 * math.pi * x / 3)) / 2
            return dim(look.colour if math.floor(x / 3) % 2 == 0 else look.second, 0.02 + 0.98 * wave)
        case "blend":
            return mix(look.colour, look.second, (1 - math.cos(2 * math.pi * x / 5)) / 2)
        case "rainbow":
            return hsv(x / 9)
        case "aurora":
            return dim(_path(AURORA, x / 3), 0.55 + 0.45 * _flicker(x * 0.7, 1))
        case "ocean":
            wave = (math.sin(x * 1.1) + math.sin(x * 0.63 + 1)) / 4 + 0.5
            return mix((0, 20, 160), (0, 220, 210), wave)
        case "sunset":
            return _path(SUNSET, x / 3)
        case "fire":
            heat = 0.35 + 0.65 * _flicker(t * min(pace * 7, CALM), 2) * (0.6 + 0.4 * _flicker(t * min(pace, 1), 3))
            return hsv(0.005 + 0.075 * heat, 1, 0.25 + 0.75 * heat)
        case "candle":
            return dim((255, 120, 25), 0.62 + 0.38 * _flicker(t * min(pace * 3, CALM), 4))
        case "heart":
            beat = t * min(pace, 1.5) / 1.3 % 1
            strength = max(math.exp(-((beat - 0.12) / 0.06) ** 2), 0.7 * math.exp(-((beat - 0.36) / 0.07) ** 2))
            return dim(look.colour, 0.06 + 0.94 * strength)
        case "police":
            phase = t * min(pace, 1.5) * 0.7 % 1
            return dim((255, 0, 0) if phase < 0.5 else (0, 40, 255), 0.25 + 0.75 * math.sin(phase * 2 % 1 * math.pi))
        case "storm":
            step, part = math.floor(x), x % 1
            flash = max(0.0, 1 - part * 3) if _chance(step, 5) > 0.72 else 0.0
            return mix((6, 12, 60), (225, 235, 255), flash)
        case "neon":
            return _path(NEON, x / 3)
        case "disco":
            step = math.floor(min(pace, 3) * t)          # never more than three changes a second
            return hsv(step * 0.381966 + 0.12 * _chance(step, 6))
    return look.colour


def scale(share: float) -> Rgb:
    """Green for 0, yellow in the middle, red for 1."""
    return hsv(0.36 * (1 - min(1.0, max(0.0, share))))


def by_heat(degrees: float) -> Rgb:
    """Blue at 40 °C, green near 60, red from 90."""
    return hsv(0.62 * (1 - min(1.0, max(0.0, (degrees - 40) / 50))))


def by_clock(hour: float) -> Rgb:
    night, evening, day = (255, 70, 10), (255, 150, 60), (225, 235, 255)
    points = ((0, dim(night, 0.35)), (5.5, dim(night, 0.35)), (8, day), (16.5, day), (19.5, evening), (22.5, dim(night, 0.45)), (24, dim(night, 0.35)))
    for (a, one), (b, two) in zip(points, points[1:]):
        if a <= hour <= b:
            return mix(one, two, (hour - a) / (b - a))
    return day


class Follower:
    """The effects that follow something. Keeps what is needed to move softly."""

    def __init__(self) -> None:
        self._now = (0.0, 0.0, 0.0)
        self._last = 0.0

    def _towards(self, rgb, t: float, seconds: float) -> Rgb:
        """Glide, so the light never jumps."""
        share = 1 - math.exp(-max(0.0, t - self._last) / seconds) if self._last else 1.0
        self._last = t
        self._now = tuple(a + (b - a) * share for a, b in zip(self._now, rgb))
        return tuple(round(c) for c in self._now)

    def screen(self, colour, look: Look, t: float) -> Rgb:
        """`sense` makes the colours livelier; a dark screen gives a dark light."""
        h, s, v = colour
        lively = 1 + look.sense * 0.22
        return self._towards(hsv(h, min(1.0, s * lively) if s > 0.04 else s, 0.03 + 0.97 * min(1.0, v * 1.15)), t, 0.18)

    def sound(self, hearing, look: Look, t: float) -> Rgb:
        gain = 0.55 + look.sense * 0.09
        loud = min(1.0, hearing.loudness * gain) ** 1.4
        if look.effect == "pulse":
            return dim(look.colour, 0.03 + 0.97 * loud)
        if look.effect == "beat":
            return dim(hsv(hearing.beat * 0.381966), 0.12 + 0.88 * loud)
        n = hearing.levels
        parts = [min(1.0, max(part) * gain) ** 1.6 for part in (n[:4], n[4:10], n[10:])]
        top = max(parts)
        return self._towards(tuple(255 * part * (part / top if top else 0) for part in parts), t, 0.05)


def bar_levels(hearing, look: Look) -> list[int]:
    """16 heights from 0 to 6."""
    gain = 0.55 + look.sense * 0.09
    return [min(6, round(6 * min(1.0, level * gain))) for level in hearing.levels[:BANDS]]


# ----- the thread -----
class Light:
    """Something with a light that can change all the time. `show` may raise DeviceError."""

    bars = False                   # can show 16 bars by itself

    def show(self, rgb: Rgb) -> None:
        raise NotImplementedError

    def show_bars(self, levels: list[int]) -> None:
        raise NotImplementedError


class Player:
    """Plays a look on each light. Lights may be added and taken away at any time."""

    LOST = 3                       # failures in a row before a light is given up
    REPEAT = 2.0                   # seconds; a busy keyboard may have missed a colour that then stays

    def __init__(self, open_screen=None, sound=Sound, computer=None):
        self.away_after = 0        # minutes without input until the lights go out; 0 is never
        self.shown: dict[str, Rgb] = {}
        self.failed: dict[str, str] = {}
        self._open_screen, self._sound = open_screen or PortalScreen, sound
        self._computer = computer or Computer()
        self._lights: dict[str, tuple[Light, Look, Follower]] = {}
        self._misses: dict[str, int] = {}
        self._sent: dict[str, float] = {}
        self._sources: dict[str, object] = {}
        self._lock, self._wake = threading.Lock(), threading.Event()
        self._thread: threading.Thread | None = None

    # Called from the window.
    def play(self, key: str, light: Light, look: Look) -> None:
        with self._lock:
            before = self._lights.get(key)
            same = before and before[0] is light and before[1].effect == look.effect
            self._lights[key] = light, look, before[2] if same else Follower()
            if not same:
                self.shown.pop(key, None)
            self.failed.pop(key, None)
            self._misses[key] = 0
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="live light", daemon=True)
                self._thread.start()
        self._wake.set()

    def drop(self, key: str) -> None:
        """After this returns, the light is not touched any more."""
        with self._lock:
            self._lights.pop(key, None)
            self.shown.pop(key, None)
            self.failed.pop(key, None)
        self._wake.set()

    def close(self) -> None:
        with self._lock:
            self._lights.clear()
            thread = self._thread
        self._wake.set()
        if thread:
            thread.join(4)
        self._computer.close()

    @property
    def playing(self) -> bool:
        return bool(self._lights)

    def problem(self, key: str) -> str:
        """Why a light does not follow what it should, in words for the user."""
        if key in self.failed:
            return self.failed[key]
        entry = self._lights.get(key)
        source = self._sources.get(BY_KEY[entry[1].effect].sense) if entry else None
        return getattr(source, "problem", "")

    def waiting(self, key: str) -> bool:
        """The screen or the sound was asked for but has not come yet."""
        entry = self._lights.get(key)
        sense = BY_KEY[entry[1].effect].sense if entry else ""
        source = self._sources.get(sense)
        return sense in (SCREEN, SOUND) and not self.problem(key) and not getattr(source, "ready", False)

    def again(self) -> None:
        """Ask for the screen or the sound once more."""
        with self._lock:
            for name in [n for n, s in self._sources.items() if s.problem]:
                del self._sources[name]
        self._wake.set()

    # The thread.
    def _run(self) -> None:
        begin = time.monotonic()
        while True:
            now = time.monotonic()
            with self._lock:
                self._listen({BY_KEY[look.effect].sense for _, look, _ in self._lights.values()})
                if not self._lights:
                    self._thread = None
                    return
                pause = 1.0
                dark = bool(self.away_after) and (self._computer.ask("away", 1.0) or 0) > self.away_after * 60
                for key, (light, look, follower) in list(self._lights.items()):
                    pause = min(pause, BY_KEY[look.effect].pace)
                    self._step(key, light, look, follower, now - begin, dark)
                if dark:
                    pause = 0.25
            self._wake.wait(max(0.005, pause - (time.monotonic() - now)))
            self._wake.clear()

    def _listen(self, wanted: set[str]) -> None:
        for name in [n for n in self._sources if n not in wanted]:
            self._sources.pop(name).stop()
        for name, make in ((SCREEN, self._open_screen), (SOUND, self._sound)):
            if name in wanted and name not in self._sources:
                source = self._sources[name] = make()
                source.start()

    def _step(self, key: str, light: Light, look: Look, follower: Follower, t: float, dark: bool) -> None:
        try:
            if BY_KEY[look.effect].sense == SOUND:
                self._sources[SOUND].hearing.fade(time.monotonic())
            if look.effect == BARS and light.bars and not dark:
                hearing = self._sources[SOUND].hearing
                levels = bar_levels(hearing, look)
                self.shown[key] = hsv(t / 6, 1, max(levels) / 6)
                light.show_bars(levels)
            else:
                rgb = (0, 0, 0) if dark else dim(self.colour(look, follower, t), look.strength / 100)
                last = self.shown.get(key)
                fresh = time.monotonic() - self._sent.get(key, 0) < self.REPEAT
                if fresh and last is not None and max(abs(a - b) for a, b in zip(last, rgb)) < (1 if rgb == (0, 0, 0) else 2):
                    return
                light.show(rgb)
                self.shown[key], self._sent[key] = rgb, time.monotonic()
            self._misses[key] = 0
        except (DeviceError, OSError) as exc:
            self._misses[key] = self._misses.get(key, 0) + 1
            if self._misses[key] >= self.LOST:
                self._lights.pop(key, None)
                self.failed[key] = str(exc)
        except Exception as exc:               # a bug must show in the window, not end the thread
            self._lights.pop(key, None)
            self.failed[key] = f"Unexpected error: {exc!r}"

    def colour(self, look: Look, follower: Follower, t: float) -> Rgb:
        effect = BY_KEY[look.effect]
        if effect.sense == SCREEN:
            source = self._sources[SCREEN]
            return follower.screen(source.colour, look, t) if source.ready else (0, 0, 0)
        if effect.sense == SOUND:
            return follower.sound(self._sources[SOUND].hearing, look, t)
        if effect.sense == HEAT:
            return follower._towards(by_heat(self._computer.ask(HEAT) or 40), t, 1.0)
        if effect.sense == LOAD:
            return follower._towards(scale(self._computer.ask(LOAD, 1.0) or 0), t, 0.7)
        if effect.sense == CHARGE:
            level = self._computer.ask(CHARGE, 30)
            return scale(1 - (level if level is not None else 1))
        if effect.key == "clock":
            clock = time.localtime()
            return by_clock(clock.tm_hour + clock.tm_min / 60)
        return played(look, t)
