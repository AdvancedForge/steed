"""Status messages over the page while the bottom status bar is hidden.

The status bar is hidden by default; its messages ("Saved …", "Downloading …",
"Declined the cookie banner") then show as a note at the bottom of the window,
in the middle, as Chrome shows its toasts, and go when the message does. The
note wears the toolbar's colours the other way round (its text colour as its
background), so it stands out in light and dark: "Hid the cookie banner" was
a small dark box in a dark corner (everyday review, round 8). While one of
Steed's dialogs is open over the window, the note shows just below that
dialog (or above it, with no room below), as a small window of its own: under
the dialog it was half hidden and blurred ("… is added" under Manage
extensions: round 21's walk), and on it, it covered its buttons (the second
walk).
"""

import re

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PyQt6.QtWidgets import QApplication, QLabel

# Long enough to read; the status bar (View menu) keeps messages longer.
HIDE_MS = 5000


def routine(text):
    """What Steed shows all the time (progress, which tab of how many is
    selected), and what the page itself says (a page that didn't load shows
    Steed's error page, and the address bar a warning sign): in the bar, not
    over the page. "Error loading page" over the page said nothing the page
    didn't, with no way on (design review, 2026-12-02)."""
    return (
        text in ("Ready", "Error loading page")
        or text.startswith("Loading")
        or re.fullmatch(r"Tab \d+ of \d+", text) is not None
    )


class StatusOverlay(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.label = None
        self.dialog = None  # The dialog the note shows beside, if any.
        self._make_label()
        self.timer = QTimer(self, singleShot=True, interval=HIDE_MS)
        self.timer.timeout.connect(self.hide)
        # While the note shows, a click anywhere takes it away (as a toast
        # goes in Chrome: "Saved to your bookmarks" stayed too long).
        self.watching = False
        window.installEventFilter(self)

    def _make_label(self):
        self.label = QLabel(self.window)
        self.label.setObjectName("StatusOverlay")
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.label.hide()

    def _front_dialog(self):
        """The dialog of Steed's open over this window, in front, or None."""
        for host in reversed(getattr(self.window, "_html_dialogs", None) or []):
            if (
                not sip.isdeleted(host)
                and not host.closed
                and host.isWindow()
                and host.isVisible()
            ):
                return host
        return None

    def _home(self):
        """Where the note shows: beside the dialog in front, else on the
        window."""
        if self.label is None or sip.isdeleted(self.label):
            self._make_label()
            self.dialog = None
        host = self._front_dialog()
        if host is None:
            if self.label.parentWidget() is not self.window or self.label.isWindow():
                self.label.hide()
                self.label.setParent(self.window)  # A part of the window again.
            self.dialog = None
            return self.window
        if self.dialog is not host or not self.label.isWindow():
            self.label.hide()
            # A small window of its own, kept with the dialog, never taking
            # the keyboard.
            self.label.setParent(
                host,
                Qt.WindowType.ToolTip
                | Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowDoesNotAcceptFocus,
            )
            self.label.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            self.label.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.dialog = host
            host.finished.connect(lambda _=None, h=host: self._dialog_gone(h))
        return host

    def _dialog_gone(self, host):
        """Back on the window before the dialog goes (and the note with it)."""
        if self.label is not None and not sip.isdeleted(self.label):
            if self.dialog is host:
                self.label.hide()
                self.label.setParent(self.window)
        if self.dialog is host:
            self.dialog = None

    def hide(self):
        if self.label is not None and not sip.isdeleted(self.label):
            self.label.hide()
        self.timer.stop()
        if self.watching:
            self.watching = False
            QApplication.instance().removeEventFilter(self)

    def show_message(self, text):
        bar = getattr(self.window, "status_bar", None)
        if not text or bar is None or bar.isVisible() or routine(text):
            self.hide()
            return
        home = self._home()
        colors = getattr(getattr(self.window, "address_bar", None), "colors", None)
        if colors:
            self.label.setStyleSheet(
                f"#StatusOverlay {{ background: {colors['ink']}; color: {colors['field']};"
                f" border: 1px solid {colors['ink']}; border-radius: 10px;"
                " padding: 8px 16px; font-weight: 600;"
                # At Text size (Settings → View), as the window's other parts.
                f" font-size: {round(13 * colors.get('text_scale', 1.0))}px; }}"
            )
        self.label.ensurePolished()
        # One line as wide as its words; a longer one wraps onto more lines
        # within the window, never cut off (round 18 check: "…Chats in the
        # agent sidebar keep g…" at half the window's width).
        self.label.setWordWrap(False)
        self.label.setText(text)
        self.label.adjustSize()
        widest = max(160, min(home.width() - 32, max(560, home.width() // 2)))
        if self.label.width() > widest:
            self.label.setWordWrap(True)
            self.label.resize(widest, self.label.heightForWidth(widest))
        self._place()
        self.label.show()
        self.label.raise_()
        self.timer.start()
        if not self.watching:
            self.watching = True
            QApplication.instance().installEventFilter(self)

    def _place(self):
        if self.label is None or sip.isdeleted(self.label):
            return
        host = self.dialog
        if self.label.isWindow() and host is not None and not sip.isdeleted(host):
            # Beside the dialog, clear of its buttons: below it, in the
            # middle, else above it.
            frame = host.frameGeometry()
            screen = host.screen().availableGeometry()
            x = frame.center().x() - self.label.width() // 2
            x = max(screen.left() + 8, min(x, screen.right() - self.label.width() - 8))
            y = frame.bottom() + 10
            if y + self.label.height() > screen.bottom() - 8:
                y = max(screen.top() + 8, frame.top() - 10 - self.label.height())
            self.label.move(x, y)
            return
        x = max(8, (self.window.width() - self.label.width()) // 2)
        tabs = getattr(self.window, "tabs", None) or []
        index = getattr(self.window, "current_tab_index", -1)
        area = getattr(self.window, "tab_container", None)
        if 0 <= index < len(tabs) and tabs[index].workspace_name and area is not None:
            # Over one of Steed's pages, whose own messages show at its foot
            # (Free memory now's), at the top of the page instead: it landed
            # on such a message and covered its words (round 18's walk).
            top = area.mapTo(self.window, QPoint(0, 0)).y() + 16
            self.label.move(x, top)
            return
        bottom = self.window.height() - 16
        # Above the pill of an agent using the tab, never over its Take Back.
        live = getattr(self.window, "live_bar", None)
        if live is not None and not live.isHidden():
            bottom = min(bottom, live.geometry().top() - 8)
        self.label.move(x, bottom - self.label.height())

    def eventFilter(self, watched, event):
        if watched is self.window and event.type() == QEvent.Type.Resize:
            self._place()
        elif (
            self.watching
            and event.type() == QEvent.Type.MouseButtonPress
            and isinstance(watched, QObject)
            and watched.isWidgetType()
            and watched.window()
            in (
                self.window,
                None
                if self.dialog is None or sip.isdeleted(self.dialog)
                else self.dialog,
            )
        ):
            self.hide()
        return False
