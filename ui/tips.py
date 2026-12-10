"""One-time tips: a small bubble the first time you reach something, once.

Each tip has a key; once shown (and closed, or acknowledged with "Got it")
it is remembered in the config ("tips_seen") and never shown again. Only
one tip at a time, none while the Welcome tour is the page in front, and
none while STEED_NO_TIPS is set (the tests set it).
"""

import os

from PyQt6 import sip
from PyQt6.QtCore import (
    QEasingCurve,
    QPoint,
    QRect,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PyQt6.QtGui import QColor, QPainter, QPainterPath
from PyQt6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

TIPS = {
    "address": "Type to search or go. Start with @ to ask your agent.",
    "dictation": "Press Ctrl+Shift+Space to speak instead of typing.",
    "customize": "Make this page yours: ☰ → Tools → Customize New Tab.",
    "agent": "Select text on any page, right-click, and choose Ask agent.",
    # Tabs so many along the top that their titles are cut to a word or so
    # (everyday review, r11: nothing offered groups or tabs on the side).
    "side_tabs": "Lots of tabs? Their titles fit down the side, or right-click "
    "one to group it.",
}
# The New Tab tip when its Customize button is showing (not hidden: then
# Customize is in the ☰ menu).
CUSTOMIZE_GEAR = "Make this page yours: Customize is the pencil in the corner."
SHOW_MS = 14000  # A tip left alone goes away (and counts as seen).
# Its buttons' padding and corners: in the window's bars (chrome) lower.
PADDING = {False: "4px 12px", True: "3px 11px"}
RADIUS = {False: 13, True: 11}


def wanted(config, key):
    if os.environ.get("STEED_NO_TIPS") or key not in TIPS:
        return False
    seen = config.get("tips_seen", [])
    return key not in (seen if isinstance(seen, list) else [])


def seen(config, key):
    found = config.get("tips_seen", [])
    found = found if isinstance(found, list) else []
    if key not in found:
        config.set("tips_seen", [*found, key])


class TipBubble(QWidget):
    """The bubble, over the window near what it is about. chrome: it is about
    a control of the window's own (the tab strip, the address bar) and sits
    in the window's bars beside it, in one row, never over the page; where
    it can't fit there, it waits (fits is False and it doesn't show)."""

    def __init__(self, window, key, anchor, text=None, action=None, chrome=False):
        super().__init__(window)
        self.window_, self.key = window, key
        self.anchor = anchor  # What it is about, to follow (follow).
        self.chrome = chrome
        self.fits = True
        colors = getattr(getattr(window, "address_bar", None), "colors", {}) or {}
        self.fill = QColor(colors.get("field") or colors.get("toolbar") or "#2b2f3a")
        self.fill.setAlpha(250)
        self.edge = QColor(colors.get("accent") or "#8caaff")
        ink = colors.get("ink") or "#e8edf6"
        text = QLabel(text or TIPS[key])
        text.setWordWrap(not chrome)
        # At Text size (Settings → View), as the window's other parts.
        scale = colors.get("text_scale", 1.0)
        size = round(13 * scale)
        text.setStyleSheet(
            f"color: {ink}; background: transparent; font-size: {size}px;"
        )
        if chrome:
            # One row: its words, then its buttons, as low as a toolbar.
            layout = QHBoxLayout(self)
            layout.setContentsMargins(16, 4, 5, 4)
            layout.setSpacing(8)
            layout.addWidget(text, 1)
        elif action is None:
            layout = QHBoxLayout(self)
            layout.setContentsMargins(16, 12, 10, 12)
            layout.setSpacing(12)
            layout.addWidget(text, 1)
        else:
            # Its words over its buttons: beside two buttons they were cut.
            column = QVBoxLayout(self)
            column.setContentsMargins(16, 12, 12, 12)
            column.setSpacing(10)
            column.addWidget(text)
            layout = QHBoxLayout()
            layout.setSpacing(8)
            layout.addStretch(1)
            column.addLayout(layout)
        # A tip that offers to do something (action: (label, callable)): its
        # button does it, and "Not now" leaves it, once as every tip.
        self.action_button = None
        if action is not None:
            label, run = action
            do = QPushButton(label)
            do.setCursor(Qt.CursorShape.PointingHandCursor)
            do.setStyleSheet(
                f"QPushButton {{ color: {self.fill.name()}; background:"
                f" {self.edge.name()}; border: 1px solid {self.edge.name()};"
                f" border-radius: {RADIUS[chrome]}px; padding: {PADDING[chrome]};"
                " font-weight: 600; }"
            )
            do.clicked.connect(lambda: (self.dismiss(), run()))
            layout.addWidget(do)
            self.action_button = do
        ok = QPushButton("Not now" if action is not None else "Got it")
        ok.setCursor(Qt.CursorShape.PointingHandCursor)
        ok.setStyleSheet(
            f"QPushButton {{ color: {ink}; background: transparent; border: 1px solid"
            f" {self.edge.name()}; border-radius: {RADIUS[chrome]}px;"
            f" padding: {PADDING[chrome]}; }}"
            f" QPushButton:hover {{ background: {self.edge.name()}33; }}"
        )
        ok.clicked.connect(self.dismiss)
        layout.addWidget(ok)
        self.ok_button = ok
        if chrome:
            self.adjustSize()
            self.fits = self._place_in_chrome(anchor)
            if not self.fits:
                return  # Not shown, nor seen: offered again later.
        else:
            # Wider with larger text (Text size), so its words still take
            # two lines or so, within the window.
            wide = round((360 if action is None else 400) * max(1.0, scale))
            self.setFixedWidth(max(220, min(wide, window.width() - 32)))
            self.adjustSize()
            self._place(anchor)
        # The bubble, its words and its button fade in together.
        self.opacity = 1.0
        self.effect = QGraphicsOpacityEffect(self)
        self.effect.setOpacity(0.0)
        self.setGraphicsEffect(self.effect)
        self.show()
        self.raise_()
        fade = QVariantAnimation(self)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setDuration(260)
        fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        fade.valueChanged.connect(self._fade)
        fade.start()
        self._fade_in = fade
        QTimer.singleShot(SHOW_MS, self.dismiss)

    def _place_in_chrome(self, anchor):
        """Beside its control in the window's bars, from the top of the
        window to the top of the page: under the control when there is room
        (under the tab strip, over the toolbar), else over the control
        itself; along the strip under the tab in front. Never over the page:
        a tip covered a weather site's header and the Downloads heading
        (everyday and ai reviews, round 13). False when it can't fit."""
        window = self.window_
        page = getattr(window, "tab_container", None)
        if (
            anchor is None
            or sip.isdeleted(anchor)
            or not anchor.isVisible()
            or page is None
            or not page.isVisible()
        ):
            return False
        bottom = page.mapTo(window, QPoint(0, 0)).y() - 3  # The page starts below.
        if self.width() > window.width() - 24 or self.height() > bottom - 3:
            return False
        box = QRect(anchor.mapTo(window, QPoint(0, 0)), anchor.size())
        y = min(box.bottom() + 2, bottom - self.height())
        # Under the tab in front (about where it is along a crowded strip,
        # whose tabs share its width), when the control is the tab strip.
        middle = box.center().x()
        tabs = getattr(window, "tabs", None) or []
        index = getattr(window, "current_tab_index", -1)
        if anchor is getattr(window, "tab_bar", None) and 0 <= index < len(tabs):
            middle = box.left() + round(box.width() * (index + 0.5) / len(tabs))
        # Over the address field's own span when it fits there, so the
        # toolbar's buttons (☰ among them) stay in reach.
        left, right = 12, window.width() - 12
        field = getattr(getattr(window, "address_bar", None), "address_input", None)
        if field is not None and field.isVisible():
            span = QRect(field.mapTo(window, QPoint(0, 0)), field.size())
            if span.width() >= self.width() and span.top() < y + self.height():
                left, right = span.left(), span.right()
        x = max(left, min(middle - self.width() // 2, right - self.width()))
        self.move(x, max(3, y))
        return True

    def _place(self, anchor):
        window = self.window_
        if (
            anchor is not None
            and not sip.isdeleted(anchor)
            and anchor.isVisible()
            and anchor.height() > window.height() // 2
        ):
            # A tall panel (the agent sidebar): on the page beside it, by its
            # message box. Inside the panel it covered the chat's replies;
            # beside its top, the toolbar's buttons.
            page = window.tab_container
            area = QRect(page.mapTo(window, QPoint(0, 0)), page.size())
            panel = QRect(anchor.mapTo(window, QPoint(0, 0)), anchor.size())
            self.setFixedWidth(max(220, min(360, area.width() - 32)))
            self.adjustSize()
            if panel.center().x() >= area.center().x():  # Docked on the right.
                x = min(area.right(), panel.left()) - self.width() - 16
            else:
                x = max(area.left(), panel.right()) + 16
            point = QPoint(x, area.bottom() - self.height() - 16)
        elif anchor is not None and not sip.isdeleted(anchor) and anchor.isVisible():
            point = anchor.mapTo(window, QPoint(16, anchor.height() + 8))
            # Under the bars below it too (the bookmarks bar, shown on New
            # Tab with its hint): on the page, where it hid the bar's start.
            page = getattr(window, "tab_container", None)
            if page is not None and page.isVisible():
                top = page.mapTo(window, QPoint(0, 0)).y()
                if anchor.mapTo(window, QPoint(0, 0)).y() < top:
                    point.setY(max(point.y(), top + 8))
        else:  # About the page: inside it, left of its ☰ button.
            page = window.tab_container
            corner = page.mapTo(window, QPoint(page.width(), 0))
            point = QPoint(corner.x() - self.width() - 96, corner.y() + 24)
        x = max(12, min(point.x(), window.width() - self.width() - 12))
        y = max(12, min(point.y(), window.height() - self.height() - 12))
        self.move(x, y)

    def follow(self):
        """The page area moved or changed size (the agent sidebar dragged
        wider, the window resized): the tip goes where it belongs now, beside
        the sidebar rather than under it. One in the window's bars that no
        longer fits there stays where it was."""
        if sip.isdeleted(self) or not self.isVisible():
            return
        if self.chrome:
            self._place_in_chrome(self.anchor)
        else:
            self._place(self.anchor)

    def _fade(self, value):
        if not sip.isdeleted(self.effect):
            self.effect.setOpacity(float(value))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(self.opacity)
        shape = QPainterPath()
        radius = min(16, self.height() / 2) if self.chrome else 16
        shape.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), radius, radius)
        painter.fillPath(shape, self.fill)
        painter.setPen(self.edge)
        painter.drawPath(shape)

    def dismiss(self):
        if sip.isdeleted(self):
            return
        seen(self.window_.config, self.key)
        if getattr(self.window_, "_tip", None) is self:
            self.window_._tip = None
        self.hide()  # Gone at once, whenever the deletion itself happens.
        self.deleteLater()


class TipBar(QFrame):
    """A tip as a bar above the page, in the look of the page bars (Allow,
    passwords), which the page makes room for, as Chrome's offers do: it
    covers nothing. For a tip that would have to cover something you need
    anywhere else: over the toolbar, the crowded tab strip's hid the address
    bar's reader and star buttons (everyday walk, round 18), and over the
    page, a site's header (round 13). It stays until answered, or until you
    go to another tab, as a tip about a page does."""

    bar = True

    def __init__(self, window, key, text=None, action=None):
        super().__init__(window)
        self.window_, self.key = window, key
        self.setObjectName("PasswordBar")  # The page bars' look.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        colors = getattr(getattr(window, "address_bar", None), "colors", None)
        if colors:
            from browser.look.chrome_style import page_bar_stylesheet

            self.setStyleSheet(page_bar_stylesheet(colors))
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 8, 6)
        row.setSpacing(8)
        words = QLabel(text or TIPS[key])
        words.setWordWrap(True)
        row.addWidget(words, 1)
        self.action_button = None
        if action is not None:
            label, run = action
            do = QPushButton(label)
            do.setProperty("primary", True)
            do.setAutoDefault(False)
            do.clicked.connect(lambda: (self.dismiss(), run()))
            row.addWidget(do)
            self.action_button = do
        ok = QPushButton("Not now" if action is not None else "Got it")
        ok.setAutoDefault(False)
        ok.clicked.connect(self.dismiss)
        row.addWidget(ok)
        self.ok_button = ok
        # Just above the page, under any other page bar.
        layout = getattr(window, "chrome_layout", None)
        page = getattr(window, "dock_host", None) or getattr(
            window, "content_area", None
        )
        place = layout.indexOf(page) if layout is not None and page else -1
        self.fits = place >= 0
        if self.fits:
            layout.insertWidget(place, self)
            self.show()

    dismiss = TipBubble.dismiss


# Tips about agents, not shown where agents are off (incognito and the
# private profile: "Start with @ to ask your agent" there, the walk after
# round 20); they wait for a window of yours.
AGENT_TIPS = ("address", "agent")


def offer(
    window,
    key,
    anchor=None,
    when=None,
    text=None,
    action=None,
    chrome=False,
    bar=False,
):
    """Show this tip if it has not been shown yet and none is showing (and,
    for a tip about a page, ``when()`` says that page is still in front);
    action: (label, callable) for a button that does what it suggests;
    chrome: about a control of the window's (anchor), in its bars beside it,
    never over the page (none now if it can't fit there); bar: a bar above
    the page, covering nothing (TipBar)."""
    if getattr(window, "_closing", False) or not window.isVisible():
        return None
    if when is not None and not when():
        return None
    manager = getattr(window, "profile_manager", None)
    if key in AGENT_TIPS and manager is not None and manager.is_private():
        return None
    current = getattr(window, "_tip", None)
    if current is not None and not sip.isdeleted(current):
        return None
    if not wanted(window.config, key):
        return None
    tab = window._current_browser_tab()
    if tab is not None and tab.url().host() == "welcome":
        return None  # The tour is talking.
    if bar:
        bubble = TipBar(window, key, text, action)
    else:
        bubble = TipBubble(window, key, anchor, text, action, chrome=chrome)
    if not bubble.fits:
        bubble.deleteLater()
        return None
    window._tip = bubble
    return bubble
