"""Tab hover previews: a small snapshot of a tab, its title and site.

A tab's snapshot is taken when you switch away from it and when a page
finishes loading while it is shown, kept as a small JPEG (about 15 KB), and
shown when you hover the tab for a moment; the tab you are on is snapshotted
live. With Liquid Glass the card is frosted over what is behind it.
"""

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QRect, Qt
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

WIDTH = 240


def _jpeg(image, quality):
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "JPEG", quality)
    return bytes(data)


def frames(view):
    """(a small snapshot for the hover card, the whole view) as JPEG bytes,
    from one picture of the view; (None, None) when it shows nothing yet.
    The whole one is shown while the tab reloads after being unloaded."""
    if view is None or not view.isVisible() or view.width() < 50:
        return None, None
    pixmap = view.grab()
    if pixmap.isNull():
        return None, None
    image = pixmap.toImage()
    small = image.scaledToWidth(WIDTH, Qt.TransformationMode.SmoothTransformation)
    if image.width() > view.width():  # A high-density screen: no larger.
        image = image.scaledToWidth(
            view.width(), Qt.TransformationMode.SmoothTransformation
        )
    return _jpeg(small, 72), _jpeg(image, 60)


def snapshot(view):
    """The view as small JPEG bytes, or None when it shows nothing yet."""
    return frames(view)[0]


class WakeCover(QWidget):
    """Over a tab that was unloaded to save memory while it loads again: the
    page as you last saw it, with a quiet "Reloading…" (not a blank page)."""

    def __init__(self, parent, frame):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.picture = QPixmap()
        self.picture.loadFromData(frame, "JPEG")
        self.note = QLabel("Reloading…", self)
        self.note.setStyleSheet(
            "background: rgba(20, 22, 28, 190); color: white; border-radius: 12px;"
            " padding: 4px 12px; font-size: 12px;"
        )
        self.note.adjustSize()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.note.move((self.width() - self.note.width()) // 2, 12)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#ffffff"))
        if not self.picture.isNull():
            # As it was: full width, from the top (a little cut off below if
            # the window grew).
            shown = self.picture.scaledToWidth(
                self.width(), Qt.TransformationMode.SmoothTransformation
            )
            painter.drawPixmap(QRect(0, 0, shown.width(), shown.height()), shown)
        painter.end()


class TabPreview(QFrame):
    """The card shown when hovering a tab, in Steed's own colours."""

    def __init__(self, parent):
        # Never the active window: the keyboard stays with the browser window
        # under it (a preview made active swallowed Ctrl+Shift+O).
        super().__init__(
            parent,
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        # The window itself is clear; the rounded card is drawn inside it, so
        # nothing square shows behind its corners.
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.card = QFrame(self)
        self.card.setObjectName("TabPreview")
        outer.addWidget(self.card)
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(3)
        self.image = QLabel(self)
        self.title = QLabel(self)
        self.title.setObjectName("TabPreviewTitle")
        self.site = QLabel(self)
        self.site.setObjectName("TabPreviewMuted")
        self.notes = QLabel(self)
        self.notes.setObjectName("TabPreviewMuted")
        for label in (self.title, self.site, self.notes):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setMaximumWidth(WIDTH)
            label.setParent(self.card)
        self.image.setParent(self.card)
        self.fixed_width = True
        self.glass = False
        self.frosted = None
        self.notes.setWordWrap(True)
        layout.addWidget(self.image)
        layout.addWidget(self.title)
        layout.addWidget(self.site)
        layout.addWidget(self.notes)

    def apply_style(self, colors):
        """The tab strip's colours, not the system's (often yellow) tooltips."""
        self.glass = bool(colors.get("glass"))
        if self.glass:  # Frosted: what is behind shows, blurred.
            fill = QColor(colors.get("card", colors["field"]))
            alpha = 150 if colors["dark"] else 140  # Lets the frost show.
            card = (
                f"background: rgba({fill.red()},{fill.green()},{fill.blue()},{alpha});"
                " border: 1px solid "
                + ("rgba(255,255,255,60)" if colors["dark"] else "#ffffff")
                + "; border-radius: 14px;"
            )
        else:
            card = (
                f"background: {colors.get('card', colors['field'])};"
                f" border: 1px solid {colors['border']}; border-radius: 10px;"
            )
        self.setStyleSheet(
            f"#TabPreview {{ {card} }}"
            f" #TabPreview QLabel {{ background: transparent; color: {colors['ink']}; }}"
            " #TabPreviewTitle { font-weight: 600; }"
            f" #TabPreviewMuted {{ color: {colors['muted']}; }}"
        )

    def show_for(
        self, tab, point, notes=(), snapshot=True, fixed_width=True, live=None
    ):
        """fixed_width: every card as wide as a snapshot (as in Chrome), so
        they do not change size from tab to tab; else as wide as the text."""
        self.fixed_width = fixed_width
        width = WIDTH + 20  # The snapshot and the card's margins.
        self.card.setMinimumWidth(width if fixed_width else 0)
        self.card.setMaximumWidth(width)
        # live: a fresh snapshot (the tab you are on), else the kept one.
        data = (live or getattr(tab, "preview", None)) if snapshot else None
        pixmap = QPixmap()
        if data:
            pixmap.loadFromData(data, "JPEG")
        self.image.setPixmap(pixmap)
        self.image.setVisible(not pixmap.isNull())
        metrics = self.title.fontMetrics()
        self.title.setText(
            metrics.elidedText(
                tab.title() or "New tab", Qt.TextElideMode.ElideRight, WIDTH
            )
        )
        url = tab.url()
        if url.scheme() in ("http", "https") and url.host():
            site = url.host().removeprefix("www.")
        else:
            from browser.newtab.start_pages import display_url

            # Steed's own pages and the rest: the address bar's way, so New
            # Tab is steed:newtab, not "newtab".
            site = display_url(url)
        self.site.setText(site)
        self.site.setVisible(bool(site))
        self.notes.setText("\n".join(notes))
        self.notes.setVisible(bool(notes))
        self.card.adjustSize()
        self.adjustSize()
        # Under the tab, but on the screen: at the strip's right end it ran
        # off it (third walk, round 18), as Chrome's never does.
        from PyQt6.QtGui import QGuiApplication

        owner = self.parentWidget()
        screen = QGuiApplication.screenAt(point) or (
            owner.screen() if owner is not None else QGuiApplication.primaryScreen()
        )
        area = screen.availableGeometry()
        x = max(area.left(), min(point.x(), area.right() + 1 - self.width()))
        y = max(area.top(), min(point.y() + 4, area.bottom() + 1 - self.height()))
        self.move(x, y)
        self.frosted = self._frost() if self.glass else None
        self.show()
        self.update()

    def _frost(self):
        """What the window shows behind the card, blurred."""
        from PyQt6.QtCore import QRect

        from browser.look.chrome_style import blurred

        owner = self.parentWidget()
        if owner is None:
            return None
        area = QRect(owner.mapFromGlobal(self.pos()), self.size())
        shown = area.intersected(owner.rect())
        if shown.isEmpty():
            return None
        backdrop = QPixmap(self.size())
        backdrop.fill(QColor(0, 0, 0, 0))
        from PyQt6.QtGui import QPainter

        painter = QPainter(backdrop)
        painter.drawPixmap(shown.topLeft() - area.topLeft(), owner.grab(shown))
        painter.end()
        return blurred(backdrop, 10)

    def paintEvent(self, event):
        if not self.glass or self.frosted is None:
            return super().paintEvent(event)
        from PyQt6.QtCore import QRectF
        from PyQt6.QtGui import QPainter, QPainterPath

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(self.card.geometry()), 14, 14)
        painter.setClipPath(shape)
        painter.drawPixmap(0, 0, self.frosted)
        painter.end()
