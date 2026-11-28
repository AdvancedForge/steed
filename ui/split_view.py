"""Split view's divider: drag it to give one side more room, double-click it
to share the width evenly again; its button closes the split."""

from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QToolButton, QWidget

from ui.chrome_style import icon

# The narrowest a side may be dragged to, in pixels.
MIN_SIDE = 240
BUTTON = 26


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
        # Leaving the split is one click away, on the split itself.
        self.close_button = QToolButton(window.tab_container)
        self.close_button.setObjectName("SteedSplitClose")
        self.close_button.setToolTip("Close split view")
        self.close_button.setAccessibleName("Close split view")
        self.close_button.setCursor(Qt.CursorShape.ArrowCursor)
        self.close_button.setFixedSize(BUTTON, BUTTON)
        self.close_button.setIconSize(QSize(14, 14))
        self.close_button.clicked.connect(window.close_split_view)
        self.close_button.hide()
        self.hide()

    def apply_style(self, colors):
        if colors == self.colors or not colors:
            return
        self.colors = dict(colors)
        self.close_button.setIcon(icon("close", colors["ink"], 14))
        self.close_button.setStyleSheet(
            "QToolButton#SteedSplitClose {"
            f" background: {colors['toolbar']}; border: 1px solid {colors['border']};"
            f" border-radius: {BUTTON // 2}px; padding: 0; }}"
            "QToolButton#SteedSplitClose:hover {"
            f" background: {colors['hover']}; border-color: {colors['accent']}; }}"
        )
        self.update()

    # The button rides on the divider, at the top of the split.
    def place_button(self):
        if not self.isVisible():
            self.close_button.hide()
            return
        self.close_button.move(self.x() + self.width() // 2 - BUTTON // 2, 8)
        self.close_button.show()
        self.close_button.raise_()

    def showEvent(self, event):
        super().showEvent(event)
        self.place_button()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.close_button.hide()

    def moveEvent(self, event):
        super().moveEvent(event)
        self.place_button()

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
