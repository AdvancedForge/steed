"""Split view's divider: drag it to give one side more room, double-click it
to share the width evenly again."""

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QWidget

# The narrowest a side may be dragged to, in pixels.
MIN_SIDE = 240


class SplitDivider(QWidget):
    """Sits between the two tabs of a split in the window's tab layout."""

    def __init__(self, window):
        super().__init__(window.tab_container)
        self.window_ = window
        self.setObjectName("SteedSplitDivider")
        self.setFixedWidth(8)
        self.setCursor(Qt.CursorShape.SplitHCursor)
        self.setToolTip("Drag to resize · Double-click to share evenly")
        self.setAccessibleName("Split view divider")
        self.setMouseTracking(True)
        self.dragging = False
        self.hovered = False
        self.colors = {}
        self.hide()

    def apply_style(self, colors):
        if colors != self.colors:
            self.colors = dict(colors)
            self.update()

    # Dragging shares the width; the window keeps the share.
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.dragging = True
            self.update()

    def mouseMoveEvent(self, event):
        if not self.dragging:
            return
        container = self.window_.tab_container
        x = self.mapTo(container, event.position().toPoint()).x()
        room = container.width() - self.width()
        if room <= 0:
            return
        low = min(MIN_SIDE, room // 2)
        left = max(low, min(room - low, x - self.width() // 2))
        self.window_.set_split_share(left / room)

    def mouseReleaseEvent(self, event):
        if self.dragging:
            self.dragging = False
            self.update()

    def mouseDoubleClickEvent(self, event):
        self.window_.set_split_share(0.5)

    def enterEvent(self, event):
        self.hovered = True
        self.update()

    def leaveEvent(self, event):
        self.hovered = False
        self.update()

    def paintEvent(self, event):
        # Transparent: the light (or the window) shows between the two
        # sides; a line marks the divider while you point at or drag it.
        if not (self.hovered or self.dragging):
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(self.colors.get("accent") or "#8caaff")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        middle = self.width() / 2
        painter.drawRoundedRect(QRectF(middle - 1.5, 4, 3, self.height() - 8), 1.5, 1.5)
        painter.end()
