"""Tools → Import and sync → Export settings… and Import settings…: a
profile's settings in one file, chosen by group (browser/settings/settings_transfer.py).
Import shows every change against what you have and applies what you tick."""

from datetime import date
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from browser.settings import settings_transfer
from browser.surfaces.html_dialog import HtmlSettingsDialog

FILTER = "Steed settings (*.json)"
NEVER = (
    "Never in the file: passwords, passkeys, addresses and cards (Passwords → "
    "Export makes its own file), history, cookies, keys and tokens, and what "
    "agents may do."
)
WHAT = {
    "settings": "every setting in Settings, and your search keywords",
    "style": "this profile's colours, fonts and CSS; spacing, text size, tabs",
    "shortcuts": "your keyboard shortcuts, the toolbar, menu order, action panels",
    "bookmarks": "this profile's bookmarks and their folders",
    "site_permissions": "what each site may use, and per-site zoom, JavaScript…",
    "extensions": "Chrome Web Store extensions, to install again",
    "watches": "this profile's watches and automations",
}


class ExportSettingsDialog(HtmlSettingsDialog):
    """Tick the groups to put in the file, then save it."""

    def __init__(self, window, parent=None):
        super().__init__(parent or window)
        self.browser = window
        self.registry = window.profile_manager.registry
        self.profile = window.profile_manager.current_profile_name
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Export settings")
        self.resize(560, 460)
        layout = QVBoxLayout(self)
        intro = QLabel(
            "One file with this profile's settings, to keep or to bring to "
            "another computer (Import settings… there). Tick what goes in it."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.boxes = {}
        for group, name in settings_transfer.GROUPS.items():
            box = QCheckBox(f"{name}: {WHAT[group]}")
            box.setChecked(True)
            self.boxes[group] = box
            layout.addWidget(box)
        never = QLabel(NEVER)
        never.setWordWrap(True)
        never.setProperty("role", "note")
        layout.addWidget(never)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status, 1)
        row = QHBoxLayout()
        save = QPushButton("Save…")
        save.setProperty("primary", True)
        save.clicked.connect(self.save)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        row.addStretch(1)
        row.addWidget(save)
        row.addWidget(close)
        layout.addLayout(row)

    def chosen(self):
        return [group for group, box in self.boxes.items() if box.isChecked()]

    def save_to(self, path):
        try:
            document = settings_transfer.build(
                self.registry, self.profile, self.chosen()
            )
            Path(path).write_text(settings_transfer.dumps(document), encoding="utf-8")
        except (OSError, ValueError) as error:
            self.status.setText(f"Not saved: {error}")
            return False
        self.status.setText(f"Saved {Path(path).name}.")
        return True

    def save(self):
        if not self.chosen():
            self.status.setText("Tick at least one group to export.")
            return
        name = f"steed-settings-{self.profile}-{date.today().isoformat()}.json"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export settings", str(Path.home() / name), FILTER
        )
        if path:
            self.save_to(path)


def _heading(text):
    item = QListWidgetItem(text)
    item.setFlags(Qt.ItemFlag.NoItemFlags)
    font = item.font()
    font.setBold(True)
    item.setFont(font)
    return item


class ImportSettingsDialog(HtmlSettingsDialog):
    """Each change a settings file would make; applies the ticked ones."""

    def __init__(self, window, found, parent=None):
        super().__init__(parent or window)
        self.browser = window
        self.found = found
        self.registry = window.profile_manager.registry
        self.profile = window.profile_manager.current_profile_name
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Import settings")
        self.resize(680, 560)
        layout = QVBoxLayout(self)
        from browser.newtab.start_pages import profile_title

        source = profile_title(found["profile"]) if found["profile"] else "a profile"
        when = f", exported {found['exported'][:10]}" if found["exported"] else ""
        heading = QLabel(
            f"Settings from {source}{when}. Tick the changes to make in this profile; "
            "nothing is removed."
        )
        heading.setWordWrap(True)
        heading.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(heading)
        self.items = QListWidget()
        self.items.setAccessibleName("Changes this file would make")
        self.changes = settings_transfer.changes(self.registry, self.profile, found)
        group = None
        for change in self.changes:
            if change["group"] != group:
                group = change["group"]
                self.items.addItem(_heading(settings_transfer.GROUPS[group]))
            text = change["label"]
            if change["careful"]:
                text += " (how agents work: check first)"
            item = QListWidgetItem(text)
            item.setToolTip(change["detail"])
            item.setData(Qt.ItemDataRole.UserRole, change["id"])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Unchecked if change["careful"] else Qt.CheckState.Checked
            )
            self.items.addItem(item)
        if not self.changes:
            self.items.addItem(_heading("This file matches what you have."))
        self.items.currentItemChanged.connect(lambda *_: self._show())
        layout.addWidget(self.items, 1)
        self.detail = QLabel("")
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.detail)
        notes = [
            "Watches and automations arrive paused. Extensions install from the "
            "Chrome Web Store."
        ]
        if found["left_out"]:
            notes.append("Left out: " + "; ".join(found["left_out"][:5]) + ".")
        note = QLabel(" ".join(notes))
        note.setWordWrap(True)
        note.setProperty("role", "note")
        layout.addWidget(note)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        self.apply_button = QPushButton("Apply ticked")
        self.apply_button.setProperty("primary", True)
        self.apply_button.setEnabled(bool(self.changes))
        self.apply_button.clicked.connect(self.apply)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row.addStretch(1)
        row.addWidget(self.apply_button)
        row.addWidget(cancel)
        layout.addLayout(row)

    def _show(self):
        item = self.items.currentItem()
        self.detail.setText(item.toolTip() if item is not None else "")

    def ticked(self):
        found = []
        for row in range(self.items.count()):
            item = self.items.item(row)
            identity = item.data(Qt.ItemDataRole.UserRole)
            if identity and item.checkState() == Qt.CheckState.Checked:
                found.append(identity)
        return found

    def apply(self):
        try:
            done = settings_transfer.apply(
                self.registry, self.profile, self.found, self.ticked()
            )
        except (OSError, ValueError) as error:
            self.status.setText(f"Nothing changed: {error}")
            return None
        count = len(done)
        self.browser.status_bar.showMessage(
            f"Imported {count} change{'s' * (count != 1)}.", 8000
        )
        self.accept()
        return done


def open_file(window, path):
    """The review of a settings file, or a message saying why it can't be read
    (then nothing changed)."""
    try:
        with Path(path).open("rb") as handle:
            data = handle.read(settings_transfer.MAX_BYTES + 1)
        found = settings_transfer.read(data)
    except (OSError, ValueError) as error:
        return str(error)
    return ImportSettingsDialog(window, found)
