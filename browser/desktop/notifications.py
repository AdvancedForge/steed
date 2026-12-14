"""Steed's notifications (agents replying or needing you, watches, routines,
automations, your pages), as Settings → General → Notifications says:

- where: on your desktop, only inside Steed (a note in the corner of the
  window you used last, which goes after a while once you are back in
  Steed, unless it needs you), or nowhere;
- how often: every time, at most one every 15 minutes or every hour (the rest
  gathered into one), or only when something needs you.

Something that needs you (an approval, a page handed to you, a watch that
lost its sign-in, an agent over its cost limit) is never held back.
"""

import re
import time

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QVBoxLayout,
)

WHERE = ("desktop", "steed", "off")
OFTEN = ("every", "15min", "hourly", "needs_me")
GAPS = {"15min": 15 * 60, "hourly": 60 * 60}
KINDS = ("news", "needs_me")
# Counted while you use Steed (not another app) with the window on screen,
# and not while the pointer is on the note.
TOAST_SECONDS = 10
MAX_TOASTS = 3
SUMMARY_TITLES = 4


def settings(config):
    where = config.get("notifications_where", "desktop")
    often = config.get("notifications_often", "every")
    return (
        where if where in WHERE else "desktop",
        often if often in OFTEN else "every",
    )


def plain_text(text):
    """Markdown (an agent's reply, a watch's summary) as the plain words a
    notification shows: no **bold**, _emphasis_ or `code` marks, # heading
    or > quote marks, link addresses or table rules; list items keep a
    bullet. Plain text passes through unchanged."""
    lines = []
    for line in str(text or "").splitlines():
        if re.match(r"\s*(```|~~~)", line):
            continue
        if re.fullmatch(r"\s*\|.*\|\s*", line):
            cells = [cell.strip() for cell in line.strip()[1:-1].split("|")]
            if all(re.fullmatch(r":?-+:?", cell) for cell in cells):
                continue
            line = " · ".join(cells)
        line = re.sub(r"^\s{0,3}#{1,6}\s+", "", line)
        line = re.sub(r"^\s*>\s?", "", line)
        line = re.sub(r"^(\s*)[-*+]\s+", r"\1• ", line)
        line = re.sub(r"!?\[([^\]\n]*)\]\([^)\s]*\)", r"\1", line)
        line = re.sub(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1", r"\2", line)
        line = re.sub(r"(?<![\w*])\*(?=[^\s*])([^*\n]*?[^\s*])\*(?![\w*])", r"\1", line)
        line = re.sub(r"(?<![\w_])_(?=[^\s_])([^_\n]*?[^\s_])_(?![\w_])", r"\1", line)
        line = re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", r"\1", line)
        line = re.sub(r"`([^`\n]*)`", r"\1", line)
        lines.append(line)
    return "\n".join(lines)


def notifications_for(registry):
    """The one Notifications for a set of windows (an application)."""
    found = getattr(registry, "_notifications", None)
    if found is None or sip.isdeleted(found):
        found = registry._notifications = Notifications(registry)
    return found


class Notifications(QObject):
    def __init__(self, registry, *, clock=time.monotonic):
        super().__init__(registry)
        self.registry = registry
        self.config = registry.config
        self.clock = clock
        self.desktop = None
        self.last_sent = None
        self.held = []  # (summary, body, on_click, about) waiting for the summary
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.flush)

    def notify(
        self,
        summary,
        body="",
        on_click=None,
        replaces=0,
        *,
        kind="news",
        about=None,
        window=None,
        private=False,
    ):
        """Show (or hold, or drop) one notification, as the settings say.
        Agents write Markdown; a notification shows it as plain text. about:
        what it is about (a chat), so a note inside Steed can go once that is
        in view or answered (dismiss_toasts). window: where a note inside
        Steed goes (else the window you used last). private: an incognito
        window's (a website's there): only inside that window, never on the
        desktop nor gathered with others. Returns what was shown (a desktop
        notification's id, a note), else 0."""
        summary, body = plain_text(summary), plain_text(body)
        where, often = settings(self.config)
        if where == "off" or (often == "needs_me" and kind != "needs_me"):
            return 0
        if private:
            return self._deliver(
                "steed", summary, body, on_click, 0, kind, about, window, True
            )
        gap = GAPS.get(often)
        if kind != "needs_me" and gap:
            now = self.clock()
            if self.last_sent is not None and now - self.last_sent < gap:
                self.held.append((summary, body, on_click, about, window))
                if not self.timer.isActive():
                    wait = gap - (now - self.last_sent)
                    self.timer.start(max(1000, int(wait * 1000)))
                return 0
            self.last_sent = now
        return self._deliver(
            where, summary, body, on_click, replaces, kind, about, window
        )

    def flush(self):
        """At the end of a quiet spell: what was held, as one notification."""
        held, self.held = self.held, []
        where, often = settings(self.config)
        if not held or where == "off" or often == "needs_me":
            return
        self.last_sent = self.clock()
        if len(held) == 1:
            summary, body, on_click, about, window = held[0]
            self._deliver(where, summary, body, on_click, 0, about=about, window=window)
            return
        titles = [summary for summary, *_ in held]
        shown = "; ".join(titles[:SUMMARY_TITLES])
        if len(titles) > SUMMARY_TITLES:
            shown += f"; and {len(titles) - SUMMARY_TITLES} more"
        self._deliver(where, f"{len(held)} updates from Steed", shown, self._front, 0)

    def _deliver(
        self,
        where,
        summary,
        body,
        on_click,
        replaces,
        kind="news",
        about=None,
        window=None,
        private=False,
    ):
        if where == "steed":
            if not _open(window):
                window = None if private else self._window()
            if window is None:
                return 0
            # A note that needs you (an approval…) stays until you see to it.
            return show_toast(
                window, summary, body, on_click, stays=kind == "needs_me", about=about
            )
        if self.desktop is None:
            from browser.desktop.desktop_notify import DesktopNotifier

            self.desktop = DesktopNotifier(self)
        return self.desktop.notify(summary, body, on_click=on_click, replaces=replaces)

    def _window(self):
        from browser.window.browser_window import last_used_window

        return last_used_window(self.registry)

    def _front(self):
        window = self._window()
        if window is not None:
            window.showNormal()
            window.raise_()
            window.activateWindow()


def _open(window):
    return (
        window is not None
        and not sip.isdeleted(window)
        and not getattr(window, "_closing", False)
        and window.isVisible()
    )


class Toast(QFrame):
    """A note in the window's top-right corner: click it to open what it is
    about; it goes after TOAST_SECONDS of you using Steed, or with ×. One
    that stays (it needs you) goes only when clicked or closed."""

    def __init__(self, window, summary, body, on_click, stays=False, about=None):
        super().__init__(window)
        self.window_ = window
        self.on_click = on_click
        self.stays = stays
        self.about = about
        self.left = TOAST_SECONDS
        self.setObjectName("SteedToast")
        self.setAccessibleName("Notification")
        self.setCursor(
            Qt.CursorShape.PointingHandCursor
            if on_click
            else Qt.CursorShape.ArrowCursor
        )
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 10, 8, 10)
        text = QVBoxLayout()
        text.setSpacing(2)
        # Made in the note, never on their own: a label shown before it has
        # a parent is a window of its own for a moment, which took the
        # keyboard from what you were typing (round 22).
        self.title = QLabel(summary[:120], self)
        self.title.setWordWrap(True)
        font = self.title.font()
        font.setBold(True)
        self.title.setFont(font)
        text.addWidget(self.title)
        self.body = QLabel(body[:400], self)
        self.body.setWordWrap(True)
        self.body.setVisible(bool(body))
        text.addWidget(self.body)
        row.addLayout(text, 1)
        close = QToolButton(self)
        close.setText("×")
        close.setAccessibleName("Dismiss")
        close.setAutoRaise(True)
        close.clicked.connect(self.dismiss)
        row.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        colors = getattr(window, "_shown_colors", None) or {}
        background = colors.get("toolbar", "palette(window)")
        ink = colors.get("ink", "palette(window-text)")
        self.setStyleSheet(
            f"#SteedToast {{ background: {background}; border-radius: 14px;"
            " border: 1px solid rgba(128,128,128,90); }"
            f"#SteedToast QLabel, #SteedToast QToolButton {{ color: {ink};"
            " background: transparent; border: none; }"
        )
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.ticker = QTimer(self)
        self.ticker.setInterval(1000)
        self.ticker.timeout.connect(self._tick)
        self.ticker.start()
        window.installEventFilter(self)
        # The page area narrows as a panel docks beside it: the notes follow.
        self.page_area = _page_area(window)
        if self.page_area is not None:
            self.page_area.installEventFilter(self)

    def eventFilter(self, watched, event):
        if (
            watched in (self.window_, self.page_area)
            and event.type() == QEvent.Type.Resize
        ):
            place_toasts(self.window_)
        return False

    def _tick(self):
        # You are using Steed (any of its windows: a dialog may be in front)
        # and the note is on screen, not under the pointer as you read it.
        if (
            self.stays
            or QGuiApplication.applicationState()
            != Qt.ApplicationState.ApplicationActive
            or not self.window_.isVisible()
            or self.window_.isMinimized()
            or self.underMouse()
        ):
            return
        self.left -= 1
        if self.left <= 0:
            self.dismiss()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.on_click:
            callback = self.on_click
            self.dismiss()
            callback()
            return
        super().mouseReleaseEvent(event)

    def dismiss(self):
        toasts = getattr(self.window_, "_toasts", [])
        if self in toasts:
            toasts.remove(self)
        self.ticker.stop()
        self.window_.removeEventFilter(self)
        if self.page_area is not None and not sip.isdeleted(self.page_area):
            self.page_area.removeEventFilter(self)
        self.hide()
        self.deleteLater()
        place_toasts(self.window_)


def show_toast(window, summary, body="", on_click=None, *, stays=False, about=None):
    toasts = getattr(window, "_toasts", None)
    if toasts is None:
        toasts = window._toasts = []
    while len(toasts) >= MAX_TOASTS:
        toasts[0].dismiss()
    toast = Toast(window, summary, body, on_click, stays, about)
    toasts.append(toast)
    place_toasts(window)
    toast.show()
    toast.raise_()
    return toast


def dismiss_toasts(window, about, *, stays=None):
    """Take down a window's notes about something (a chat) that is no longer
    news: it is in view, or what it asked was answered. stays: only notes
    that need you (True), or only the others (False)."""
    for toast in list(getattr(window, "_toasts", None) or ()):
        if toast.about == about and (stays is None or toast.stays == stays):
            toast.dismiss()


def _page_area(window):
    """The window's page area (beside its docked panels; a main window's
    central widget), or None."""
    for name in ("page_area", "centralWidget"):
        found = getattr(window, name, None)
        area = found() if callable(found) else None
        if area is not None and not sip.isdeleted(area):
            return area
    return None


def place_toasts(window):
    """Newest on top, in the top-right corner of the page area: beside a
    panel docked on the right (the agent sidebar), never over it."""
    right = window.width()
    area = _page_area(window)
    if area is not None and area.isVisible():
        right = min(right, area.mapTo(window, QPoint(area.width(), 0)).x())
    width = min(360, max(240, right - 32))
    top = 72
    bar = getattr(window, "address_bar", None)
    if bar is not None and not sip.isdeleted(bar) and bar.isVisible():
        top = bar.mapTo(window, bar.rect().bottomLeft()).y() + 12
    for toast in reversed(getattr(window, "_toasts", [])):
        toast.setFixedWidth(width)
        layout = toast.layout()
        layout.activate()
        height = layout.totalHeightForWidth(width)
        toast.setFixedHeight(height if height > 0 else toast.sizeHint().height())
        toast.move(right - width - 16, top)
        top += toast.height() + 8
