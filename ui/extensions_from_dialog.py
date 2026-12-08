"""Manage extensions → Use extensions from your other profiles…: your other
profiles' extensions, a switch each (off by default; extensions_from.py).
The same for the private profile (Settings → Privacy & security → Private
windows → Extensions in the private profile: Choose…), with all of yours."""

from PyQt6.QtWidgets import (
    QCheckBox,
    QDialogButtonBox,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from browser import extensions_from
from browser.extensions import icon_from
from browser.i18n import fill, tr
from browser.incognito import PRIVATE_NAME
from services.start_pages import profile_title
from ui.html_dialog import HtmlSettingsDialog


class ExtensionsFromDialog(HtmlSettingsDialog):
    def __init__(self, window, name=None, parent=None):
        super().__init__(parent or window)
        self.browser = window
        self.registry = window.profile_manager.registry
        self.name = name or window.profile_manager.current_profile_name
        self.resize(560, 480)
        layout = QVBoxLayout(self)
        if self.name == PRIVATE_NAME:
            self.setWindowTitle(tr("Extensions in the private profile"))
            said = tr(
                "Choose which of your profiles' extensions the private profile "
                "runs. Each runs there as its own copy, with its own settings and "
                "data, kept in memory until Steed quits or you forget the private "
                "profile: a password manager, say, is signed in to separately. "
                "Switched off, updated or removed in its own profile, it follows "
                "there. Incognito windows never run any."
            )
        else:
            self.setWindowTitle(tr("Extensions from your other profiles"))
            said = fill(
                tr(
                    "Run extensions from your other profiles in {profile} too. "
                    "Each runs here as its own copy, with its own settings and "
                    "data: a password manager, say, is signed in to separately. "
                    "Switched off, updated or removed in its own profile, it "
                    "follows here."
                ),
                profile=profile_title(self.name),
            )
        note = QLabel(said)
        note.setWordWrap(True)
        layout.addWidget(note)
        self.switches = {}  # (profile, extension id) -> its switch
        rows = extensions_from.offered(self.registry, self.name)
        heading = None
        for row in rows:
            if row["profile"] != heading:
                heading = row["profile"]
                layout.addWidget(
                    QLabel(fill(tr("From {profile}"), profile=profile_title(heading)))
                )
            switch = QCheckBox(row["name"])
            switch.setIcon(icon_from(row["icon"]))
            switch.toggled.connect(
                lambda on, r=row: self._toggled(r["profile"], r["id"], on)
            )
            layout.addWidget(switch)
            self.switches[(row["profile"], row["id"])] = switch
        if not rows:
            layout.addWidget(
                QLabel(
                    tr("Your profiles have no extensions yet.")
                    if self.name == PRIVATE_NAME
                    else tr("Your other profiles have no extensions yet.")
                )
            )
        layout.addStretch(1)
        row = QDialogButtonBox()  # Kept in view at the bottom.
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.accept)
        row.addButton(close, QDialogButtonBox.ButtonRole.RejectRole)
        layout.addWidget(row)
        self._show(rows)
        # As things change in your profiles (one switched on there, say).
        extensions = self.registry.extensions
        extensions.changed.connect(self._changed)
        self.finished.connect(lambda _: extensions.changed.disconnect(self._changed))

    def _changed(self, _profile):
        self._show(extensions_from.offered(self.registry, self.name))

    def _toggled(self, source, extension_id, on):
        extensions_from.choose(self.registry, self.name, source, extension_id, on)
        self._show(extensions_from.offered(self.registry, self.name))

    def _show(self, rows):
        """Each switch as things are: on when brought in; one installed
        here, or brought in from another profile already, can't be."""
        for row in rows:
            switch = self.switches.get((row["profile"], row["id"]))
            if switch is None:
                continue
            if row["here"]:
                said = tr("Already here: installed in this profile")
            elif row["taken"]:
                said = fill(
                    tr("Already here from {profile}"),
                    profile=profile_title(row["taken"]),
                )
            elif not row["on"]:
                said = tr("Switched off in its profile: runs here once it is on")
            else:
                said = ""
            switch.blockSignals(True)
            switch.setChecked(row["chosen"] and not row["here"] and not row["taken"])
            switch.blockSignals(False)
            switch.setEnabled(not row["here"] and not row["taken"])
            switch.setProperty("detail", said)
            switch.setToolTip(said)
