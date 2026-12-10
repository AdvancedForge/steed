"""Tabs → More tab tools → Sessions…: this profile's named sessions (browser/tabs/named_sessions.py).
Save this window or all of them under a name; open, update, rename, delete."""

from datetime import datetime

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from browser.surfaces.html_dialog import HtmlSettingsDialog
from browser.tabs import named_sessions


def default_name():
    return "Session " + datetime.now().strftime("%b %d %H:%M")


class NamedSessionsDialog(HtmlSettingsDialog):
    def __init__(self, window, *, save=False):
        super().__init__(window)
        self.browser = window
        self.sessions = named_sessions.store(window)
        self.setWindowTitle("Sessions")
        self.resize(760, 500)
        layout = QVBoxLayout(self)
        notice = QLabel(
            "Save your windows under a name and open them again whenever you "
            "like. A session stays until you delete it; tabs load as you "
            "select them."
        )
        notice.setWordWrap(True)
        notice.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(notice)
        row = QHBoxLayout()
        self.name = QLineEdit(default_name() if save else "")
        self.name.setPlaceholderText("Name a new session")
        self.name.setAccessibleName("New session's name")
        self.name.returnPressed.connect(lambda: self.save_new("window"))
        row.addWidget(self.name, 1)
        self.save_window = QPushButton("Save this window")
        self.save_window.clicked.connect(lambda: self.save_new("window"))
        self.save_all = QPushButton("Save all windows")
        self.save_all.clicked.connect(lambda: self.save_new("all"))
        for button in (self.save_window, self.save_all):
            button.setAutoDefault(False)
            row.addWidget(button)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.list = QListWidget()
        self.list.setAccessibleName("Your sessions")
        self.preview = QListWidget()
        self.preview.setAccessibleName("Tabs in the selected session")
        row.addWidget(self.list, 3)
        row.addWidget(self.preview, 4)
        layout.addLayout(row, 1)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        self.open_button = QPushButton("Open")
        self.open_button.setToolTip("Open the session in new windows")
        self.open_button.clicked.connect(lambda: self.open_selected())
        self.replace_button = QPushButton("Open here")
        self.replace_button.setToolTip(
            "Open the session in place of this window's tabs (they stay in "
            "Session history)"
        )
        self.replace_button.clicked.connect(lambda: self.open_selected(replace=True))
        self.update_button = QPushButton("Update")
        self.update_button.setToolTip("The session takes what is open now")
        self.update_button.clicked.connect(self.update_selected)
        self.rename_button = QPushButton("Rename…")
        self.rename_button.clicked.connect(lambda: self.rename_selected())
        self.delete_button = QPushButton("Delete")
        self.delete_button.clicked.connect(self.delete_selected)
        self.row_buttons = (
            self.open_button,
            self.replace_button,
            self.update_button,
            self.rename_button,
            self.delete_button,
        )
        for button in self.row_buttons:
            button.setAutoDefault(False)
            buttons.addWidget(button)
        buttons.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.list.currentRowChanged.connect(self.show_preview)
        self.list.itemActivated.connect(lambda _: self.open_selected())
        self.refresh()
        if save:
            self.name.setFocus()
            self.name.selectAll()

    def refresh(self, select=None):
        others = len(self.browser._same_profile_windows())
        self.save_all.setVisible(others > 0)
        self.save_all.setText(f"Save all {others + 1} windows")
        self.entries = self.sessions.entries() if self.sessions else []
        self.list.clear()
        for entry in self.entries:
            item = QListWidgetItem(named_sessions.describe(entry))
            item.setData(Qt.ItemDataRole.UserRole, entry["id"])
            self.list.addItem(item)
        if not self.entries:
            self.list.addItem("No sessions yet: name one above and save it.")
            self.list.item(0).setFlags(Qt.ItemFlag.NoItemFlags)
        else:
            ids = [e["id"] for e in self.entries]
            self.list.setCurrentRow(ids.index(select) if select in ids else 0)
        self.show_preview()

    def selected(self):
        row = self.list.currentRow()
        return self.entries[row] if 0 <= row < len(self.entries) else None

    def show_preview(self, _row=None):
        self.preview.clear()
        entry = self.selected()
        for button in self.row_buttons:
            button.setEnabled(entry is not None)
        if entry is None:
            return
        for number, window in enumerate(entry["windows"], 1):
            if len(entry["windows"]) > 1:
                heading = QListWidgetItem(f"Window {number}")
                heading.setFlags(Qt.ItemFlag.NoItemFlags)
                self.preview.addItem(heading)
            for state in window:
                item = QListWidgetItem(state.title or state.url)
                item.setToolTip(state.url)
                self.preview.addItem(item)

    def _do(self, action):
        try:
            return action()
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
            return None

    def save_new(self, scope):
        entry = self._do(
            lambda: named_sessions.save(
                self.browser, self.name.text() or default_name(), scope
            )
        )
        if entry is not None:
            self.name.clear()
            self.status.setText(f"Saved “{entry['name']}”.")
            self.refresh(entry["id"])
        return entry

    def open_selected(self, replace=False):
        entry = self.selected()
        if entry is None:
            return []
        opened = self._do(
            lambda: named_sessions.open_session(self.browser, entry["id"], replace)
        )
        if opened:
            # Done here: what it opened comes in front, not this dialog (nor,
            # as the dialog closes, the window it was opened from).
            self.accept()
            for window in opened:
                window.come_forward()
        return opened or []

    def update_selected(self):
        entry = self.selected()
        if entry is None:
            return None
        updated = self._do(lambda: named_sessions.update(self.browser, entry["id"]))
        if updated is not None:
            self.status.setText(f"“{updated['name']}” now holds what is open.")
            self.refresh(updated["id"])
        return updated

    def rename_selected(self, name=None):
        entry = self.selected()
        if entry is None:
            return None
        if name is None:
            name, accepted = QInputDialog.getText(
                self, "Rename session", "Name:", text=entry["name"]
            )
            if not accepted:
                return None
        renamed = self._do(lambda: self.sessions.rename(entry["id"], name))
        if renamed is not None:
            self.refresh(renamed["id"])
        return renamed

    def delete_selected(self):
        entry = self.selected()
        if entry is not None:
            self.sessions.delete(entry["id"])
            self.status.setText(f"Deleted “{entry['name']}”.")
            self.refresh()


def save_window(window, name=None):
    """The tab menu's Save window as session…: ask for a name, save this window."""
    if named_sessions.store(window) is None:
        QMessageBox.information(
            window, "Sessions", "Incognito windows keep no sessions."
        )
        return None
    if name is None:
        name, accepted = QInputDialog.getText(
            window, "Save window as session", "Name the session:", text=default_name()
        )
        if not accepted:
            return None
    try:
        entry = named_sessions.save(window, name, "window")
    except (OSError, ValueError) as error:
        QMessageBox.warning(window, "Save window as session", str(error))
        return None
    window.status_bar.showMessage(f"Saved “{entry['name']}” (Tabs → Sessions…)", 6000)
    return entry
