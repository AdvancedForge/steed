"""Adding extensions: what they ask for, the store download and its page bar."""

from PyQt6 import sip
from PyQt6.QtCore import QObject, QSize, Qt, QUrl, pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton

from browser.extension_build import runs_on
from browser.extensions import icon_from, inspect, missing_words, store_id
from ui.prompts import MessageBox

# What an extension asking for one of these does with it, as an example.
MISSING_EXAMPLES = {"userScripts": "an ad blocker's own custom filters"}


def missing_note(details) -> str:
    """What won't work, in plain words: only the parts that need what Steed
    doesn't give extensions (it read as if the whole extension won't)."""
    missing = details["unsupported"]
    words = missing_words(missing)
    plural = len(missing) > 1 or words.endswith("s")
    examples = [MISSING_EXAMPLES[name] for name in missing if name in MISSING_EXAMPLES]
    return (
        f"\n\n{details['name']} will install and run. Steed doesn't give extensions "
        f"{words} yet, so only the parts of it that need "
        f"{'them' if plural else 'it'} won't work"
        + (f", such as {' and '.join(examples)}" if examples else "")
        + "."
    )


def profile_note(window) -> str:
    """Which profile an extension goes in: each has its own (Dark Reader added
    in Work was missing from Global, with no word why: power, round 9)."""
    from services.start_pages import profile_title

    manager = getattr(window, "profile_manager", None)
    if manager is None:
        return ""
    title = profile_title(manager.current_profile_name)
    return (
        f"\n\nIt goes in your {title} profile only: each profile has its own "
        "extensions."
    )


# Extensions never run on the Chrome Web Store's own pages.
STORE_HOSTS = ("chromewebstore.google.com", "chrome.google.com")


def tabs_it_runs_on(window, entry) -> list:
    """The open tabs (this profile's, in every window) an extension just added
    runs on. A page loaded before it was added doesn't have it until it loads
    again, as in Chrome: Dark Reader left Hacker News white until F5 (power,
    round 10). Unloaded tabs load afresh anyway."""
    from PyQt6.QtWidgets import QApplication

    from browser import webengine

    extensions = window.profile_manager.registry.extensions
    manifest = extensions.bridges.manifest(entry) or {}
    profile = window.profile_manager.current_profile_name
    found = []
    for other in QApplication.topLevelWidgets():
        manager = getattr(other, "profile_manager", None)
        if (
            manager is None
            or getattr(other, "_closing", True)
            or manager.current_profile_name != profile
        ):
            continue
        for tab in getattr(other, "tabs", []):
            url = tab.url()
            if (
                url.host() not in STORE_HOSTS
                and webengine.tab_state(tab.page()) != webengine.UNLOADED
                and runs_on(manifest, url.toString())
            ):
                found.append(tab)
    return found


# The extension's icon in the add dialog, in pixels (drawn at twice that).
ICON_SIZE = 48


def confirm(window, details) -> bool:
    """Ask before installing, listing what the extension asks for, in Steed's
    own look (a grey system box among Steed's pages: power, round 9). What it
    can do comes first, under a small icon, and the button says what it does:
    uBlock Origin Lite's icon filled the dialog, blurry, with its permissions
    below the fold and "Add Anyway" (power, round 11)."""
    box = MessageBox(window)
    box.setWindowTitle("Add Extension")
    box.setText(f"Add {details['name']}?")
    lines = details["permissions"] or ["Nothing beyond its own pages"]
    version = str(details.get("version") or "").strip()
    box.setInformativeText(
        "It can:\n"
        + "\n".join(f"• {line}" for line in lines)
        + (missing_note(details) if details["unsupported"] else "")
        + ("\n\n" + details["description"] if details["description"] else "")
        + profile_note(window)
        + "\n\n"
        + (f"Version {version}. " if version else "")
        + "Add only extensions you trust."
    )
    icon = icon_from(details["icon"])
    if not icon.isNull():
        # Drawn at twice its size and shown at ICON_SIZE: crisp on any
        # screen, and Steed's dialog shows it at that size (image_size).
        pixels = ICON_SIZE * 2
        pixmap = icon.pixmap(QSize(pixels, pixels))
        if pixmap.width() < pixels:
            pixmap = pixmap.scaled(
                pixels,
                pixels,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        pixmap.setDevicePixelRatio(2)
        box.setIconPixmap(pixmap)
        label = box.findChild(QLabel, "qt_msgboxex_icon_label")
        if label is not None:
            label.setProperty("image_size", ICON_SIZE)
    # One button whatever it lacks: the note above says which parts won't
    # work ("Add Anyway" said nothing of what it does).
    add = box.addButton("Add Extension", QMessageBox.ButtonRole.AcceptRole)
    add.setProperty("primary", True)
    box.addButton(QMessageBox.StandardButton.Cancel)
    box.exec()
    return box.clickedButton() is add


class ExtensionInstaller(QObject):
    """One per window: checks, asks, then installs into the window's profile."""

    # A store extension this window asked for that was not added after all
    # (cancelled, or its download or install failed): its id and why ("" when
    # you cancelled).
    not_added = pyqtSignal(str, str)

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.extensions = window.profile_manager.registry.extensions
        self.extensions.downloaded.connect(self._downloaded)
        self.extensions.failed.connect(self._failed)
        self.extensions.changed.connect(self._changed)
        self.waiting = set()  # (profile, store id) this window asked for
        # (profile, id) -> (name, store id or None) while "Adding …" shows.
        self.adding = {}

    @property
    def profile(self):
        return self.window.profile_manager.current_profile_name

    def say(self, text):
        self.window.status_bar.showMessage(text, 8000)

    def add_path(self, path, *, store=None) -> bool:
        """Install a folder, .zip or .crx after asking; False when not added."""
        if not self.extensions.available(self.profile):
            self.say("Incognito windows have no extensions.")
            return False
        try:
            details = inspect(path)
        except (OSError, ValueError) as error:
            self.say(str(error))
            return False
        if not confirm(self.window, details):
            self.say("Not added.")
            return False
        try:
            added = self.extensions.install(self.profile, path, store=store)
        except (OSError, ValueError) as error:
            self.say(str(error))
            return False
        self.say(f"Adding {details['name']}…")
        self.adding[(self.profile, added)] = (details["name"], store)
        return True

    def _changed(self, profile):
        """An extension being added is in: "Adding …" ends there ("Adding
        Vimium…" stayed on after the store bar said it was added: power,
        round 12). One from a file also says which tabs need a reload (from
        the store, its page's bar offers that)."""
        for key in [k for k in self.adding if k[0] == profile]:
            entry = next(
                (e for e in self.extensions.installed(profile) if e["id"] == key[1]),
                None,
            )
            if entry is None:
                continue
            name, store = self.adding.pop(key)
            if profile != self.profile:
                continue
            count = 0 if store else len(tabs_it_runs_on(self.window, entry))
            if count:
                self.say(
                    f"{name} is added. Reload the {count} tab"
                    f"{'s' if count != 1 else ''} you opened before (F5) to use"
                    " it there."
                )
            else:
                self.say(f"{name} is added.")

    def add_store(self, text) -> bool:
        """Download from a Chrome Web Store address or id, then add_path."""
        extension_id = store_id(text)
        if extension_id is None:
            self.say("That is not a Chrome Web Store extension address.")
            return False
        if not self.extensions.available(self.profile):
            self.say("Incognito windows have no extensions.")
            return False
        if self.extensions.from_store(self.profile, extension_id) is not None:
            self.say("That extension is already added.")
            return False
        self.waiting.add((self.profile, extension_id))
        self.extensions.download(self.profile, extension_id)
        self.say("Downloading from the Chrome Web Store…")
        return True

    def _downloaded(self, profile, extension_id, path, error):
        if (profile, extension_id) not in self.waiting:
            return
        self.waiting.discard((profile, extension_id))
        if error:
            self.say(error)
            self.not_added.emit(extension_id, error)
        elif profile == self.profile:
            if not self.add_path(path, store=extension_id):
                # Cancelled, or it could not be added (the status bar says why).
                self.not_added.emit(extension_id, "")
        # Installed or not, the download is no longer needed.
        if path:
            self.extensions.discard_download(path)

    def _failed(self, profile, message):
        for key in [k for k in self.adding if k[0] == profile]:
            del self.adding[key]  # Not added after all: nothing is coming.
        if profile == self.profile:
            self.say(f"Extension not added: {message}")
            self.not_added.emit("", message)


class StoreBar(QFrame):
    """On a Chrome Web Store extension page: "Add to Steed"."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setObjectName("PasswordBar")  # Same look as the password bar.
        self.extension_id = None
        self.url = QUrl()
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 8, 6)
        self.label = QLabel(self)
        self.label.setWordWrap(True)
        row.addWidget(self.label, 1)
        self.add = QPushButton("Add to Steed", self)
        self.add.setProperty("primary", True)
        self.add.setAutoDefault(False)
        self.add.clicked.connect(self._add)
        row.addWidget(self.add)
        # Added: its button can go on the toolbar, as Chrome's puzzle menu
        # pins one (otherwise it waits under the puzzle button).
        self.pin = QPushButton("Pin to Toolbar", self)
        self.pin.setAutoDefault(False)
        self.pin.clicked.connect(self._pin)
        self.pin.hide()
        row.addWidget(self.pin)
        # Just added: the tabs open before, where it runs only after a reload,
        # offered on the tab it was added in (offer_tab, for offer_id) until
        # you reload them or close the bar, or that tab goes or leaves the
        # extension's page. Kept for good, it came back on the store page
        # reopened with Ctrl+Shift+T (power review, r11).
        self.stale = []
        self.offer_tab = None
        self.offer_id = None
        self.reload = QPushButton(self)
        self.reload.setProperty("primary", True)
        self.reload.setAutoDefault(False)
        self.reload.clicked.connect(self._reload)
        self.reload.hide()
        row.addWidget(self.reload)
        close = QPushButton("✕", self)
        close.setAccessibleName("Close")
        close.setAutoDefault(False)
        close.clicked.connect(self._close)
        row.addWidget(close)
        self.close_button = close
        window.extension_installer.not_added.connect(self._not_added)
        self.hide()

    def _close(self):
        """Closed by its ✕: the reload offer goes with it."""
        self._forget_offer()
        self.hide()

    def _forget_offer(self):
        self.stale, self.offer_tab, self.offer_id = [], None, None

    def update_for(self, url: QUrl):
        self.url = QUrl(url)
        extension_id = store_id(url.toString())
        extensions = self.window.profile_manager.registry.extensions
        profile = self.window.profile_manager.current_profile_name
        current = self.window._current_browser_tab()
        tab = self.offer_tab
        if tab is not None and (
            sip.isdeleted(tab)
            or tab not in self.window.tabs
            or (tab is current and extension_id != self.offer_id)
        ):
            self._forget_offer()
        if extension_id is None or not extensions.available(profile):
            self.extension_id = None
            self.hide()
            return
        if extension_id == self.extension_id and self.isHidden():
            return  # Closed for this extension.
        self.extension_id = extension_id
        entry = extensions.from_store(profile, extension_id)
        added = entry is not None
        # A button of its own to pin: one with a popup or a click action.
        pinnable = added and bool(entry["popup"] or entry["action"])
        pinned = pinnable and entry["id"] in {
            e["id"] for e in extensions.pinned(profile)
        }
        self.stale = [t for t in self.stale if not sip.isdeleted(t)] if added else []
        count = len(self.stale) if current is self.offer_tab else 0
        self.reload.setText(f"Reload {count} Tab{'s' if count != 1 else ''}")
        self.reload.setVisible(bool(count))
        self.label.setText(
            "This extension is added to Steed. Tabs you opened before need a "
            f"reload to use it ({count} open where it runs)."
            if count
            else "This extension is added to Steed. Its button is on the toolbar."
            if pinned
            else "This extension is added to Steed. Pin its button to the toolbar,"
            " or find it under the puzzle button."
            if pinnable
            else "This extension is added to Steed."
            if added
            # The store's own notes are about Chrome; adding works all the same
            # (they read as if it couldn't be added: power, round 11).
            else "Add to Steed works here even when the store says “Item currently "
            "unavailable” or “Switch to Chrome?”: those notes are for Chrome."
        )
        self.add.setVisible(not added)
        self.pin.setVisible(pinnable and not pinned)
        self.show()

    def _pin(self):
        extensions = self.window.profile_manager.registry.extensions
        profile = self.window.profile_manager.current_profile_name
        entry = (
            extensions.from_store(profile, self.extension_id)
            if self.extension_id
            else None
        )
        if entry is None:
            return
        extensions.set_pinned(profile, entry["id"], True)
        self.extension_id = None
        self.update_for(self.url)

    def _add(self):
        if self.extension_id and self.window.extension_installer.add_store(
            self.extension_id
        ):
            self.add.setEnabled(False)
            self.label.setText("Downloading…")
            self.window.profile_manager.registry.extensions.changed.connect(
                self._refresh, Qt.ConnectionType.SingleShotConnection
            )

    def _refresh(self, *_):
        self.add.setEnabled(True)
        wanted, self.extension_id = self.extension_id, None
        extensions = self.window.profile_manager.registry.extensions
        profile = self.window.profile_manager.current_profile_name
        entry = extensions.from_store(profile, wanted) if wanted else None
        # Added just now: the open pages it runs on, to reload.
        self.stale = tabs_it_runs_on(self.window, entry) if entry else []
        self.offer_tab = self.window._current_browser_tab() if self.stale else None
        self.offer_id = wanted if self.stale else None
        self.update_for(self.url)

    def _reload(self):
        for tab in self.stale:
            if not sip.isdeleted(tab):
                tab.reload()
        self.window.status_bar.showMessage(
            f"Reloaded {len(self.stale)} tab{'s' if len(self.stale) != 1 else ''}.",
            4000,
        )
        self._forget_offer()
        self.extension_id = None
        self.update_for(self.url)

    def _not_added(self, extension_id, error):
        """Cancelled or failed: the bar offers it again (saying why it failed)
        instead of "Downloading…" for ever."""
        if self.add.isEnabled() or extension_id not in ("", self.extension_id):
            return
        try:
            self.window.profile_manager.registry.extensions.changed.disconnect(
                self._refresh
            )
        except TypeError:
            pass
        self._refresh()
        if error and not self.isHidden():
            self.label.setText(f"Not added: {error}")
