"""Lumen's own widgets: the page card's rounded corners, the old picture that
fades away on a tab switch, and the toolbar's glide (a capsule under the
hovered button, a glow around the focused address field).
"""

from PyQt6.QtCore import QEasingCurve, QObject, QPointF, QRectF, Qt, QVariantAnimation
from PyQt6.QtGui import QColor, QPainter, QPainterPath
from PyQt6.QtWidgets import QWidget

from browser.look.lumen import CARD_RADIUS, HOVER_MS, OPEN_MS, STRIDE


class CardCorner(QWidget):
    """One rounded corner of the page card: paints the light outside the
    curve over the page (pages are drawn by the engine and cannot be clipped)."""

    def __init__(self, window, corner):
        super().__init__(window)
        self.window_ = window
        self.corner = corner  # "tl", "tr", "bl", "br"
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.resize(CARD_RADIUS, CARD_RADIUS)

    def paintEvent(self, event):
        if getattr(self.window_, "light", None) is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.width()
        x = 0 if "l" in self.corner else -r
        y = 0 if "t" in self.corner else -r
        curve = QPainterPath()
        curve.addRoundedRect(QRectF(x, y, 2 * r, 2 * r), r, r)
        outside = QPainterPath()
        outside.addRect(QRectF(self.rect()))
        painter.setClipPath(outside.subtracted(curve))
        origin = QPointF(self.mapTo(self.window_, self.rect().topLeft()))
        self.window_.paint_backdrop(painter, QRectF(self.rect()), origin)


class Dissolve(QWidget):
    """What was shown, fading away over what is shown now (tab switches)."""

    def __init__(self, parent, picture, duration=OPEN_MS):
        super().__init__(parent)
        self.picture = picture
        self.opacity = 1.0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(parent.rect())
        self.show()
        self.raise_()
        animation = QVariantAnimation(self)
        animation.setStartValue(1.0)
        animation.setEndValue(0.0)
        animation.setDuration(duration)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.valueChanged.connect(self._step)
        animation.finished.connect(self.deleteLater)
        animation.start()

    def _step(self, value):
        self.opacity = float(value)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setOpacity(self.opacity)
        painter.drawPixmap(0, 0, self.picture)


class Glide(QObject):
    """Toolbar motion: a capsule that fades in under a hovered button (and
    deepens while pressed), and a soft glow around the focused address
    field, in the accent colour."""

    def __init__(self, parent):
        super().__init__(parent)
        self.levels = {}  # button -> [shown, animation]
        self.hover = QColor(255, 255, 255, 22)
        self.pressed = QColor(255, 255, 255, 38)
        self.field = None
        self.glow = None

    def set_colors(self, colors):
        dark = bool(colors.get("dark"))
        self.hover = QColor(255, 255, 255, 24) if dark else QColor(255, 255, 255, 150)
        self.pressed = QColor(255, 255, 255, 40) if dark else QColor(255, 255, 255, 215)
        if self.glow is not None:
            accent = QColor(colors.get("accent", "#8caaff"))
            accent.setAlpha(150)
            self.glow.setColor(accent)

    def attach(self, button):
        if button not in self.levels:
            self.levels[button] = [0.0, None]
            button.installEventFilter(self)
            # Holds the table itself: this can run after the helper is gone.
            levels = self.levels
            button.destroyed.connect(lambda *_: levels.pop(button, None))

    def attach_field(self, field):
        from PyQt6.QtWidgets import QGraphicsDropShadowEffect

        if self.field is field:
            return
        self.field = field
        self.glow = QGraphicsDropShadowEffect(field)
        self.glow.setOffset(0, 0)
        self.glow.setBlurRadius(0)
        self.glow.setColor(QColor(140, 170, 255, 150))
        field.setGraphicsEffect(self.glow)
        field.installEventFilter(self)

    def detach(self):
        for button in list(self.levels):
            button.removeEventFilter(self)
            button.update()
        self.levels.clear()
        if self.field is not None:
            self.field.removeEventFilter(self)
            self.field.setGraphicsEffect(None)
            self.field = self.glow = None

    def _to(self, button, target, duration=HOVER_MS):
        entry = self.levels.get(button)
        if entry is None:
            return
        if entry[1] is not None:
            entry[1].stop()
        animation = QVariantAnimation(self)
        animation.setStartValue(entry[0])
        animation.setEndValue(target)
        animation.setDuration(duration)
        animation.setEasingCurve(STRIDE)

        def step(value):
            entry[0] = float(value)
            button.update()

        animation.valueChanged.connect(step)
        entry[1] = animation
        animation.start()

    def _glow(self, focused):
        if self.glow is None:
            return
        animation = QVariantAnimation(self)
        animation.setStartValue(self.glow.blurRadius())
        animation.setEndValue(22.0 if focused else 0.0)
        animation.setDuration(OPEN_MS)
        animation.setEasingCurve(STRIDE)
        animation.valueChanged.connect(
            lambda v: self.glow and self.glow.setBlurRadius(v)
        )
        self._glowing = animation
        animation.start()

    def eventFilter(self, watched, event):
        from PyQt6.QtCore import QEvent

        kind = event.type()
        levels = getattr(self, "levels", None)
        if levels is None:  # Being torn down.
            return False
        if watched is getattr(self, "field", None):
            if kind == QEvent.Type.FocusIn:
                self._glow(True)
            elif kind == QEvent.Type.FocusOut:
                self._glow(False)
            return False
        if kind == QEvent.Type.Enter and watched.isEnabled():
            self._to(watched, 1.0)
        elif kind == QEvent.Type.Leave:
            self._to(watched, 0.0, OPEN_MS)
        elif kind == QEvent.Type.MouseButtonPress:
            self._to(watched, 1.6, 90)
        elif kind == QEvent.Type.MouseButtonRelease:
            self._to(watched, 1.0 if watched.underMouse() else 0.0)
        elif kind == QEvent.Type.Paint:
            shown = levels.get(watched, [0.0])[0]
            if shown > 0.001 and watched.isEnabled():
                painter = QPainter(watched)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(Qt.PenStyle.NoPen)
                if shown > 1.0:
                    color = _between(self.hover, self.pressed, shown - 1.0)
                else:
                    color = QColor(self.hover)
                    color.setAlphaF(self.hover.alphaF() * shown)
                painter.setBrush(color)
                rect = QRectF(watched.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
                # Grows a touch as it appears.
                inset = (1.0 - min(shown, 1.0)) * 3
                rect = rect.adjusted(inset, inset, -inset, -inset)
                radius = min(rect.width(), rect.height()) / 2
                painter.drawRoundedRect(rect, radius, radius)
                painter.end()
        return False


def _between(first, second, amount):
    amount = max(0.0, min(1.0, amount))
    return QColor.fromRgbF(
        *(
            first.getRgbF()[i] + (second.getRgbF()[i] - first.getRgbF()[i]) * amount
            for i in range(4)
        )
    )
