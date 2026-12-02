"""Status messages over the page while the bottom status bar is hidden.

The status bar is hidden by default; its messages ("Saved …", "Downloading …",
"Declined the cookie banner") then show as a note at the bottom of the window,
in the middle, as Chrome shows its toasts, and go when the message does. The
note wears the toolbar's colours the other way round (its text colour as its
background), so it stands out in light and dark: "Hid the cookie banner" was
a small dark box in a dark corner (everyday review, round 8).
"""

import re

from PyQt6.QtCore import QEvent, QObject, Qt, QTimer
from PyQt6.QtWidgets import QLabel

# Long enough to read; the status bar (View menu) keeps messages longer.
HIDE_MS = 5000


def routine(text):
    """What Steed shows all the time (progress, which tab of how many is
    selected): in the bar, not over the page."""
    return (
        text == "Ready"
        or text.startswith("Loading")
        or re.fullmatch(r"Tab \d+ of \d+", text) is not None
    )


class StatusOverlay(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.label = QLabel(window)
        self.label.setObjectName("StatusOverlay")
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.label.hide()
        self.timer = QTimer(self, singleShot=True, interval=HIDE_MS)
        self.timer.timeout.connect(self.label.hide)
        window.installEventFilter(self)

    def show_message(self, text):
        bar = getattr(self.window, "status_bar", None)
        if not text or bar is None or bar.isVisible() or routine(text):
            self.label.hide()
            return
        colors = getattr(getattr(self.window, "address_bar", None), "colors", None)
        if colors:
            self.label.setStyleSheet(
                f"#StatusOverlay {{ background: {colors['ink']}; color: {colors['field']};"
                f" border: 1px solid {colors['ink']}; border-radius: 10px;"
                " padding: 8px 16px; font-size: 13px; font-weight: 600; }"
            )
        width = max(120, self.window.width() // 2)
        self.label.setText(
            self.label.fontMetrics().elidedText(
                text, Qt.TextElideMode.ElideRight, width
            )
        )
        self.label.adjustSize()
        self._place()
        self.label.show()
        self.label.raise_()
        self.timer.start()

    def _place(self):
        self.label.move(
            max(8, (self.window.width() - self.label.width()) // 2),
            self.window.height() - self.label.height() - 16,
        )

    def eventFilter(self, watched, event):
        if watched is self.window and event.type() == QEvent.Type.Resize:
            self._place()
        return False
