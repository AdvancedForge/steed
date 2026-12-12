"""Extensions from your other profiles (browser/extensions/extensions_from.py): none
by default; one brought in runs as its own copy, with its own data, and
follows its own profile (temporary homes, a local server, test extensions)."""

import json
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.extensions import extension_copies, extensions_from
from browser.extensions import extensions as ext
from browser.window.browser_window import BrowserWindow
from extensions.extension_support import (
    BRIDGE_BACKGROUND,
    BRIDGE_CONTENT,
    FIXTURES,
    FakeMenuRequest,
    Pages,
    write_extension,
)


def write_marker(folder: Path, name="Marker") -> Path:
    """An extension whose content script marks the page with the first page
    its copy saw (kept in chrome.storage: each copy's own data)."""
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(
        json.dumps(
            {
                "manifest_version": 3,
                "name": name,
                "version": "1.0",
                "background": {"service_worker": "bg.js"},
                "content_scripts": [
                    {"matches": ["http://127.0.0.1/*"], "js": ["content.js"]}
                ],
                "action": {"default_popup": "popup.html"},
                "permissions": ["storage"],
            }
        )
    )
    (folder / "bg.js").write_text("chrome.storage.local.set({started: 1});")
    (folder / "content.js").write_text(
        "chrome.storage.local.get('first').then(async (kept) => {"
        " if (!kept.first) await chrome.storage.local.set({first: location.href});"
        " const now = await chrome.storage.local.get('first');"
        " document.documentElement.dataset.first = now.first; });"
    )
    (folder / "popup.html").write_text("<title>Marker popup</title>")
    return folder


class Harness(unittest.TestCase):
    """A Global window on a temporary home, a Work profile, and a local
    server."""

    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.root = Path(self.directory.name)
        self.home = patch("pathlib.Path.home", return_value=self.root)
        self.home.start()
        self.window = BrowserWindow()
        self.window.show()
        self.windows = [self.window]
        self.manager = self.window.profile_manager
        self.registry = self.manager.registry
        self.extensions = self.registry.extensions
        self.assertTrue(self.manager.create_profile("Work"))

    def tearDown(self):
        # Closing waits for a copy still starting (as for a profile's own).
        for window in reversed(self.windows):
            if not sip.isdeleted(window) and not window._closing:
                window.close()
        self.wait(
            lambda: all(sip.isdeleted(w) or not w.isVisible() for w in self.windows),
            seconds=ext.SETTLE_LIMIT,
        )
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def wait(self, predicate, message="Timed out", seconds=WAIT_SECONDS):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail(message)

    def install(self, profile, folder):
        extension_id = self.extensions.install(profile, folder)
        self.wait(
            lambda: any(
                e["id"] == extension_id and e["enabled"]
                for e in self.extensions.installed(profile)
            )
        )
        self.settled()
        return extension_id

    def settled(self):
        self.wait(lambda: not self.extensions.unsettled(), seconds=ext.SETTLE_LIMIT)

    def engine(self, name):
        return self.registry.profiles[name]

    def copies(self, name):
        return extension_copies.held(self.engine(name))

    def path(self, profile, extension_id):
        found = extensions_from.offered_by(self.registry, profile)
        return found[extension_id]["path"] if extension_id in found else None

    def open_window(self, profile):
        window = BrowserWindow(profile_name=profile)
        window.show()
        self.windows.append(window)
        return window

    def first(self, tab):
        """The first page the extension's copy in this tab's profile saw."""
        found = []

        def read():
            found.clear()
            tab.page().runJavaScript(
                "document.documentElement.dataset.first || ''", found.append
            )
            end = time.monotonic() + 2
            while not found and time.monotonic() < end:
                self.app.processEvents()
            return found and found[0]

        end = time.monotonic() + 5
        while not read() and time.monotonic() < end:
            time.sleep(0.05)
        if not found or not found[0]:
            tab.reload()  # Loaded before its copy was.
        self.wait(read, "the extension never ran")
        return found[0]

    def evaluate(self, page, script):
        from browser import webengine

        found = []
        webengine.run_script(page, script, found.append, world=webengine.PAGE_WORLD)
        self.wait(lambda: found)
        return found[0]

    def tab(self, window, address):
        tab = window._new_tab(url=address, return_tab=True)
        self.wait(lambda: tab.title() == "Plain" and not tab.page().isLoading())
        return tab


class BringingInTests(Harness):
    def setUp(self):
        super().setUp()
        self.marker = self.install("global", write_marker(self.root / "marker"))

    def test_nothing_by_default_then_one_brought_in_runs_its_own_copy(self):
        from browser.extensions.extensions_dialog import ExtensionsDialog
        from browser.extensions.extensions_from_dialog import ExtensionsFromDialog

        # Nothing changes for anyone who doesn't choose it.
        self.assertIsNone(self.window.config.get("extensions_from"))
        self.assertEqual(extensions_from.choices(self.window.config), {})
        self.assertEqual(self.copies("Work"), {})
        self.assertEqual(self.extensions.listed("Work"), [])
        own = self.tab(self.window, self.url + "?own")
        self.assertIn("?own", self.first(own))
        work = self.open_window("Work")
        dialog = ExtensionsDialog(work)
        try:
            # A quiet line on Work's Manage extensions, a switch each.
            self.assertEqual(
                dialog.others.text(), "Bring in extensions from your profiles…"
            )
            picker = dialog.use_others()
            self.assertIsInstance(picker, ExtensionsFromDialog)
            switch = picker.switches[("global", self.marker)]
            self.assertEqual(switch.text(), "Marker")
            self.assertFalse(switch.isChecked())
            self.assertTrue(switch.isEnabled())
            switch.setChecked(True)
            self.assertEqual(
                self.window.config.get("extensions_from"),
                {"Work": [{"profile": "global", "id": self.marker}]},
            )
            # Loaded from Global's installed copy (nothing copied).
            self.wait(lambda: self.copies("Work"), "no copy in Work")
            self.assertEqual(
                self.copies("Work"), {self.marker: self.path("global", self.marker)}
            )
            self.wait(lambda: dialog.entries, "not listed")
            (entry,) = dialog.entries
            self.assertEqual(entry["from"], "global")
            self.assertEqual(dialog.list.item(0).text(), "Marker  (from Global)")
            dialog.list.setCurrentRow(0)
            self.assertEqual(dialog.buttons["Switch off"].text(), "Stop using here")
            self.assertFalse(dialog.buttons["Remove"].isEnabled())
            self.assertIn("from your Global profile", dialog.about.text())
        finally:
            dialog.deleteLater()
        # Watched while its background starts, as a profile's own is.
        self.settled()
        # In Work's puzzle menu, with a small note.
        work._show_extensions_menu()
        menu = work.extensions_popup_menu
        (action,) = [a for a in menu.actions() if a.text() == "Marker"]
        self.assertEqual(action.property("steed_detail"), "from Global")
        menu.close()
        # Its own data: the first page Work's copy saw, not Global's.
        page = self.tab(work, self.url + "?work")
        self.assertIn("?work", self.first(page))
        self.assertIn("?own", self.first(self.tab(self.window, self.url + "?again")))
        # Its popup is Work's copy.
        popup = work.open_extension_popup(entry)
        try:
            self.assertIs(popup.page.profile(), self.engine("Work"))
        finally:
            popup.close()

    def test_the_switches_follow_your_profiles_as_they_change(self):
        from browser.extensions.extensions_from_dialog import ExtensionsFromDialog

        self.extensions.set_enabled("global", self.marker, False)
        picker = ExtensionsFromDialog(self.window, "Work")
        try:
            switch = picker.switches[("global", self.marker)]
            self.assertIn("Switched off in its profile", switch.property("detail"))
            # Switched on in Global meanwhile: the switch says so at once.
            self.extensions.set_enabled("global", self.marker, True)
            self.wait(lambda: not switch.property("detail"), "still says off")
        finally:
            picker.reject()
            picker.deleteLater()
        self.settled()

    def test_switched_off_updated_and_removed_in_its_profile_it_follows(self):
        extensions_from.choose(self.registry, "Work", "global", self.marker, True)
        self.wait(lambda: self.copies("Work"))
        self.settled()
        # Switched off in Global: Work lets go of it; on again, it is back.
        self.extensions.set_enabled("global", self.marker, False)
        self.wait(lambda: not self.copies("Work"), "still in Work")
        self.assertEqual(self.extensions.listed("Work"), [])
        self.extensions.set_enabled("global", self.marker, True)
        self.wait(lambda: self.copies("Work"), "not back in Work")
        self.settled()
        # Installed again in Global (here: narrowed to one site): it follows.
        going = []
        self.extensions.before_uninstall.append(lambda *a: going.append(a))

        def followed():
            entry = next(iter(self.extensions.installed("global")), None)
            return (
                going
                and entry is not None
                and entry["enabled"]
                and self.copies("Work") == {self.marker: entry["path"]}
                and not extension_copies.going(self.registry)
            )

        self.extensions.set_sites("global", self.marker, ["127.0.0.1"])
        self.wait(followed, "the copy never followed the extension")
        self.settled()
        # Removed from Global: gone from Work first, and no longer chosen.
        self.extensions.remove("global", self.marker)
        self.wait(lambda: not self.copies("Work"), "still in Work")
        self.wait(lambda: not self.extensions.installed("global"))
        self.assertEqual(extensions_from.choices(self.window.config), {})

    def test_one_installed_in_the_profile_itself_wins(self):
        from browser.extensions.extensions_from_dialog import ExtensionsFromDialog

        # The same extension (the same id) installed in Work too.
        source = self.extensions.source("global", self.marker)
        self.assertEqual(self.install("Work", source), self.marker)
        work = self.open_window("Work")
        picker = ExtensionsFromDialog(work, "Work")
        try:
            # Left out: it can't be brought in over Work's own.
            switch = picker.switches[("global", self.marker)]
            self.assertTrue(switch.isHidden())
            self.assertFalse(switch.isChecked())
        finally:
            picker.deleteLater()
        # Chosen anyway: Work's own stays, and no copy comes in over it.
        extensions_from.choose(self.registry, "Work", "global", self.marker, True)
        time.sleep(0.5)
        self.app.processEvents()
        self.assertEqual(self.copies("Work"), {})
        (entry,) = self.extensions.listed("Work")
        self.assertEqual((entry["from"], entry["enabled"]), ("", True))
        # Removed from Work: Global's comes in.
        self.extensions.remove("Work", self.marker)
        self.wait(
            lambda: (
                self.copies("Work") == {self.marker: self.path("global", self.marker)}
            ),
            "Global's never came in",
        )
        self.settled()
        # Installed in Work again: its own replaces the copy.
        self.extensions.install("Work", source)

        def own():
            entries = self.extensions.installed("Work")
            return entries and entries[0]["enabled"] and not self.copies("Work")

        self.wait(own, "Work's own never replaced the copy")
        self.settled()
        (entry,) = self.extensions.listed("Work")
        self.assertEqual(entry["from"], "")


class RenameTests(Harness):
    def test_renamed_profiles_carry_their_choices_and_deleted_ones_drop_them(self):
        self.assertTrue(self.manager.create_profile("Home"))
        marker = self.install("Home", write_marker(self.root / "marker"))
        extensions_from.choose(self.registry, "global", "Home", marker, True)
        extensions_from.choose(self.registry, "Work", "Home", marker, True)
        self.wait(lambda: self.copies("global") and self.copies("Work"))
        self.settled()
        config = self.window.config
        # The profile it is from, renamed: carried along, and loaded again
        # from its new folder (let go of before the old one moved).
        self.assertTrue(self.manager.rename_profile("Home", "House"))
        self.assertEqual(
            extensions_from.choices(config),
            {"global": [("House", marker)], "Work": [("House", marker)]},
        )
        house = self.path("House", marker)
        self.assertIn("House", house)
        self.wait(lambda: self.copies("global") == {marker: house}, "not reloaded")
        self.wait(lambda: self.copies("Work") == {marker: house}, "not reloaded")
        self.settled()
        # The profile it is brought into, renamed: its choices go along.
        self.assertTrue(self.manager.rename_profile("Work", "Office"))
        self.assertEqual(
            extensions_from.choices(config),
            {"global": [("House", marker)], "Office": [("House", marker)]},
        )
        self.manager.get_profile("Office")
        self.wait(lambda: self.copies("Office") == {marker: house}, "not in Office")
        self.settled()
        # Deleted: no longer chosen anywhere, and its copies go.
        self.assertTrue(self.manager.delete_profile("House"))
        self.assertEqual(extensions_from.choices(config), {})
        self.wait(lambda: not self.copies("global") and not self.copies("Office"))
        self.settled()
        self.assertTrue(self.manager.delete_profile("Office"))
        self.assertEqual(config.get("extensions_from"), {})


class StartingTests(Harness):
    def test_no_profile_goes_while_a_copy_in_it_or_from_it_starts(self):
        # Qt WebEngine 6.11 crashes when an engine profile goes while an
        # extension's background is still starting: neither the profile a
        # copy runs in nor the one it is from is deleted or renamed then.
        self.assertTrue(self.manager.create_profile("Home"))
        data = self.install("Home", FIXTURES / "data")
        extensions_from.choose(self.registry, "Work", "Home", data, True)
        self.wait(lambda: self.copies("Work"), "no copy in Work")
        if not self.extensions.unsettled():  # Started already: once more.
            self.extensions.watch_start(
                extensions_from.settle_name("Work"), data, self.engine("Work")
            )
        self.assertEqual(self.extensions.unsettled(), ["Steed data test"])
        self.assertFalse(self.manager.delete_profile("Work"))
        self.assertFalse(self.manager.rename_profile("Work", "Office"))
        self.assertFalse(self.manager.delete_profile("Home"))
        self.assertFalse(self.manager.rename_profile("Home", "House"))
        self.assertEqual(self.manager.list_profiles(), ["Home", "Work", "global"])
        self.assertIn("Work", self.registry.profiles)
        self.assertTrue(self.copies("Work"))
        # Started: they can go.
        self.settled()
        self.assertTrue(self.manager.delete_profile("Home"))
        self.wait(lambda: not self.copies("Work"), "still in Work")
        self.settled()
        self.assertTrue(self.manager.delete_profile("Work"))
        self.assertEqual(self.manager.list_profiles(), ["global"])


class ContainerTests(Harness):
    def test_with_extensions_in_containers_the_profiles_containers_run_it_too(self):
        marker = self.install("global", write_marker(self.root / "marker"))
        extensions_from.choose(self.registry, "Work", "global", marker, True)
        self.wait(lambda: self.copies("Work"))
        self.settled()
        # Manage containers → Run extensions in container tabs too.
        self.window.config.set("container_extensions", True)
        self.manager.refresh_settings()
        work = self.open_window("Work")
        tab = work._new_tab(
            url=self.url + "?boxed", return_tab=True, container="personal"
        )

        def held():
            engine = self.registry.containers.engines.get(("Work", "personal"))
            return extension_copies.held(engine)

        self.wait(lambda: held() == {marker: self.path("global", marker)}, "none")
        self.wait(lambda: tab.title() == "Plain" and not tab.page().isLoading())
        # Its own copy, with its own data.
        self.assertIn("?boxed", self.first(tab))
        self.settled()
        # Switched off in Global: the container lets go of it too.
        self.extensions.set_enabled("global", marker, False)
        self.wait(lambda: not held() and not self.copies("Work"), "still there")


class StandInTests(Harness):
    """Steed's stand-ins through the profile's bridge pages answer a copy
    brought in, in the profile it runs in."""

    def test_page_menus_badges_scripting_and_bookmarks(self):
        from PyQt6.QtWidgets import QMenu

        folder = write_extension(
            self.root / "bridge",
            permissions=["storage", "contextMenus", "scripting"],
            host_permissions=["<all_urls>"],
            background={"service_worker": "bg.js"},
            content_scripts=[{"matches": ["http://127.0.0.1/*"], "js": ["c.js"]}],
            action={"default_title": "Bridge"},
        )
        (folder / "bg.js").write_text(BRIDGE_BACKGROUND)
        (folder / "c.js").write_text(BRIDGE_CONTENT)
        bridge = self.install("global", folder)
        data = self.install("global", FIXTURES / "data")
        pages = self.registry.start_pages
        pages.add_bookmark("global", "https://example.org/", "Global's")
        pages.add_bookmark("Work", "https://example.com/w", "Work's")
        for extension_id in (bridge, data):
            extensions_from.choose(self.registry, "Work", "global", extension_id, True)
        self.wait(lambda: len(self.copies("Work")) == 2)
        self.settled()
        bridges = self.extensions.bridges
        work = self.open_window("Work")
        tab = self.tab(work, self.url)
        self.wait(lambda: bridges.tab_id("Work", bridge, tab) is not None)
        self.wait(lambda: len(bridges.menus("Work", bridge)) == 2, "no page menu")

        def data_of(key):
            return self.evaluate(
                tab.page(), f"document.documentElement.dataset.{key} || ''"
            )

        # Its page menu item, and a click reaching it (it marks the page
        # through scripting).
        menu = QMenu()
        work._add_extension_menu_items(menu, tab, FakeMenuRequest())
        (item,) = [a for a in menu.actions() if not a.isSeparator()]
        self.assertEqual(item.text(), "Page item")
        item.trigger()
        self.wait(lambda: data_of("mark") == "menu:page:", "the click never came")
        # Its badge.
        self.wait(lambda: bridges.badge("Work", bridge, tab).get("text") == "7")
        # Styles put in by scripting.
        from browser import webengine

        webengine.run_script(
            tab.page(),
            "window.postMessage({ask: 'css'}, '*')",
            world=webengine.PAGE_WORLD,
        )
        self.wait(lambda: data_of("gotcss") == '"ok"', "no style")
        # Bookmarks: Work's, where it runs.
        page = work._new_tab(
            url=f"chrome-extension://{data}/page.html", return_tab=True
        )
        self.wait(lambda: page.title() == "Data" and not page.page().isLoading())
        self.evaluate(
            page.page(),
            "window.__done = ''; chrome.bookmarks.getTree().then((tree) =>"
            " { window.__done = JSON.stringify(tree); }); 1",
        )
        self.wait(lambda: self.evaluate(page.page(), "window.__done"))
        tree = json.loads(self.evaluate(page.page(), "window.__done"))
        titles = [b["title"] for b in tree[0]["children"][0]["children"]]
        self.assertEqual(titles, ["Work's"])


class WalkTests(Harness):
    """What round 20's walk of the real app found."""

    def setUp(self):
        super().setUp()
        self.marker = self.install("global", write_marker(self.root / "marker"))

    def test_the_picker_takes_manage_extensions_place_then_gives_it_back(self):
        # It opened over Manage extensions, shorter: the lower half showed
        # beneath it, with a second Close that did nothing.
        work = self.open_window("Work")
        host = work._open_extensions()
        dialog = host.source
        self.wait(lambda: host.isVisible())
        picker = dialog.use_others()
        self.wait(lambda: picker.isVisible(), "no picker")
        self.assertFalse(host.isVisible())
        self.assertFalse(host.closed)
        picker.switches[("global", self.marker)].setChecked(True)
        picker._html_host.reject()
        self.wait(lambda: host.isVisible(), "Manage extensions never came back")
        self.wait(lambda: dialog.entries, "not listed")
        self.assertEqual(dialog.entries[0]["from"], "global")
        self.settled()


class OverTests(Harness):
    def test_no_dialog_opened_from_manage_extensions_shows_beside_it(self):
        # Round 21's walk: Remove's question opened over Manage extensions,
        # shorter, and Manage extensions' second set of buttons showed beneath
        # (the picker did so in round 20). Every one of them takes its place.
        from PyQt6.QtCore import QTimer

        marker = self.install("global", write_marker(self.root / "marker"))
        self.install("Work", write_marker(self.root / "work", name="Worker"))
        extensions_from.choose(self.registry, "Work", "global", marker, True)
        self.wait(lambda: self.copies("Work"))
        self.settled()
        host = self.window._open_extensions()
        dialog = host.source
        self.wait(lambda: host.isVisible())
        dialog.list.setCurrentRow([e["id"] for e in dialog.entries].index(marker))
        self.extensions.bridges.errors[("global", marker)] = [
            {"time": time.time(), "message": "boom", "source": "", "line": 0}
        ]
        dialog.update_selection()
        opened = {
            "Remove's question": dialog.remove,
            "Errors": dialog.show_errors,
            "Site access": dialog.site_access,
            "Add extension": lambda: dialog.install(self.root / "work"),
            "Other profiles' extensions": dialog.use_others,
        }
        for name, action in opened.items():
            seen = []

            def look(name=name, seen=seen):
                others = [
                    h
                    for h in self.window._html_dialogs
                    if h is not host and h.isVisible() and not h.closed
                ]
                if not others:
                    QTimer.singleShot(20, look)
                    return
                seen.append(host.isVisible())
                others[-1].reject()

            QTimer.singleShot(0, look)
            action()
            self.wait(lambda seen=seen: seen, f"{name} never opened")
            self.assertEqual(seen, [False], f"Manage extensions beside {name}")
            self.wait(lambda: host.isVisible(), f"not back after {name}")
        # Nothing was removed or added meanwhile.
        self.assertEqual(len(self.extensions.installed("global")), 1)
        host.reject()


class OwnCopyTests(Harness):
    def test_nothing_to_bring_in_when_the_profile_has_its_own(self):
        # Round 21's walk: Work had its own copy of Global's only extension,
        # yet Manage extensions offered the line, and the switches showed a
        # bare "From Global".
        from browser.extensions.extensions_dialog import ExtensionsDialog
        from browser.extensions.extensions_from_dialog import ExtensionsFromDialog

        marker = self.install("global", write_marker(self.root / "marker"))
        self.install("Work", self.extensions.source("global", marker))
        work = self.open_window("Work")
        self.assertFalse(extensions_from.anything_to_bring(self.registry, "Work"))
        dialog = ExtensionsDialog(work)
        picker = ExtensionsFromDialog(work, "Work")
        try:
            self.assertTrue(dialog.others.isHidden())
            self.assertTrue(picker.headings["global"].isHidden())
            self.assertTrue(picker.switches[("global", marker)].isHidden())
            self.assertFalse(picker.empty.isHidden())
            # Removed from Work: Global's can be brought in again.
            self.extensions.remove("Work", marker)
            self.wait(lambda: not dialog.others.isHidden(), "not offered again")
            self.wait(lambda: not picker.headings["global"].isHidden())
            self.assertFalse(picker.switches[("global", marker)].isHidden())
            self.assertTrue(picker.empty.isHidden())
        finally:
            picker.reject()
            dialog.deleteLater()


class NoteTests(Harness):
    def test_a_note_said_while_manage_extensions_is_open_shows_on_it(self):
        # Round 21's walk: "Steed data test is added" sat under Manage
        # extensions' top edge, half hidden and blurred.
        overlay = self.window.status_overlay
        host = self.window._open_extensions()
        self.wait(lambda: host.isVisible())
        self.window.status_bar.showMessage("Marker is added.", 8000)
        self.wait(lambda: overlay.label.isVisible())
        # A small window of its own beside the dialog, clear of its buttons
        # (on the dialog it covered its second row: the second walk).
        self.assertTrue(overlay.label.isWindow())
        self.assertIs(overlay.dialog, host)
        box = overlay.label.frameGeometry()
        self.assertFalse(
            box.intersects(host.frameGeometry()), (box, host.frameGeometry())
        )
        self.assertLess(abs(box.center().x() - host.frameGeometry().center().x()), 2)
        # The dialog closed: the note is the window's again.
        host.reject()
        self.wait(lambda: host.closed)
        self.assertFalse(overlay.label.isVisible())
        self.window.status_bar.showMessage("Marker is switched off.", 8000)
        self.wait(lambda: overlay.label.isVisible())
        self.assertFalse(overlay.label.isWindow())
        self.assertIs(overlay.label.window(), self.window)


class SameExtensionTests(Harness):
    def test_the_same_extension_added_in_two_profiles_is_one(self):
        # Round 21's second walk: added from a folder in Global and in Home,
        # one extension got two ids, so Home was offered Global's beside its
        # own (and ran both), Global was offered Home's back, and the private
        # profile's switches listed it twice.
        from browser.extensions.extensions_from_dialog import ExtensionsFromDialog
        from browser.incognito import PRIVATE_NAME

        mine = self.install("global", write_marker(self.root / "one"))
        theirs = self.install("Work", write_marker(self.root / "two"))
        self.assertNotEqual(mine, theirs)
        for name in ("global", "Work"):
            self.assertFalse(extensions_from.anything_to_bring(self.registry, name))
        work = self.open_window("Work")
        picker = ExtensionsFromDialog(work, "Work")
        try:
            self.assertTrue(picker.switches[("global", mine)].isHidden())
        finally:
            picker.reject()
        # Chosen anyway: Work runs only its own.
        extensions_from.choose(self.registry, "Work", "global", mine, True)
        time.sleep(0.5)
        self.app.processEvents()
        self.assertEqual(self.copies("Work"), {})
        self.assertEqual(extensions_from.used_by(self.registry, "global", mine), [])
        # The private profile is offered it once.
        rows = extensions_from.offered(self.registry, PRIVATE_NAME)
        self.assertEqual([r["name"] for r in rows], ["Marker"])


class StopUsingTests(Harness):
    def test_stop_using_here_says_so_and_where_to_bring_it_back(self):
        from browser.extensions.extensions_dialog import ExtensionsDialog

        marker = self.install("global", write_marker(self.root / "marker"))
        extensions_from.choose(self.registry, "Work", "global", marker, True)
        self.wait(lambda: self.copies("Work"))
        self.settled()
        work = self.open_window("Work")
        dialog = ExtensionsDialog(work)
        try:
            self.wait(lambda: dialog.entries, "not listed")
            dialog.list.setCurrentRow(0)
            dialog.toggle()  # Stop using here.
            self.assertEqual(
                work.status_bar.currentMessage(),
                "Stopped using Marker here. Bring in extensions from your "
                "profiles… brings it back.",
            )
            self.wait(lambda: not self.copies("Work"), "still in Work")
        finally:
            dialog.deleteLater()


class PickerLookTests(Harness):
    def test_each_profiles_switches_are_set_apart_from_the_words_above(self):
        # Round 21's second walk: "From …" sat right under the paragraph.
        self.install("global", write_marker(self.root / "marker"))
        work = self.open_window("Work")
        picker = work.open_extensions_from("Work")
        host = picker._html_host
        self.wait(lambda: host.isVisible() and host.surface.ready)
        gap = (
            "(() => { const all = [...document.querySelectorAll('#controls *')];"
            " const words = all.find(e => e.children.length === 0"
            " && e.textContent.startsWith('Run extensions'));"
            " const heading = all.find(e => e.children.length === 0"
            " && e.textContent === 'From Global');"
            " if (!words || !heading) return null;"
            " return heading.getBoundingClientRect().top"
            " - words.getBoundingClientRect().bottom; })()"
        )
        self.wait(lambda: self.evaluate(host.surface.page, gap) is not None)
        self.assertGreaterEqual(self.evaluate(host.surface.page, gap), 12)
        host.reject()


def write_i18n(folder: Path, name="", description="") -> Path:
    """An extension named and described from its _locales, as many are
    ("__MSG_extName__"); name or description left out: its message is
    missing."""
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(
        json.dumps(
            {
                "manifest_version": 3,
                "name": "__MSG_extName__",
                "description": "__MSG_extDescription__",
                "default_locale": "en",
                "version": "1.0",
                "background": {"service_worker": "bg.js"},
            }
        )
    )
    (folder / "bg.js").write_text("")
    messages = {}
    if name:
        messages["extName"] = {"message": name}
    if description:
        messages["extDescription"] = {"message": description}
    (folder / "_locales" / "en").mkdir(parents=True)
    (folder / "_locales" / "en" / "messages.json").write_text(json.dumps(messages))
    return folder


class I18nSameExtensionTests(Harness):
    def test_extensions_named_from_their_locales_are_told_apart_by_what_they_say(
        self,
    ):
        # Many extensions are "__MSG_extName__": what they show (their name
        # and description, from their default locale) tells them apart.
        from browser.incognito import PRIVATE_NAME

        kind = extensions_from.kind_of
        alpha = write_i18n(self.root / "alpha", "Alpha", "Blocks ads")
        self.assertEqual(
            kind(alpha), kind(write_i18n(self.root / "alpha2", "ALPHA", "blocks  ads"))
        )
        self.assertNotEqual(
            kind(alpha), kind(write_i18n(self.root / "other", "Alpha", "Reads aloud"))
        )
        # A name whose message is missing tells nothing: only ids count.
        self.assertEqual(kind(write_i18n(self.root / "blank")), "")
        # Two different ones, both "__MSG_extName__": two.
        mine = self.install("global", alpha)
        theirs = self.install("Work", write_i18n(self.root / "beta", "Beta", "Dark"))
        self.assertTrue(extensions_from.anything_to_bring(self.registry, "Work"))
        rows = extensions_from.offered(self.registry, PRIVATE_NAME)
        self.assertEqual(sorted(r["id"] for r in rows), sorted([mine, theirs]))
        # The same one added from a folder in two profiles: one.
        self.extensions.remove("Work", theirs)
        self.wait(lambda: not self.extensions.installed("Work"))
        self.install("Work", self.root / "alpha2")
        self.assertFalse(extensions_from.anything_to_bring(self.registry, "Work"))
        self.assertFalse(extensions_from.anything_to_bring(self.registry, "global"))
        rows = extensions_from.offered(self.registry, PRIVATE_NAME)
        self.assertEqual(len(rows), 1)


class WhereElseTests(Harness):
    def test_removing_or_switching_off_says_where_else_it_runs(self):
        # Round 20's walk: no word that Work and the private profile used it,
        # and Remove took their choice away without asking.
        from browser.extensions.extensions_dialog import ExtensionsDialog
        from browser.incognito import PRIVATE_NAME
        from browser.surfaces.prompts import MessageBox

        marker = self.install("global", write_marker(self.root / "marker"))
        for name in ("Work", PRIVATE_NAME):
            extensions_from.choose(self.registry, name, "global", marker, True)
        self.wait(lambda: self.copies("Work"))
        self.settled()
        config = self.window.config
        dialog = ExtensionsDialog(self.window)
        try:
            dialog.list.setCurrentRow(0)
            said = "Work and the private profile use it too"
            self.assertIn(said, dialog.about.text())
            # Switched off: quietly, where else it went off.
            dialog.toggle()
            self.assertEqual(
                dialog.status.text(),
                "Switched off here and in Work and the private profile, which "
                "use it too.",
            )
            dialog.toggle()
            self.wait(lambda: self.copies("Work"), "not back in Work")
            self.settled()
            # Remove asks first, naming them; Cancel keeps it everywhere.
            with patch.object(MessageBox, "confirm", return_value=False) as asked:
                dialog.remove()
            asked.assert_called_once()
            self.assertEqual(asked.call_args.args[1], "Remove Marker?")
            self.assertEqual(
                asked.call_args.args[2],
                "Work and the private profile use it too; it goes there as well.",
            )
            self.assertTrue(self.extensions.installed("global"))
            self.assertEqual(len(extensions_from.choices(config)), 2)
            with patch.object(MessageBox, "confirm", return_value=True):
                dialog.remove()
            self.wait(lambda: not self.extensions.installed("global"))
            self.assertEqual(extensions_from.choices(config), {})
        finally:
            dialog.deleteLater()


class OfferedTests(Harness):
    def test_the_line_shows_only_when_another_profile_has_extensions(self):
        from browser.extensions.extensions_dialog import ExtensionsDialog

        # Global's own extension, and Work with none: nothing to bring in.
        self.install("global", write_marker(self.root / "marker"))
        dialog = ExtensionsDialog(self.window)
        try:
            self.assertTrue(dialog.others.isHidden())
            work = self.install("Work", write_marker(self.root / "w", name="Worker"))
            self.wait(lambda: not dialog.others.isHidden(), "never offered")
            # Gone again once Work has none.
            self.extensions.remove("Work", work)
            self.wait(lambda: dialog.others.isHidden(), "still offered")
        finally:
            dialog.deleteLater()


class MenuTests(Harness):
    def test_an_empty_puzzle_menu_points_to_other_profiles_extensions(self):
        from PyQt6.QtWidgets import QMenu

        from browser.extensions.extensions_from_dialog import ExtensionsFromDialog

        work = self.open_window("Work")
        line = "Bring in extensions from your profiles…"
        menu = QMenu()
        work._fill_extensions_menu(menu)
        # Nothing anywhere: nothing to point to.
        self.assertNotIn(line, [a.text() for a in menu.actions()])
        self.install("global", write_marker(self.root / "marker"))
        menu = QMenu()
        work._fill_extensions_menu(menu)
        (action,) = [a for a in menu.actions() if a.text() == line]
        action.trigger()
        self.wait(lambda: work.findChildren(ExtensionsFromDialog), "no picker")
        (picker,) = work.findChildren(ExtensionsFromDialog)
        self.assertEqual(picker.name, "Work")
        picker.reject()


class QuitTests(Harness):
    def test_steed_waits_for_a_copy_still_starting_before_it_quits(self):
        # Qt WebEngine 6.11 crashes when an engine profile goes while an
        # extension's background is still starting: closing Steed waits for
        # a copy brought in, as for a profile's own.
        data = self.install("Work", FIXTURES / "data")
        extensions_from.choose(self.registry, "global", "Work", data, True)
        self.wait(lambda: self.copies("global"), "no copy in Global")
        if not self.extensions.unsettled():  # Started already: once more.
            self.extensions.watch_start(
                extensions_from.settle_name("global"), data, self.engine("global")
            )
        self.assertEqual(self.extensions.unsettled(), ["Steed data test"])
        self.assertFalse(self.window.close())
        self.assertIn(
            "Finishing setting up Steed data test",
            self.window.status_bar.currentMessage(),
        )
        self.wait(lambda: not self.window.isVisible(), seconds=ext.SETTLE_LIMIT)
        self.assertEqual(self.extensions.settling, {})


if __name__ == "__main__":
    unittest.main()
