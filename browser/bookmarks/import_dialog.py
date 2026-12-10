"""Tools → Import and Sync → Import from Another Browser…: bookmarks, history and open tabs,
and how to bring passwords (browsers only hand them out as an exported file)."""

from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from browser.bookmarks import browser_import
from browser.i18n import fill, tr
from browser.surfaces.html_dialog import HtmlSettingsDialog


class ImportDialog(HtmlSettingsDialog):
    def __init__(self, window, sources=None):
        super().__init__(window)
        self.browser = window
        self.setWindowTitle(tr("Import from another browser"))
        self.resize(560, 320)
        self.sources = browser_import.discover() if sources is None else sources
        layout = QVBoxLayout(self)
        intro = QLabel(
            fill(
                tr(
                    "Steed reads a copy of the other browser's files, so it can stay "
                    "open and nothing in it changes. Imports go into this profile "
                    "({profile})."
                ),
                profile=window.profile_manager.current_profile_name,
            )
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.source = QComboBox()
        for source in self.sources:
            self.source.addItem(
                fill(
                    tr("{browser} — {profile}"),
                    browser=source["browser"],
                    profile=source["name"],
                )
            )
        layout.addWidget(self.source)
        self.bookmarks = QCheckBox(tr("Bookmarks (duplicates are skipped)"))
        self.history = QCheckBox(tr("History (the latest 10,000 pages)"))
        self.tabs = QCheckBox(tr("Open tabs, as a saved group (Firefox)"))
        for box in (self.bookmarks, self.history, self.tabs):
            box.setChecked(True)
            layout.addWidget(box)
        # Nothing to choose from: no empty dropdown or choices, just the news.
        for widget in (self.source, self.bookmarks, self.history, self.tabs):
            widget.setVisible(bool(self.sources))
        passwords = QLabel(
            tr(
                "Passwords: export them from the other browser as a file, import it on "
                "Steed's Passwords page, then delete the file."
            )
        )
        passwords.setWordWrap(True)
        passwords.setProperty("role", "note")
        layout.addWidget(passwords)
        self.status = QLabel(
            ""
            if self.sources
            else tr(
                "No Chrome, Chromium, Brave, Edge, Vivaldi or Firefox profiles "
                "were found on this computer. You can still import a bookmarks file "
                "you exported from any browser."
            )
        )
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        row.addStretch(1)
        # A bookmarks file exported from any browser, found or not.
        from_file = QPushButton(tr("Import a bookmarks file…"))
        from_file.clicked.connect(self.import_file)
        row.addWidget(from_file)
        open_passwords = QPushButton(tr("Open passwords"))
        open_passwords.clicked.connect(
            lambda: (self.browser._new_tab(url="steed:passwords"), self.accept())
        )
        row.addWidget(open_passwords)
        self.import_button = QPushButton(tr("Import"))
        self.import_button.setProperty("primary", True)
        self.import_button.setEnabled(bool(self.sources))
        self.import_button.clicked.connect(self.run)
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.accept)
        row.addWidget(self.import_button)
        row.addWidget(close)
        layout.addLayout(row)
        self.source.currentIndexChanged.connect(self._source_changed)
        self._source_changed()

    def _source_changed(self, *_):
        source = self.selected()
        firefox = source is not None and source["kind"] == "firefox"
        self.tabs.setEnabled(firefox)
        if not firefox:
            self.tabs.setChecked(False)

    def import_file(self):
        summary = self.browser.import_bookmarks_file()
        if summary:
            self.status.setText(summary)
        return summary

    def selected(self):
        index = self.source.currentIndex()
        return self.sources[index] if 0 <= index < len(self.sources) else None

    def run(self):
        source = self.selected()
        if source is None:
            return None
        summary = self.browser.import_from_browser(
            source,
            bookmarks=self.bookmarks.isChecked(),
            history=self.history.isChecked(),
            tabs=self.tabs.isChecked(),
        )
        self.status.setText(summary)
        return summary
