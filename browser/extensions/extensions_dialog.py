"""Tools → Extensions → Manage Extensions…: add, switch on or off, remove."""

import time

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from browser.extensions.extensions import STORE, icon_from
from browser.surfaces.html_dialog import HtmlSettingsDialog


class ExtensionsDialog(HtmlSettingsDialog):
    # Every dialog opened over it (questions, Add extension, the switches
    # for other profiles' extensions) takes its place until it closes.
    steps_aside = True

    def __init__(self, window):
        super().__init__(window)
        self.browser = window
        self.extensions = window.profile_manager.registry.extensions
        self.profile = window.profile_manager.current_profile_name
        self.setWindowTitle("Extensions")
        self.resize(700, 500)
        layout = QVBoxLayout(self)
        from browser.newtab.start_pages import profile_title

        self.title = profile_title(self.profile)
        # Each profile has its own: an extension added in Work was missing
        # from Global, with no word why (power, round 9).
        from browser.i18n import fill, tr

        # Its own, and those it brings in (it said each profile has its own,
        # to add in every one: round 21's walk).
        notice = QLabel(
            fill(
                tr(
                    "Extensions in your {profile} profile: its own, and any it "
                    "brings in from your other profiles. Some Chrome features are "
                    "missing here, so a few extensions may not work."
                ),
                profile=self.title,
            )
        )
        notice.setWordWrap(True)
        layout.addWidget(notice)
        from browser.incognito import PRIVATE_NAME

        # The private profile has none of its own: only those brought in.
        self.private = self.profile == PRIVATE_NAME
        if self.private:
            from browser.i18n import tr

            notice.setText(
                tr(
                    "Extensions brought into the private profile from your "
                    "profiles, each its own copy. Nothing is installed here."
                )
            )
        # People ask this first; say what is known, and nothing more.
        managers = QLabel(
            "Password managers: Bitwarden's extension installs and runs here, but "
            "filling logins with it has not been checked yet. 1Password's has not "
            "been tried. Steed's own Passwords can import from either, and "
            "Tools → Import and sync → Bitwarden… fills logins straight from your Bitwarden "
            "vault."
        )
        managers.setWordWrap(True)
        layout.addWidget(managers)
        self.list = QListWidget()
        layout.addWidget(self.list, 1)
        from browser.i18n import tr

        # Quietly, off by default: your other profiles' extensions here too
        # (browser/extensions/extensions_from.py).
        self.others = QPushButton(tr("Bring in extensions from your profiles…"))
        self.others.setProperty("tone", "quiet")
        self.others.setAutoDefault(False)
        self.others.clicked.connect(self.use_others)
        layout.addWidget(self.others, 0, Qt.AlignmentFlag.AlignLeft)
        self.about = QLabel()
        self.about.setWordWrap(True)
        self.about.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.about)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        grid = QGridLayout()
        self.buttons = {}
        for index, (label, action) in enumerate(
            (
                ("Browse Chrome Web Store", self.browse),
                ("Add from store link…", self.add_link),
                ("Add folder…", self.add_folder),
                ("Add file…", self.add_file),
                ("Switch off", self.toggle),
                ("Pin to toolbar", self.toggle_pin),
                ("Site access…", self.site_access),
                ("Options", self.options),
                ("Errors…", self.show_errors),
                ("Remove", self.remove),
                ("Check for updates", self.check_updates),
                ("Update…", self.update),
                ("Close", self.accept),
            )
        ):
            button = QPushButton(label)
            button.setAutoDefault(False)
            button.clicked.connect(action)
            grid.addWidget(button, index // 4, index % 4)
            self.buttons[label] = button
        if self.private:
            for label in (
                "Browse Chrome Web Store",
                "Add from store link…",
                "Add folder…",
                "Add file…",
                "Check for updates",
            ):
                self.buttons[label].hide()
            # The main and default button is the harmless one: with the
            # store's buttons gone, Stop using here was (round 20's walk).
            close = self.buttons["Close"]
            close.setProperty("primary", True)
            close.setDefault(True)
        layout.addLayout(grid)
        self.list.currentRowChanged.connect(self.update_selection)
        self.extensions.changed.connect(self._changed)
        self.extensions.failed.connect(self._failed)
        self.extensions.updates_checked.connect(self._checked)
        self.refresh()

    def _checked(self, profile, summary):
        if profile == self.profile:
            self.status.setText(summary)

    def _changed(self, profile):
        if profile == self.profile:
            self.status.clear()
            self.refresh()
        else:  # Another profile's: whether there is something to bring in.
            self._offer_others()

    def _failed(self, profile, message):
        if profile == self.profile:
            self.status.setText(f"Not added: {message}")

    def refresh(self):
        self._offer_others()
        self._refresh_list()

    def _offer_others(self):
        """Bring in extensions from your profiles…, only when another
        profile has something to bring in (it said "Your other profiles have
        no extensions yet": round 20's walk)."""
        from browser.extensions import extensions_from

        self.others.setVisible(
            extensions_from.anything_to_bring(
                self.browser.profile_manager.registry, self.profile
            )
        )

    def _refresh_list(self):
        from browser.i18n import fill, tr
        from browser.newtab.start_pages import profile_title

        selected = self.selected()
        self.entries = self.extensions.listed(self.profile)
        self.details = [self.extensions.details(e) for e in self.entries]
        self.list.clear()
        for entry, details in zip(self.entries, self.details, strict=True):
            state = "on" if entry["enabled"] else "off"
            if entry.get("from"):
                # Brought in from another profile: a small note says whose.
                state = fill(tr("from {profile}"), profile=profile_title(entry["from"]))
            item = QListWidgetItem(f"{entry['name']}  ({state})")
            if details is not None:
                item.setIcon(icon_from(details["icon"]))
            item.setToolTip(entry["description"] or entry["name"])
            self.list.addItem(item)
        if not self.entries:
            self.list.addItem(
                tr("Nothing brought into the private profile yet.")
                if self.private
                else f"No extensions in {self.title} yet: browse the Chrome Web Store."
            )
            self.list.item(0).setFlags(Qt.ItemFlag.NoItemFlags)
        else:
            ids = [e["id"] for e in self.entries]
            row = ids.index(selected["id"]) if selected and selected["id"] in ids else 0
            self.list.setCurrentRow(row)
        self.update_selection()

    def selected(self):
        row = self.list.currentRow()
        entries = getattr(self, "entries", [])
        return entries[row] if 0 <= row < len(entries) else None

    def _used_by(self, entry):
        """The other profiles that bring this profile's extension in."""
        from browser.extensions import extensions_from

        if entry is None or entry.get("from"):
            return []
        return extensions_from.used_by(
            self.browser.profile_manager.registry, self.profile, entry["id"]
        )

    @staticmethod
    def _named(users):
        from browser.extensions import extensions_from

        return extensions_from.named(users)

    def update_selection(self, *_):
        from browser.i18n import fill, tr, trn
        from browser.newtab.start_pages import profile_title

        entry = self.selected()
        brought = bool(entry and entry.get("from"))
        for label in ("Switch off", "Remove", "Site access…"):
            self.buttons[label].setEnabled(entry is not None)
        self.buttons["Switch off"].setText(
            "Switch on" if entry and not entry["enabled"] else "Switch off"
        )
        if brought:
            # Its own profile decides the rest; here it is used, or not.
            self.buttons["Switch off"].setText(tr("Stop using here"))
            self.buttons["Remove"].setEnabled(False)
            self.buttons["Site access…"].setEnabled(False)
        self.buttons["Pin to toolbar"].setEnabled(bool(entry and entry["popup"]))
        self.buttons["Pin to toolbar"].setText(
            "Unpin" if entry and entry["pinned"] else "Pin to toolbar"
        )
        self.buttons["Update…"].setVisible(bool(entry and entry["update"]))
        self.buttons["Options"].setEnabled(bool(entry and entry.get("options")))
        errors = (
            self.extensions.bridges.recent_errors(self.profile, entry["id"])
            if entry
            else []
        )
        self.buttons["Errors…"].setEnabled(bool(errors))
        self.buttons["Errors…"].setText(
            f"Errors ({len(errors)})…" if errors else "Errors…"
        )
        if entry is None:
            self.about.clear()
            return
        details = self.details[self.entries.index(entry)] or {}
        source = "the Chrome Web Store" if entry["store"] else "a file on this computer"
        lines = [
            f"<b>{_html(entry['name'])}</b> {_html(details.get('version', ''))}"
            f" — from {source}"
        ]
        if brought:
            lines = [
                f"<b>{_html(entry['name'])}</b> {_html(details.get('version', ''))}"
                " — "
                + _html(
                    fill(
                        tr(
                            "from your {profile} profile. It runs here as its own "
                            "copy, with its own settings and data; switched off, "
                            "updated or removed there, it follows here."
                        ),
                        profile=profile_title(entry["from"]),
                    )
                )
            ]
        users = self._used_by(entry)
        if users:
            # Where else it runs: they follow what you do with it here.
            lines.append(
                _html(
                    fill(
                        trn(
                            "{profiles} uses it too: switched off or removed "
                            "here, it is there too.",
                            "{profiles} use it too: switched off or removed "
                            "here, it is there too.",
                            len(users),
                        ),
                        profiles=self._named(users),
                    )
                )
            )
        if entry["error"]:
            lines.append(f"Problem: {_html(entry['error'])}")
        if entry["sites"] is not None:
            lines.append(
                "Only on: " + (_html(", ".join(entry["sites"])) or "no sites") + "."
            )
        if entry["update"]:
            lines.append(
                f"Version {_html(entry['update'])} is waiting: it asks for more "
                "than this one, so it needs your yes (Update…)."
            )
        asks = details.get("permissions") or ["Nothing beyond its own pages"]
        lines.append("It can: " + "; ".join(_html(line) for line in asks) + ".")
        if details.get("unsupported"):
            lines.append(
                "Steed's engine lacks Chrome features it uses: "
                + ", ".join(details["unsupported"])
                + "; parts of it may not work."
            )
        self.about.setText("<br>".join(lines))

    def browse(self):
        self.browser._new_tab(url=STORE)
        self.accept()

    def add_link(self):
        self.browser._add_extension_link()

    def install(self, path):
        """Ask, then add; problems show in the status line."""
        if self.browser.extension_installer.add_path(path):
            self.status.setText("Adding…")
        else:
            self.status.setText(self.browser.status_bar.currentMessage())

    def add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Extension folder")
        if folder:
            self.install(folder)

    def add_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Extension file", "", "Extensions (*.crx *.zip)"
        )
        if path:
            self.install(path)

    def toggle(self):
        entry = self.selected()
        if entry is not None and entry.get("from"):
            self.stop_using(entry)
        elif entry is not None:
            users = self._used_by(entry)
            self.extensions.set_enabled(self.profile, entry["id"], not entry["enabled"])
            if not entry["enabled"]:  # Switched on: its background starts now.
                self.extensions.watch_start(self.profile, entry["id"])
            elif users:
                from browser.i18n import fill, trn

                # Quietly, where else it went off.
                self.status.setText(
                    fill(
                        trn(
                            "Switched off here and in {profiles}, which uses it too.",
                            "Switched off here and in {profiles}, which use it too.",
                            len(users),
                        ),
                        profiles=self._named(users),
                    )
                )

    def toggle_pin(self):
        entry = self.selected()
        if entry is not None:
            self.extensions.set_pinned(self.profile, entry["id"], not entry["pinned"])

    def site_access(self):
        from browser.extensions.extension_sites_dialog import ExtensionSitesDialog

        entry = self.selected()
        if entry is None:
            return
        dialog = ExtensionSitesDialog(entry, self.browser, self)
        if dialog.exec():
            self.extensions.set_sites(self.profile, entry["id"], dialog.sites())
            self.status.setText("Changing where it runs…")

    def check_updates(self):
        self.status.setText("Checking the Chrome Web Store…")
        self.extensions.check_updates(self.profile)

    def update(self):
        from browser.extensions.extension_install import confirm
        from browser.extensions.extensions import inspect

        entry = self.selected()
        waiting = entry and self.extensions.waiting_update(self.profile, entry["store"])
        if not waiting:
            return
        if confirm(self.browser, inspect(waiting)):
            self.extensions.apply_update(self.profile, entry["store"])
            self.status.setText("Updating…")

    def options(self):
        entry = self.selected()
        if entry and entry.get("options"):
            self.browser._new_tab(url=entry["options"])

    def show_errors(self):
        from browser.surfaces.prompts import MessageBox

        entry = self.selected()
        if entry is None:
            return
        errors = self.extensions.bridges.recent_errors(self.profile, entry["id"])
        lines = [
            time.strftime("%H:%M:%S", time.localtime(e["time"]))
            + f"  {e['message']}"
            + (f"\n    {e['source']}:{e['line']}" if e["source"] else "")
            for e in reversed(errors)
        ]
        box = MessageBox(self)
        box.setWindowTitle(f"Errors: {entry['name']}")
        box.setText(f"The latest {len(errors)} error(s), newest first.")
        box.setDetailedText("\n\n".join(lines))
        clear = box.addButton("Clear", MessageBox.ButtonRole.ResetRole)
        box.addButton(MessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is clear:
            self.extensions.bridges.clear_errors(self.profile, entry["id"])
            self.update_selection()

    def remove(self):
        entry = self.selected()
        if entry is not None and entry.get("from"):
            self.stop_using(entry)
        elif entry is not None:
            from browser.i18n import fill, tr, trn
            from browser.surfaces.prompts import MessageBox

            # Asked first, as Chrome does (Cancel is the default): it went at
            # once (round 21's second walk). And where else it goes with it.
            users = self._used_by(entry)
            said = (
                fill(
                    trn(
                        "{profiles} uses it too; it goes there as well.",
                        "{profiles} use it too; it goes there as well.",
                        len(users),
                    ),
                    profiles=self._named(users),
                )
                if users
                else fill(
                    tr("It goes from your {profile} profile."), profile=self.title
                )
            )
            if MessageBox.confirm(
                self,
                fill(tr("Remove {name}?"), name=entry["name"]),
                said,
                tr("Remove"),
            ):
                self.extensions.remove(self.profile, entry["id"])

    def stop_using(self, entry):
        """A copy brought in from another profile: no longer used here, and
        a note says so and where to bring it back (it went without a word:
        round 21's second walk)."""
        from browser.extensions import extensions_from
        from browser.i18n import fill, tr

        extensions_from.choose(
            self.browser.profile_manager.registry,
            self.profile,
            entry["from"],
            entry["id"],
            False,
        )
        self.browser.status_bar.showMessage(
            fill(
                tr(
                    "Stopped using {name} here. Bring in extensions from your "
                    "profiles… brings it back."
                ),
                name=entry["name"],
            ),
            8000,
        )

    def use_others(self):
        """Bring in extensions from your profiles…: a switch each, in this
        dialog's place until it closes (steps_aside), then this one again,
        up to date."""
        from browser.extensions.extensions_from_dialog import ExtensionsFromDialog

        # The window's (closing this dialog leaves it open).
        dialog = ExtensionsFromDialog(self.browser, self.profile)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.finished.connect(self._others_closed)
        dialog.show()
        return dialog

    def _others_closed(self, _result=None):
        from PyQt6 import sip

        if not sip.isdeleted(self) and not getattr(self.browser, "_closing", False):
            self.refresh()


def _html(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
