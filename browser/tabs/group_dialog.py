"""Group operations use stable IDs, independent of visual tab indices."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from browser.i18n import tr
from browser.surfaces.html_dialog import HtmlSettingsDialog, needs_selection
from browser.surfaces.prompts import InputDialog as QInputDialog
from browser.tabs.tab_manager import group_color_value

# The colour box's last choice: your own colour, typed as #rrggbb.
OWN = "own"


class GroupNameDialog(HtmlSettingsDialog):
    """A tab's group in one small box, opening at the tab: its name and its
    colour, as Chrome's group editor (the first group took a sub-menu, a
    name box and no colour: everyday review, round 8). Beyond the nine
    colours, your own as #rrggbb, as a container takes one."""

    def __init__(self, parent, colors, name="", color=""):
        super().__init__(parent)
        self.setWindowTitle("Tab group")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Name"))
        self.name = QLineEdit(name)
        self.name.setPlaceholderText("Work, Shopping, Trip…")
        layout.addWidget(self.name)
        layout.addWidget(QLabel("Colour"))
        self.color = QComboBox()
        # Automatic follows the browser's own colours (its accent first).
        self.color.addItem("Automatic (matches Steed's colours)", "")
        for key in colors:
            self.color.addItem(key.title(), key)
        self.color.addItem(tr("Your own colour (below)"), OWN)
        layout.addWidget(self.color)
        self.own = QLineEdit()
        self.own.setPlaceholderText(tr("Your own colour, as #rrggbb"))
        # Typing a colour chooses it.
        self.own.textEdited.connect(
            lambda text: (
                text.strip() and self.color.setCurrentIndex(self.color.findData(OWN))
            )
        )
        layout.addWidget(self.own)
        if color.startswith("#"):
            self.own.setText(color)
            self.color.setCurrentIndex(self.color.findData(OWN))
        else:
            self.color.setCurrentIndex(max(0, self.color.findData(color)))
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Done")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def chosen_color(self):
        """The colour chosen: a name, your own as #rrggbb, or "" (automatic,
        or your own left empty or not a colour)."""
        chosen = self.color.currentData() or ""
        if chosen == OWN:
            value = group_color_value(self.own.text())
            return value if value.startswith("#") else ""
        return chosen


class GroupDialog(HtmlSettingsDialog):
    def __init__(self, window):
        super().__init__(window)
        self.browser = window
        self.setWindowTitle("Tab groups")
        self.resize(500, 350)
        layout = QVBoxLayout(self)
        self.list = QListWidget()
        self.list.setProperty(
            "empty", "No tab groups yet. Right-click a tab to put it in a group."
        )
        layout.addWidget(self.list)
        buttons = QHBoxLayout()
        chosen = []
        for label, operation in (
            ("Create", "create"),
            ("Rename", "rename"),
            ("Ungroup / delete", "delete"),
            ("Collapse / expand", "toggle"),
            ("Move to start", "move"),
        ):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, op=operation: self.perform(op))
            buttons.addWidget(button)
            if operation != "create":
                chosen.append(button)
        layout.addLayout(buttons)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        layout.addWidget(close)
        self.refresh()
        needs_selection(self.list, chosen)
        manager = self.browser.tab_manager
        manager.group_data_updated.connect(self.refresh)
        self.finished.connect(
            lambda _: manager.group_data_updated.disconnect(self.refresh)
        )

    def refresh(self):
        self.list.clear()
        for group in self.browser.tab_manager.groups.values():
            notes = (
                [group.color if group.color.startswith("#") else group.color.title()]
                if group.color
                else []
            )
            if group.collapsed:
                notes.append("collapsed")
            item = QListWidgetItem(
                group.name + (f" ({', '.join(notes)})" if notes else "")
            )
            item.setData(Qt.ItemDataRole.UserRole, group.group_id)
            self.list.addItem(item)

    def perform(self, operation):
        item = self.list.currentItem()
        key = item.data(Qt.ItemDataRole.UserRole) if item else None
        if operation != "create" and key is None:
            return
        if operation in ("create", "rename"):
            previous = self.browser.tab_manager.groups[key].name if key else ""
            name, ok = QInputDialog.getText(self, "Tab group", "Name:", text=previous)
            if not ok or not name.strip():
                return
            if key is not None and key not in self.browser.tab_manager.groups:
                self.refresh()
                return
            if operation == "create":
                self.browser.tab_manager.ensure_group(name.strip())
            else:
                self.browser.rename_group(key, name.strip())
        elif operation == "delete":
            self.browser.delete_group(key)
        elif operation == "move":
            self.browser.move_group(key)
        else:
            self.browser.toggle_group(key)
        self.browser._sync_tab_group_labels()
        self.refresh()
