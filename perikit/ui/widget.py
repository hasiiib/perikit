"""A small battery card on the desktop.

Wayland on GNOME lets no program place its own window or keep it on top. There the
card runs as a second small process through XWayland, where both work.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QByteArray, QObject, QPoint, QProcess, QProcessEnvironment, QRectF, QSocketNotifier, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from ..devices import Charge
from ..storage import Preferences
from . import theme
from .tray import level_colour, says

FLAG = "--widget"                  # starts the second process
SCALES = {"small": 85, "medium": 100, "large": 130}          # names of the first version
WIDTH, EDGE = 216, 12              # at 100 %
# background, line, text, faint text, groove of the bars
LOOKS = {"dark": ("#15171c", "#343944", "#eceef2", "#a0a7b4", "#343944"),
         "light": ("#ffffff", "#d3d7de", "#1c1f26", "#5c6470", "#dfe2e8")}
STYLES, CORNERS = ("list", "row", "rings"), ("top-left", "top-right", "bottom-left", "bottom-right")
MARGIN = 24                        # between a corner of the screen and the card


def look_of(preferences: Preferences) -> dict:
    get = preferences.get
    return {"style": get("widget_style", "list"), "scale": get("widget_scale", SCALES.get(get("widget_size", "medium"), 100)),
            "opacity": get("widget_opacity", 90), "colours": get("widget_colours", "dark"),
            "back": get("widget_back", [21, 23, 28]), "text": get("widget_text", [236, 238, 242]),
            "bar": get("widget_bar", [111, 207, 151]), "own_bar": get("widget_own_bar", False),
            "round": get("widget_round", 12), "line": get("widget_line", True),
            "icon": get("widget_icon", True), "name": get("widget_name", True), "number": get("widget_number", True),
            "meter": get("widget_meter", True), "top": get("widget_top", True), "locked": get("widget_locked", False),
            "corner": get("widget_corner", ""), "place": get("widget_place", []), "low": get("low", 20)}


def _colour(value, usual: str) -> QColor:
    try:
        colour = QColor(*value)
        return colour if colour.isValid() else QColor(usual)
    except (TypeError, ValueError):
        return QColor(usual)


def palette(look: dict) -> tuple[QColor, QColor, QColor, QColor, QColor]:
    kind = look["colours"]
    if kind == "system":
        kind = "light" if QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Light else "dark"
    if kind != "own":
        return tuple(QColor(c) for c in LOOKS.get(kind, LOOKS["dark"]))
    back, text = _colour(look["back"], "#15171c"), _colour(look["text"], "#eceef2")

    def between(share: float) -> QColor:
        return QColor(*(round(a + (b - a) * share) for a, b in zip(back.getRgb()[:3], text.getRgb()[:3])))
    return back, between(.15), text, between(.65), between(.18)


def size_of(look: dict, count: int) -> tuple[int, int]:
    """Width and height of the card at 100 %."""
    n = max(1, count)
    if not count:
        return WIDTH, 44
    if look["style"] == "row":
        cell = 26 * look["icon"] + 44 * look["number"] + 34 * (look["meter"] and not look["number"])
        return 2 * EDGE + n * max(26, cell) + (n - 1) * 10, 34 + 6 * (look["meter"] and look["number"])
    if look["style"] == "rings":
        return 2 * EDGE - 8 + n * 70, 72 + 15 * look["number"] + 14 * look["name"]
    wide = WIDTH if look["name"] else 2 * EDGE + 28 * look["icon"] + (52 if look["number"] else 0) + 40 * look["meter"]
    return max(70, wide), 2 * EDGE - 4 + n * _line(look)


def _line(look: dict) -> int:
    return 36 if look["meter"] and (look["name"] or look["number"]) else 28


class Card(QWidget):
    moved = Signal(int, int)
    wanted = Signal(str)           # open, settings, lock or hide

    def __init__(self):
        super().__init__()
        self.charges: list[Charge] = []
        self.look: dict = {}
        self._icons: dict[tuple, QSvgRenderer] = {}
        self._pressed: QPoint | None = None
        self._dragged = False
        self.setWindowTitle("Perikit battery")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)
        self.setAccessibleName("Battery levels")
        self._settle = QTimer(self, singleShot=True, interval=400)
        self._settle.timeout.connect(self._settled)

    def update_card(self, charges: list[Charge], look: dict) -> None:
        look = {**look_of(Preferences(Path())), **look}       # nothing is missing after an update of the app
        above, first = look["top"], not self.look
        changed = first or above != self.look["top"]
        self.charges, self.look = charges, look
        width, height = size_of(look, len(charges))
        self.setFixedSize(round(width * look["scale"] / 100), round(height * look["scale"] / 100))
        self.setToolTip("\n".join(map(says, charges)))
        if changed:
            self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowDoesNotAcceptFocus
                                | (Qt.WindowType.WindowStaysOnTopHint if above else Qt.WindowType.WindowStaysOnBottomHint))
        if look["corner"] or first:
            self.move(self._start())
        self.show()
        self.update()

    def _start(self) -> QPoint:
        """In its corner, or where it was if that is still on a screen; otherwise at the top right."""
        place, corner = self.look["place"], self.look["corner"]
        if corner not in CORNERS and len(place) == 2 and QGuiApplication.screenAt(QPoint(*place) + self.rect().center()):
            return QPoint(*place)
        here = len(place) == 2 and QGuiApplication.screenAt(QPoint(*place))
        area = (here or QGuiApplication.primaryScreen()).availableGeometry()
        return QPoint(area.left() + MARGIN if corner.endswith("left") else area.right() - self.width() - MARGIN,
                      area.bottom() - self.height() - MARGIN if corner.startswith("bottom") else area.top() + MARGIN)

    # ----- drawing -----
    def _icon(self, kind: str, colour: str) -> QSvgRenderer:
        if (kind, colour) not in self._icons:
            path = theme.ICONS / f"{kind}.svg"
            text = path.read_text(encoding="utf-8").replace(theme.TEXT, colour)
            self._icons[kind, colour] = QSvgRenderer(QByteArray(text.encode()))
        return self._icons[kind, colour]

    def paintEvent(self, _event) -> None:
        if not self.look:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint(painter, self.look, self.charges, self.font(), self._icon)
        painter.end()

    # ----- mouse -----
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = event.position().toPoint()

    def mouseMoveEvent(self, event) -> None:
        if self._pressed is not None and not self.look.get("locked") and (event.position().toPoint() - self._pressed).manhattanLength() > 5:
            self._pressed, self._dragged = None, True
            self.windowHandle().startSystemMove()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._pressed is not None:
            self.wanted.emit("open")
        self._pressed = None

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(theme.STYLE)
        lock = "Unlock its place" if self.look.get("locked") else "Lock its place"
        for text, wish in (("Open Perikit", "open"), ("Settings…", "settings"), (lock, "lock"), ("Hide widget", "hide")):
            menu.addAction(text).triggered.connect(lambda _=False, w=wish: self.wanted.emit(w))
        menu.popup(event.globalPos())
        menu.aboutToHide.connect(menu.deleteLater)

    def moveEvent(self, event) -> None:
        self._settle.start()
        super().moveEvent(event)

    def _settled(self) -> None:
        if QGuiApplication.platformName() != "wayland" and self.look:        # which never tells where a window is
            if self._dragged or not self.look["corner"]:
                self.moved.emit(self.x(), self.y())
            self._dragged = False


def paint(painter: QPainter, look: dict, charges: list[Charge], font: QFont, icon) -> None:
    """Draw the card. `icon(kind, colour)` gives a picture to render."""
    back, line, text, faint, groove = palette(look)
    painter.scale(look["scale"] / 100, look["scale"] / 100)
    width, height = size_of(look, len(charges))
    ground, border = QColor(back), QColor(line)
    ground.setAlphaF(max(0, min(100, look["opacity"])) / 100)
    border.setAlphaF(ground.alphaF())
    painter.setPen(border if look["line"] else Qt.PenStyle.NoPen)
    painter.setBrush(ground)
    corner = min(look["round"], height / 2)
    painter.drawRoundedRect(QRectF(.5, .5, width - 1, height - 1), corner, corner)
    font = QFont(font)
    middle, centre = Qt.AlignmentFlag.AlignVCenter, Qt.AlignmentFlag.AlignCenter

    def write(place: QRectF, words: str, size: int = 12, bold: bool = False, colour: QColor = text, how=middle) -> None:
        font.setPixelSize(size)
        font.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(colour)
        painter.drawText(place, how, QFontMetricsF(font).elidedText(words, Qt.TextElideMode.ElideRight, place.width() + 1))

    def picture(charge: Charge, x: float, y: float, size: float = 20) -> None:
        icon(charge.kind, text.name()).render(painter, QRectF(x, y, size, size))

    def level(charge: Charge) -> QColor:
        own = look["own_bar"] and (charge.charging or charge.percent > look["low"])
        return _colour(look["bar"], "#6fcf97") if own else QColor(level_colour(charge.percent, charge.charging, look["low"]))

    def bar(charge: Charge, place: QRectF) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(groove)
        painter.drawRoundedRect(place, 2, 2)
        painter.setBrush(level(charge))
        painter.drawRoundedRect(QRectF(place.left(), place.top(), max(4, place.width() * charge.percent / 100), place.height()), 2, 2)

    if not charges:
        write(QRectF(0, 0, width, height), "No battery to show", colour=faint, how=centre)
        return
    for i, charge in enumerate(charges):
        number = f"{charge.percent}%" + (" ⚡" if charge.charging else "")
        if look["style"] == "rings":
            left, ring = EDGE - 4 + i * 70, QRectF(EDGE - 4 + i * 70 + 13, 14, 44, 44)
            pen = QPen(groove, 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(pen)
            painter.drawArc(ring, 0, 360 * 16)
            pen.setColor(level(charge))
            painter.setPen(pen)
            painter.drawArc(ring, 90 * 16, -round(max(3, charge.percent) * 3.6 * 16))
            if look["icon"]:
                picture(charge, ring.center().x() - 10, ring.center().y() - 10)
            y = 65
            if look["number"]:
                write(QRectF(left, y, 70, 16), number, bold=True, how=centre)
                y += 15
            if look["name"]:
                write(QRectF(left + 3, y, 64, 14), charge.name, 10, colour=faint, how=centre)
        elif look["style"] == "row":
            cell = (width - 2 * EDGE + 10) / len(charges)
            left = EDGE + i * cell
            if look["icon"]:
                picture(charge, left, 7)
            start = left + 26 * look["icon"]
            if look["number"]:
                write(QRectF(start, 8, cell - 10 - 26 * look["icon"] + 8, 18), number, bold=True)
            if look["meter"]:
                bar(charge, QRectF(left, 31, cell - 10, 4) if look["number"] else QRectF(start, 15, cell - 10 - 26 * look["icon"], 4))
        else:
            step = _line(look)
            top, left, right = EDGE - 2 + i * step, EDGE + 28 * look["icon"], width - EDGE
            if look["icon"]:
                picture(charge, EDGE, top + (step - 20) / 2)
            wordy, wide = look["name"] or look["number"], 0.0
            line_at = top + (step - (30 if look["meter"] else 18)) / 2 + (2 if look["meter"] else 0)
            if look["number"]:
                font.setPixelSize(12)
                font.setWeight(QFont.Weight.DemiBold)
                wide = QFontMetricsF(font).horizontalAdvance(number)
                write(QRectF(right - wide if look["name"] else left, line_at, wide + 1, 18), number, bold=True)
            if look["name"]:
                write(QRectF(left, line_at, right - wide - 8 * look["number"] - left, 18), charge.name)
            if look["meter"]:
                bar(charge, QRectF(left, top + 25 if wordy else top + (step - 4) / 2, right - left, 4))


def needs_own_process() -> bool:
    return QGuiApplication.platformName() == "wayland" and bool(os.environ.get("DISPLAY")) and bool(shutil.which("Xwayland"))


class Widget(QObject):
    """Shows or hides the card, in this process or in its own."""

    wanted = Signal(str)

    def __init__(self, preferences: Preferences):
        super().__init__()
        self.preferences = preferences
        self.card: Card | None = None
        self._process: QProcess | None = None
        self._text, self._sent, self._failed = b"", "", False

    @property
    def on(self) -> bool:
        return self.preferences.get("widget", False)

    def show(self, charges: list[Charge]) -> None:
        if not self.on:
            self.close()
            return
        hidden = self.preferences.get("widget_hidden", [])
        charges, look = [c for c in charges if c.key not in hidden], look_of(self.preferences)
        if needs_own_process() and not self._failed:
            self._send(charges, look)
            return
        if self.card is None:
            self.card = Card()
            self.card.moved.connect(self._moved)
            self.card.wanted.connect(self.wanted)
        self.card.update_card(charges, look)

    def close(self) -> None:
        card, self.card = self.card, None
        if card:
            card.hide()
            card.deleteLater()
        process, self._process, self._sent = self._process, None, ""
        if process:
            process.finished.disconnect()
            process.closeWriteChannel()                # it ends by itself
            if not process.waitForFinished(1500):
                process.kill()
                process.waitForFinished(500)
            process.deleteLater()

    def _moved(self, x: int, y: int) -> None:
        if self.preferences.get("widget_corner", ""):          # dragged out of its corner
            self.preferences.set("widget_corner", "")
            self.wanted.emit("again")
        if self.preferences.get("widget_place", []) != [x, y]:
            self.preferences.set("widget_place", [x, y])

    # ----- the second process -----
    def _send(self, charges, look) -> None:
        if self._process is None:
            process = self._process = QProcess(self)
            env = QProcessEnvironment.systemEnvironment()
            env.insert("QT_QPA_PLATFORM", "xcb")
            process.setProcessEnvironment(env)
            process.setProcessChannelMode(QProcess.ProcessChannelMode.ForwardedErrorChannel)
            process.readyReadStandardOutput.connect(self._read)
            process.finished.connect(self._ended)
            process.errorOccurred.connect(self._ended)
            packaged = getattr(sys, "frozen", False)
            start = [] if packaged else ["-c", "import sys; sys.path.insert(0, sys.argv.pop(1)); "
                                         "from perikit.__main__ import main; sys.exit(main())", str(Path(__file__).parents[2])]
            process.start(sys.executable, [*start, FLAG])
        text = json.dumps({"charges": [asdict(c) for c in charges], "look": look})
        if text != self._sent:
            self._sent = text
            self._process.write(text.encode() + b"\n")

    def _read(self) -> None:
        self._text += bytes(self._process.readAllStandardOutput().data())
        *lines, self._text = self._text.split(b"\n")
        for line in lines:
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if "moved" in data:
                self._moved(*data["moved"])
            elif "want" in data:
                self.wanted.emit(data["want"])

    def _ended(self, *_result) -> None:
        """XWayland is missing or broken: a card without a fixed place is better than none."""
        process, self._process, self._sent = self._process, None, ""
        if process:
            process.deleteLater()
            self._failed = True
            self.wanted.emit("again")


def run_card() -> int:
    """The second process: reads what to show, and tells what the user did with the card."""
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Perikit")
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    card, text = Card(), b""

    def tell(**what) -> None:
        try:
            sys.stdout.write(json.dumps(what) + "\n")
            sys.stdout.flush()
        except OSError:
            app.quit()

    def read() -> None:
        nonlocal text
        piece = os.read(0, 65536)
        if not piece:
            app.quit()                 # the app has ended
            return
        text += piece
        *lines, text = text.split(b"\n")
        for line in lines[-1:]:
            data = json.loads(line)
            card.update_card([Charge(**c) for c in data["charges"]], data["look"])
    card.moved.connect(lambda x, y: tell(moved=[x, y]))
    card.wanted.connect(lambda wish: tell(want=wish))
    notifier = QSocketNotifier(0, QSocketNotifier.Type.Read)
    notifier.activated.connect(read)
    code = app.exec()
    card.hide()
    return code
