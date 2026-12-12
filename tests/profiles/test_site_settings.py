"""Per-site zoom, JavaScript, autoplay and pop-ups."""

import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, QUrl
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import webengine
from browser.profiles.site_settings import SiteSettings, site_key
from browser.window.browser_window import BrowserWindow

PAGE = b"<title>static</title><script>document.title = 'scripted'</script>"
# A page whose script comes from another host (localhost), as trackers do.
TRACKED = (
    b"<title>waiting</title><script>const s = document.createElement('script');"
    b"s.src = 'http://localhost:' + location.port + '/tracker.js';"
    b"s.onload = () => { document.title = 'tracked'; };"
    b"s.onerror = () => { document.title = 'blocked'; };"
    b"document.head.append(s);</script>"
)


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        body, kind = PAGE, "text/html"
        if self.path == "/tracked":
            body = TRACKED
        elif self.path == "/tracker.js":
            body, kind = b"window.tracker = true;", "text/javascript"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class StoreTests(unittest.TestCase):
    def test_a_frames_grant_lasts_until_its_time(self):
        from browser.profiles.site_settings import GRANT_SECONDS, storage_access

        self.assertEqual(GRANT_SECONDS, 30 * 24 * 3600)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "site_settings.json"
            store = SiteSettings(path)
            now = time.time()
            store.set("rp.example", "storage_access", {"idp.example": now + 10})
            self.assertEqual(
                store.get("rp.example")["storage_access"], {"idp.example": now + 10}
            )
            self.assertEqual(
                storage_access(store.sites), [("idp.example", "rp.example", now + 10)]
            )
            with patch("time.time", return_value=now + 11):
                self.assertEqual(store.get("rp.example")["storage_access"], {})
                self.assertEqual(storage_access(store.sites), [])
            for wrong in ({"idp.example": "soon"}, {"bad host!": now}):
                with self.assertRaises(ValueError):
                    store.set("rp.example", "storage_access", wrong)
            # One kept before grants ended (a list of sites) ends 30 days
            # after the file last changed.
            day = 24 * 3600
            path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "sites": {"rp.example": {"storage_access": ["idp.example"]}},
                    }
                )
            )
            os.utime(path, (now - 10 * day, now - 10 * day))
            until = SiteSettings(path).get("rp.example")["storage_access"][
                "idp.example"
            ]
            self.assertAlmostEqual(until, now + 20 * day, delta=5)
            os.utime(path, (now - 31 * day, now - 31 * day))
            self.assertEqual(SiteSettings(path).get("rp.example")["storage_access"], {})
            # Ended, a grant is gone from the store, and a site with nothing
            # else with it.
            self.assertEqual(SiteSettings(path).sites, {})

    def test_values_defaults_validation_and_persistence(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "site_settings.json"
            store = SiteSettings(path)
            self.assertEqual(store.get("a.org")["javascript"], "allow")
            store.set("a.org", "javascript", "block")
            store.set("a.org", "zoom", 1.25)
            for key, value in (("zoom", 9), ("zoom", True), ("popups", "maybe")):
                with self.assertRaises(ValueError):
                    store.set("a.org", key, value)
            with self.assertRaises(ValueError):
                store.set(None, "zoom", 1.1)
            again = SiteSettings(path)
            self.assertEqual(
                again.changed_keys("a.org"), {"javascript": "block", "zoom": 1.25}
            )
            # Back to the default removes it; an empty site disappears.
            again.set("a.org", "javascript", "allow")
            again.set("a.org", "zoom", 1.0)
            self.assertEqual(json.loads(path.read_text())["sites"], {})
            path.write_text(
                '{"version": 1, "sites": {"b.org": {"zoom": "x", "popups": "block"}}}'
            )
            self.assertEqual(
                SiteSettings(path).changed_keys("b.org"), {"popups": "block"}
            )
            path.write_text("not json")
            self.assertEqual(SiteSettings(path).sites, {})
            memory = SiteSettings(None)
            memory.set("c.org", "zoom", 1.5)
            self.assertEqual(memory.get("c.org")["zoom"], 1.5)

    def test_site_key(self):
        self.assertEqual(site_key(QUrl("https://Example.org/x")), "example.org")
        self.assertEqual(site_key("http://127.0.0.1:8000/"), "127.0.0.1")
        for url in ("steed:memory", "file:///tmp/a.html", "about:blank", ""):
            self.assertIsNone(site_key(url))


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = HTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.port = cls.server.server_port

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
        self.store = self.window._site_settings()

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def wait(self, predicate):
        end = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def open(self, host="127.0.0.1"):
        tab = self.window._new_tab(url=f"http://{host}:{self.port}/", return_tab=True)
        self.wait(
            lambda: not tab.page().isLoading() and tab.title() in ("static", "scripted")
        )
        return tab

    def test_blocking_javascript_applies_to_the_site_only(self):
        tab = self.open()
        self.assertEqual(tab.title(), "scripted")
        self.window._set_site_setting(tab, "127.0.0.1", "javascript", "block")
        self.wait(lambda: tab.title() == "static" and not tab.page().isLoading())
        other = self.open("localhost")
        self.assertEqual(other.title(), "scripted")
        settings = tab.page().settings()
        self.assertFalse(webengine.option(settings, "javascript"))
        self.window._clear_site_settings(tab, "127.0.0.1")
        self.wait(lambda: tab.title() == "scripted")

    def test_zoom_is_remembered_per_site(self):
        tab = self.open()
        self.window._switch_tab(self.window.tabs.index(tab))
        self.window._zoom(1)
        zoomed = tab.zoomFactor()
        self.assertGreater(zoomed, 1.0)
        self.assertEqual(self.store.get("127.0.0.1")["zoom"], round(zoomed, 3))
        second = self.open()
        self.wait(lambda: abs(second.zoomFactor() - zoomed) < 0.01)
        tab.setUrl(QUrl(f"http://localhost:{self.port}/"))
        self.wait(lambda: abs(tab.zoomFactor() - 1.0) < 0.01)
        # Resetting from another place updates open tabs of the site.
        self.store.set("127.0.0.1", "zoom", 1.0)
        self.wait(lambda: abs(second.zoomFactor() - 1.0) < 0.01)

    def test_autoplay_popups_and_the_menu(self):
        tab = self.open()
        self.window._switch_tab(self.window.tabs.index(tab))
        self.window._show_site_menu()
        menu = self.window.site_menu
        actions = {a.text(): a for a in menu.actions()}
        # The page's own server is plain http here: said first.
        self.assertEqual(menu.title(), "127.0.0.1")
        self.assertIn("Connection is not secure", actions)
        self.assertIn("Allow JavaScript", actions)
        self.assertTrue(actions["Allow pop-ups and new windows"].isChecked())
        self.assertFalse(actions["Reset settings for this site"].isEnabled())
        actions["Allow autoplay with sound"].setChecked(False)
        actions["Allow pop-ups and new windows"].setChecked(False)
        menu.close()
        self.wait(lambda: not tab.page().isLoading())
        settings = tab.page().settings()
        self.assertTrue(webengine.option(settings, "media_needs_gesture"))
        self.assertFalse(webengine.option(settings, "scripts_open_windows"))
        self.assertEqual(
            self.store.changed_keys("127.0.0.1"),
            {"autoplay": "block", "popups": "block"},
        )
        # Internal pages have no site menu.
        self.window._new_tab(url="steed:memory")
        self.window.site_menu = None
        self.window._show_site_menu()
        self.assertIsNone(self.window.site_menu)

    def test_the_site_menu_says_how_the_page_is_protected(self):
        # No sign that ad blocking or fingerprinting protection was at work
        # on the page (round 8, power).
        tab = self.open()
        self.window._switch_tab(self.window.tabs.index(tab))
        blocker = self.window.adblock
        page = tab.url().toString()
        blocker.page_started(page)
        for host in ("ads.example", "track.example"):
            blocker.note_blocked(host, page)
        self.window.config.update(
            {"adblock_enabled": True, "resist_fingerprinting": True}
        )

        def lines():
            self.window._show_site_menu()
            menu = self.window.site_menu
            menu.close()
            return [a.text() for a in menu.actions() if not a.isEnabled()]

        shown = lines()
        self.assertIn("2 ads and trackers blocked", shown)
        self.assertIn("Fingerprinting protection on", shown)
        self.window.config.update(
            {"adblock_exceptions": ["127.0.0.1"], "resist_fingerprinting": False}
        )
        shown = lines()
        self.assertIn("Ad blocking is off for this site", shown)
        self.assertNotIn("Fingerprinting protection on", shown)
        self.window.config.update({"adblock_enabled": False})
        self.assertIn("Ad blocking is off", lines())

    def test_the_site_menus_switch_turns_ad_blocking_off_for_the_site(self):
        # aboutamazon.com: "17 ads and trackers blocked", greyed, and no way
        # to let one site through short of turning blocking off everywhere.
        from browser.privacy.ad_blocker import FilterEngine

        self.window.config.update({"adblock_enabled": True, "adblock_exceptions": []})
        self.window.adblock.engine = FilterEngine(["||localhost^$third-party"])
        tab = self.window._new_tab(
            url=f"http://127.0.0.1:{self.port}/tracked", return_tab=True
        )
        self.wait(lambda: tab.title() == "blocked")
        self.window._switch_tab(self.window.tabs.index(tab))

        def switch():
            self.window._show_site_menu()
            menu = self.window.site_menu
            menu.close()
            return next(
                action
                for action in menu.actions()
                if action.text() == "Block ads and trackers here"
            )

        here = switch()
        self.assertTrue(here.isCheckable() and here.isEnabled() and here.isChecked())
        here.setChecked(False)
        # The site is left alone, with what its pages load from other hosts,
        # and the page loads again.
        self.assertEqual(self.window.config.get("adblock_exceptions"), ["127.0.0.1"])
        self.wait(lambda: tab.title() == "tracked")
        self.assertFalse(switch().isChecked())
        switch().setChecked(True)
        self.assertEqual(self.window.config.get("adblock_exceptions"), [])
        self.wait(lambda: tab.title() == "blocked")

    def test_the_site_menu_starts_with_a_header_block_of_its_status(self):
        # "Connection is secure" and "1 ad or tracker blocked" were greyed
        # rows that read as disabled (design review): they are a header block
        # at the top, each with its icon, at full strength, then the switches.
        from browser.surfaces.interface_mode import native

        if native():
            self.skipTest("plain menus show plain rows")
        tab = self.open()
        self.window._switch_tab(self.window.tabs.index(tab))
        blocker = self.window.adblock
        page = tab.url().toString()
        blocker.page_started(page)
        blocker.note_blocked("ads.example", page)
        self.window.config.update({"adblock_enabled": True})
        self.window._show_site_menu()
        popup = self.window._html_menu
        self.wait(lambda: popup.surface.ready)
        found = []

        def run(script):
            found.clear()
            popup.surface.page.runJavaScript(script, found.append)
            self.wait(lambda: found)
            return found[0]

        self.wait(lambda: run("document.querySelectorAll('.status-row').length") == 2)
        rows = run(
            "[...document.querySelectorAll('.status-row')].map(r => [r.querySelector('.label').textContent,"
            " r.dataset.tone || '', !!r.querySelector('svg.status-icon path'),"
            " getComputedStyle(r).opacity])"
        )
        self.assertEqual(
            rows,
            [
                ["Connection is not secure", "warn", True, "1"],
                ["1 ad or tracker blocked", "good", True, "1"],
            ],
        )
        # Before every row you can choose, none of them a disabled row.
        self.assertTrue(
            run(
                "(() => { const first = document.querySelector('nav button');"
                " return [...document.querySelectorAll('.status-row')].every(r =>"
                " r.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING); })()"
            )
        )
        self.assertFalse(
            run(
                "[...document.querySelectorAll('nav button:disabled .label')]"
                ".some(l => /Connection|blocked/.test(l.textContent))"
            )
        )
        popup.close()

    def test_no_item_of_the_site_menu_is_cut_off(self):
        from browser.surfaces.interface_mode import native

        if native():
            self.skipTest("plain menus size to their items")
        # A frame of a site with a long name allowed its cookies here too.
        self.window.config.set("block_third_party_cookies", True)
        self.store.set(
            "127.0.0.1", "storage_access", ["accounts.identity-provider.example.com"]
        )
        tab = self.open()
        self.window._switch_tab(self.window.tabs.index(tab))
        self.window._show_site_menu()
        popup = self.window._html_menu
        self.wait(lambda: popup.surface.ready)
        found = []

        def labels():
            found.clear()
            popup.surface.page.runJavaScript(
                "[...document.querySelectorAll('.label')]"
                ".map(l => [l.textContent, l.scrollWidth - l.clientWidth])",
                found.append,
            )
            self.wait(lambda: found)
            return found[0] or []

        self.wait(lambda: len(labels()) > 5)
        self.assertEqual([text for text, over in labels() if over > 0], [])
        self.assertIn("Forget site when tabs close", [text for text, _ in labels()])
        popup.close()

    def test_permissions_page_lists_and_resets_sites(self):
        from browser.profiles.site_permissions_ui import (
            SitePermissionsDialog,
            describe_site_settings,
        )

        self.store.set("a.example", "javascript", "block")
        self.store.set("a.example", "third_party_cookies", "allow")
        self.store.set("a.example", "zoom", 1.25)
        self.store.set("b.example", "popups", "block")
        # A frame's grant that ended while Steed ran lists nothing.
        self.store.sites["c.example"] = {"storage_access": {"x.example": 1.0}}
        self.assertEqual(
            describe_site_settings(self.store.sites["a.example"]),
            "JavaScript blocked · third-party cookies allowed · zoom 125%",
        )
        # A frame's grant says until when.
        from datetime import date

        from browser import i18n

        until = time.mktime((2031, 1, 11, 12, 0, 0, 0, 0, -1))
        self.assertEqual(
            describe_site_settings({"storage_access": {"idp.example": until}}),
            f"cookies allowed for idp.example until {i18n.date(date(2031, 1, 11))}",
        )
        tab = self.window._new_tab(url="steed:permissions", return_tab=True)
        self.wait(lambda: tab.workspace_controller is not None)
        dialog = tab.workspace_controller.source
        self.assertIsInstance(dialog, SitePermissionsDialog)
        sites = dialog.sites
        self.assertEqual(
            [sites.item(row, 0).text() for row in range(sites.rowCount())],
            ["a.example", "b.example"],
        )
        sites.selectRow(0)
        dialog.reset_site()
        self.assertNotIn("a.example", self.store.sites)
        self.assertEqual(sites.rowCount(), 1)

    def test_incognito_settings_stay_in_memory(self):
        registry = self.window.profile_manager.registry
        private = registry.site_settings("search")
        self.assertIsNone(private.path)
        private.set("127.0.0.1", "zoom", 1.5)
        self.assertFalse(
            any(Path(self.directory.name).rglob("site_settings.json"))
            and json.loads(
                next(Path(self.directory.name).rglob("site_settings.json")).read_text()
            )["sites"]
        )
        registry._create_search_profile()
        self.assertEqual(registry.site_settings("search").get("127.0.0.1")["zoom"], 1.0)


if __name__ == "__main__":
    unittest.main()
