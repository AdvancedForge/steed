"""A crashed tab's page, or one a site refused: what happened, and a way on."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from browser.navigation import crash_log


class CrashPanel(QFrame):
    """Laid over a tab whose page process ended, until it loads again."""

    def __init__(self, window, tab, reason):
        super().__init__(tab)
        self.setObjectName("CrashPanel")
        self.setAutoFillBackground(True)
        layout = QVBoxLayout(self)
        layout.addStretch(1)
        title = QLabel("This tab crashed")
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 1.6)
        font.setBold(True)
        title.setFont(font)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        text = QLabel(
            crash_log.REASONS.get(reason, crash_log.REASONS["abnormal"])
            + "\nReloading usually brings it back. Anything you typed on the page"
            " may be lost."
        )
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text.setWordWrap(True)
        layout.addWidget(text)
        row = QHBoxLayout()
        row.addStretch(1)
        self.reload = QPushButton("Reload")
        self.reload.setDefault(True)
        self.reload.clicked.connect(tab.reload)
        row.addWidget(self.reload)
        log = QPushButton("Crash log…")
        log.clicked.connect(window._open_crash_log)
        row.addWidget(log)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addStretch(2)
        self.setGeometry(tab.rect())


class RefusedPanel(QFrame):
    """Laid over a tab whose site turned Steed away (a bot check that takes
    any browser it doesn't know for a script), until it loads again: says so
    plainly and opens the page in another browser in one click."""

    def __init__(self, window, tab, url):
        from browser.desktop import default_browser

        super().__init__(tab)
        self.setObjectName("RefusedPanel")
        self.setAutoFillBackground(True)
        self.url = url
        self.browsers = default_browser.other_browsers()
        outer = QHBoxLayout(self)
        column = QWidget()
        column.setMaximumWidth(600)  # Lines short enough to read.
        outer.addWidget(column)
        layout = QVBoxLayout(column)
        layout.setSpacing(14)
        layout.addStretch(1)
        title = QLabel("This site refused Steed")
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 1.6)
        font.setBold(True)
        title.setFont(font)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        site = url.host().removeprefix("www.") or "This site"
        elsewhere = (
            ""
            if self.browsers
            else " No other browser was found on this computer: copy the address "
            "to open it in one."
        )
        text = QLabel(
            f"{site} turned Steed away before showing its page. Some shops and "
            "banks only let in the browsers they know and take others for "
            "robots. It isn't something you did, and trying again usually gets "
            "the same answer." + elsewhere
        )
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text.setWordWrap(True)
        layout.addWidget(text)
        row = QHBoxLayout()
        row.addStretch(1)
        self.open = None
        if self.browsers:
            self.open = QPushButton(f"Open in {self.browsers[0]['name']}")
            self.open.setDefault(True)
            self.open.clicked.connect(self.open_elsewhere)
            row.addWidget(self.open)
        again = QPushButton("Try again")
        again.clicked.connect(tab.reload)
        row.addWidget(again)
        copy = QPushButton("Copy address")
        copy.clicked.connect(self.copy)
        row.addWidget(copy)
        row.addStretch(1)
        layout.addLayout(row)
        self.status = QLabel("")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.status)
        layout.addStretch(2)
        self.setGeometry(tab.rect())

    def open_elsewhere(self):
        from browser.desktop import default_browser

        browser = self.browsers[0]
        if default_browser.open_in(browser, self.url.toString()):
            self.status.setText(f"Opened in {browser['name']}.")
        else:
            self.status.setText(f"{browser['name']} didn't start.")

    def copy(self):
        from PyQt6.QtWidgets import QApplication

        QApplication.clipboard().setText(self.url.toString())
        self.status.setText("Address copied.")


class CrashLogDialog(QDialog):
    def __init__(self, config_dir, parent=None):
        super().__init__(parent)
        self.config_dir = config_dir
        self.setWindowTitle("Crash log")
        self.resize(640, 380)
        layout = QVBoxLayout(self)
        note = QLabel(
            "Tabs whose page crashed: when, which site and why. Steed keeps the "
            "last 200, with no page content."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.list = QListWidget()
        layout.addWidget(self.list, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        clear = buttons.addButton("Clear", QDialogButtonBox.ButtonRole.ResetRole)
        clear.clicked.connect(self.clear)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.refresh()

    def refresh(self):
        self.list.clear()
        found = crash_log.entries(self.config_dir)
        for entry in reversed(found):
            self.list.addItem(crash_log.describe(entry))
        if not found:
            self.list.addItem("No crashes recorded.")

    def clear(self):
        crash_log.clear(self.config_dir)
        self.refresh()
