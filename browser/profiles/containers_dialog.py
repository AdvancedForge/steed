"""Making and managing containers (browser/profiles/containers.py): a container's name
and colour in one small box, and the list to rename, recolour or delete them
and forget the sites that always open in one."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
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

from browser.profiles.containers import COLORS, color_value
from browser.surfaces.html_dialog import HtmlSettingsDialog, needs_selection
from browser.surfaces.prompts import MessageBox as QMessageBox

# The colour box's last choice: your own colour, typed as #rrggbb.
OWN = "own"


class ContainerBox(HtmlSettingsDialog):
    """A container's name and colour: Firefox's colours, or your own."""

    def __init__(self, parent, name="", color="", title="New container"):
        super().__init__(parent)
        self.setWindowTitle(title)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Name"))
        self.name = QLineEdit(name)
        self.name.setPlaceholderText("Personal, Work, Banking, Shopping…")
        layout.addWidget(self.name)
        layout.addWidget(QLabel("Colour"))
        self.color = QComboBox()
        for key in COLORS:
            self.color.addItem(key.title(), key)
        self.color.addItem("Your own colour (below)", OWN)
        layout.addWidget(self.color)
        self.own = QLineEdit()
        self.own.setPlaceholderText("Your own colour, as #rrggbb")
        # Typing a colour chooses it (it was ignored unless the list was set
        # to your own first: power, round 18).
        self.own.textEdited.connect(self._typed)
        layout.addWidget(self.own)
        color = color_value(color)
        if color.startswith("#"):
            self.own.setText(color)
            self.color.setCurrentIndex(self.color.findData(OWN))
        else:
            self.color.setCurrentIndex(max(0, self.color.findData(color or "blue")))
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Done")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _typed(self, text):
        if text.strip():
            self.color.setCurrentIndex(self.color.findData(OWN))

    def values(self):
        """(name, colour) as chosen; the colour "" when your own is not one."""
        chosen = self.color.currentData()
        color = color_value(self.own.text()) if chosen == OWN else chosen
        return " ".join(self.name.text().split()), color or ""


def ask(window, name="", color="", title="New container"):
    """The container box over window: (name, colour) or None if cancelled."""
    box = ContainerBox(window, name, color, title)
    box.popup_size = (420, 340)
    try:
        if box.exec() != ContainerBox.DialogCode.Accepted:
            return None
        return box.values()
    finally:
        box.deleteLater()


class ContainersDialog(HtmlSettingsDialog):
    """The profile's containers: make, rename, recolour, delete, and forget
    the sites that always open in one."""

    def __init__(self, window):
        super().__init__(window)
        self.browser = window
        self.store = window.profile_manager.registry.containers
        self.profile = window.profile_manager.current_profile_name
        self.setWindowTitle("Containers")
        self.resize(520, 380)
        layout = QVBoxLayout(self)
        about = QLabel(
            "Tabs in a container keep their own cookies and site data, so you "
            "can be signed in to two accounts on one site side by side. They "
            "share this profile's bookmarks, history, passwords and settings."
        )
        about.setWordWrap(True)
        layout.addWidget(about)
        self.list = QListWidget()
        self.list.setProperty("empty", "No containers. Make one with New container.")
        layout.addWidget(self.list)
        row = QHBoxLayout()
        chosen = []
        for label, operation in (
            ("New container…", "create"),
            ("Rename or recolour…", "edit"),
            ("Forget its sites", "sites"),
            ("Delete…", "delete"),
        ):
            button = QPushButton(label)
            button.clicked.connect(lambda _=False, op=operation: self.perform(op))
            row.addWidget(button)
            if operation != "create":
                chosen.append(button)
        layout.addLayout(row)
        from browser.extensions import container_extensions
        from browser.i18n import tr

        # Off by default: each container in use would run its own copy of
        # every extension (browser/extensions/container_extensions.py).
        self.extensions = QCheckBox(tr("Run extensions in container tabs too"))
        self.extensions.setToolTip(
            tr(
                "Each container in use gets its own copy of this profile's "
                "extensions, with its own settings and sign-ins, and its own "
                "memory. Tabs already open pick it up when they load again."
            )
        )
        self.extensions.setChecked(container_extensions.wanted(window.config))
        self.extensions.toggled.connect(self._extensions_toggled)
        layout.addWidget(self.extensions)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        layout.addWidget(close)
        self.refresh()
        needs_selection(self.list, chosen)
        self.store.changed.connect(self._changed)
        self.finished.connect(lambda _: self.store.changed.disconnect(self._changed))

    def _extensions_toggled(self, on):
        from browser.extensions import container_extensions

        self.browser.config.set("container_extensions", bool(on))
        container_extensions.sync(self.browser.profile_manager.registry)

    def _changed(self, profile):
        if profile == self.profile:
            self.refresh()

    def refresh(self):
        current = self.list.currentItem()
        key = current.data(Qt.ItemDataRole.UserRole) if current else None
        self.list.clear()
        for item in self.store.entries(self.profile):
            sites = self.store.sites(self.profile, item["id"])
            color = item["color"] if not item["color"].startswith("#") else "own"
            notes = [color.title() if color != "own" else item["color"]]
            if sites:
                shown = ", ".join(sites[:3]) + ("…" if len(sites) > 3 else "")
                notes.append(f"always opens {shown}")
            row = QListWidgetItem(f"{item['name']} ({'; '.join(notes)})")
            row.setData(Qt.ItemDataRole.UserRole, item["id"])
            self.list.addItem(row)
            if item["id"] == key:
                self.list.setCurrentItem(row)

    def perform(self, operation):
        item = self.list.currentItem()
        key = item.data(Qt.ItemDataRole.UserRole) if item else None
        if operation == "create":
            answer = ask(self)
            if answer and answer[0]:
                try:
                    self.store.create(self.profile, *answer)
                except ValueError as error:
                    QMessageBox.information(self, "Containers", str(error))
            return
        found = self.store.get(self.profile, key)
        if found is None:
            return
        if operation == "edit":
            answer = ask(self, found["name"], found["color"], "Container")
            if answer:
                name, color = answer
                if name and name != found["name"]:
                    self.store.rename(self.profile, key, name)
                if color and color != found["color"]:
                    self.store.recolor(self.profile, key, color)
        elif operation == "sites":
            for site in self.store.sites(self.profile, key):
                self.store.set_site_container(self.profile, site, None)
        elif operation == "delete":
            from browser.profiles import container_tabs

            container_tabs.confirm_delete(self.browser, key, parent=self)
