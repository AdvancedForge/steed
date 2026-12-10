"""Bring in extensions from your profiles… (Manage extensions, an empty
puzzle menu): your other profiles' extensions, a switch each (off by
default; extensions_from.py). The same for the private profile (Settings →
Privacy & security → Private browsing), with all of yours."""

from PyQt6.QtWidgets import (
    QCheckBox,
    QDialogButtonBox,
    QGroupBox,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from browser.extensions import extensions_from
from browser.extensions.extensions import icon_from
from browser.i18n import fill, tr
from browser.incognito import PRIVATE_NAME
from browser.newtab.start_pages import profile_title
from browser.surfaces.html_dialog import HtmlSettingsDialog


class ExtensionsFromDialog(HtmlSettingsDialog):
    def __init__(self, window, name=None, parent=None):
        super().__init__(parent or window)
        self.browser = window
        self.registry = window.profile_manager.registry
        self.name = name or window.profile_manager.current_profile_name
        self.resize(560, 480)
        layout = QVBoxLayout(self)
        if self.name == PRIVATE_NAME:
            self.setWindowTitle(tr("Bring in extensions from your profiles"))
            said = tr(
                "Choose which of your profiles' extensions the private profile "
                "runs. Each runs there as its own copy, with its own settings and "
                "data, kept in memory until Steed quits or you forget the private "
                "profile: a password manager, say, is signed in to separately. "
                "Switched off, updated or removed in its own profile, it follows "
                "there. Incognito windows never run any."
            )
        else:
            self.setWindowTitle(tr("Bring in extensions from your profiles"))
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
        # profile -> its group, "From …" and its switches: set apart from the
        # paragraph above (a bare heading sat right under it: the second walk).
        self.headings = {}
        rows = extensions_from.offered(self.registry, self.name)
        for row in rows:
            if row["profile"] not in self.headings:
                group = QGroupBox(
                    fill(tr("From {profile}"), profile=profile_title(row["profile"]))
                )
                QVBoxLayout(group)
                self.headings[row["profile"]] = group
                layout.addWidget(group)
            switch = QCheckBox(row["name"])
            switch.setIcon(icon_from(row["icon"]))
            switch.toggled.connect(
                lambda on, r=row: self._toggled(r["profile"], r["id"], on)
            )
            self.headings[row["profile"]].layout().addWidget(switch)
            self.switches[(row["profile"], row["id"])] = switch
        self.empty = QGroupBox()  # Set apart the same way.
        QVBoxLayout(self.empty).addWidget(
            QLabel(
                tr("Your profiles have no extensions yet.")
                if self.name == PRIVATE_NAME
                else tr("Your other profiles have no extensions yet.")
            )
        )
        layout.addWidget(self.empty)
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
        """Each switch as things are: on when brought in. One installed here,
        or brought in from another profile already, can't be: left out, and
        a profile with nothing left to bring in has no heading (a bare "From
        Global" showed: round 21's walk)."""
        shown = set()
        for row in rows:
            switch = self.switches.get((row["profile"], row["id"]))
            if switch is None:
                continue
            said = (
                tr("Switched off in its profile: runs here once it is on")
                if not row["on"]
                else ""
            )
            available = not row["here"] and not row["taken"]
            switch.blockSignals(True)
            switch.setChecked(row["chosen"] and available)
            switch.blockSignals(False)
            switch.setVisible(available)
            switch.setProperty("detail", said)
            switch.setToolTip(said)
            if available:
                shown.add(row["profile"])
        for profile, heading in self.headings.items():
            heading.setVisible(profile in shown)
        self.empty.setVisible(not shown)
