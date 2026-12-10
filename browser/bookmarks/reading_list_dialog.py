"""Tabs → Reading List…: pages saved to read later."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from browser.surfaces.html_dialog import HtmlSettingsDialog


class ReadingListDialog(HtmlSettingsDialog):
    def __init__(self, window):
        super().__init__(window)
        self.browser = window
        self.setWindowTitle("Reading list")
        self.resize(680, 460)
        layout = QVBoxLayout(self)
        notice = QLabel(
            "Pages you saved to read later. Read offline shows the text kept when you saved it."
        )
        notice.setWordWrap(True)
        layout.addWidget(notice)
        self.list = QListWidget()
        self.list.itemActivated.connect(lambda _: self.open_online())
        layout.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.buttons = {}
        for label, action in (
            ("Open", self.open_online),
            ("Read offline", self.read_offline),
            ("Mark read", self.toggle_read),
            ("Remove", self.remove),
            ("Export as e-book…", self.export_book),
        ):
            button = QPushButton(label)
            button.setAutoDefault(False)
            button.clicked.connect(action)
            row.addWidget(button)
            self.buttons[label] = button
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        layout.addLayout(row)
        self.list.currentRowChanged.connect(self.update_buttons)
        self.refresh()

    def store(self):
        return self.browser._reading_list()

    def refresh(self):
        self.entries = self.store().entries()
        self.list.clear()
        for entry in self.entries:
            notes = [
                note
                for note, on in (
                    ("read", entry["read"]),
                    ("saved for offline", entry["article"] is not None),
                )
                if on
            ]
            item = QListWidgetItem(
                entry["title"] + (f"  ({', '.join(notes)})" if notes else "")
            )
            item.setToolTip(entry["url"])
            self.list.addItem(item)
        if not self.entries:
            self.list.addItem("Nothing saved yet: View → Save to reading list.")
            self.list.item(0).setFlags(Qt.ItemFlag.NoItemFlags)
        else:
            self.list.setCurrentRow(0)
        self.update_buttons()

    def selected(self):
        row = self.list.currentRow()
        return self.entries[row] if 0 <= row < len(self.entries) else None

    def update_buttons(self, *_):
        entry = self.selected()
        for label, button in self.buttons.items():
            button.setEnabled(entry is not None or label == "Export as e-book…")
        if entry is not None:
            self.buttons["Read offline"].setEnabled(entry["article"] is not None)
            self.buttons["Mark read"].setText(
                "Mark unread" if entry["read"] else "Mark read"
            )

    def open_online(self):
        entry = self.selected()
        if entry is not None:
            self.store().set_read(entry["id"], True)
            self.browser._new_tab(url=entry["url"])
            self.refresh()

    def read_offline(self):
        entry = self.selected()
        if entry is not None and entry["article"] is not None:
            self.store().set_read(entry["id"], True)
            self.browser.read_offline(entry)
            self.refresh()

    def toggle_read(self):
        entry = self.selected()
        if entry is not None:
            self.store().set_read(entry["id"], not entry["read"])
            self.refresh()

    def export_book(self, path=None):
        """Every article kept for offline reading, as one EPUB file."""
        from browser.bookmarks import epub

        if path is None:
            from PyQt6.QtWidgets import QFileDialog

            path, _ = QFileDialog.getSaveFileName(
                self, "Export as e-book", "Reading list.epub", "E-books (*.epub)"
            )
            if not path:
                return None
            if not path.lower().endswith(".epub"):
                path += ".epub"
        try:
            count = epub.write(self.store().entries(), path)
        except (OSError, ValueError) as error:
            from browser.surfaces.prompts import MessageBox

            MessageBox.warning(self, "Export as e-book", str(error))
            return None
        self.browser.status_bar.showMessage(
            f"Saved {count} article(s) to {path}.", 6000
        )
        return path

    def remove(self):
        entry = self.selected()
        if entry is not None:
            self.store().remove(entry["id"])
            self.refresh()
