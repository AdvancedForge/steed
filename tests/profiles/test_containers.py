"""Containers: tabs of one profile with their own sign-ins (temporary homes,
a local server and made-up cookies)."""

import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QUrl
from PyQt6.QtWidgets import QMenu
from qt_test_support import WAIT_SECONDS, application, keep_directory

import browser.tabs.tab_manager as tab_manager
from browser.profiles import containers
from browser.tabs.tab_manager import TabState, _parse_states
from browser.window.browser_window import BrowserWindow


class Pages(BaseHTTPRequestHandler):
    """/set?who=x sets a cookie (&domain=d: for the domain d and its
    subdomains); /echo shows the cookie sent back as its title."""

    def do_GET(self):
        parts = urlsplit(self.path)
        self.send_response(200)
        if parts.path == "/set":
            query = parse_qs(parts.query)
            who = query.get("who", ["nobody"])[0]
            domain = query.get("domain", [""])[0]
            self.send_header(
                "Set-Cookie",
                f"who={who}; Path=/" + (f"; Domain={domain}" if domain else ""),
            )
            title = "set " + who
        else:
            title = "cookie " + (self.headers.get("Cookie") or "none")
        body = f"<title>{title}</title><a id=out href='/echo'>out</a>".encode()
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class ContainerListTests(unittest.TestCase):
    """The list: names, colours and site rules, kept in the profile's folder."""

    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.config = SimpleNamespace(
            config_dir=root, profiles_dir=root / "profiles", get=lambda *a: None
        )
        (root / "profiles" / "work").mkdir(parents=True)
        self.parent = QObject()
        self.parent.config = self.config
        self.store = containers.Containers(self.parent)

    def fresh(self):
        return containers.Containers(self.parent)

    def test_a_profile_starts_with_firefoxs_four_and_saves_nothing_yet(self):
        names = [c["name"] for c in self.store.entries("work")]
        self.assertEqual(names, ["Personal", "Work", "Banking", "Shopping"])
        self.assertFalse(
            (self.config.profiles_dir / "work" / "containers.json").exists()
        )
        self.assertEqual(self.store.entries("search"), [])

    def test_create_rename_recolour_and_delete_are_kept(self):
        made = self.store.create("work", "  Client   A ", "#12AB34")
        self.assertEqual(made["name"], "Client A")
        self.assertEqual(made["color"], "#12ab34")  # Your own colour.
        self.assertTrue(self.store.rename("work", made["id"], "Client B"))
        self.assertTrue(self.store.recolor("work", made["id"], "purple"))
        self.assertFalse(self.store.recolor("work", made["id"], "not a colour"))
        self.assertFalse(self.store.rename("work", made["id"], "   "))
        again = self.fresh().get("work", made["id"])
        self.assertEqual((again["name"], again["color"]), ("Client B", "purple"))
        self.assertEqual(containers.color_hex("purple"), "#af51f5")
        self.assertEqual(containers.color_hex("#12ab34"), "#12ab34")
        with self.assertRaises(ValueError):
            self.store.create("work", "   ")
        self.assertTrue(self.store.delete("work", made["id"]))
        self.assertIsNone(self.fresh().get("work", made["id"]))

    def test_sites_always_open_in_their_container_with_subdomains(self):
        self.store.set_site_container("work", "www.Example.com", "banking")
        self.assertEqual(
            self.store.site_container("work", "mail.example.com"), "banking"
        )
        self.assertEqual(self.store.site_container("work", "example.com"), "banking")
        self.assertIsNone(self.store.site_container("work", "example.org"))
        self.assertEqual(self.store.sites("work", "banking"), ["example.com"])
        with self.assertRaises(ValueError):
            self.store.set_site_container("work", "a.example", "gone")
        # Deleting a container drops its rules.
        self.assertTrue(self.store.delete("work", "banking"))
        self.assertIsNone(self.fresh().site_container("work", "example.com"))

    def test_a_damaged_list_is_read_as_far_as_it_makes_sense(self):
        path = self.config.profiles_dir / "work" / "containers.json"
        path.write_text(
            '{"containers": [{"id": "a1", "name": "Kept", "color": "nope"},'
            ' {"id": "../x", "name": "Bad id"}, {"id": "a1", "name": "Twice"},'
            ' "junk"], "sites": {"x.example": "a1", "y.example": "missing"}}'
        )
        store = self.fresh()
        self.assertEqual(
            store.entries("work"), [{"id": "a1", "name": "Kept", "color": "grey"}]
        )
        self.assertEqual(store.site_container("work", "x.example"), "a1")
        self.assertIsNone(store.site_container("work", "y.example"))


class WindowHarness(unittest.TestCase):
    """A window on a temporary home, and a local server setting cookies."""

    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        self.window = BrowserWindow()
        self.window.show()
        self.windows = [self.window]
        self.registry = self.window.profile_manager.registry

    def tearDown(self):
        for window in reversed(self.windows + list(self.window._child_windows)):
            if not sip.isdeleted(window) and not window._closing:
                window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def wait(self, predicate, message="Timed out"):
        end = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail(message)

    def open(self, path, container=""):
        tab = self.window._new_tab(
            url=self.origin + path, return_tab=True, container=container
        )
        return tab

    def titled(self, tab, title):
        self.wait(lambda: tab.title() == title, f"{tab.title()!r} != {title!r}")


class ContainerTabTests(WindowHarness):
    def test_two_containers_are_signed_in_side_by_side(self):
        self.assertEqual(self.registry.containers.engines, {})  # None loaded.
        work = self.open("/set?who=work", "work")
        self.titled(work, "set work")
        personal = self.open("/set?who=personal", "personal")
        self.titled(personal, "set personal")
        plain = self.open("/set?who=profile")
        self.titled(plain, "set profile")
        # Only the containers tabs used were loaded.
        self.assertEqual(
            set(self.registry.containers.engines),
            {("global", "work"), ("global", "personal")},
        )
        self.assertIsNot(work.page().profile(), personal.page().profile())
        self.assertIs(
            plain.page().profile(), self.window.profile_manager.current_profile
        )
        for path, container, title in (
            ("/echo", "work", "cookie who=work"),
            ("/echo", "personal", "cookie who=personal"),
            ("/echo", "", "cookie who=profile"),
        ):
            self.titled(self.open(path, container), title)
        # The profile's history has them all: containers share it.
        visited = [e.url for e in self.registry.get_history("global").entries()]
        self.assertIn(self.origin + "/set?who=work", visited)
        self.assertIn(self.origin + "/set?who=personal", visited)

    def test_links_and_copies_stay_in_their_container(self):
        work = self.open("/set?who=work", "work")
        self.titled(work, "set work")
        for kind in ("tab", "background_tab", "dialog"):
            opened = work.new_window(kind)
            self.assertEqual(opened.container, "work", kind)
            self.assertIs(opened.page().profile(), work.page().profile(), kind)
        self.window._duplicate_tab(work)
        copy = self.window.tabs[self.window.tabs.index(work) + 1]
        self.assertEqual(copy.container, "work")
        self.titled(copy, "set work")
        again = self.window.duplicate_with_history(work)
        self.assertEqual(again.container, "work")
        other = work.new_window("window")
        self.windows.append(other.browser_window)
        self.assertEqual(other.container, "work")
        self.assertEqual(len(other.browser_window.tabs), 1)

    def test_steed_pages_gone_containers_and_incognito_use_none(self):
        settings = self.window._new_tab(
            url="steed:settings", return_tab=True, container="work"
        )
        self.assertEqual(settings.container, "")
        gone = self.open("/echo", "no-such-container")
        self.assertEqual(gone.container, "")
        self.assertIs(
            gone.page().profile(), self.window.profile_manager.current_profile
        )
        private = BrowserWindow(profile_name="search")
        self.windows.append(private)
        tab = private._new_tab(
            url=self.origin + "/echo", return_tab=True, container="work"
        )
        self.assertEqual(tab.container, "")
        self.assertIs(tab.page().profile(), private.profile_manager.search_profile)

    def test_a_containers_pages_ask_with_the_profiles_permissions(self):
        work = self.open("/echo", "work")
        own = self.registry.site_permission_context(
            self.window.profile_manager.current_profile
        )
        self.assertEqual(
            self.registry.site_permission_context(work.page().profile()), own
        )


class ContainerSessionTests(WindowHarness):
    """A tab's container comes back: after a restart, reopened, moved, saved."""

    def engine(self, key):
        return self.window.profile_manager.registry.containers.engines[("global", key)]

    def test_a_tabs_container_comes_back_after_a_restart(self):
        work = self.open("/echo?restart", "work")
        self.open("/echo?plain")
        self.window._switch_tab(self.window.tabs.index(work))
        self.window._save_current_tabs()
        self.window.quit_steed()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        tab_manager._OPEN.clear()
        getattr(tab_manager, "_AWAY_AT", {}).clear()
        self.window = BrowserWindow()
        self.window.show()
        self.windows = [self.window]
        by_url = {(t.pending_url or t.url()).toString(): t for t in self.window.tabs}
        back = by_url[self.origin + "/echo?restart"]
        self.assertEqual(back.container, "work")
        self.assertIs(back.page().profile(), self.engine("work"))
        self.assertEqual(by_url[self.origin + "/echo?plain"].container, "")

    def test_reopened_moved_and_saved_tabs_keep_their_container(self):
        window = self.window
        work = self.open("/echo?closed", "work")
        self.titled(work, "cookie none")
        window._close_tab_object(work)
        window._restore_closed_tab()
        reopened = window.tabs[window.current_tab_index]
        self.assertEqual(reopened.container, "work")
        self.assertIs(reopened.page().profile(), self.engine("work"))
        # Moved to a new window: there too, and in that window's session.
        moved = window._move_tab(reopened)
        self.windows.append(moved)
        self.assertEqual(moved.tabs[-1].container, "work")
        moved._save_current_tabs()
        self.assertEqual([s.container for s in moved.tab_manager.tab_states], ["work"])
        # A saved group reopens in its containers.
        personal = self.open("/echo?grouped", "personal")
        window._set_tab_group_existing(window.tabs.index(personal), "Trip")
        group = window.tab_manager.ensure_group("Trip")
        window.save_and_close_group(group.group_id)
        saved = window.tab_manager.saved_groups()[0]
        window.open_saved_group(saved["group_id"])
        again = window.tabs[-1]
        self.assertEqual(again.container, "personal")

    def test_a_workspace_switch_keeps_containers(self):
        window = self.window
        self.titled(self.open("/echo?space", "banking"), "cookie none")
        window._workspaces().create("Elsewhere")
        window.switch_workspace("Elsewhere")
        self.assertNotIn(
            self.origin + "/echo?space", [t.url().toString() for t in window.tabs]
        )
        window.switch_workspace("Main")
        back = [
            t
            for t in window.tabs
            if (t.pending_url or t.url()).toString() == self.origin + "/echo?space"
        ]
        self.assertEqual([t.container for t in back], ["banking"])

    def test_saved_sessions_keep_only_real_container_ids(self):
        states = _parse_states(
            [
                {"url": "https://a.example/", "title": "A", "container": "work"},
                {"url": "https://b.example/", "title": "B", "container": "../x"},
                {"url": "https://c.example/", "title": "C", "container": 7},
            ]
        )
        self.assertEqual([s.container for s in states], ["work", "", ""])
        self.assertEqual(TabState("u", "t").container, "")


class ContainerMarkTests(WindowHarness):
    """A tab shows its container's colour and name."""

    def record(self, tab):
        return self.window.tab_bar.records[self.window.tabs.index(tab)]

    def test_the_tab_strip_and_address_bar_show_the_container(self):
        window, store = self.window, self.registry.containers
        work = self.open("/echo", "work")
        self.assertEqual(
            (self.record(work)["container"], self.record(work)["container_color"]),
            ("Work", "#ff9f00"),
        )
        self.assertEqual(window.address_bar.container_shown, ("Work", "#ff9f00"))
        self.assertFalse(window.address_bar.container_btn.isHidden())
        plain = self.open("/echo")
        self.assertEqual(self.record(plain)["container"], "")
        self.assertEqual(window.address_bar.container_shown, ("", ""))
        self.assertTrue(window.address_bar.container_btn.isHidden())
        # Renamed and recoloured: every tab shows it at once.
        store.rename("global", "work", "Office")
        store.recolor("global", "work", "#123456")
        self.assertEqual(
            (self.record(work)["container"], self.record(work)["container_color"]),
            ("Office", "#123456"),
        )
        window._switch_tab(window.tabs.index(work))
        self.assertEqual(window.address_bar.container_shown[0], "Office")
        # The strip draws it: a line of its colour, its name said.
        surface = window.tab_bar.surface
        self.wait(lambda: surface.ready)

        def drawn():
            results = []
            surface.page.runJavaScript(
                "JSON.stringify([...document.querySelectorAll('.tab.contained')]"
                ".map(t => [t.dataset.container, "
                "getComputedStyle(t.querySelector('.container-line'))"
                ".backgroundColor, t.getAttribute('aria-description')]))",
                results.append,
            )
            self.wait(lambda: bool(results))
            return json.loads(results[0])

        self.wait(lambda: len(drawn()) == 1)
        name, color, description = drawn()[0]
        self.assertEqual((name, color), ("Office", "rgb(18, 52, 86)"))
        self.assertIn("In the Office container", description)

    def test_the_native_strip_says_it_in_the_tooltip(self):
        from browser.tabs.native_tab_strip import NativeTabStrip

        strip = NativeTabStrip()
        self.addCleanup(strip.deleteLater)
        strip.insert_tab(0, "Mail")
        strip.set_tab_container(0, "Work", "#ff9f00")
        strip.set_tab_container(0, "Bad", "red; x")  # Only real colours.
        self.assertEqual(strip.records[0]["container"], "")
        strip.set_tab_container(0, "Work", "#ff9f00")
        strip._publish()
        self.assertIn("in the Work container", strip.bar.tabToolTip(0))
        self.assertEqual(strip.bar.tabTextColor(0).name(), "#ff9f00")


class ContainerManagementTests(WindowHarness):
    """Make, rename, recolour and delete containers."""

    def test_the_box_takes_firefoxs_colours_or_your_own(self):
        from browser.profiles.containers_dialog import OWN, ContainerBox

        box = ContainerBox(self.window, "Trip", "#00aa11")
        self.addCleanup(box.deleteLater)
        self.assertEqual(box.color.currentData(), OWN)
        self.assertEqual(box.values(), ("Trip", "#00aa11"))
        box.own.setText("not a colour")
        self.assertEqual(box.values(), ("Trip", ""))
        box.color.setCurrentIndex(box.color.findData("red"))
        box.name.setText("  Two   words ")
        self.assertEqual(box.values(), ("Two words", "red"))

    def test_a_typed_colour_chooses_your_own_colour(self):
        # A colour typed in New container was ignored unless the list was
        # first set to "Your own colour" (power, round 18): typing one
        # chooses it; a colour picked from the list after that wins again.
        from PyQt6.QtTest import QTest

        from browser.profiles.containers_dialog import OWN, ContainerBox

        box = ContainerBox(self.window, "Clients")
        self.addCleanup(box.deleteLater)
        self.assertEqual(box.color.currentData(), "blue")
        QTest.keyClicks(box.own, "#336699")
        self.assertEqual(box.color.currentData(), OWN)
        self.assertEqual(box.values(), ("Clients", "#336699"))
        box.color.setCurrentIndex(box.color.findData("red"))
        self.assertEqual(box.values(), ("Clients", "red"))
        # Emptied, it chooses nothing of its own.
        box.own.clear()
        QTest.keyClicks(box.own, " ")
        self.assertEqual(box.values(), ("Clients", "red"))

    def test_the_tabs_menu_and_palette_offer_them_but_not_in_incognito(self):
        from browser.menus.command_palette import menu_commands

        names = [a.text() for a in self.window.containers_menu.actions()]
        self.assertIn("New container…", names)
        self.assertIn("Manage containers…", names)
        listed = [text for _, text, _ in menu_commands(self.window._layout_menus)]
        self.assertIn("Manage containers…", listed)
        private = BrowserWindow(profile_name="search")
        self.windows.append(private)
        self.assertFalse(private.containers_menu.menuAction().isVisible())

    def test_a_new_container_opens_a_tab_in_it(self):
        from browser.profiles import container_tabs

        with patch(
            "browser.profiles.containers_dialog.ask",
            return_value=("Clients", "#336699"),
        ):
            made = container_tabs.new_container(self.window)
        self.assertEqual((made["name"], made["color"]), ("Clients", "#336699"))
        tab = self.window.tabs[self.window.current_tab_index]
        self.assertEqual(tab.container, made["id"])

    def test_the_list_renames_recolours_and_forgets_sites(self):
        from browser.profiles.containers_dialog import ContainersDialog

        store = self.registry.containers
        store.set_site_container("global", "mail.example", "work")
        dialog = ContainersDialog(self.window)
        self.addCleanup(dialog.deleteLater)
        rows = [dialog.list.item(i).text() for i in range(dialog.list.count())]
        self.assertIn("Work (Orange; always opens mail.example)", rows)
        dialog.list.setCurrentRow(1)
        with patch(
            "browser.profiles.containers_dialog.ask", return_value=("Office", "#010203")
        ):
            dialog.perform("edit")
        self.assertEqual(
            store.get("global", "work"),
            {"id": "work", "name": "Office", "color": "#010203"},
        )
        dialog.perform("sites")
        self.assertIsNone(store.site_container("global", "mail.example"))
        self.assertIn("Office (#010203)", dialog.list.item(1).text())

    def test_deleting_one_closes_its_tabs_and_moves_its_data_aside(self):
        from browser.profiles import container_tabs

        store = self.registry.containers
        work = self.open("/set?who=work", "work")
        self.titled(work, "set work")
        self.open("/echo")
        folder = self.registry.containers.folder("global") / "containers" / "work"
        self.wait(lambda: folder.exists())
        results = []
        container_tabs.delete(self.window, "work", results.append)
        self.wait(lambda: results, "not deleted")
        self.assertEqual(results, [True])
        self.assertNotIn(work, self.window.tabs)
        self.assertIsNone(store.get("global", "work"))
        self.assertNotIn(("global", "work"), store.engines)
        # Moved aside; what the engine writes there afterwards on its own
        # threads (its cache index: the folder came back under load) goes
        # aside too, a moment later.
        self.wait(lambda: not folder.exists(), "its folder stayed")
        (folder / "cache" / "late").mkdir(parents=True)
        self.wait(lambda: not folder.exists(), "what came back stayed")
        trash = Path(self.directory.name) / ".custom_browser" / "deleted_profiles"
        self.assertTrue(
            any(p.name.startswith("global-container-work-") for p in trash.iterdir())
        )

    def test_deleting_the_containers_only_tab_keeps_the_window(self):
        from browser.profiles import container_tabs

        window = self.window
        work = self.open("/echo", "work")
        for tab in [t for t in window.tabs if t is not work]:
            window._close_tab(window.tabs.index(tab), remember=False)
        self.assertEqual(window.tabs, [work])
        results = []
        container_tabs.delete(window, "work", results.append)
        self.wait(lambda: results)
        self.assertEqual(results, [True])
        self.assertFalse(window._closing)
        self.assertEqual([t.container for t in window.tabs], [""])


def choose(menu, *path):
    """Trigger the row at path ("New tab in container", "Work") in menu."""
    for name in path[:-1]:
        menu = next(a.menu() for a in menu.actions() if a.text() == name)
    action = next(a for a in menu.actions() if a.text() == path[-1])
    action.trigger()


class OpenInContainerTests(WindowHarness):
    """A new tab or a link in a container: menus, the palette and a shortcut."""

    def shown_menus(self):
        shown = []
        patcher = patch.object(
            self.window,
            "_show_html_menu",
            side_effect=lambda menu, *a, **k: shown.append(menu),
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        return shown

    def front(self):
        return self.window.tabs[self.window.current_tab_index]

    def test_tabs_menu_palette_and_shortcut(self):
        from browser.menus.command_palette import menu_commands
        from browser.profiles import container_tabs

        window = self.window
        listed = [(path, text) for path, text, _ in menu_commands(window._layout_menus)]
        self.assertIn(("Tabs › Containers", "Work"), listed)
        self.assertIn(("Tabs › Containers", "New tab in container…"), listed)
        choose(window.containers_menu, "Banking")
        self.assertEqual(self.front().container, "banking")
        shortcut = next(
            a
            for _, text, a in menu_commands(window._layout_menus)
            if text == "New tab in container…"
        )
        self.assertEqual(shortcut.shortcut().toString(), "Ctrl+.")
        shown = self.shown_menus()
        shortcut.trigger()
        self.assertEqual(
            [a.text() for a in shown[-1].actions() if a.text()][:4],
            ["Personal", "Work", "Banking", "Shopping"],
        )
        choose(shown[-1], "Shopping")
        self.assertEqual(self.front().container, "shopping")
        # A new container made from the picker gets the tab.
        with patch(
            "browser.profiles.containers_dialog.ask", return_value=("Side job", "red")
        ):
            choose(container_tabs.pick(window), "New container…")
        self.assertEqual(
            window.profile_manager.registry.containers.get(
                "global", self.front().container
            )["name"],
            "Side job",
        )

    def test_the_tab_menu_opens_beside_and_reopens_in_another(self):
        window = self.window
        page = self.open("/echo?reopen")
        self.titled(page, "cookie none")
        shown = self.shown_menus()
        window._show_tab_menu(window.tabs.index(page), QPoint(0, 0))
        choose(shown[-1], "Containers", "New tab in container", "Banking")
        beside = window.tabs[window.tabs.index(page) + 1]
        self.assertEqual(beside.container, "banking")
        window._show_tab_menu(window.tabs.index(page), QPoint(0, 0))
        holder = next(a.menu() for a in shown[-1].actions() if a.text() == "Containers")
        reopen = next(
            a.menu() for a in holder.actions() if a.text() == "Reopen in container"
        )
        # Not in one yet: no "No container" row.
        self.assertNotIn("No container", [a.text() for a in reopen.actions()])
        choose(reopen, "Personal")
        self.assertNotIn(page, window.tabs)
        again = self.front()
        self.assertEqual(again.container, "personal")
        self.assertEqual(window._tab_url(again), self.origin + "/echo?reopen")
        # And back out of it from the address bar's label.
        from browser.profiles import container_tabs

        container_tabs.label_menu(window)
        choose(shown[-1], "Reopen in container", "No container")
        self.assertEqual(self.front().container, "")
        self.assertEqual(window._tab_url(self.front()), self.origin + "/echo?reopen")

    def test_a_link_opens_beside_in_a_container_and_the_page_stays_in_front(self):
        from browser.profiles import container_tabs

        window = self.window
        page = self.open("/echo?from")
        parent = QMenu()
        choices = container_tabs.link_menu(
            window, parent, page, QUrl(self.origin + "/echo?link")
        )
        choose(choices, "Work")
        self.assertIs(self.front(), page)
        opened = window.tabs[window.tabs.index(page) + 1]
        self.assertEqual(opened.container, "work")
        self.titled(opened, "cookie none")
        self.assertEqual(opened.url().toString(), self.origin + "/echo?link")
        self.assertIsNone(
            container_tabs.link_menu(window, QMenu(), page, QUrl("mailto:a@b.example"))
        )

    def test_incognito_offers_none(self):
        from browser.profiles import container_tabs

        private = BrowserWindow(profile_name="search")
        self.windows.append(private)
        menu = QMenu()
        container_tabs.add_tab_menu(private, menu, private.tabs[0], 0)
        self.assertEqual(menu.actions(), [])
        self.assertIsNone(container_tabs.pick(private))
        self.assertIsNone(
            container_tabs.link_menu(private, menu, private.tabs[0], QUrl(self.origin))
        )


class SiteRuleTests(WindowHarness):
    """Always open this site in a container."""

    def test_a_typed_site_opens_in_its_container_and_the_blank_tab_goes(self):
        window, store = self.window, self.registry.containers
        store.set_site_container("global", "127.0.0.1", "banking")
        blank = window._new_tab(url="about:blank", return_tab=True)
        window._navigate_tab_to_url(blank, self.origin + "/echo?typed")
        self.wait(
            lambda: any(
                t.container == "banking"
                and t.url().toString() == self.origin + "/echo?typed"
                for t in window.tabs
            ),
            "not opened in Banking",
        )
        self.wait(lambda: blank not in window.tabs, "the blank tab stayed")
        self.assertIn("always opens there", window.status_bar.currentMessage())

    def test_a_link_to_it_opens_beside_and_the_page_stays(self):
        window, store = self.window, self.registry.containers
        page = self.open("/echo?page")
        self.titled(page, "cookie none")
        store.set_site_container("global", "127.0.0.1", "work")
        page.page().runJavaScript("document.getElementById('out').click()")
        self.wait(
            lambda: any(t.container == "work" for t in window.tabs), "no Work tab"
        )
        self.assertIn(page, window.tabs)
        self.assertEqual(page.url().toString(), self.origin + "/echo?page")
        work = next(t for t in window.tabs if t.container == "work")
        self.assertEqual(window.tabs.index(work), window.tabs.index(page) + 1)
        # In its own container, its links stay where they are.
        self.titled(work, "cookie none")
        count = len(window.tabs)
        work.page().runJavaScript("document.getElementById('out').click()")
        self.wait(lambda: work.url().toString() == self.origin + "/echo")
        self.assertEqual(len(window.tabs), count)

    def test_the_site_menu_and_the_label_set_the_rule(self):
        from browser.profiles import container_tabs

        window, store = self.window, self.registry.containers
        page = self.open("/echo?menu")
        self.titled(page, "cookie none")
        menu = QMenu()
        rules = container_tabs.add_site_rules(window, menu, "127.0.0.1")
        self.assertEqual(
            [a.text() for a in rules.actions()][:3], ["No rule", "Personal", "Work"]
        )
        self.assertTrue(rules.actions()[0].isChecked())
        choose(rules, "Shopping")
        self.assertEqual(store.site_container("global", "127.0.0.1"), "shopping")
        choose(rules, "No rule")
        self.assertIsNone(store.site_container("global", "127.0.0.1"))
        # From the address bar's label, while the tab is in one.
        work = self.open("/echo?label", "work")
        self.titled(work, "cookie none")
        shown = []
        with patch.object(
            window, "_show_html_menu", side_effect=lambda m, *a, **k: shown.append(m)
        ):
            container_tabs.label_menu(window)
        choose(shown[-1], "Always open 127.0.0.1 in Work")
        self.assertEqual(store.site_container("global", "127.0.0.1"), "work")
        # The site menu offers it, beside Always open in profile.
        with patch.object(
            window, "_show_html_menu", side_effect=lambda m, *a, **k: shown.append(m)
        ):
            window._show_site_menu()
        names = [a.text() for a in shown[-1].actions()]
        self.assertIn("Always open in container", names)


class ContainerPolicyTests(WindowHarness):
    """What the ad blocker, user scripts, site settings, extensions and agents
    do in a container."""

    def test_the_ad_blocker_and_your_user_scripts_run_in_containers(self):
        work = self.open("/echo", "work")
        engine = work.page().profile()
        self.assertIsNotNone(getattr(engine, "adblock_interceptor", None))
        scripts = self.registry.user_scripts("global")
        scripts.save({"name": "Tint", "sites": "127.0.0.1", "css": "p{color:red}"})
        own = {
            s.name()
            for s in self.window.profile_manager.current_profile.scripts().toList()
        }
        inside = {s.name() for s in engine.scripts().toList()}
        tint = {name for name in own if name.startswith("steed-user")}
        self.assertTrue(tint)
        self.assertLessEqual(tint, inside)
        # Password and passkey capture too: the profile's vault serves them.
        self.assertIn("steed-password-capture", inside)
        self.assertIn("steed-passkeys", inside)

    def test_extensions_stay_with_the_profiles_own_tabs(self):
        work = self.open("/echo", "work")
        engine = work.page().profile()
        attached = [p for p, _ in self.registry.extensions.profiles.values()]
        self.assertNotIn(engine, attached)
        self.assertIsNone(getattr(engine, "steed_rules", None))

    def test_a_sites_third_party_cookie_choice_reaches_its_containers(self):
        from browser import webengine

        work = self.open("/echo", "work")
        engine = work.page().profile()
        calls = []
        with patch.object(
            webengine,
            "block_third_party_cookies",
            side_effect=lambda *a: calls.append(a),
        ):
            self.registry.site_settings("global").set(
                "example.com", "third_party_cookies", "allow"
            )
        self.assertIn(engine, [call[0] for call in calls])

    def test_container_tabs_are_not_handed_to_agents(self):
        from browser.agents.pages import live_tabs

        work = self.open("/echo", "work")
        plain = self.open("/echo")
        self.titled(plain, "cookie none")
        self.titled(work, "cookie none")
        self.assertFalse(live_tabs.is_website(work))
        self.assertTrue(live_tabs.is_website(plain))
        self.window._switch_tab(self.window.tabs.index(work))
        self.assertIsNone(self.window._give_tab_control())
        self.assertIn("not handed to agents", self.window.status_bar.currentMessage())


class ContainerClearingTests(WindowHarness):
    """Clear browsing data reaches the profile's containers."""

    def clear(self, since, kinds):
        said = []
        self.window.clear_browsing_data(since, kinds, said.append)
        self.wait(lambda: said, "never finished")
        return said[0]

    def test_clearing_cookies_signs_out_of_the_containers_too(self):
        work = self.open("/set?who=work", "work")
        self.titled(work, "set work")
        plain = self.open("/set?who=profile")
        self.titled(plain, "set profile")
        said = self.clear(0, ["cookies", "cache"])
        self.assertIn("(and in 1 container)", said)
        self.titled(self.open("/echo?after", "work"), "cookie none")
        self.titled(self.open("/echo?after"), "cookie none")

    def test_the_last_hour_clears_the_sites_visited_in_it(self):
        work = self.open("/set?who=work", "work")
        self.titled(work, "set work")
        # The profile's history (containers share it) says which sites.
        history = self.registry.get_history("global")
        self.wait(lambda: any("/set?who=work" in e.url for e in history.entries()))
        said = self.clear(time.time() - 3600, ["cookies"])
        self.assertIn("container", said)
        self.titled(self.open("/echo?hour", "work"), "cookie none")

    def test_clear_on_exit_signs_out_of_the_containers(self):
        from browser import webengine

        work = self.open("/set?who=work", "work")
        self.titled(work, "set work")
        engine = work.page().profile()
        self.window.config.set("clear_on_exit", ["cookies"])
        cleared = []
        store = webengine.cookie_store(engine)
        with patch.object(type(store), "deleteAllCookies", lambda s: cleared.append(s)):
            self.window._closing = True
            try:
                said = []
                self.window.clear_browsing_data(0, ["cookies"], said.append)
                self.wait(lambda: said)
            finally:
                self.window._closing = False
        self.assertIn(store, cleared)
        self.assertIn("(and in 1 container)", said[0])

    def test_containers_never_used_are_left_alone(self):
        said = self.clear(0, ["cookies"])
        self.assertNotIn("container", said)
        self.assertEqual(self.registry.containers.engines, {})


class ContainerSiteDataTests(WindowHarness):
    """Clear data for this site and Forget site reach the containers. The
    site is www.site.localhost (the engine finds every name under localhost
    here), its cookies set for the whole of site.localhost."""

    def setUp(self):
        super().setUp()
        self.site = f"http://www.site.localhost:{self.server.server_port}"
        self.said = []
        shown = self.window.status_bar.showMessage
        self.window.status_bar.showMessage = lambda text, *rest: (
            self.said.append(text),
            shown(text, *rest),
        )

    def visit(self, path, container=""):
        return self.window._new_tab(
            url=self.site + path, return_tab=True, container=container
        )

    def signed_in(self, who, container=""):
        tab = self.visit(f"/set?who={who}&domain=site.localhost", container)
        self.titled(tab, f"set {who}")
        return tab

    def test_clear_data_for_this_site_clears_it_in_every_container(self):
        self.signed_in("work", "work")
        self.signed_in("personal", "personal")
        self.signed_in("own")
        # Another site in Work keeps its cookie.
        self.titled(self.open("/set?who=other", "work"), "set other")
        self.window.clear_site_data("www.site.localhost", ask=False)
        self.wait(lambda: any(t.startswith("Cleared") for t in self.said))
        for container in ("work", "personal", ""):
            self.titled(self.visit("/echo?after", container), "cookie none")
        self.titled(self.open("/echo?after", "work"), "cookie who=other")
        cleared = next(t for t in self.said if t.startswith("Cleared"))
        self.assertIn("in 2 containers too", cleared)

    def forgotten(self, tab):
        """Close tab, its site set to be forgotten; wait for the clearing."""
        from browser.profiles import site_data

        self.window._site_settings().set("www.site.localhost", "forget", "forget")
        jobs, start = [], site_data.SiteDataJob.start

        def started(job):
            jobs.append(job)
            start(job)

        with patch.object(site_data.SiteDataJob, "start", started):
            self.window._close_tab(self.window.tabs.index(tab))
            self.wait(lambda: jobs and all(job.done for job in jobs))

    def test_forget_site_clears_each_container_when_its_last_tab_there_closes(self):
        work = self.signed_in("work", "work")
        personal = self.signed_in("personal", "personal")
        # Its tab in Work stays: Work stays signed in; Personal is signed out.
        self.forgotten(personal)
        self.assertIn(
            "Forgot site.localhost in Personal: its cookies and data there are "
            "cleared.",
            self.said,
        )
        self.titled(self.visit("/echo?personal", "personal"), "cookie none")
        self.titled(self.visit("/echo?work", "work"), "cookie who=work")
        # The last of its tabs in Work goes: Work forgets it too.
        for tab in [t for t in self.window.tabs if t.container and t is not work]:
            self.window._close_tab(self.window.tabs.index(tab))
        self.forgotten(work)
        self.titled(self.visit("/echo?after", "work"), "cookie none")

    def test_its_cookies_for_the_whole_domain_go_from_the_profiles_own_tabs(self):
        # The cookie list reads the store a moment after it changes (later
        # still in Memory saver): clearing at once doesn't depend on it.
        listed = patch.object(
            self.window.cookie_manager, "get_cookies_for_domain", return_value=[]
        )
        self.signed_in("own")
        with listed:
            self.window.clear_site_data("www.site.localhost", ask=False)
            self.wait(lambda: any(t.startswith("Cleared") for t in self.said))
        self.titled(self.visit("/echo?cleared"), "cookie none")
        tab = self.signed_in("again")
        for other in [t for t in self.window.tabs if t is not tab]:
            if "site.localhost" in other.url().host():
                self.window._close_tab(self.window.tabs.index(other))
        with listed:
            self.forgotten(tab)
        self.titled(self.visit("/echo?forgotten"), "cookie none")

    def test_the_last_hour_signs_out_of_the_sites_whole_domain_everywhere(self):
        # Clear browsing data for a range clears the sites visited in it:
        # their cookies set for the whole domain too, in the profile's own
        # tabs (whatever the cookie list has seen yet) and in containers.
        self.signed_in("work", "work")
        self.signed_in("own")
        history = self.registry.get_history("global")
        self.wait(lambda: any("who=own" in e.url for e in history.entries()))
        said = []
        with patch.object(
            self.window.cookie_manager, "get_cookies_for_domain", return_value=[]
        ):
            self.window.clear_browsing_data(
                time.time() - 3600, ["cookies"], said.append
            )
            self.wait(lambda: said, "never finished")
        self.assertIn("(and in 1 container)", said[0])
        self.titled(self.visit("/echo?own"), "cookie none")
        self.titled(self.visit("/echo?work", "work"), "cookie none")

    def test_a_closing_window_forgets_the_sites_cookies_in_its_containers(self):
        self.signed_in("work", "work")
        self.window._site_settings().set("www.site.localhost", "forget", "forget")
        tracked = self.registry.containers.tracked("global", "work")
        self.wait(lambda: tracked.get_cookies_for_domain("site.localhost"))
        # As the window closes, its tabs no longer count.
        self.window._site_left("www.site.localhost", closing=True, container="work")
        self.wait(lambda: not tracked.get_cookies_for_domain("site.localhost"))
        self.titled(self.visit("/echo?after", "work"), "cookie none")


class ContainerExtensionTests(WindowHarness):
    """Run extensions in container tabs too (off by default): each container
    in use runs its own copy of the profile's switched-on extensions."""

    def setUp(self):
        super().setUp()
        folder = Path(self.directory.name) / "extension"
        folder.mkdir()
        (folder / "manifest.json").write_text(
            json.dumps(
                {
                    "manifest_version": 3,
                    "name": "Marker",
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
        # Each copy keeps its own data: the first page it saw.
        (folder / "content.js").write_text(
            "chrome.storage.local.get('first').then(async (kept) => {"
            " if (!kept.first) await chrome.storage.local.set({first: location.href});"
            " const now = await chrome.storage.local.get('first');"
            " document.documentElement.dataset.first = now.first; });"
        )
        (folder / "popup.html").write_text("<title>Marker popup</title>")
        self.extensions = self.registry.extensions
        self.extension = self.extensions.install("global", folder)
        self.wait(lambda: self.entry() and self.entry()["enabled"])
        self.wait(lambda: not self.extensions.unsettled())

    def tearDown(self):
        self.window.config.set("container_extensions", False)
        # Closing waits for a copy still starting (as for the profile's).
        self.wait(lambda: not self.extensions.unsettled())
        super().tearDown()

    def entry(self):
        found = [e for e in self.extensions.installed("global")]
        return found[0] if found else None

    def first(self, tab):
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
            # Loaded before its copy was (a tab open before the setting).
            tab.reload()
        self.wait(read, "the extension never ran")
        return found[0]

    def choose(self, on):
        self.window.config.set("container_extensions", on)
        self.window.profile_manager.refresh_settings()

    def copies(self, key="work"):
        from browser.extensions import container_extensions

        engine = self.registry.containers.engines.get(("global", key))
        if engine is None:
            return {}
        return container_extensions.copies(self.registry, "global", engine)

    def test_off_by_default_then_each_container_runs_its_own_copy(self):
        own = self.open("/echo?own")
        self.titled(own, "cookie none")
        self.assertIn("/echo?own", self.first(own))
        work = self.open("/echo?work", "work")
        self.titled(work, "cookie none")
        self.assertEqual(self.copies(), {})
        # Manage containers has the switch (steed:config too).
        from browser.profiles.containers_dialog import ContainersDialog

        dialog = ContainersDialog(self.window)
        try:
            self.assertFalse(dialog.extensions.isChecked())
            dialog.extensions.setChecked(True)
        finally:
            dialog.deleteLater()
        self.assertTrue(self.window.config.get("container_extensions"))
        self.wait(lambda: self.copies(), "no copy in Work")
        self.assertEqual(list(self.copies()), [self.extension])
        # Watched while it starts, as the profile's own copy is.
        self.wait(lambda: not self.extensions.unsettled())
        work.reload()
        # Its own data: the first page it saw, not the profile's.
        self.assertIn("/echo?work", self.first(work))
        # A container opened afterwards gets one at once.
        personal = self.open("/echo?personal", "personal")
        self.assertIn("/echo?personal", self.first(personal))
        # Switched off in the profile: the containers let go of it too.
        self.extensions.set_enabled("global", self.extension, False)
        self.wait(lambda: not self.copies() and not self.copies("personal"))
        self.extensions.set_enabled("global", self.extension, True)
        self.wait(lambda: self.copies())
        self.wait(lambda: not self.extensions.unsettled())
        # And with the setting off.
        self.choose(False)
        self.wait(lambda: not self.copies() and not self.copies("personal"))
        self.choose(True)
        self.wait(lambda: self.copies() and self.copies("personal"))
        self.wait(lambda: not self.extensions.unsettled())
        # Installed again (here: narrowed to one site): the copies follow.
        going, changed = [], []
        self.extensions.before_uninstall.append(
            lambda name, extension_id: going.append(extension_id)
        )
        self.extensions.changed.connect(changed.append)
        self.extensions.set_sites("global", self.extension, ["127.0.0.1"])

        def reinstalled():
            # Gone, installed again (changed), and a copy of the one now
            # installed in Work; under load the profile's own may still be
            # between the two (no entry at all).
            entry = self.entry()
            return (
                going
                and changed
                and entry is not None
                and entry["enabled"]
                and self.copies() == {self.extension: entry["path"]}
            )

        self.wait(reinstalled, "the copy never followed the extension")
        self.wait(lambda: not self.extensions.unsettled())
        # Removed from the profile: its copies go first (its files go).
        self.extensions.remove("global", self.extension)
        self.wait(lambda: not self.copies() and not self.copies("personal"))
        self.wait(lambda: not self.extensions.installed("global"))

    def test_a_containers_first_tab_waits_for_its_copies(self):
        # Round 21 left: a container's first tab could load before the
        # container's copies of extensions were ready, so their content
        # scripts missed that page until it loaded again. It waits for them.
        from browser.extensions import extension_copies

        self.choose(True)
        work = self.open("/echo?work", "work")
        # The container's engine profile was just made and its copy asked to
        # load (the engine says when, later): the page isn't asked for yet,
        # and the tab shows its address meanwhile.
        self.assertTrue(extension_copies.loading(work.page().profile()))
        self.assertTrue(work.page().url().isEmpty())
        self.assertEqual(work.url().toString(), self.origin + "/echo?work")
        self.titled(work, "cookie none")
        found = []

        def ran():
            found.clear()
            work.page().runJavaScript(
                "document.documentElement.dataset.first || ''", found.append
            )
            end = time.monotonic() + 2
            while not found and time.monotonic() < end:
                self.app.processEvents()
            return bool(found and found[0])

        self.wait(ran, "the copy missed the container's first page")
        self.assertIn("/echo?work", found[0])
        self.wait(lambda: not self.extensions.unsettled())

    def test_a_container_without_extensions_loads_at_once(self):
        # Nothing to wait for (extensions in containers off, the default):
        # it goes to its page at once, as before.
        work = self.open("/echo?work", "work")
        self.assertIsNone(work.pending_url)
        self.assertEqual(work.page().url().toString(), self.origin + "/echo?work")
        self.titled(work, "cookie none")

    def test_its_popup_from_a_container_tab_is_that_containers_copy(self):
        self.choose(True)
        work = self.open("/echo?work", "work")
        self.titled(work, "cookie none")
        self.wait(lambda: self.copies())
        self.wait(lambda: not self.extensions.unsettled())
        self.window._switch_tab(self.window.tabs.index(work))
        popup = self.window.open_extension_popup(self.entry())
        try:
            self.assertIs(popup.page.profile(), work.page().profile())
        finally:
            popup.close()
        own = self.open("/echo?own")
        self.titled(own, "cookie none")
        self.window._switch_tab(self.window.tabs.index(own))
        popup = self.window.open_extension_popup(self.entry())
        try:
            self.assertIs(
                popup.page.profile(), self.window.profile_manager.current_profile
            )
        finally:
            popup.close()

    def test_a_container_waits_for_a_copy_still_starting(self):
        # Qt WebEngine 6.11 crashes when an engine profile goes while an
        # extension's background is still starting: a container isn't let
        # go of, and Steed doesn't close, until its copies have started.
        from browser.extensions import container_extensions

        self.choose(True)
        work = self.open("/echo?work", "work")
        self.titled(work, "cookie none")
        self.wait(lambda: self.copies())
        self.wait(lambda: not self.extensions.unsettled())
        engine = work.page().profile()
        self.window._close_tab(self.window.tabs.index(work))
        self.wait(lambda: not self.registry.containers.in_use("global", "work"))
        name = container_extensions.settle_name("global", "work")
        self.extensions.watch_start(name, self.extension, engine)
        self.assertEqual(self.extensions.unsettled(), ["Marker"])
        self.assertFalse(self.registry.containers.unload("global", "work"))
        self.assertIn(("global", "work"), self.registry.containers.engines)
        self.assertFalse(self.window.close())
        self.assertIn(
            "Finishing setting up Marker", self.window.status_bar.currentMessage()
        )
        # Started: it goes, and so does the window.
        self.wait(lambda: not self.window.isVisible())
        self.assertEqual(self.extensions.settling, {})


class CopiesWaitTests(unittest.TestCase):
    """A page waiting for an engine profile's copies of extensions
    (extension_copies.when_loaded) goes on once they have loaded, or after a
    while when one never says so; with none loading it doesn't wait."""

    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def test_it_waits_for_the_copies_but_not_for_ever(self):
        from browser.extensions import extension_copies

        engine = QObject()
        self.addCleanup(engine.deleteLater)
        went = []
        self.assertFalse(
            extension_copies.when_loaded(engine, lambda: went.append("none"))
        )
        engine.steed_loading = {"/a": "a"}
        self.assertTrue(
            extension_copies.when_loaded(
                engine, lambda: went.append("a"), wait_ms=60000
            )
        )
        extension_copies._all_loaded(engine)  # Still loading: it waits.
        self.assertEqual(went, [])
        engine.steed_loading.clear()
        extension_copies._all_loaded(engine)
        self.assertEqual(went, ["a"])
        # A copy that never says it loaded: the page goes on after a while.
        engine.steed_loading = {"/b": "b"}
        self.assertTrue(
            extension_copies.when_loaded(engine, lambda: went.append("b"), wait_ms=50)
        )
        end = time.monotonic() + WAIT_SECONDS
        while went == ["a"] and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertEqual(went, ["a", "b"])
        engine.steed_loading.clear()
        extension_copies._all_loaded(engine)  # Once only.
        self.assertEqual(went, ["a", "b"])


class ContainerLanguageTests(WindowHarness):
    """The Containers menu and the four defaults in the language Steed is
    shown in (Canadian French here)."""

    def setUp(self):
        from browser import i18n

        i18n.use("fr-CA")
        self.addCleanup(i18n.use, i18n.ENGLISH)
        super().setUp()

    def test_the_menu_and_the_defaults_are_in_french(self):
        menu = self.window.containers_menu
        self.assertEqual(menu.title(), "Conteneurs")
        names = [a.text() for a in menu.actions() if not a.isSeparator()]
        self.assertEqual(
            names,
            [
                "Nouvel onglet dans un conteneur…",
                "Personnel",
                "Travail",
                "Banque",
                "Magasinage",
                "Nouveau conteneur…",
                "Gérer les conteneurs…",
            ],
        )
