"""Extensions in the private profile (browser/extensions/extensions_from.py): only those
you bring into it from your profiles, each its own copy kept in memory with
the rest of it; never any in incognito windows (temporary homes, a local
server, test extensions)."""

import os
import tempfile
import time
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from PyQt6 import sip
from qt_test_support import keep_directory

from browser import incognito
from browser.extensions import extension_copies, extensions_from
from browser.extensions import extensions as ext
from browser.incognito import PRIVATE_NAME, SEARCH_NAME
from extensions.extension_support import (
    BRIDGE_BACKGROUND,
    BRIDGE_CONTENT,
    FIXTURES,
    FakeMenuRequest,
    write_extension,
)
from extensions.extensions_from_support import Harness, write_marker


class PrivateHarness(Harness):
    def setUp(self):
        # The private profile's memory folder: a temporary one of the test's.
        runtime = tempfile.TemporaryDirectory()
        keep_directory(runtime)
        os.chmod(runtime.name, 0o700)
        self.runtime = patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime.name})
        self.runtime.start()
        self.addCleanup(self.runtime.stop)
        super().setUp()
        self.choose("private")

    def choose(self, mode):
        self.window.config.set("incognito_mode", mode)
        self.registry.settings_changed.emit()

    def private_window(self):
        window = self.window._open_window(PRIVATE_NAME)
        self.windows.append(window)
        self.assertEqual(window.profile_manager.current_profile_name, PRIVATE_NAME)
        return window

    def private_copies(self):
        return extension_copies.held(self.registry.private_profile)

    def memory(self):
        return incognito.memory_folder(self.window.config.config_dir)

    def starting(self, extension_id):
        """Watched while its background starts (once more if it has already
        started: the test needs it still starting)."""
        if not self.extensions.unsettled():
            self.extensions.watch_start(
                extensions_from.settle_name(PRIVATE_NAME),
                extension_id,
                self.registry.private_profile,
            )


class SettingsTests(PrivateHarness):
    def test_privacy_offers_it_with_the_private_profile_listing_all_profiles(self):
        from browser.extensions.extensions_from_dialog import ExtensionsFromDialog

        marker = self.install("global", write_marker(self.root / "marker"))
        work = self.install("Work", write_marker(self.root / "work", name="Worker"))
        self.choose("fresh")
        self.window._open_settings("privacy")
        dialog = self.window.settings_dialog
        self.wait(lambda: dialog.surface.ready)
        page = dialog.surface.page
        row = "document.getElementById('private_extensions')"
        self.wait(lambda: self.evaluate(page, f"{row}.hidden") is True)
        # Shown where the private profile is offered (private, or both).
        for mode in ("private", "both"):
            self.choose(mode)
            self.wait(lambda: self.evaluate(page, f"!{row}.hidden"), mode)
        self.assertIn(
            "Private profile: Bring in extensions from your profiles…",
            self.evaluate(page, f"{row}.textContent"),
        )
        self.evaluate(page, f"{row}.querySelector('button').click(); true")
        self.wait(lambda: self.window.findChildren(ExtensionsFromDialog))
        (picker,) = self.window.findChildren(ExtensionsFromDialog)
        self.assertEqual(picker.name, PRIVATE_NAME)
        # Every profile's extensions: the private profile has none of its own.
        self.assertEqual(set(picker.switches), {("global", marker), ("Work", work)})
        picker.switches[("global", marker)].setChecked(True)
        self.assertEqual(
            self.window.config.get("extensions_from"),
            {PRIVATE_NAME: [{"profile": "global", "id": marker}]},
        )
        picker.reject()

    def test_privacy_offers_it_only_when_a_profile_has_an_extension(self):
        # Round 21's second walk: offered with none anywhere, the switches
        # said only "Your profiles have no extensions yet".
        self.choose("both")
        self.window._open_settings("privacy")
        dialog = self.window.settings_dialog
        self.wait(lambda: dialog.surface.ready)
        page = dialog.surface.page
        row = "document.getElementById('private_extensions')"
        self.wait(lambda: dialog.state is not None)
        time.sleep(0.3)
        self.app.processEvents()
        self.assertIs(self.evaluate(page, f"{row}.hidden"), True)
        self.install("Work", write_marker(self.root / "work", name="Worker"))
        self.wait(lambda: self.evaluate(page, f"!{row}.hidden"), "never offered")


class PrivateTests(PrivateHarness):
    def setUp(self):
        super().setUp()
        self.marker = self.install("global", write_marker(self.root / "marker"))

    def test_its_first_tab_waits_for_what_you_brought_in(self):
        # Its engine profile is made with its first window and the copies
        # you brought in asked to load: its first page waits for them, so
        # their content scripts reach it (as a container's first tab does).
        extensions_from.choose(self.registry, PRIVATE_NAME, "global", self.marker, True)
        self.assertIsNone(self.registry.private_profile)
        window = self.private_window()
        self.assertTrue(extension_copies.loading(self.registry.private_profile))
        tab = window._new_tab(url=self.url + "?first", return_tab=True)
        self.assertTrue(tab.page().url().isEmpty())
        self.assertEqual(tab.url().toString(), self.url + "?first")
        self.wait(lambda: tab.title() == "Plain" and not tab.page().isLoading())
        self.wait(lambda: self.marked(tab), "the copy missed the first page")
        self.assertIn("?first", self.marked(tab))
        self.settled()

    def test_it_runs_its_own_copy_and_nothing_of_it_reaches_the_data_folder(self):
        source = Path(self.path("global", self.marker))
        files = sorted(p.relative_to(source) for p in source.rglob("*"))
        # Nothing brought in: no puzzle button, and nothing loaded.
        window = self.private_window()
        self.assertFalse(window._extensions_here())
        self.assertEqual(self.private_copies(), {})
        extensions_from.choose(self.registry, PRIVATE_NAME, "global", self.marker, True)
        self.wait(lambda: self.private_copies(), "no copy in the private profile")
        self.assertEqual(self.private_copies(), {self.marker: str(source)})
        self.wait(lambda: window._extensions_here(), "no puzzle button")
        self.settled()
        window._show_extensions_menu()
        menu = window.extensions_popup_menu
        (action,) = [a for a in menu.actions() if a.text() == "Marker"]
        self.assertEqual(action.property("steed_detail"), "from Global")
        labels = [a.text() for a in menu.actions()]
        self.assertNotIn("Browse Chrome Web Store", labels)
        menu.close()
        # Nothing can be installed there.
        self.assertFalse(self.extensions.installs(PRIVATE_NAME))
        self.assertFalse(window.extension_installer.add_path(self.root / "marker"))
        self.assertIn(
            "runs only extensions you bring into it",
            window.status_bar.currentMessage(),
        )
        # Its own data, kept in the private profile's memory folder.
        unique = f"private-only-{uuid4().hex}"
        tab = self.tab(window, self.url + "?" + unique)
        self.assertIn(unique, self.first(tab))
        self.assertEqual(
            self.extensions.folder(PRIVATE_NAME), self.registry._private_folder
        )
        needle = unique.encode()

        def holding(folder):
            found = []
            for path in folder.rglob("*"):
                try:
                    if path.is_file() and needle in path.read_bytes():
                        found.append(path)
                except OSError:
                    continue
            return found

        self.wait(lambda: holding(self.memory()), "not kept in memory")
        self.assertEqual(holding(self.window.config.config_dir), [])
        # The other profile's installed copy is only read.
        self.assertEqual(
            sorted(p.relative_to(source) for p in source.rglob("*")), files
        )

    def test_steeds_stand_ins_answer_it_there_but_for_bookmarks(self):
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
        for extension_id in (bridge, data):
            extensions_from.choose(
                self.registry, PRIVATE_NAME, "global", extension_id, True
            )
        window = self.private_window()
        self.wait(lambda: len(self.private_copies()) == 2)
        self.settled()
        bridges = self.extensions.bridges
        tab = self.tab(window, self.url)
        self.wait(lambda: bridges.tab_id(PRIVATE_NAME, bridge, tab) is not None)
        self.wait(lambda: len(bridges.menus(PRIVATE_NAME, bridge)) == 2)
        menu = QMenu()
        window._add_extension_menu_items(menu, tab, FakeMenuRequest())
        (item,) = [a for a in menu.actions() if not a.isSeparator()]
        self.assertEqual(item.text(), "Page item")
        item.trigger()
        self.wait(
            lambda: (
                self.evaluate(tab.page(), "document.documentElement.dataset.mark || ''")
                == "menu:page:"
            )
        )
        self.wait(lambda: bridges.badge(PRIVATE_NAME, bridge, tab).get("text") == "7")
        # Its history (kept in memory) yes; bookmarks no: its windows show
        # another profile's.
        page = window._new_tab(
            url=f"chrome-extension://{data}/page.html", return_tab=True
        )
        self.wait(lambda: page.title() == "Data" and not page.page().isLoading())

        def call(expression):
            self.evaluate(
                page.page(),
                "window.__done = ''; Promise.resolve().then(() => "
                f"{expression}).then((v) => {{ window.__done = 'ok'; }},"
                " (e) => { window.__done = 'error: ' + e.message; }); 1",
            )
            self.wait(lambda: self.evaluate(page.page(), "window.__done"))
            return self.evaluate(page.page(), "window.__done")

        self.assertEqual(call("chrome.history.search({text: ''})"), "ok")
        self.assertIn("no bookmarks of its own", call("chrome.bookmarks.getTree()"))


class OneNameTests(PrivateHarness):
    def test_bringing_in_has_one_name_everywhere(self):
        # Round 21's walk: four wordings for one thing.
        from PyQt6.QtWidgets import QMenu

        from browser.extensions.extensions_dialog import ExtensionsDialog
        from browser.extensions.extensions_from_dialog import ExtensionsFromDialog

        name = "Bring in extensions from your profiles…"
        marker = self.install("global", write_marker(self.root / "marker"))
        work = self.open_window("Work")
        menu = QMenu()
        work._fill_extensions_menu(menu)
        self.assertIn(name, [a.text() for a in menu.actions()])
        dialog = ExtensionsDialog(work)
        self.assertEqual(dialog.others.text(), name)
        dialog.deleteLater()
        extensions_from.choose(self.registry, PRIVATE_NAME, "global", marker, True)
        private = self.private_window()
        self.wait(lambda: self.private_copies(), "no copy in the private profile")
        self.settled()
        menu = QMenu()
        private._fill_extensions_menu(menu)
        self.assertIn(name, [a.text() for a in menu.actions()])
        dialog = ExtensionsDialog(private)
        self.assertEqual(dialog.others.text(), name)
        dialog.deleteLater()
        for window, profile in ((work, "Work"), (private, PRIVATE_NAME)):
            picker = ExtensionsFromDialog(window, profile)
            self.assertEqual(picker.windowTitle(), name.rstrip("…"))
            picker.reject()


class DefaultButtonTests(PrivateHarness):
    def test_close_is_the_main_button_of_its_manage_extensions(self):
        marker = self.install("global", write_marker(self.root / "marker"))
        extensions_from.choose(self.registry, PRIVATE_NAME, "global", marker, True)
        window = self.private_window()
        self.wait(lambda: self.private_copies(), "no copy in the private profile")
        self.settled()
        host = window._open_extensions()
        self.wait(lambda: host.isVisible() and host.surface.ready)
        main = (
            "[...document.querySelectorAll('button.primary')].map(b => b.textContent)"
        )
        self.wait(lambda: self.evaluate(host.surface.page, main), "no main button")
        self.assertEqual(self.evaluate(host.surface.page, main), ["Close"])
        self.assertTrue(host.source.buttons["Close"].isDefault())
        host.reject()


class IncognitoTests(PrivateHarness):
    def test_incognito_windows_never_run_any(self):
        marker = self.install("global", write_marker(self.root / "marker"))
        self.choose("both")
        extensions_from.choose(self.registry, PRIVATE_NAME, "global", marker, True)
        # Not even chosen for them in config.json by hand.
        extensions_from.choose(self.registry, SEARCH_NAME, "global", marker, True)
        config = self.window.config
        config.set(
            "extensions_from",
            {
                **config.get("extensions_from"),
                SEARCH_NAME: [{"profile": "global", "id": marker}],
            },
        )
        self.assertNotIn(SEARCH_NAME, extensions_from.choices(config))
        private = self.private_window()
        self.wait(lambda: self.private_copies(), "no copy in the private profile")
        self.settled()
        window = self.window._open_window(SEARCH_NAME)
        self.windows.append(window)
        tab = self.tab(window, self.url + "?incognito")
        engine = tab.page().profile()
        self.assertTrue(engine.isOffTheRecord())
        self.assertFalse(window._extensions_here())
        self.assertFalse(self.extensions.available(SEARCH_NAME))
        manager = engine.extensionManager()
        loaded = [i.id() for i in manager.extensions()] if manager else []
        self.assertNotIn(marker, loaded)
        time.sleep(0.5)
        self.app.processEvents()
        self.assertEqual(
            self.evaluate(tab.page(), "document.documentElement.dataset.first || ''"),
            "",
        )
        self.assertTrue(private._extensions_here())


class StartingTests(PrivateHarness):
    """Qt WebEngine 6.11 crashes when an engine profile goes while an
    extension's background is still starting."""

    def setUp(self):
        super().setUp()
        self.data = self.install("global", FIXTURES / "data")
        extensions_from.choose(self.registry, PRIVATE_NAME, "global", self.data, True)

    def test_forgetting_the_private_profile_waits_for_a_copy_still_starting(self):
        window = self.private_window()
        self.wait(lambda: self.private_copies(), "no copy in the private profile")
        engine = self.registry.private_profile
        window.close()
        self.wait(lambda: sip.isdeleted(window) or not window.isVisible())
        self.starting(self.data)
        self.assertEqual(self.extensions.unsettled(), ["Steed data test"])
        self.assertTrue(self.registry.forget_private_profile())
        self.assertIsNone(self.registry.private_profile)
        # Its engine profile stays while the copy starts, then goes.
        time.sleep(0.3)
        self.app.processEvents()
        if self.extensions.unsettled():
            self.assertFalse(sip.isdeleted(engine))
        self.settled()
        self.wait(lambda: sip.isdeleted(engine), "never let go of")
        # The next private profile brings it in again.
        self.private_window()
        self.wait(lambda: self.private_copies(), "not brought in again")
        self.settled()

    def test_steed_waits_for_a_copy_starting_there_before_it_quits(self):
        window = self.private_window()
        self.wait(lambda: self.private_copies(), "no copy in the private profile")
        window.close()
        self.wait(lambda: sip.isdeleted(window) or not window.isVisible())
        self.starting(self.data)
        self.assertEqual(self.extensions.unsettled(), ["Steed data test"])
        self.assertFalse(self.window.close())
        self.assertIn(
            "Finishing setting up Steed data test",
            self.window.status_bar.currentMessage(),
        )
        self.wait(lambda: not self.window.isVisible(), seconds=ext.SETTLE_LIMIT)
        self.assertEqual(self.extensions.settling, {})
