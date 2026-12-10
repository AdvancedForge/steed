"""The agent sidebar's inner edge: a grip you can see, drag and reach from
the keyboard, as Chrome's side panel has (its resize handle).

Drag it, or Tab to it (it is between the page and the sidebar in the Tab
order: BrowserWindow.focus_leaving) and use ← and → (Shift: further), Home
for the narrowest and End for the widest. The width it is left at is remembered for
every window and after a restart (BrowserWindow.remember_sidebar_width, the
layout's sidebar width: Style → Layout shows the same number).
"""

from PyQt6 import sip
from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QWidget

from browser.i18n import tr
from browser.look.layout_preferences import SIDEBAR_WIDTH_RANGE

# How wide the grip is, and its pill's size, in pixels.
WIDTH = 8
PILL = (3, 28)
# What a key moves the edge by (Shift: BIG_STEP).
STEP, BIG_STEP = 16, 64
# Keys pressed in a row are saved once, this long after the last.
SAVE_MS = 600


class SidebarGrip(QWidget):
    def __init__(self, dock):
        super().__init__(dock)
        self.dock = dock
        self.start = None  # (pointer x, width) while dragged.
        self.hovered = False
        self.setFixedWidth(WIDTH)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setToolTip(tr("Drag to make the agent sidebar wider or narrower"))
        self.setAccessibleName(tr("Agent sidebar width"))
        self.setAccessibleDescription(
            tr(
                "Use the Left and Right arrow keys to make the sidebar wider or narrower."
            )
        )
        self.saving = QTimer(self)
        self.saving.setSingleShot(True)
        self.saving.setInterval(SAVE_MS)
        self.saving.timeout.connect(self.save)

    # ---------- Where it is ----------

    def window_of(self):
        window = getattr(self.dock, "browser_window", None)
        return None if window is None or sip.isdeleted(window) else window

    def on_left(self):
        """Docked on the right, the sidebar's inner edge is its left one."""
        window = self.window_of()
        return window is None or (
            window.dockWidgetArea(self.dock) != Qt.DockWidgetArea.LeftDockWidgetArea
        )

    # ---------- Resizing ----------

    def resize_to(self, width):
        window = self.window_of()
        if window is None:
            return
        low, high = SIDEBAR_WIDTH_RANGE
        width = int(max(low, min(high, width)))
        window.resizeDocks([self.dock], [width], Qt.Orientation.Horizontal)

    def save(self):
        self.saving.stop()
        window = self.window_of()
        if window is not None and not getattr(window, "_closing", False):
            window.remember_sidebar_width(self.dock.width())

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start = (event.globalPosition().x(), self.dock.width())
            self.update()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.start is None:
            return super().mouseMoveEvent(event)
        x, width = self.start
        moved = event.globalPosition().x() - x
        self.resize_to(width - moved if self.on_left() else width + moved)

    def mouseReleaseEvent(self, event):
        if self.start is not None and event.button() == Qt.MouseButton.LeftButton:
            self.start = None
            self.update()
            self.save()
        else:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        step = (
            BIG_STEP if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else STEP
        )
        low, high = SIDEBAR_WIDTH_RANGE
        width = self.dock.width()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            # The arrow moves the edge: left widens a sidebar on the right.
            wider = (key == Qt.Key.Key_Left) == self.on_left()
            width += step if wider else -step
        elif key == Qt.Key.Key_Home:
            width = low
        elif key == Qt.Key.Key_End:
            width = high
        else:
            return super().keyPressEvent(event)
        self.resize_to(width)
        self.saving.start()
        event.accept()

    def focusNextPrevChild(self, next):
        """Between the page and the sidebar in the window's Tab order: Tab
        goes on to the sidebar's first control, Shift+Tab back to the page's
        last one."""
        window = self.window_of()
        surface = getattr(self.dock, "surface", None)
        view = getattr(surface, "view", None)
        if next and view is not None and view.isVisible():
            view.setFocus(Qt.FocusReason.TabFocusReason)
            return True
        page = window.page_view_in_front() if window is not None else None
        if not next and page is not None:
            page.setFocus(Qt.FocusReason.BacktabFocusReason)
            return True
        return super().focusNextPrevChild(next)

    def focusOutEvent(self, event):
        if self.saving.isActive():
            self.save()
        super().focusOutEvent(event)

    # ---------- Its look ----------

    def event(self, event):
        from PyQt6.QtCore import QEvent

        if event.type() in (QEvent.Type.HoverEnter, QEvent.Type.HoverLeave):
            self.hovered = event.type() == QEvent.Type.HoverEnter
            self.update()
        return super().event(event)

    def colors(self):
        """(muted, accent) from the toolbar's colours, else the palette's."""
        window = self.window_of()
        chrome = getattr(getattr(window, "address_bar", None), "colors", None) or {}
        palette = self.palette()
        muted = QColor(chrome.get("muted") or "")
        if not muted.isValid():
            muted = palette.placeholderText().color()
        accent = QColor(chrome.get("accent") or "")
        if not accent.isValid():
            accent = palette.highlight().color()
        return muted, accent

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # The sidebar page's own colour behind it, so it reads as the
        # sidebar's edge (see-through pages keep the window's light).
        surface = getattr(self.dock, "surface", None)
        page = getattr(surface, "page", None)
        if page is not None and not sip.isdeleted(page):
            behind = page.backgroundColor()
            if behind.alpha() == 255:
                painter.fillRect(self.rect(), behind)
        muted, accent = self.colors()
        active = self.start is not None or self.hasFocus()
        color = QColor(accent if active else muted)
        if not active and not self.hovered:
            color.setAlphaF(0.7)
        width, height = PILL
        if active or self.hovered:
            width += 1
        pill = QRectF(
            (self.width() - width) / 2, (self.height() - height) / 2, width, height
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect(pill, width / 2, width / 2)
        if self.hasFocus():
            # The focus ring, in the accent, around the pill.
            ring = QColor(accent)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(ring)
            painter.drawRoundedRect(
                QRectF(0.5, pill.top() - 4, self.width() - 1, pill.height() + 8), 3, 3
            )
        painter.end()
