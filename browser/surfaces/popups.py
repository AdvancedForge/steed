"""What Steed's frameless popups share (its menus, popover dialogs and the
command palette): the window behind their rounded glass, and the window that
shows a right-click menu as Steed's menu."""

from PyQt6.QtCore import QRect
from PyQt6.QtWidgets import QApplication

# The panel's corners (menu.css: --radius-card).
RADIUS = 14


def behind(popup, owner, fill):
    """What a window shows behind a frameless popup (its corners, outside
    its rounded panel), and a frosted copy for inside it. Rounded panels
    without asking the desktop for see-through windows (not every desktop
    draws one)."""
    from PyQt6.QtGui import QColor, QPainter, QPixmap

    from browser.look.chrome_style import blurred

    backdrop = QPixmap(popup.size())
    backdrop.fill(QColor(fill))
    area = QRect(owner.mapFromGlobal(popup.pos()), popup.size())
    shown = area.intersected(owner.rect())
    if not shown.isEmpty():
        painter = QPainter(backdrop)
        painter.drawPixmap(shown.topLeft() - area.topLeft(), owner.grab(shown))
        painter.end()
    return backdrop, blurred(backdrop)


def paint_rounded(popup, backdrop, frosted, radius=None):
    """Paint behind(): the window's own corners, frosted glass in the
    rounded panel (its page draws the panel's tint over it)."""
    from PyQt6.QtCore import QRectF
    from PyQt6.QtGui import QPainter, QPainterPath

    radius = RADIUS if radius is None else radius
    painter = QPainter(popup)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.drawPixmap(0, 0, backdrop)  # The corners: what is behind.
    shape = QPainterPath()
    shape.addRoundedRect(
        QRectF(popup.rect()).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius
    )
    painter.setClipPath(shape)
    painter.drawPixmap(0, 0, frosted)
    painter.end()


def browser_window_of(widget):
    """The browser window a widget is in (the one that shows Steed's
    menus), or None for a widget on its own."""
    while widget is not None and not hasattr(widget, "_show_html_menu"):
        widget = widget.parentWidget()
    return widget


def show_context_menu(menu, widget, point):
    """A right-click menu (a History row's, a download's, a Steed page's
    Copy and Select All) at point, on the screen: Steed's one menu
    component in a browser window (it was a small square Qt menu: design
    review), else a Qt menu. Returns what shows it."""
    window = browser_window_of(widget)
    modal = QApplication.activeModalWidget()
    if window is None or (modal is not None and modal is not window):
        # A modal dialog blocks the window's own popups: a Qt menu, beside it.
        menu.popup(point)
        return menu
    return window._show_html_menu(menu, point, context=True)
