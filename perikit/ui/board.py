"""The keyboard drawing: selection, legends, colours and live travel."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..layout import Place, places
from . import theme


@dataclass(frozen=True)
class Key:
    slot: int
    label: str
    rect: QRectF


@dataclass
class Cap:
    """What to draw on one key."""

    text: str = ""
    note: str = ""
    changed: bool = False
    colour: tuple[int, int, int] | None = None


class Board(QWidget):
    selection_changed = Signal()
    painted = Signal(int)
    released = Signal()

    def __init__(self):
        super().__init__()
        self.places: list[Place] = []
        self.keys: list[Key] = []
        self.by_slot: dict[int, Key] = {}
        self._bounds = QRectF(0, 0, 1, 1)
        self.caps: dict[int, Cap] = {}
        self.selected: list[int] = []
        self.multi = False        # drag and Ctrl-click select several keys
        self.painting = False     # clicks paint instead of selecting
        self.travel: dict[int, float] = {}   # slot -> 0..1
        self._hover = self._origin = self._drag = None
        self.selecting = True
        self.peaks: dict[int, str] = {}  # deepest press per key while live travel is on
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Keyboard")
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setSizePolicy(policy)
        self.setMinimumSize(700, 216)

    def sizeHint(self):
        return QSize(1000, 300)

    def set_model(self, board: int, keys: list[bytes], iso: bool = False) -> None:
        """Draw another keyboard. `keys` is its table of factory assignments."""
        self.set_places(places(board, keys, iso))

    def set_places(self, drawn: list[Place]) -> None:
        self.places = drawn
        self.keys = [Key(k.slot, k.label, QRectF(k.x, k.y, k.w, k.h)) for k in drawn]
        self.by_slot = {k.slot: k for k in self.keys}
        self._bounds = QRectF()
        for key in self.keys:
            self._bounds = self._bounds.united(key.rect)
        self.selected = [s for s in self.selected if s in self.by_slot]
        self.caps, self.travel, self.peaks, self._hover = {}, {}, {}, None
        self.update()

    def set_caps(self, caps: dict[int, Cap]) -> None:
        self.caps = caps
        self.update()

    def select(self, slots) -> None:
        self.selected = list(dict.fromkeys(slots))
        self.update()
        self.selection_changed.emit()

    # ----- geometry -----
    def _scale(self) -> tuple[float, QPointF]:
        scale = min(2.2, (self.width() - 28) / self._bounds.width(), (self.height() - 28) / self._bounds.height())
        size = self._bounds.size() * scale
        return scale, QPointF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2)

    def _rect(self, key: Key) -> QRectF:
        scale, origin = self._scale()
        r = key.rect.translated(-self._bounds.topLeft())
        return QRectF(origin.x() + r.x() * scale, origin.y() + r.y() * scale,
                      r.width() * scale, r.height() * scale)

    def key_at(self, point: QPointF) -> int | None:
        return next((k.slot for k in self.keys if self._rect(k).contains(point)), None)

    # ----- input -----
    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        slot = self.key_at(event.position())
        if self.painting:
            self._drag = "paint"
            if slot is not None:
                self.painted.emit(slot)
            return
        extend = self.multi and event.modifiers() & (Qt.KeyboardModifier.ControlModifier
                                                     | Qt.KeyboardModifier.ShiftModifier)
        if slot is None:
            if self.multi:
                self._origin = event.position()
                self._drag = QRectF()
        elif extend:
            self.select([s for s in self.selected if s != slot] if slot in self.selected
                        else self.selected + [slot])
        else:
            self.select([slot])
            if self.multi:
                self._origin, self._drag = event.position(), QRectF()

    def mouseMoveEvent(self, event):
        slot = self.key_at(event.position())
        if self._drag == "paint":
            if slot is not None:
                self.painted.emit(slot)
        elif self._origin is not None:
            self._drag = QRectF(self._origin, event.position()).normalized()
            if self._drag.width() + self._drag.height() > 12:
                self.select(k.slot for k in self.keys if self._rect(k).intersects(self._drag))
        if slot != self._hover:
            self._hover = slot
            self.setCursor(Qt.CursorShape.PointingHandCursor if slot is not None
                           else Qt.CursorShape.ArrowCursor)
        self.update()

    def mouseReleaseEvent(self, _event):
        if self._drag == "paint":
            self.released.emit()
        self._origin = self._drag = None
        self.update()

    def leaveEvent(self, _event):
        self._hover = None
        self.update()

    def keyPressEvent(self, event):
        step = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0),
                Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}.get(event.key())
        if step is None:
            return super().keyPressEvent(event)
        if not self.keys:
            return None
        if not self.selected:
            return self.select([self.keys[0].slot])
        here = self.by_slot[self.selected[-1]].rect.center()

        def distance(key):
            d = key.rect.center() - here
            along, across = d.x() * step[0] + d.y() * step[1], abs(d.x() * step[1]) + abs(d.y() * step[0])
            return along + across * 3 if along > 1 else float("inf")
        best = min(self.keys, key=distance)
        if distance(best) < float("inf"):
            self.select([best.slot])

    # ----- drawing -----
    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        scale, origin = self._scale()
        size = self._bounds.size() * scale
        painter.setPen(QPen(QColor(theme.LINE), 1))
        painter.setBrush(QColor("#0f1115"))
        painter.drawRoundedRect(QRectF(origin.x() - 11, origin.y() - 11, size.width() + 22,
                                       size.height() + 22), 12, 12)
        for key in self.keys:
            self._draw_key(painter, key, scale)
        if isinstance(self._drag, QRectF) and not self._drag.isEmpty():
            painter.setPen(QPen(QColor(theme.ACCENT), 1, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self._drag)

    def _draw_key(self, painter: QPainter, key: Key, scale: float) -> None:
        rect, cap = self._rect(key), self.caps.get(key.slot, Cap(key.label))
        chosen, radius = self.selecting and key.slot in self.selected, 5 * scale
        base = QColor(*cap.colour) if cap.colour is not None else QColor(theme.RAISED)
        if key.slot == self._hover:
            base = base.lighter(118) if base.lightness() > 8 else QColor(theme.RAISED)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(base.darker(165))
        painter.drawRoundedRect(rect, radius, radius)
        top = rect.adjusted(2 * scale, 1 * scale, -2 * scale, -4 * scale)
        painter.setBrush(base)
        painter.drawRoundedRect(top, radius * .8, radius * .8)
        depth = self.travel.get(key.slot, 0.0)
        if depth > 0:
            painter.save()
            painter.setClipRect(QRectF(top.x(), top.bottom() - top.height() * min(depth, 1), top.width(), top.height()))
            painter.setBrush(QColor(theme.ACCENT))
            painter.drawRoundedRect(top, radius * .8, radius * .8)
            painter.restore()
        if chosen:
            painter.setPen(QPen(QColor(theme.ACCENT), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), radius, radius)
        dark_text = base.lightness() > 150 or depth > .6
        ink = QColor("#15171c" if dark_text else theme.TEXT)
        area = top.adjusted(3 * scale, 2 * scale, -3 * scale, -2 * scale)
        note = self.peaks.get(key.slot) or cap.note
        if note:
            self._text(painter, area, cap.text, ink, 9.5 * scale,
                       Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            self._text(painter, area, note, ink if dark_text else QColor(theme.ACCENT if cap.changed else theme.MUTED),
                       9 * scale, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)
        else:
            colour = QColor(theme.ACCENT) if cap.changed and not dark_text else ink
            self._text(painter, area, cap.text, colour, 11 * scale, Qt.AlignmentFlag.AlignCenter)

    @staticmethod
    def _text(painter, area, text, colour, size, align) -> None:
        font = QFont(painter.font())
        font.setPixelSize(max(7, round(size)))
        width = QFontMetricsF(font).horizontalAdvance(text)
        if width > area.width():
            font.setPixelSize(max(7, int(font.pixelSize() * area.width() / width)))
        font.setWeight(QFont.Weight.Medium)
        painter.setFont(font)
        painter.setPen(colour)
        painter.drawText(area, align, text)
