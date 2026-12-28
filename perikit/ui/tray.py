"""Battery icons in the system tray, one for each wireless device or one for all."""
from __future__ import annotations

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..devices import Charge
from ..storage import Preferences
from . import theme

FULL, HALF, LOW, FILLING = "#6fcf97", "#f2c94c", "#ff7b7b", "#6cc5f0"
SIZES = (16, 22, 24, 32, 44, 64)
APP = ""                           # the icon that stands for the app when no battery is known


def level_colour(percent: int, charging: bool, low: int = 20) -> str:
    return FILLING if charging else LOW if percent <= low else HALF if percent <= max(40, low) else FULL


def says(charge: Charge) -> str:
    return f"{charge.name}: {charge.percent}%" + (", charging" if charge.charging else "")


def battery_icon(percent: int, charging: bool, look: str = "number", low: int = 20) -> QIcon:
    """A coloured tile with the number, or a battery that fills up. Both read well on light and dark bars."""
    icon, colour = QIcon(), QColor(level_colour(percent, charging, low))
    for size in SIZES:
        picture = QPixmap(size, size)
        picture.fill(Qt.GlobalColor.transparent)
        painter = QPainter(picture)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        if look == "number":
            box = QRectF(0, size * .1, size, size * .8)
            painter.setBrush(colour)
            painter.drawRoundedRect(box, size * .2, size * .2)
            font = QFont()
            font.setPixelSize(max(7, round(size * (.52 if percent == 100 else .66))))
            font.setWeight(QFont.Weight.Bold)
            font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 94)
            painter.setFont(font)
            painter.setPen(QColor("#14161a"))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, str(percent))
        else:
            body = QRectF(size * .22, size * .14, size * .56, size * .82)
            painter.setBrush(QColor(128, 134, 146, 150))
            painter.drawRoundedRect(QRectF(size * .38, size * .02, size * .24, size * .16), size * .05, size * .05)
            painter.drawRoundedRect(body, size * .12, size * .12)
            painter.setBrush(colour)
            height = max(size * .12, body.height() * percent / 100)
            painter.setClipRect(QRectF(body.left(), body.bottom() - height, body.width(), height))
            painter.drawRoundedRect(body, size * .12, size * .12)
        painter.end()
        icon.addPixmap(picture)
    return icon


class Tray(QObject):
    open_app = Signal()
    open_device = Signal(str)
    settings = Signal()
    widget = Signal(bool)
    quit = Signal()

    def __init__(self, preferences: Preferences, make=QSystemTrayIcon, available=QSystemTrayIcon.isSystemTrayAvailable):
        super().__init__()
        self.preferences, self._make, self._available = preferences, make, available
        self.icons: dict[str, QSystemTrayIcon] = {}
        self._menus: dict[str, QMenu] = {}
        self._shown: dict[str, tuple] = {}
        self._last: dict[str, Charge] = {}
        self._warned: set[str] = set()

    @property
    def active(self) -> bool:
        return bool(self.icons)

    def show(self, charges: list[Charge], widget_on: bool = False) -> None:
        """Bring the icons in line with these batteries and the user's choices."""
        choices = self.preferences
        if not choices.get("tray", True) or not self._available():
            self.close()
            return
        hidden = choices.get("tray_hidden", [])
        seen = [c for c in charges if c.key not in hidden]
        low, look = choices.get("low", 20), choices.get("tray_look", "number")
        if choices.get("tray_icons", "each") == "one" and seen:
            icons = {"lowest": min(seen, key=lambda c: (c.charging, c.percent))}
        else:
            icons = {c.key: c for c in seen} or {APP: None}
        for key in self.icons.keys() - icons.keys():
            self._remove(key)
        for key, charge in icons.items():
            wanted = (charge, look, low, tuple(charges), widget_on)
            if self._shown.get(key) == wanted:
                continue
            self._shown[key] = wanted
            icon = battery_icon(charge.percent, charge.charging, look, low) if charge else QIcon(str(theme.ICONS / "app.svg"))
            tip = "\n".join(says(c) for c in ([charge] if key != "lowest" else seen)) if charge else "Perikit"
            if key not in self.icons:
                self._menus[key] = QMenu()
                item = self.icons[key] = self._make()
                item.activated.connect(self._clicked)
                item.setContextMenu(self._menus[key])
            self._fill(self._menus[key], charge, charges, widget_on)
            self.icons[key].setIcon(icon)
            self.icons[key].setToolTip(tip)
            self.icons[key].show()
        self._warn(seen, low)

    def _fill(self, menu: QMenu, charge: Charge | None, charges, widget_on: bool) -> None:
        menu.clear()
        first = [charge] if charge else []
        for c in [*first, *(c for c in charges if c != charge)]:
            menu.addAction(says(c)).triggered.connect(lambda _=False, a=c.address: self.open_device.emit(a))
        if charges:
            menu.addSeparator()
        menu.addAction("Open Perikit").triggered.connect(lambda _=False: self.open_app.emit())
        item = menu.addAction("Desktop widget")
        item.setCheckable(True)
        item.setChecked(widget_on)
        item.triggered.connect(lambda on: self.widget.emit(on))
        menu.addAction("Settings…").triggered.connect(lambda _=False: self.settings.emit())
        menu.addSeparator()
        menu.addAction("Quit").triggered.connect(lambda _=False: self.quit.emit())

    def _clicked(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.open_app.emit()

    def _warn(self, charges: list[Charge], low: int) -> None:
        for c in charges:
            before = self._last.get(c.key)
            if low and c.percent <= low and not c.charging and c.key not in self._warned:
                self._warned.add(c.key)
                self.say(f"{c.name} is at {c.percent}%", "Charge it soon.", c.key)
            elif c.charging or c.percent > low + 5:
                self._warned.discard(c.key)
            if before and before.charging and before.percent < 100 == c.percent and self.preferences.get("tell_full", True):
                self.say(f"{c.name} is fully charged", "You can unplug it.", c.key)
            self._last[c.key] = c

    def say(self, title: str, text: str, key: str = "") -> None:
        item = self.icons.get(key) or next(iter(self.icons.values()), None)
        if item:                       # Linux shows the message's icon in the tray meanwhile, so it keeps the number
            item.showMessage(title, text, item.icon(), 8000)

    def _remove(self, key: str) -> None:
        item, menu = self.icons.pop(key), self._menus.pop(key)
        self._shown.pop(key, None)
        item.hide()
        item.deleteLater()
        menu.deleteLater()

    def close(self) -> None:
        for key in list(self.icons):
            self._remove(key)
