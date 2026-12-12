"""Regression checks using temporary profiles and local pages only."""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

import repo
from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, Qt, QUrl
from PyQt6.QtNetwork import QNetworkCookie
from PyQt6.QtTest import QSignalSpy, QTest
from PyQt6.QtWebEngineCore import QWebEngineFullScreenRequest
from PyQt6.QtWidgets import QDialog, QFileDialog
from qt_test_support import application, keep_directory

from browser import paths
from browser.config import Config
from browser.privacy.ad_blocker import FilterEngine
from browser.profiles.cookie_dialog import CookieDialog
from browser.profiles.cookie_manager import CookieInfo
from browser.profiles.cookie_sharing import cookie_site, delete_exact
from browser.settings.settings_dialog import SettingsDialog
from browser.surfaces.prompts import MessageBox as QMessageBox
from browser.tabs.tab_manager import TabManager, TabState
from browser.tabs.tab_strip import TabStrip
from browser.utils import load_json, sanitize_profile_name, save_json
from browser.webengine import Permission as QWebEnginePermission
from browser.window.browser_window import BrowserWindow
from main import configure_chromium_flags


class PersistenceTests(unittest.TestCase):
    def test_failed_write_preserves_previous_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tabs.json"
            save_json(path, [{"url": "https://example.org"}])
            previous = path.read_bytes()
            with patch(
                "browser.utils.json.dump", side_effect=ValueError("invalid data")
            ):
                with self.assertRaises(ValueError):
                    save_json(path, object())
            self.assertEqual(path.read_bytes(), previous)
            self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_config_updates_preserve_unknown_preferences(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch("pathlib.Path.home", return_value=Path(directory)):
                config = Config()
                config.update({"custom_preference": 42, "dark_mode": True})
                restored = Config()
                self.assertTrue(restored.dark_mode)
                self.assertEqual(restored.get("custom_preference"), 42)
                save_json(config.config_file, [])
                self.assertEqual(Config().default_profile, "global")

    def test_a_profile_named_default_and_a_search_home_page_stick(self):
        # Conversions from older defaults ran on every load: a default
        # profile named "default" became Global, and Google's or DuckDuckGo's
        # front page as home page became New Tab, so neither could be chosen.
        with tempfile.TemporaryDirectory() as directory:
            with patch("pathlib.Path.home", return_value=Path(directory)):
                config = Config()
                for home in ("https://www.google.com", "https://www.duckduckgo.com"):
                    config.update({"default_profile": "default", "home_page": home})
                    restored = Config()
                    self.assertEqual(restored.default_profile, "default")
                    self.assertEqual(restored.get("home_page"), home)

    def test_a_new_install_blocks_third_party_cookies(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch("pathlib.Path.home", return_value=Path(directory)):
                config = Config()
                self.assertIs(config.get("block_third_party_cookies"), True)
                # Steed from before, which never chose, keeps allowing them.
                save_json(config.config_file, {"dark_mode": True})
                self.assertIsNone(Config().get("block_third_party_cookies"))
                save_json(config.config_file, {"block_third_party_cookies": False})
                self.assertIs(Config().get("block_third_party_cookies"), False)

    def test_a_new_install_keeps_each_profiles_sign_ins_to_itself(self):
        sharing = (
            "global_cookie_sharing_mode",
            "global_cookie_sharing_apply_on_startup",
        )
        with tempfile.TemporaryDirectory() as directory:
            with patch("pathlib.Path.home", return_value=Path(directory)):
                config = Config()
                self.assertEqual([config.get(key) for key in sharing], ["off", False])
                config.set("dark_mode", True)  # The first write keeps them.
                self.assertEqual([Config().get(key) for key in sharing], ["off", False])
                # A config.json from before keeps its choices; a key it never
                # had keeps the earlier default.
                save_json(config.config_file, {"dark_mode": True})
                self.assertEqual(
                    [Config().get(key) for key in sharing], ["on_switch", True]
                )
                save_json(
                    config.config_file, {"global_cookie_sharing_mode": "all_profiles"}
                )
                self.assertEqual(Config().get(sharing[0]), "all_profiles")

    def test_tabs_round_trip_and_malformed_data(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = TabManager(Path(directory))
            states = [TabState("https://example.org", "Example", "Work")]
            manager.save_tabs(states)
            self.assertEqual(manager.get_saved_tabs(), states)
            save_json(manager.tabs_file, [None, {"url": "https://example.org"}])
            self.assertEqual(len(manager.get_saved_tabs()), 1)
            save_json(manager.tabs_file, {})
            self.assertEqual(manager.get_saved_tabs(), [])

    def test_invalid_json_uses_default(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.json"
            save_json(path, {"value": 1})
            with patch(
                "browser.utils.json.load",
                side_effect=json.JSONDecodeError("bad", "", 0),
            ):
                with self.assertLogs("browser.utils", level="WARNING"):
                    self.assertEqual(load_json(path, []), [])

    def test_profile_names_stay_inside_profile_directory(self):
        for name in (".", "..", "../other", "a/b", "a\\b"):
            safe_name = sanitize_profile_name(name)
            self.assertNotIn(safe_name, (".", ".."))
            self.assertNotIn("/", safe_name)
            self.assertNotIn("\\", safe_name)


class StartupTests(unittest.TestCase):
    def test_default_flags_do_not_force_opengl(self):
        with patch.dict(os.environ, {"QTWEBENGINE_CHROMIUM_FLAGS": ""}):
            configure_chromium_flags()
            flags = os.environ["QTWEBENGINE_CHROMIUM_FLAGS"]
            self.assertNotIn("--use-gl", flags)
            self.assertNotIn("--ignore-gpu-blocklist", flags)
            self.assertIn("WebRTCPipeWireCapturer", flags)

    def test_flags_preserve_user_options_and_merge_features(self):
        original = "--disable-gpu --enable-features=ExistingFeature"
        with patch.dict(os.environ, {"QTWEBENGINE_CHROMIUM_FLAGS": original}):
            configure_chromium_flags()
            first = os.environ["QTWEBENGINE_CHROMIUM_FLAGS"]
            configure_chromium_flags()
            self.assertEqual(os.environ["QTWEBENGINE_CHROMIUM_FLAGS"], first)
            self.assertIn("--disable-gpu", first)
            self.assertEqual(first.count("--enable-features="), 1)
            self.assertIn("ExistingFeature,WebRTCPipeWireCapturer", first)

    def test_thin_overlay_scrollbars_unless_turned_off(self):
        with patch.dict(os.environ, {"QTWEBENGINE_CHROMIUM_FLAGS": ""}):
            configure_chromium_flags()
            self.assertIn(
                "FluentOverlayScrollbar", os.environ["QTWEBENGINE_CHROMIUM_FLAGS"]
            )
        with patch.dict(os.environ, {"QTWEBENGINE_CHROMIUM_FLAGS": ""}):
            configure_chromium_flags(thin_scrollbars=False)
            flags = os.environ["QTWEBENGINE_CHROMIUM_FLAGS"]
            self.assertNotIn("FluentOverlayScrollbar", flags)
            self.assertIn("WebRTCPipeWireCapturer", flags)

    def test_one_scrollbar_style_for_steed_pages(self):
        web = paths.WEB
        root = (web / "root.css").read_text(encoding="utf-8")
        self.assertIn("::-webkit-scrollbar-thumb", root)
        self.assertIn("::-webkit-scrollbar-button { display: none", root)
        # scrollbar-width/-color make Chromium skip the shared rules (only the
        # tab strip hides its scrollbar on purpose).
        for sheet in web.glob("*.css"):
            if sheet.name == "tabs.css":
                continue
            text = sheet.read_text(encoding="utf-8")
            for name in ("scrollbar-width:", "scrollbar-color:"):
                self.assertNotIn(name, text, sheet.name)


class BrowserTests(unittest.TestCase):
    def test_menu_categories_keep_shortcuts_and_profile_controls(self):
        menus = {
            action.text(): action.menu() for action in self.window.menuBar().actions()
        }
        self.assertEqual(
            list(menus),
            ["Tools", "Profile", "Tabs", "View", "Bookmarks and history", "Agents"],
        )
        texts = [a.text() for a in menus["Bookmarks and history"].actions()]
        self.assertIn("Bookmark this page…", texts)
        self.assertIn("Manage bookmarks…", texts)
        self.assertIn(self.window.reload_action, menus["Tabs"].actions())
        self.assertIn(self.window.find_action, menus["View"].actions())
        self.assertIn(self.window.agent_sidebar_action, menus["Agents"].actions())
        # The file library is in Settings → Agents now (and the palette).
        self.assertIn(self.window.file_library_action, self.window.actions())
        profiles = menus["Profile"]
        self.assertIn(
            self.window.profile_shortcuts_menu.menuAction(), profiles.actions()
        )
        history = next(
            action
            for action in menus["Bookmarks and history"].actions()
            if action.text() == "Clear browsing history…"
        )
        from browser.surfaces.prompts import MessageBox

        asked = {}

        def answer(box):
            # Clear history, red, beside Cancel, which Enter presses.
            asked["buttons"] = [b.text() for b in box.buttons()]
            asked["default"] = box.defaultButton().text()
            next(b for b in box.buttons() if b.text() == "Clear history").click()
            return 0

        with patch.object(self.window.history, "clear") as clear:
            with patch.object(MessageBox, "exec", answer):
                history.trigger()
            clear.assert_called_once()
        self.assertIn("Clear history", asked["buttons"])
        self.assertEqual(asked["default"], "Cancel")

    def test_tab_group_menu_operates_on_current_tab(self):
        tabs = next(
            action.menu()
            for action in self.window.menuBar().actions()
            if action.text() == "Tabs"
        )
        groups = next(
            action.menu() for action in tabs.actions() if action.text() == "Tab groups"
        )
        actions = {action.text(): action for action in groups.actions()}
        # Its name (and colour) in the group box.
        with patch.object(self.window, "_ask_group", return_value=("Research", "")):
            actions["Set current tab group…"].trigger()
        current = self.window.tabs[self.window.current_tab_index]
        self.assertEqual(current.group, "Research")
        group = self.window.tab_manager.groups[current.group_id]
        groups.aboutToShow.emit()
        actions["Collapse / expand current group"].trigger()
        self.assertTrue(group.collapsed)
        # Folded away with the window's only tab: a new tab shows instead,
        # as in Chrome; choosing the grouped tab again opens its group.
        self.assertIsNot(self.window.tabs[self.window.current_tab_index], current)
        self.window._switch_tab(self.window.tabs.index(current))
        self.assertFalse(group.collapsed)
        actions["Remove current tab from group"].trigger()
        self.assertIsNone(current.group_id)
        groups.aboutToShow.emit()
        self.assertFalse(actions["Collapse / expand current group"].isEnabled())

    def test_task_permissions_menu_reports_storage_failure_without_crashing(self):
        with patch(
            "browser.agents.tasks.task_service.TaskService",
            side_effect=sqlite3.OperationalError("fixture unavailable"),
        ):
            tab = self.window._open_tasks()
        self.assertEqual(tab.workspace_name, "tasks")
        self.assertEqual(
            tab.workspace_controller.source.windowTitle(), "Page unavailable"
        )
        self.assertIsNone(self.window.profile_manager.registry._tasks)

    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.directories = []
        # A site icon: a red square.
        from PyQt6.QtCore import QBuffer, QIODevice
        from PyQt6.QtGui import QColor, QImage

        image = QImage(16, 16, QImage.Format.Format_ARGB32)
        image.fill(QColor("#e5484d"))
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        icon_png = bytes(buffer.data())
        owner = cls
        cls.lists_down = False  # The annoyances list's server answers with a page.

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/icon.png":
                    payload = icon_png
                    content_type = "image/png"
                elif self.path.startswith("/with-icon"):
                    payload = (
                        b'<html><head><title>With icon</title><link rel="icon"'
                        b' href="/icon.png"></head><body>Icon</body></html>'
                    )
                    content_type = "text/html"
                elif self.path.startswith("/wiki-search"):
                    # A site's search that found nothing (MediaWiki's mark).
                    payload = (
                        b"<html><head><title>Search results</title></head><body>"
                        b'<main><p class="mw-search-nonefound">There were no results'
                        b" matching the query.</p></main></body></html>"
                    )
                    content_type = "text/html"
                elif self.path == "/file":
                    payload = b"verified-download\n" * 4096
                    content_type = "application/octet-stream"
                elif self.path == "/advert.js":
                    payload = b"window.adLoaded = true;"
                    content_type = "text/javascript"
                elif self.path == "/filters":
                    payload = (
                        "[Adblock Plus 2.0]\n" + "||fixture-ads.example^\n" * 20
                    ).encode()
                    content_type = "text/plain"
                elif self.path == "/annoyances" and not owner.lists_down:
                    payload = (
                        "[Adblock Plus 2.0]\n! Title: Fixture annoyances\n"
                        + "||fixture-popup.example^\n" * 20
                    ).encode()
                    content_type = "text/plain"
                elif self.path == "/frames":
                    payload = (
                        '<html><body><div class="advert">Main ad</div>'
                        '<iframe id="child" src="/frame"></iframe>'
                        '<iframe id="inline" srcdoc="<div class=inline-ad>Inline ad</div>"></iframe>'
                        f'<iframe id="cross" src="http://localhost:{self.server.server_port}/frame"></iframe>'
                        "</body></html>"
                    ).encode()
                    content_type = "text/html"
                elif self.path == "/frame":
                    payload = b'<html><body><div class="frame-ad">Frame ad</div><iframe src="/nested"></iframe></body></html>'
                    content_type = "text/html"
                elif self.path == "/slow.png":
                    time.sleep(4)  # The page's last image, still on its way.
                    payload = icon_png
                    content_type = "image/png"
                elif self.path == "/slow-page":
                    payload = (
                        b'<html><body><div class="early-ad">Ad</div><p>Story</p>'
                        b'<img src="/slow.png"><script>setTimeout(() => {'
                        b" const ad = document.createElement('div');"
                        b" ad.className = 'late-ad'; ad.textContent = 'Late ad';"
                        b" document.body.append(ad); }, 4800)</script></body></html>"
                    )
                    content_type = "text/html"
                elif self.path == "/nested":
                    payload = b'<html><body><div class="nested-ad">Nested ad</div></body></html>'
                    content_type = "text/html"
                else:
                    payload = b'<html><head><title>Fixture</title></head><body><div class="advert">Ad</div><div>Content</div><script src="/advert.js"></script></body></html>'
                    content_type = "text/html"
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload)))
                if self.path == "/file":
                    self.send_header(
                        "Content-Disposition", 'attachment; filename="fixture.bin"'
                    )
                self.end_headers()
                try:
                    self.wfile.write(payload)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # A deliberately blocked/cancelled request closed it.

            def log_message(self, *args):
                pass

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.server_thread = threading.Thread(
            target=cls.server.serve_forever, daemon=True
        )
        cls.server_thread.start()
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.server_thread.join()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.directories.append(self.directory)
        keep_directory(self.directory)
        self.home_patch = patch(
            "pathlib.Path.home", return_value=Path(self.directory.name)
        )
        self.home_patch.start()
        config = Config()
        self.local_page = (repo.FIXTURES / "codec_test.html").as_uri()
        config.update(
            {
                "home_page": self.local_page,
                "new_tab_page": self.local_page,
                # These tests share Global's sign-ins, as Steed did before it
                # left that off for new installs.
                "global_cookie_sharing_mode": "on_switch",
                "global_cookie_sharing_apply_on_startup": True,
            }
        )
        self.window = BrowserWindow("default")

    def tearDown(self):
        if not self.window._closing:
            self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home_patch.stop()

    # Chromium warm-up plus the DevTools cookie snapshot costs several seconds
    # on a cold engine, so the default budget is generous on purpose.
    SNAPSHOT_TIMEOUT = 30

    # Budget for an assertion that must observe a complete engine round trip
    # while other windows from earlier tests are still shutting down.
    SNAPSHOT_ROUND_TRIP = 120

    def wait_for(self, predicate, timeout=None):
        deadline = time.monotonic() + (timeout or self.SNAPSHOT_TIMEOUT)
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out waiting for local Chromium fixture")

    def javascript(self, script):
        result = []
        self.window.tabs[self.window.current_tab_index].page().runJavaScript(
            script, result.append
        )
        self.wait_for(lambda: bool(result))
        return result[0]

    def test_closed_tab_restores_position_group_and_identity(self):
        window = self.window
        window._new_tab(self.local_page)
        window._set_tab_group_existing(1, "Work")
        identity = window.tabs[1].tab_id
        window._new_tab(self.local_page)
        window._close_tab(1)
        window._restore_closed_tab()
        self.assertEqual(window.tabs[1].tab_id, identity)
        self.assertEqual(window.tabs[1].group, "Work")
        self.assertEqual(window.current_tab_index, 1)
        self.assertFalse(window.restore_tab_action.isEnabled())

    def test_a_new_tab_closed_as_it_opened_is_not_kept_in_recently_closed(self):
        # Design review, 2026-12-02: Recently closed listed a blank "New Tab".
        window = self.window
        profile = window.profile_manager.current_profile_name
        tab = window._new_tab("steed:newtab", return_tab=True)
        self.wait_for(lambda: not tab.is_loading)
        window._close_tab(window.tabs.index(tab))
        self.assertFalse(window.closed_tabs.available(profile))
        self.assertFalse(window.restore_tab_action.isEnabled())
        # Something typed for it and it is kept, as a page it went to is.
        tab = window._new_tab("steed:newtab", return_tab=True)
        self.wait_for(lambda: not tab.is_loading)
        self.assertIs(window.tabs[window.current_tab_index], tab)
        window.address_bar.address_input.insert("half a thought")
        window._close_tab(window.tabs.index(tab))
        self.assertTrue(window.closed_tabs.available(profile))
        self.assertTrue(window.restore_tab_action.isEnabled())

    def test_an_unreachable_site_shows_a_warning_and_a_quiet_scheme(self):
        # Design review, 2026-12-02: on an unreachable domain the address bar
        # still showed https:// and a lock. A warning sign takes the lock's
        # place and the scheme is drawn quieter while the page is an error.
        window = self.window
        bar, field = window.address_bar, window.address_bar.address_input
        tab = window._new_tab(self.origin + "/with-icon", return_tab=True)
        self.wait_for(lambda: tab.title() == "With icon" and not tab.is_loading)
        self.assertEqual(bar.site_kind, "unlocked")
        gone = "http://127.0.0.1:1/nothing-here"
        tab.setUrl(QUrl(gone))
        self.wait_for(lambda: tab.url().toString() == gone and not tab.is_loading)
        self.wait_for(lambda: bar.site_kind == "warning")
        self.assertEqual(field.quiet_prefix, len("http://"))
        self.assertIn("couldn't load", bar.site_action.toolTip())
        # Drawn: the scheme in the quiet colour, the site in ink.
        field.clearFocus()
        field.show_start()
        image = field.grab().toImage()
        start = field.cursorRect().center().x()
        scheme = field.fontMetrics().horizontalAdvance("http://")

        def darkest(left, right):
            return min(
                image.pixelColor(x, y).lightness()
                for x in range(left, right)
                for y in range(image.height())
            )

        self.assertGreater(
            darkest(start + 1, start + scheme - 1),
            darkest(start + scheme + 2, start + scheme + 60) + 40,
        )
        # Another tab and back: still said; a page that loads puts it right.
        window._switch_tab(0)
        self.assertNotEqual(bar.site_kind, "warning")
        window._switch_tab(window.tabs.index(tab))
        self.assertEqual(bar.site_kind, "warning")
        tab.setUrl(QUrl(self.origin + "/with-icon"))
        self.wait_for(lambda: tab.title() == "With icon" and not tab.is_loading)
        self.assertEqual(bar.site_kind, "unlocked")
        self.assertEqual(field.quiet_prefix, 0)

    def test_a_keyword_search_that_finds_nothing_offers_the_web(self):
        # Everyday review, round 13: "w Sony WH-1000XM6" went to Wikipedia's
        # search, which found nothing and "corrected" it to car articles,
        # with no way on. A quiet bar offers the web search instead.
        window, bar = self.window, self.window.keyword_bar
        window.config.set(
            "search_keywords",
            {
                "wk": ["Local wiki", self.origin + "/wiki-search?search={q}"],
                "wf": ["Found wiki", self.origin + "/with-icon?search={q}"],
            },
        )
        # The web's search engine elsewhere than the site searched.
        engine = self.origin.replace("127.0.0.1", "localhost") + "/web?q="
        window.config.set("search_engine", engine)
        tab = window.tabs[window.current_tab_index]
        window._navigate_tab_to_url(tab, "wk Sony WH-1000XM6")
        self.wait_for(lambda: tab.url().path() == "/wiki-search" and not tab.is_loading)
        self.wait_for(lambda: not bar.isHidden())
        self.assertEqual(
            bar.label.text(), "Local wiki found no match for “Sony WH-1000XM6”."
        )
        # The page changing its own address in place (Wikipedia adds "&ns0=1"
        # once loaded) keeps it.
        self.javascript("history.replaceState(null, '', location.href + '&ns0=1'); 1")
        self.wait_for(lambda: tab.url().query().endswith("ns0=1"))
        self.assertFalse(bar.isHidden())
        # Another tab and back: it belongs to that page.
        window._new_tab(self.local_page)
        self.assertTrue(bar.isHidden())
        window._switch_tab(window.tabs.index(tab))
        self.assertFalse(bar.isHidden())
        bar.web.click()  # The web search, for the same words, in this tab.
        self.wait_for(lambda: tab.url().path() == "/web" and not tab.is_loading)
        self.assertEqual(tab.url().query(), "q=Sony WH-1000XM6")
        self.assertTrue(bar.isHidden())
        # A search that found something, or an address typed: no bar.
        window._navigate_tab_to_url(tab, "wf horse")
        self.wait_for(lambda: tab.url().path() == "/with-icon" and not tab.is_loading)
        window._navigate_tab_to_url(tab, self.origin + "/wiki-search?search=x")
        self.wait_for(lambda: tab.url().path() == "/wiki-search" and not tab.is_loading)
        self.wait_for(lambda: tab.title() == "Search results")
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            self.app.processEvents()
        self.assertTrue(bar.isHidden())

    def test_closed_tab_profile_isolation(self):
        self.window._new_tab(self.local_page)
        self.window._close_tab(1)
        self.window._switch_to_profile("search")
        self.window._restore_closed_tab()
        self.assertEqual(len(self.window.tabs), 1)
        self.window._switch_to_profile("default")
        self.window._restore_closed_tab()
        self.assertEqual(len(self.window.tabs), 2)

    def test_groups_rename_collapse_reorder_delete_and_restore(self):
        window = self.window
        window._new_tab(self.local_page)
        window._new_tab(self.local_page)
        window._set_tab_group_existing(1, "Work")
        window._set_tab_group_existing(2, "Work")
        group_id = window.tabs[1].group_id
        window.rename_group(group_id, "Renamed")
        window.toggle_group(group_id)
        # Folded away, every tab of it, as in Chrome.
        self.assertFalse(window.tab_bar.is_tab_visible(1))
        self.assertFalse(window.tab_bar.is_tab_visible(2))
        window.move_group(group_id)
        self.assertEqual(window.tabs[0].group_id, group_id)
        self.assertEqual(window.tabs[1].group_id, group_id)
        window._switch_to_profile("search")
        window._switch_to_profile("default")
        self.assertEqual(window.tabs[0].group, "Renamed")
        self.assertTrue(window.tab_manager.groups[group_id].collapsed)
        window.delete_group(group_id)
        self.assertTrue(all(tab.group_id is None for tab in window.tabs))
        self.assertTrue(all(window.tab_bar.is_tab_visible(i) for i in range(3)))

    def test_windows_share_profiles_until_last_owner_closes(self):
        second = BrowserWindow("default")
        profile = self.window.profile_manager.current_profile
        self.assertIs(second.profile_manager.current_profile, profile)
        second.close()
        self.assertFalse(sip.isdeleted(profile))
        self.window.close()
        self.assertTrue(sip.isdeleted(profile))

    def test_startup_sharing_flag_gates_all_profiles_mode(self):
        """The startup checkbox must also gate all-profiles sharing.

        Otherwise the preference looks functional while inheritance is applied
        anyway, which can overwrite local logins on every launch.
        """
        manager = self.window.profile_manager
        registry = manager.registry
        self.window.config.update(
            {
                "global_cookie_sharing_mode": "all_profiles",
                "global_cookie_sharing_apply_on_startup": False,
            }
        )
        manager.refresh_settings()
        self.assertFalse(registry.sharing_applies_to_all())
        self.assertEqual(registry.sharing.enabled, set())
        self.window.config.set("global_cookie_sharing_apply_on_startup", True)
        manager.refresh_settings()
        self.assertTrue(registry.sharing_applies_to_all())
        self.assertIn("default", registry.sharing.enabled)

    def test_adblock_settings_change_is_visible_to_request_path(self):
        service = self.window.adblock
        self.assertTrue(service.applies("https://fixture.example/page"))
        self.window.config.set("adblock_enabled", False)
        self.assertFalse(
            service.applies("https://fixture.example/page"),
            "config writes must invalidate the cached request-path state",
        )
        self.window.config.set("adblock_enabled", True)
        self.window.config.set("adblock_exceptions", ["fixture.example"])
        self.assertTrue(service.host_excluded("fixture.example"))
        self.assertTrue(service.host_excluded("www.fixture.example"))
        self.assertFalse(service.host_excluded("notfixture.example"))
        self.assertFalse(service.applies("https://fixture.example/page"))

    def test_closing_the_last_tab_closes_the_window(self):
        window = BrowserWindow()
        window.show()
        self.assertEqual(len(window.tabs), 1)
        window._close_tab(0)
        self.wait_for(lambda: sip.isdeleted(window) or window._closing)
        self.assertTrue(window._closing)
        # Other windows stay open.
        self.assertFalse(self.window._closing)

    def test_restoring_into_collapsed_group_expands_it_deliberately(self):
        window = self.window
        window._new_tab(self.local_page)
        window._new_tab(self.local_page)
        window._set_tab_group_existing(1, "Work")
        window._set_tab_group_existing(2, "Work")
        group_id = window.tabs[1].group_id
        window._close_tab(2)
        window.toggle_group(group_id)
        self.assertTrue(window.tab_manager.groups[group_id].collapsed)
        window._restore_closed_tab()
        self.assertFalse(
            window.tab_manager.groups[group_id].collapsed,
            "a restored tab must not stay hidden inside a collapsed group",
        )
        restored = next(t for t in window.tabs if t.group_id == group_id)
        self.assertTrue(window.tab_bar.is_tab_visible(window.tabs.index(restored)))

    def test_shutdown_confirms_active_downloads_only_for_last_window(self):
        """Closing must ask exactly when this window's close ends the downloads."""
        second = BrowserWindow()
        self.addCleanup(second.close)
        self.assertIs(
            second.download_manager,
            self.window.download_manager,
            "windows on one registry share download state",
        )
        with (
            patch.object(self.window.download_manager, "active", return_value=["key"]),
            patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.No
            ) as question,
        ):
            self.window.close()
        self.assertFalse(
            question.called,
            "another window keeps the shared downloads running, so nothing is cancelled",
        )
        # The last window closes every remaining owner, so it must ask; declining
        # leaves the window open and its downloads intact.
        with (
            patch.object(self.window.download_manager, "active", return_value=["key"]),
            patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.No
            ) as question,
        ):
            second.close()
        self.assertTrue(
            question.called, "the last window must ask before cancelling downloads"
        )
        self.assertFalse(second._closing, "declining must abort the close")

    def test_permission_and_picker_dialogs_open_after_the_engine_callback(self):
        """Asking inside the engine's callback hung the window on a blank dialog."""
        permission = Mock()
        permission.isValid.return_value = True
        request = Mock()
        with (
            patch.object(self.window, "_ask_permission", return_value=True) as asked,
            patch.object(self.window, "_pick_desktop_media") as picked,
            # The real copy is covered by test_permission_prompts.
            patch("browser.webengine.keep_permission", side_effect=lambda p: p),
        ):
            self.window._on_permission_requested(permission)
            self.window._on_desktop_media_requested(request)
            asked.assert_not_called()
            picked.assert_not_called()
            self.wait_for(lambda: permission.grant.called and picked.called)
        picked.assert_called_once_with(request)
        self.window._pending_desktop_request = None

    def test_overlapping_media_picker_declines_second_request(self):
        """A second request while the picker is open must be declined, not lost."""
        first = Mock()
        first.screensModel.return_value.rowCount.return_value = 0
        first.windowsModel.return_value.rowCount.return_value = 0
        second = Mock()

        def hold_dialog(dialog):
            dialog = getattr(dialog, "source", dialog)
            self.window._on_desktop_media_requested(second)
            dialog.reject()
            return QDialog.DialogCode.Rejected

        with patch.object(QDialog, "exec", hold_dialog):
            self.window._pick_desktop_media(first)
        second.cancel.assert_called_once()
        first.cancel.assert_called_once()
        self.assertIsNone(self.window._pending_desktop_request)

    def test_user_agent_applies_at_creation_and_clear_restores_default(self):
        manager = self.window.profile_manager
        original = manager.current_profile.httpUserAgent()
        self.assertNotIn("Chrome/122.0.0.0", original)
        self.window.config.set("user_agent_override", "Fixture-UA")
        manager.refresh_settings()
        manager.create_profile("ua-test")
        for profile in (
            manager.get_profile("ua-test"),
            manager.global_profile,
            manager.search_profile,
        ):
            self.assertEqual(profile.httpUserAgent(), "Fixture-UA")
        self.window.config.set("user_agent_override", "")
        manager.refresh_settings()
        self.assertEqual(manager.current_profile.httpUserAgent(), original)

    def test_native_global_cookies_and_local_override(self):
        manager = self.window.profile_manager
        sharing = manager.registry.sharing
        global_store = manager.global_profile.cookieStore()
        target_store = manager.current_profile.cookieStore()
        cookie = QNetworkCookie(b"test_session", b"shared")
        cookie.setDomain(".cookie-fixture.example")
        cookie.setPath("/")
        global_store.setCookie(cookie, QUrl("https://cookie-fixture.example"))
        self.wait_for(
            lambda: any(
                c.value() == b"shared" for c in sharing.observed["default"].values()
            )
        )
        cookie.setValue(b"independent")
        target_store.setCookie(cookie, QUrl("https://cookie-fixture.example"))
        self.wait_for(lambda: sharing.local("default", "cookie-fixture.example"))
        cookie.setValue(b"changed-global")
        global_store.setCookie(cookie, QUrl("https://cookie-fixture.example"))
        self.wait_for(
            lambda: any(
                c.value() == b"changed-global" for c in sharing.global_cookies.values()
            )
        )
        values = {
            bytes(c.value())
            for c in sharing.observed["default"].values()
            if cookie_site(c) == "cookie-fixture.example"
        }
        self.assertEqual(values, {b"independent"})

    def test_native_host_only_cookie_scope(self):
        sharing = self.window.profile_manager.registry.sharing
        cookie = QNetworkCookie(b"host_cookie", b"value")
        cookie.setPath("/")
        self.window.profile_manager.global_profile.cookieStore().setCookie(
            cookie, QUrl("https://host-fixture.example")
        )
        self.wait_for(
            lambda: any(
                bytes(c.name()) == b"host_cookie"
                for c in sharing.observed["default"].values()
            )
        )
        target = next(
            c
            for c in sharing.observed["default"].values()
            if bytes(c.name()) == b"host_cookie"
        )
        self.assertEqual(target.domain(), "host-fixture.example")

    def test_native_global_update_and_logout_delete_inherited_cookie(self):
        manager = self.window.profile_manager
        sharing = manager.registry.sharing
        cookie = QNetworkCookie(b"session", b"first")
        cookie.setDomain(".update-fixture.example")
        cookie.setPath("/")
        store = manager.global_profile.cookieStore()
        origin = QUrl("https://update-fixture.example")
        store.setCookie(cookie, origin)
        self.wait_for(
            lambda: any(
                bytes(c.value()) == b"first"
                for c in sharing.observed["default"].values()
            )
        )
        cookie.setValue(b"second")
        store.setCookie(cookie, origin)
        self.wait_for(
            lambda: any(
                bytes(c.value()) == b"second"
                for c in sharing.observed["default"].values()
            )
        )
        self.assertFalse(sharing.local("default", "update-fixture.example"))
        store.deleteCookie(cookie, origin)
        self.wait_for(lambda: not sharing.observed["default"])
        self.assertFalse(sharing.local("default", "update-fixture.example"))

    def test_inheritance_persists_and_global_loads_without_visible_tab(self):
        data = Path(self.directory.name) / "restart"
        data.mkdir()
        script = repo.TESTS / "profile_restart.py"
        for phase in ("write", "read"):
            result = subprocess.run(
                [sys.executable, str(script), "--data", str(data), "--phase", phase],
                capture_output=True,
                text=True,
                timeout=60,  # A busy machine starts the engine slowly.
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_sharing_off_keeps_a_profile_to_itself(self):
        manager = self.window.profile_manager
        sharing = manager.registry.sharing
        self.assertIn("default", sharing.enabled)
        self.window.config.set("global_cookie_sharing_mode", "off")
        manager.refresh_settings()
        self.assertEqual(sharing.enabled, set())
        self.window._switch_to_profile("global")
        self.window._switch_to_profile("default")
        self.assertEqual(sharing.enabled, set())
        cookie = QNetworkCookie(b"kept", b"global")
        cookie.setDomain(".off-fixture.example")
        cookie.setPath("/")
        manager.global_profile.cookieStore().setCookie(
            cookie, QUrl("https://off-fixture.example")
        )
        self.wait_for(lambda: sharing.global_cookies)
        self.assertEqual(sharing.states["default"]["inherited"], {})

    def test_startup_sharing_can_be_disabled(self):
        self.window.close()
        Config().set("global_cookie_sharing_apply_on_startup", False)
        self.window = BrowserWindow()
        sharing = self.window.profile_manager.registry.sharing
        self.assertEqual(sharing.enabled, set())
        self.window._switch_to_profile("default")
        self.assertIn("default", sharing.enabled)

    def test_cookie_viewer_filtered_selection_targets_displayed_cookie(self):
        manager = self.window.cookie_manager
        first = QNetworkCookie(b"first", b"1")
        first.setDomain(".first.example")
        second = QNetworkCookie(b"second", b"2")
        second.setDomain(".second.example")
        manager.cookies = [CookieInfo(first), CookieInfo(second)]
        dialog = CookieDialog(manager, self.window)
        dialog.filter_input.setText("second")
        dialog.table.selectRow(0)
        with (
            patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
            ),
            patch.object(manager, "delete_cookie") as delete,
        ):
            dialog.delete_selected()
        self.assertEqual(delete.call_args.args[0].name, "second")
        dialog.accept()

    def test_cookie_enumeration_preserves_identical_rows_but_clears_changed_targets(
        self,
    ):
        manager = self.window.cookie_manager
        cookie = QNetworkCookie(b"stable", b"first")
        cookie.setDomain(".row-fixture.example")
        manager.cookies = [CookieInfo(cookie)]
        dialog = CookieDialog(manager, self.window)
        dialog.table.selectRow(0)
        item = dialog.table.item(0, 0)
        dialog.update_cookies([CookieInfo(QNetworkCookie(cookie))])
        self.assertIs(dialog.table.item(0, 0), item)
        self.assertTrue(dialog.table.selectedItems())
        replacement = QNetworkCookie(cookie)
        replacement.setValue(b"changed")
        dialog.update_cookies([CookieInfo(replacement)])
        self.assertFalse(dialog.table.selectedItems())
        self.assertEqual(dialog.table.item(0, 2).text(), "changed")
        dialog.accept()

    def test_exact_cookie_deletion_preserves_same_name_on_other_path(self):
        manager = self.window.cookie_manager
        store = manager.cookie_store
        root = QNetworkCookie(b"same_name", b"root")
        root.setDomain(".paths-fixture.example")
        root.setPath("/")
        nested = QNetworkCookie(root)
        nested.setPath("/nested")
        nested.setValue(b"nested")
        # Mirror the store's own signals instead of CookieManager: the manager
        # re-reads through the private DevTools adapter, whose enumeration costs
        # seconds, and this test covers exact-path deletion rather than that
        # adapter. Qt's signals are authoritative for cookies written here.
        seen = {}

        def record(cookie):
            seen[(bytes(cookie.name()), cookie.domain(), cookie.path())] = bytes(
                cookie.value()
            )

        def forget(cookie):
            seen.pop((bytes(cookie.name()), cookie.domain(), cookie.path()), None)

        store.cookieAdded.connect(record)
        store.cookieRemoved.connect(forget)

        def nested_paths():
            return {path for (name, _, path) in seen if name == b"same_name"}

        try:
            store.setCookie(root, QUrl("http://paths-fixture.example"))
            store.setCookie(nested, QUrl("http://paths-fixture.example/nested"))
            self.wait_for(lambda: nested_paths() == {"/", "/nested"})
            self.window.profile_manager.protect_cookie_deletion([nested])
            delete_exact(store, nested)
            self.wait_for(lambda: nested_paths() == {"/"})
            self.assertEqual(
                seen[(b"same_name", ".paths-fixture.example", "/")],
                b"root",
                "deleting /nested must not remove the same name on /",
            )
        finally:
            # Disconnect while the store is still alive; tearDown deletes the
            # profile afterwards, so a deferred disconnect would touch freed
            # engine objects.
            store.cookieAdded.disconnect(record)
            store.cookieRemoved.disconnect(forget)

    def test_real_download_completes_and_empty_save_cancels(self):
        destination = Path(self.directory.name) / "fixture.bin"
        page = self.window.tabs[0].page()
        # Asking where to save is a setting (off: straight to Downloads).
        self.window.config.set("ask_download_location", True)
        with patch.object(
            QFileDialog, "getSaveFileName", return_value=(str(destination), "")
        ):
            page.download(QUrl(self.origin + "/file"))
            self.wait_for(lambda: bool(self.window.download_manager.records))
            self.wait_for(
                lambda: any(
                    r.state == "DownloadCompleted"
                    for r in self.window.download_manager.records.values()
                )
            )
        self.assertEqual(destination.read_bytes(), b"verified-download\n" * 4096)
        with patch.object(
            QFileDialog, "getSaveFileName", return_value=("", "")
        ) as picker:
            page.download(QUrl(self.origin + "/file"))
            self.wait_for(lambda: picker.called)
            self.wait_for(lambda: not self.window.download_manager.active())

    def test_actual_request_filter_and_cosmetic_hiding(self):
        self.window.adblock.engine = FilterEngine(
            ["/advert.js$script", "127.0.0.1##.advert"]
        )
        loaded = []
        self.window.tabs[0].loadFinished.connect(loaded.append)
        self.window.tabs[0].setUrl(QUrl(self.origin + "/index"))
        self.wait_for(lambda: any(loaded) and self.window.adblock.count > 0)
        self.wait_for(
            lambda: (
                self.javascript(
                    "getComputedStyle(document.querySelector('.advert')).display"
                )
                == "none"
            )
        )
        self.assertFalse(self.javascript("window.adLoaded === true"))
        self.window.config.set("adblock_exceptions", ["127.0.0.1"])
        loaded.clear()
        self.window.tabs[0].reload()
        self.wait_for(lambda: bool(loaded))
        self.assertTrue(self.javascript("window.adLoaded === true"))

    def test_new_lists_hide_what_they_cover_on_pages_already_open(self):
        # BBC's "Subscribe now" bar, which the annoyances list hides, went
        # only after a reload once the list was turned on (everyday review,
        # round 10): pages already open hide what the new rules cover.
        from browser.privacy.ad_blocker import FilterEngine as Engine

        service = self.window.adblock
        service.engine = Engine(["/nothing-here.js$script"])
        tab = self.window.tabs[0]
        loaded = []
        tab.loadFinished.connect(loaded.append)
        tab.setUrl(QUrl(self.origin + "/index"))
        self.wait_for(lambda: any(loaded))
        shown = "getComputedStyle(document.querySelector('.advert')).display"
        # Past the second look a page gets once it has loaded.
        from browser.window.browser_window import COSMETIC_AGAIN_MS

        QTest.qWait(COSMETIC_AGAIN_MS + 800)
        self.assertNotEqual(self.javascript(shown), "none")
        rules = ["127.0.0.1##.advert"]
        service.install(Engine(rules), rules, {})
        self.wait_for(lambda: self.javascript(shown) == "none")
        self.assertEqual(len(loaded), 1)  # Without a reload.

    def test_cosmetic_hiding_comes_before_the_load_ends_and_after_it(self):
        self.window.adblock.engine = FilterEngine(["##.early-ad", "##.late-ad"])
        tab = self.window.tabs[0]
        loaded = []
        tab.loadFinished.connect(loaded.append)
        tab.setUrl(QUrl(self.origin + "/slow-page"))
        shown = "getComputedStyle(document.querySelector('.{}')).display"
        # Hidden while the page's last image is still loading.
        self.wait_for(lambda: self.javascript(shown.format("early-ad")) == "none")
        self.assertFalse(loaded)
        # An ad the page adds once it has loaded is hidden too.
        self.wait_for(lambda: any(loaded))
        self.wait_for(lambda: self.javascript("!!document.querySelector('.late-ad')"))
        self.wait_for(lambda: self.javascript(shown.format("late-ad")) == "none")

    def load_frame_fixture(self):
        self.window.adblock.engine = FilterEngine(
            [
                "127.0.0.1##.advert",
                "##.frame-ad",
                "##.nested-ad",
                "##.inline-ad",
            ]
        )
        loaded = []
        self.window.tabs[0].loadFinished.connect(loaded.append)
        self.window.tabs[0].setUrl(QUrl(self.origin + "/frames"))
        self.wait_for(lambda: any(loaded))

    def test_cosmetic_hiding_applies_to_nested_and_srcdoc_frames(self):
        self.load_frame_fixture()
        script = """(() => {
            const child = document.querySelector('#child').contentDocument;
            const nested = child?.querySelector('iframe')?.contentDocument;
            const inline = document.querySelector('#inline').contentDocument;
            if (!nested || !inline) return [];
            const display = (doc, selector) => doc.defaultView.getComputedStyle(doc.querySelector(selector)).display;
            return [display(document, '.advert'), display(child, '.frame-ad'),
                    display(nested, '.nested-ad'), display(inline, '.inline-ad')];
        })();"""
        self.wait_for(lambda: self.javascript(script) == ["none"] * 4)
        self.assertTrue(
            self.javascript("document.querySelector('#cross').contentDocument === null")
        )
        # Generic rules discovered in a child belong to that document only.
        parent_css = self.javascript(
            "document.getElementById('__custom_browser_adblock').textContent"
        )
        self.assertNotIn(".frame-ad", parent_css)
        self.assertNotIn(".nested-ad", parent_css)

    def test_cosmetic_frame_exception_takes_effect_after_reload(self):
        self.load_frame_fixture()
        self.wait_for(
            lambda: self.javascript(
                "document.querySelector('#child').contentDocument.getElementById('__custom_browser_adblock') !== null"
            )
        )
        self.window.config.set("adblock_exceptions", ["127.0.0.1"])
        loaded = []
        self.window.tabs[0].loadFinished.connect(loaded.append)
        self.window.tabs[0].reload()
        self.wait_for(lambda: any(loaded))
        self.assertEqual(
            self.javascript("""(() => {
                const child = document.querySelector('#child').contentDocument;
                const nested = child.querySelector('iframe').contentDocument;
                return [document, child, nested].map(doc => doc.getElementById('__custom_browser_adblock') === null);
            })();"""),
            [True, True, True],
        )
        self.assertNotEqual(
            self.javascript("""(() => {
                const child = document.querySelector('#child').contentDocument;
                return child.defaultView.getComputedStyle(child.querySelector('.frame-ad')).display;
            })();"""),
            "none",
        )

    def test_filter_list_update_compiles_in_worker(self):
        service = self.window.adblock
        with patch("browser.privacy.ad_blocker.SOURCES", (self.origin + "/filters",)):
            service.update()
            self.wait_for(lambda: not service.updating)
        self.assertTrue(
            service.engine.blocked(
                "https://fixture-ads.example/ad", "https://example.org", "script"
            )
        )
        self.assertTrue(service.cache.exists())

    def test_the_annoyances_list_is_optional_and_a_failed_download_keeps_it(self):
        from browser.privacy.ad_blocker import extra_sources
        from browser.utils import load_json

        service = self.window.adblock
        config = self.window.config
        popup = (
            "https://fixture-popup.example/offer.js",
            "https://example.org",
            "script",
        )
        ad = ("https://fixture-ads.example/ad", "https://example.org", "script")

        def settled():
            self.wait_for(lambda: not service.updating and not service.compiling)

        self.addCleanup(setattr, type(self), "lists_down", False)
        with (
            patch("browser.privacy.ad_blocker.SOURCES", (self.origin + "/filters",)),
            patch("browser.privacy.ad_blocker.ANNOYANCES", self.origin + "/annoyances"),
        ):
            # Off by default: with uBlock Origin's lists off too, the update
            # fetches EasyList and EasyPrivacy alone.
            config.set("adblock_ublock", False)
            self.assertEqual(extra_sources(config), [])
            service.update()
            settled()
            self.assertTrue(service.engine.blocked(*ad))
            self.assertFalse(service.engine.blocked(*popup))
            # Turning it on downloads it with the others.
            config.set("adblock_annoyances", True)
            service.lists_changed()
            settled()
            self.assertTrue(service.engine.blocked(*popup))
            self.assertTrue(service.engine.blocked(*ad))
            # A failed download keeps its last working rules, and says so.
            type(self).lists_down = True
            service.update()
            settled()
            self.assertTrue(service.engine.blocked(*popup))
            self.assertTrue(service.engine.blocked(*ad))
            self.assertIn("Couldn't download", service.status)
            # ...after a restart too: its rules are kept beside the lists'.
            self.assertIn(
                self.origin + "/annoyances",
                load_json(service.extra_cache, {}),
            )
            type(self).lists_down = False
            # Off removes its rules at once, downloading nothing.
            config.set("adblock_annoyances", False)
            with patch.object(service, "update") as update:
                service.lists_changed()
            update.assert_not_called()
            settled()
            self.assertFalse(service.engine.blocked(*popup))
            self.assertTrue(service.engine.blocked(*ad))
            self.assertNotIn(
                self.origin + "/annoyances", load_json(service.extra_cache, {})
            )

    def test_the_ad_blocking_page_offers_the_annoyances_list_and_your_own(self):
        from browser.privacy.adblock_dialog import AdBlockDialog

        service = self.window.adblock
        config = self.window.config
        dialog = AdBlockDialog(service, self.window)
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog.annoyances.isChecked())
        self.assertEqual(dialog.lists.text(), "")
        # Only https addresses: the page says what is wrong and keeps it.
        dialog.lists.setText("http://insecure.example/list.txt")
        with patch.object(service, "lists_changed") as changed:
            dialog.save()
        changed.assert_not_called()
        self.assertIn("http://insecure.example/list.txt", dialog.list_error.text())
        self.assertFalse(dialog.list_error.isHidden())
        self.assertIsNone(config.get("adblock_lists"))
        dialog.annoyances.setChecked(True)
        dialog.lists.setText(
            "https://lists.example/mine.txt, https://lists.example/mine.txt"
        )
        with patch.object(service, "lists_changed") as changed:
            dialog.save()
        changed.assert_called_once_with()
        self.assertTrue(config.get("adblock_annoyances"))
        self.assertEqual(
            config.get("adblock_lists"), ["https://lists.example/mine.txt"]
        )
        self.assertTrue(dialog.list_error.isHidden())
        # Saving again without a change downloads nothing.
        again = AdBlockDialog(service, self.window)
        self.addCleanup(again.deleteLater)
        self.assertTrue(again.annoyances.isChecked())
        self.assertEqual(again.lists.text(), "https://lists.example/mine.txt")
        with patch.object(service, "lists_changed") as changed:
            again.save()
        changed.assert_not_called()

    def test_ad_blocking_saves_as_you_change_it(self):
        # Design reviews (2026-12-02): Ad blocking had a sticky Save while
        # the rest of Settings saves at once. Its switches and choices save
        # as you change them, and say so in their section; sites to leave
        # alone when typing rests; lists and rules of your own wait for their
        # own button (a half-typed address would be downloaded).
        from PyQt6.QtWidgets import QDialogButtonBox, QPushButton

        from browser.privacy.adblock_dialog import AdBlockDialog

        service = self.window.adblock
        config = self.window.config
        dialog = AdBlockDialog(service, self.window)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.findChildren(QDialogButtonBox), [])
        self.assertNotIn(
            "Save",
            [
                b.text()
                for b in dialog.findChildren(QPushButton)
                if b.isVisibleTo(dialog)
            ],
        )
        dialog.annoyances.setChecked(True)
        self.assertTrue(config.get("adblock_annoyances"))
        saved = [n for _, n in dialog._notes if n.isVisibleTo(dialog)]
        self.assertEqual([n.text() for n in saved], ["✓ Saved"])
        dialog.enabled.setChecked(False)
        self.assertFalse(config.get("adblock_enabled"))
        dialog.update_days.setCurrentIndex(dialog.update_days.count() - 1)
        self.assertEqual(
            config.get("adblock_update_days"), dialog.update_days.currentData()
        )
        dialog.exceptions.setText("Example.com, news.example")
        dialog.exceptions.textEdited.emit(dialog.exceptions.text())
        self.assertFalse(config.get("adblock_exceptions"))  # While you type.
        deadline = time.monotonic() + 3
        while not config.get("adblock_exceptions") and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.02)
        self.assertEqual(
            config.get("adblock_exceptions"), ["example.com", "news.example"]
        )
        # Your own lists wait for their button.
        dialog.lists.setText("https://lists.example/mine.txt")
        dialog.annoyances.setChecked(False)
        self.assertFalse(config.get("adblock_lists"))
        with patch.object(service, "lists_changed") as changed:
            dialog.own_save.click()
        changed.assert_called_once_with()
        self.assertEqual(
            config.get("adblock_lists"), ["https://lists.example/mine.txt"]
        )

    def test_quick_switch_available_before_first_profile_switch(self):
        manager = self.window.profile_manager
        self.assertEqual(manager.current_profile_name, "default")
        actions = self.window.profile_shortcuts_menu.actions()
        self.assertEqual(
            [action.text() for action in actions],
            ["default", "Global"],
        )
        # A new window must list profiles that already exist, without switching.
        manager.create_profile("work")
        second = BrowserWindow()
        try:
            actions = second.profile_shortcuts_menu.actions()
            self.assertEqual(
                [action.text() for action in actions],
                ["default", "Global", "work"],
            )
            second.show()
            second.activateWindow()
            self.wait_for(second.isActiveWindow)
            second.address_bar.focus_address()
            QTest.keyClick(
                second.address_bar.address_input,
                Qt.Key.Key_3,
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
            )
            self.app.processEvents()
            self.assertEqual(second.profile_manager.current_profile_name, "work")
        finally:
            second.close()

    def test_quick_switch_checks_the_current_profile(self):
        window = self.window
        window.profile_manager.create_profile("work")

        def checked():
            return [
                a.text()
                for a in window.profile_shortcuts_menu.actions()
                if a.isChecked()
            ]

        self.assertEqual(checked(), ["default"])
        window._switch_to_profile("work")
        self.assertEqual(checked(), ["work"])
        # Choosing the current one again changes nothing (its tabs stay).
        tab = window.tabs[0]
        current = next(
            a for a in window.profile_shortcuts_menu.actions() if a.text() == "work"
        )
        current.trigger()
        self.assertIs(window.tabs[0], tab)
        self.assertEqual(checked(), ["work"])
        window._switch_to_profile("default")
        self.assertEqual(checked(), ["default"])

    def test_a_new_profile_never_takes_another_profiles_quick_switch_key(self):
        window = self.window
        manager = window.profile_manager

        def keys():
            return {
                a.text(): a.shortcut().toString()
                for a in window.profile_shortcuts_menu.actions()
            }

        self.assertEqual(keys(), {"default": "Ctrl+Shift+1", "Global": "Ctrl+Shift+2"})
        # "Work" sorts before both by name; it takes the next key instead of
        # moving them.
        manager.create_profile("Work")
        self.assertEqual(
            keys(),
            {
                "default": "Ctrl+Shift+1",
                "Global": "Ctrl+Shift+2",
                "Work": "Ctrl+Shift+3",
            },
        )
        # A renamed profile keeps its key, and a new window has the same keys.
        self.assertTrue(manager.rename_profile("Work", "Archive"))
        self.assertEqual(keys()["Archive"], "Ctrl+Shift+3")
        second = BrowserWindow()
        try:
            self.assertEqual(
                [a.text() for a in second.profile_shortcuts_menu.actions()],
                ["default", "Global", "Archive"],
            )
        finally:
            second.close()

    def test_a_renamed_profile_keeps_its_place_in_settings_naming_it(self):
        # Renaming the startup profile left default_profile on the old name,
        # so the next start couldn't open it; a site that always opens in it,
        # and the windows Steed reopens, lost it too.
        from browser.tabs.tab_manager import last_open_profiles, record_open_profiles

        window = self.window
        manager = window.profile_manager
        config = window.config
        self.assertTrue(manager.create_profile("Work"))
        sites = {"mail.example": "Work", "news.example": "default"}
        config.update({"default_profile": "Work", "site_profiles": sites})
        record_open_profiles(config.config_dir, ["default", "Work"])
        self.assertTrue(manager.rename_profile("Work", "Office"))
        moved = {"mail.example": "Office", "news.example": "default"}
        for saved in (config, Config()):
            self.assertEqual(saved.default_profile, "Office")
            self.assertEqual(saved.get("site_profiles"), moved)
        self.assertEqual(last_open_profiles(config.config_dir), ["default", "Office"])
        self.assertEqual(window.site_profile("mail.example"), "Office")
        # The next window, as at a start, opens in it.
        second = BrowserWindow()
        try:
            self.assertEqual(second.profile_manager.current_profile_name, "Office")
        finally:
            second.close()
        # Renaming another profile leaves them be, and a rename refused
        # changes nothing.
        self.assertTrue(manager.create_profile("Spare"))
        self.assertTrue(manager.rename_profile("Spare", "Extra"))
        self.assertFalse(manager.rename_profile("Extra", "Office"))
        self.assertFalse(manager.rename_profile("Office", "global"))
        self.assertEqual(Config().default_profile, "Office")
        self.assertEqual(Config().get("site_profiles"), moved)

    def test_the_toolbar_names_the_profile_and_marks_incognito(self):
        window = self.window
        bar = window.address_bar
        button = bar.profile_btn
        self.assertFalse(button.isHidden())
        self.assertEqual(button.text(), "default")
        # Steed's one menu component under it, not a Qt menu.
        self.assertIsNone(button.menu())
        button.click()
        self.assertIs(window._html_menu.stack[0], window._layout_menus["profile"])
        window._html_menu.close()
        window.profile_manager.create_profile("work")
        window._switch_to_profile("work")
        self.assertEqual(button.text(), "work")
        self.assertEqual(button.accessibleName(), "Profile: work")
        # The layout can hide it…
        bar.apply_toolbar(bar.toolbar_order, ["profile"])
        self.assertTrue(button.isHidden())
        # …but an incognito window is always marked.
        window.toggle_incognito()
        self.assertFalse(button.isHidden())
        self.assertEqual(button.text(), "Incognito")
        self.assertEqual(button.objectName(), "IncognitoBadge")
        window.toggle_incognito()
        self.assertTrue(button.isHidden())
        bar.apply_toolbar(bar.toolbar_order, [])
        self.assertEqual(button.text(), "work")
        self.assertEqual(button.objectName(), "TextButton")
        # With a single profile there is nothing to tell apart.
        bar.show_profile("Global", private=False, shown=False)
        self.assertTrue(button.isHidden())

    def test_incognito_is_one_item_in_and_the_same_item_out(self):
        window = self.window
        window.profile_manager.create_profile("work")
        window._switch_to_profile("work")
        profile_menu = window._layout_menus["profile"]
        profile_menu.aboutToShow.emit()
        # One name in and out (Keyboard shortcuts named it after the window
        # it was opened from: the walk after round 20).
        self.assertEqual(window.incognito_action.text(), "Switch to incognito and back")
        window.incognito_action.trigger()
        self.assertEqual(window.profile_manager.current_profile_name, "search")
        self.assertEqual(window.windowTitle().split(" - ")[:2], ["Steed", "Incognito"])
        profile_menu.aboutToShow.emit()
        self.assertEqual(window.incognito_action.text(), "Switch to incognito and back")
        window.incognito_action.trigger()  # Back where you were.
        self.assertEqual(window.profile_manager.current_profile_name, "work")
        window._switch_to_profile("default")

    def test_a_shortcut_set_on_an_old_name_carries_over(self):
        from browser.menus import shortcuts

        self.window.config.set(
            "shortcuts", {"Switch to Search Profile (Incognito)": "Ctrl+Alt+I"}
        )
        self.assertEqual(
            shortcuts.overrides(self.window.config),
            {"switch_to_incognito": "Ctrl+Alt+I"},
        )

    def test_empty_menu_lines_are_not_commands_and_split_view_has_a_menu_item(self):
        from browser.menus import shortcuts

        window = self.window
        window._fill_automations_menu()
        names = [name for name, _ in shortcuts.commands(window)]
        self.assertNotIn("No automations yet", names)
        self.assertIn("Reopen closed tab", names)  # Disabled, but a command.
        view = window._layout_menus["view"]
        view.aboutToShow.emit()
        shown = [a.text() for a in view.actions() if a.isVisible()]
        self.assertIn("Split view with next tab", shown)
        self.assertNotIn("Close split view", shown)
        window._new_tab(url=self.local_page)
        window.split_with_next()
        self.assertIsNotNone(window.split_tab)
        view.aboutToShow.emit()
        shown = [a.text() for a in view.actions() if a.isVisible()]
        self.assertIn("Close split view", shown)
        self.assertNotIn("Split view with next tab", shown)
        window.close_split_view()

    def test_tabs_and_profile_switching(self):
        self.window._new_tab(self.local_page, "Codec")
        # The local page itself, not the engine's "file not found" page.
        self.wait_for(lambda: self.window.tabs[-1].title() == "Codec test")
        self.window.tabs[-1].group = "Media"
        self.window._save_current_tabs()
        self.assertEqual(len(self.window.tab_manager.get_saved_tabs()), 2)
        self.window.profile_manager.create_profile("work")
        self.window._switch_to_profile("work")
        self.assertEqual(len(self.window.tabs), 1)
        self.window._switch_to_profile("default")
        self.assertEqual(len(self.window.tabs), 2)
        self.assertEqual(self.window.tabs[-1].group, "Media")
        self.window._close_tab(1)
        self.assertEqual(len(self.window.tabs), 1)

    def test_switching_back_to_a_profile_selects_the_tab_you_were_on(self):
        window = self.window
        for path in ("/a", "/b", "/c"):
            window._new_tab(self.origin + path)
        selected = window.tabs.index(
            next(t for t in window.tabs if t.url().path() == "/b")
        )
        window._switch_tab(selected)
        window.profile_manager.create_profile("work")
        window._switch_to_profile("work")
        window._switch_to_profile("default")
        self.assertEqual(window.current_tab_index, selected)
        self.assertEqual(window.tab_bar.get_current_index(), selected)
        self.assertEqual(window.tabs[selected].url().path(), "/b")
        # Only the selected tab is marked in the saved session.
        saved = window.tab_manager.get_saved_tabs()
        self.assertEqual([s.active for s in saved].count(True), 1)
        self.assertTrue(saved[selected].active)

    def test_tabs_restored_without_loading_show_their_site_icons(self):
        window = self.window
        window.config.set("restore_tabs_lazily", True)
        tab = window._new_tab(self.origin + "/with-icon", return_tab=True)
        self.wait_for(lambda: not tab.icon().isNull(), 30)
        window._switch_tab(0)  # The tab with the icon is not the selected one.
        window.profile_manager.create_profile("work")
        window._switch_to_profile("work")
        window._switch_to_profile("default")
        index = next(
            i for i, t in enumerate(window.tabs) if t.url().path() == "/with-icon"
        )
        restored = window.tabs[index]
        self.assertIsNotNone(restored.pending_url, "restored without loading")
        self.assertTrue(
            window.tab_bar.records[index]["icon"].startswith("data:image/png")
        )
        # Saved again while still not loaded, it keeps the icon.
        window._save_current_tabs()
        self.assertTrue(window.tab_manager.get_saved_tabs()[index].icon)

    def test_a_reopened_tab_keeps_its_site_icons_back_and_forward(self):
        window = self.window
        tab = window._new_tab(self.origin + "/with-icon", return_tab=True)
        self.wait_for(lambda: not tab.icon().isNull())
        tab.setUrl(QUrl(self.origin + "/with-icon?page=2"))
        self.wait_for(lambda: tab.url().query() == "page=2" and not tab.is_loading)
        self.wait_for(lambda: not tab.icon().isNull())
        index = window.tabs.index(tab)
        window._close_tab(index)
        window._restore_closed_tab()  # Ctrl+Shift+T: its Back comes too.
        tab = window.tabs[index]
        self.wait_for(lambda: tab.url().query() == "page=2" and not tab.is_loading)

        def shown():
            return not tab.icon().isNull() and bool(
                window.tab_bar.records[window.tabs.index(tab)]["icon"]
            )

        self.wait_for(shown)
        window._go_back()  # Its site icon, not a blank globe.
        self.wait_for(lambda: tab.url().query() == "" and not tab.is_loading)
        self.wait_for(shown)

    def test_incognito_does_not_save_tabs(self):
        self.window._switch_to_profile("search")
        self.assertTrue(self.window.profile_manager.current_profile.isOffTheRecord())
        self.window._new_tab(self.local_page)
        self.assertFalse((Path.cwd() / "tabs.json").exists())
        self.assertFalse((self.window.config.profiles_dir / "search").exists())

    def test_group_order_follows_tab_order(self):
        bar = TabStrip()
        moves = []
        bar.tab_moved.connect(lambda a, b: moves.append((a, b)))
        for index, name in enumerate(("A", "B", "C")):
            bar.insert_tab(index, name)
        bar.set_current_tab(0)
        bar.set_tab_group(0, "First")
        bar.set_tab_group(2, "Last")
        bar.move_tab(0, 2)
        self.assertEqual(moves, [(0, 2)])
        self.assertEqual(bar.get_current_index(), 2)
        self.assertEqual(bar.groups, {0: None, 1: "Last", 2: "First"})
        bar.insert_tab(1, "Inserted")
        self.assertEqual(bar.groups, {0: None, 1: None, 2: "Last", 3: "First"})
        self.assertEqual(bar.get_current_index(), 3)
        bar.clear_all_tabs()
        self.assertEqual(bar.groups, {})
        bar.dispose()
        bar.deleteLater()

    def test_permission_response_uses_request_object(self):
        permission = Mock()
        permission.permissionType.return_value = (
            QWebEnginePermission.PermissionType.Notifications
        )
        permission.origin.return_value = QUrl("https://example.org")
        with patch.object(self.window, "_ask_permission", return_value=True):
            self.window._resolve_permission(permission)
        permission.grant.assert_called_once()
        permission.deny.assert_not_called()

    def bubble(self, index=0):
        """The website question shown in its bubble (the window in use)."""
        self.window.show()
        self.window.activateWindow()
        self.wait_for(self.window.isActiveWindow)
        bubbles = self.window.permission_bubbles
        self.wait_for(
            lambda: (
                len(bubbles.waiting) > index
                and bubbles.waiting[index].dialog is not None
            )
        )
        return bubbles.waiting[index].dialog

    def quiet_page(self, tab):
        """A tab's page that has loaded (its questions go when it loads
        another)."""
        self.window.show()
        tab.setUrl(QUrl("data:text/html,<title>quiet</title>"))
        self.wait_for(lambda: tab.title() == "quiet" and not tab.page().isLoading())
        return tab.page()

    def choose(self, text, index=0):
        from PyQt6.QtWidgets import QPushButton

        dialog = self.bubble(index)
        next(b for b in dialog.findChildren(QPushButton) if b.text() == text).click()

    def test_website_permission_uses_requesting_page_profile_and_is_reusable(self):
        page = self.quiet_page(self.window.tabs[0])
        original = self.window.profile_manager.registry.site_permission_context(
            page.profile()
        )
        self.window.profile_manager.create_profile("other")
        self.window.profile_manager.switch_to_profile("other")
        feature = QWebEnginePermission.PermissionType.MediaVideoCapture
        answers = []
        asked = self.window._ask_permission(
            QUrl("https://example.org"), feature, page, answers.append
        )
        self.assertIsNone(asked)  # Asked in a bubble: the answer comes later.
        self.choose("Always allow")
        self.assertEqual(answers, [True])
        rules = self.window.profile_manager.registry.site_permissions.rules()
        self.assertEqual(rules[0]["key"], original["key"])
        self.assertEqual(rules[0]["profile"], original["profile"])
        # Remembered: settled at once, without a bubble.
        self.assertTrue(
            self.window._ask_permission(
                QUrl("https://example.org"), feature, page, answers.append
            )
        )
        self.assertEqual(self.window.permission_bubbles.waiting, [])

    def test_allow_once_and_closing_the_question_never_save_website_rules(self):
        feature = QWebEnginePermission.PermissionType.Geolocation
        answers = []
        origin = QUrl("https://example.org")
        self.assertIsNone(
            self.window._ask_permission(origin, feature, None, answers.append)
        )
        self.choose("Allow this time")
        # Closed without an answer (its ×): refused this time, asked again.
        self.window._ask_permission(origin, feature, None, answers.append)
        self.bubble().reject()
        self.assertEqual(answers, [True, False])
        self.assertFalse(self.window.profile_manager.registry.site_permissions.rules())
        # Nobody to tell later: refused, and nothing is shown.
        self.assertFalse(self.window._ask_permission(origin, feature))
        self.assertEqual(self.window.permission_bubbles.waiting, [])

    def test_a_blocked_site_is_refused_without_asking_again(self):
        feature = QWebEnginePermission.PermissionType.Geolocation
        page = self.quiet_page(self.window.tabs[0])
        answers = []
        self.window._ask_permission(
            QUrl("https://example.org"), feature, page, answers.append
        )
        # It opens as a bubble under the address bar.
        field = self.window.address_bar.address_input
        self.assertEqual(
            self.bubble().popup_anchor, field.mapToGlobal(field.rect().bottomLeft())
        )
        self.choose("Block")
        self.assertEqual(answers, [False])
        self.assertFalse(
            self.window._ask_permission(
                QUrl("https://example.org"), feature, page, answers.append
            )
        )
        self.assertEqual(self.window.permission_bubbles.waiting, [])
        store = self.window.profile_manager.registry.site_permissions
        self.assertEqual(store.rules()[0]["decision"], "block")

    def test_the_bubble_leaves_the_keyboard_and_the_window_to_you(self):
        from PyQt6.QtWidgets import QApplication

        page = self.quiet_page(self.window.tabs[0])
        permission = Mock()
        permission.isValid.return_value = True
        permission.permissionType.return_value = (
            QWebEnginePermission.PermissionType.Notifications
        )
        permission.origin.return_value = QUrl("https://example.org")
        self.window.show()
        self.window.activateWindow()
        self.wait_for(self.window.isActiveWindow)
        field = self.window.address_bar.address_input
        self.window.address_bar.focus_address()
        self.wait_for(field.hasFocus)
        # A site asks while you are typing in the address bar.
        self.window._resolve_permission(permission, page)
        dialog = self.bubble()
        host = dialog.presentation_host()
        self.wait_for(lambda: host.isVisible() and host.surface.ready)
        self.app.processEvents()
        self.assertIs(QApplication.activeWindow(), self.window)
        self.assertIs(QApplication.focusWidget(), field)
        # Typing goes on where it was, and nothing is answered meanwhile.
        field.selectAll()
        QTest.keyClicks(field, "still typing")
        self.assertEqual(field.text(), "still typing")
        permission.grant.assert_not_called()
        permission.deny.assert_not_called()
        # Answered later: the site is told then.
        self.choose("Allow")
        permission.grant.assert_called_once()
        permission.deny.assert_not_called()
        self.assertFalse(host.isVisible())

    def test_a_bubble_goes_with_its_tab_and_waits_while_you_are_elsewhere(self):
        first = self.window.tabs[0]
        second = self.window._new_tab(url="about:blank", return_tab=True)
        self.window._switch_tab(0)
        page = self.quiet_page(first)

        def request(feature):
            permission = Mock()
            permission.isValid.return_value = True
            permission.permissionType.return_value = feature
            permission.origin.return_value = QUrl("https://example.org")
            return permission

        types = QWebEnginePermission.PermissionType
        location = request(types.Geolocation)
        again = request(types.Geolocation)
        camera = request(types.MediaVideoCapture)
        for permission in (location, again, camera):
            self.window._resolve_permission(permission, page)
        bubbles = self.window.permission_bubbles
        # One bubble at a time: the same question asked twice shares it, and
        # the camera waits its turn.
        self.assertEqual(len(bubbles.waiting), 2)
        shown = self.bubble()
        self.assertTrue(shown.isVisible())
        self.assertIsNone(bubbles.waiting[1].dialog)
        # Another tab: hidden until you come back.
        self.window._switch_tab(self.window.tabs.index(second))
        self.assertFalse(shown.isVisible())
        self.window._switch_tab(0)
        self.assertTrue(shown.isVisible())
        self.choose("Allow this time")
        location.grant.assert_called_once()
        again.grant.assert_called_once()
        # Then the camera's question; the tab closing refuses it, saving nothing.
        self.assertEqual(self.bubble().windowTitle(), "example.org wants to")
        self.window._close_tab(0)
        camera.deny.assert_called_once()
        camera.grant.assert_not_called()
        self.assertEqual(bubbles.waiting, [])
        self.assertFalse(self.window.profile_manager.registry.site_permissions.rules())

    def test_a_tab_that_loads_another_page_takes_its_question_with_it(self):
        tab = self.window.tabs[0]
        self.quiet_page(tab)
        answers = []
        self.window._ask_permission(
            QUrl("https://example.org"),
            QWebEnginePermission.PermissionType.Geolocation,
            tab.page(),
            answers.append,
        )
        shown = self.bubble()
        tab.setUrl(QUrl("data:text/html,<title>two</title>"))
        self.wait_for(lambda: answers == [False])
        self.assertEqual(self.window.permission_bubbles.waiting, [])
        self.assertTrue(sip.isdeleted(shown) or not shown.isVisible())
        self.assertFalse(self.window.profile_manager.registry.site_permissions.rules())

    def test_website_persistence_failure_denies_engine_request(self):
        permission = Mock()
        permission.permissionType.return_value = (
            QWebEnginePermission.PermissionType.Notifications
        )
        permission.origin.return_value = QUrl("https://example.org")
        with (
            patch(
                "browser.profiles.site_permissions.save_json",
                side_effect=OSError("fixture"),
            ),
            patch.object(QMessageBox, "warning"),
        ):
            self.window._resolve_permission(
                permission, self.quiet_page(self.window.tabs[0])
            )
            self.choose("Allow")
        permission.deny.assert_called_once()
        permission.grant.assert_not_called()
        self.assertFalse(self.window.profile_manager.registry.site_permissions.rules())

    def test_native_permission_policy_always_defers_to_steed_choices(self):
        registry = self.window.profile_manager.registry
        for profile in (*registry.profiles.values(), registry.search_profile):
            self.assertEqual(
                profile.persistentPermissionsPolicy(),
                profile.PersistentPermissionsPolicy.AskEveryTime,
            )

    def test_global_browser_profile_has_its_own_website_permission_identity(self):
        registry = self.window.profile_manager.registry
        context = registry.site_permission_context(registry.global_profile)
        self.assertEqual(context["profile"], "global")
        self.assertFalse(context["private"])
        self.assertEqual(len(context["key"]), 32)
        self.assertNotEqual(
            context["key"],
            registry.site_permission_context(
                self.window.profile_manager.current_profile
            )["key"],
        )

    def test_shutdown_during_website_prompt_does_not_persist_choice(self):
        feature = QWebEnginePermission.PermissionType.MediaVideoCapture
        answers = []
        self.window._ask_permission(
            QUrl("https://example.org"), feature, None, answers.append
        )
        dialog = self.bubble()
        try:
            self.window._closing = True  # The window closes before you answer.
            dialog.choice = "always"
            dialog.accept()
            self.assertEqual(answers, [False])
            self.assertFalse(
                self.window.profile_manager.registry.site_permissions.rules()
            )
        finally:
            self.window._closing = False

    def test_fullscreen_enter_and_exit_follow_requested_state(self):
        request = Mock(spec=QWebEngineFullScreenRequest)
        initial_state = self.window.windowState()
        request.toggleOn.return_value = True
        self.window._on_fullscreen_requested(request)
        self.assertTrue(self.window._was_fullscreen)
        request.toggleOn.return_value = False
        self.window._on_fullscreen_requested(request)
        self.assertFalse(self.window._was_fullscreen)
        self.assertEqual(self.window.windowState(), initial_state)
        self.assertEqual(request.accept.call_count, 2)
        request.reject.assert_not_called()

    def test_repeated_fullscreen_entry_does_not_toggle_off(self):
        request = Mock(spec=QWebEngineFullScreenRequest)
        request.toggleOn.return_value = True
        self.window._on_fullscreen_requested(request)
        saved_geometry = self.window._saved_geometry
        self.window._on_fullscreen_requested(request)
        self.assertTrue(self.window._was_fullscreen)
        self.assertEqual(self.window._saved_geometry, saved_geometry)
        self.window._exit_fullscreen()

    def test_a_page_in_full_screen_shows_alone_until_it_leaves(self):
        from PyQt6.QtWidgets import QDockWidget, QLabel

        window = self.window
        window.resize(900, 600)
        window.show()
        window.show_bookmarks_bar(True)  # On every page, not New Tab alone.
        panel = QDockWidget("Agent", window)  # A docked panel (the agent chat).
        panel.setWidget(QLabel("chat"))
        window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, panel)
        panel.show()
        window._new_tab(self.local_page)
        video, beside = window.tabs[-1], window.tabs[0]
        window.show_beside(beside)
        self.wait_for(lambda: beside.isVisible() and video.isVisible())
        shown = [window.bookmarks_bar, window.address_bar, window.tab_bar, panel]
        window._enter_fullscreen(video.page())
        for widget in shown + [beside, window.split_divider]:
            self.assertFalse(widget.isVisible(), widget)
        self.assertTrue(video.isVisible())
        window._exit_fullscreen()
        for widget in shown + [beside, window.split_divider]:
            self.assertTrue(widget.isVisible(), widget)

    def test_escape_takes_a_page_out_of_full_screen(self):
        window = self.window
        window.resize(900, 600)
        window.show()
        tab = window.tabs[0]
        tab.setUrl(
            QUrl(
                "data:text/html,<title>Video</title><button style='position:fixed;"
                "inset:0' onclick='document.body.requestFullscreen()'>Full screen"
                "</button>"
            )
        )
        self.wait_for(lambda: tab.title() == "Video")
        window.activateWindow()
        target = tab.focusProxy()
        self.wait_for(lambda: target is not None)
        # A click: pages may only ask for full screen when you do something.
        QTest.mouseClick(target, Qt.MouseButton.LeftButton, pos=target.rect().center())
        self.wait_for(lambda: window._was_fullscreen)
        self.assertTrue(self.javascript("!!document.fullscreenElement"))
        QTest.keyClick(target, Qt.Key.Key_Escape)
        self.wait_for(lambda: not window._was_fullscreen)
        self.assertTrue(window.address_bar.isVisible())
        # The page left full screen too (not only the window).
        self.wait_for(lambda: not self.javascript("!!document.fullscreenElement"))

    def test_fullscreen_exit_while_normal_is_harmless(self):
        request = Mock(spec=QWebEngineFullScreenRequest)
        request.toggleOn.return_value = False
        self.window._on_fullscreen_requested(request)
        self.assertFalse(self.window._was_fullscreen)
        request.accept.assert_called_once()
        request.reject.assert_not_called()

    def test_media_picker_cancel_calls_request_once(self):
        request = Mock()
        request.screensModel.return_value.rowCount.return_value = 0
        request.windowsModel.return_value.rowCount.return_value = 0

        def reject_dialog(dialog):
            dialog = getattr(dialog, "source", dialog)
            dialog.reject()
            return QDialog.DialogCode.Rejected

        with patch.object(QDialog, "exec", reject_dialog):
            self.window._pick_desktop_media(request)
        request.cancel.assert_called_once()

    def test_media_picker_selected_source_is_not_cancelled_on_cleanup(self):
        for screen in (True, False):
            with self.subTest(screen=screen):
                request = Mock()
                request.screensModel.return_value.rowCount.return_value = 1
                request.windowsModel.return_value.rowCount.return_value = 1

                def select_source(dialog, screen=screen):
                    dialog = getattr(dialog, "source", dialog)
                    items = dialog.screens_list if screen else dialog.windows_list
                    button = dialog.share_screen if screen else dialog.share_window
                    items.setCurrentRow(0)
                    button.click()
                    return QDialog.DialogCode.Accepted

                with patch.object(QDialog, "exec", select_source):
                    self.window._pick_desktop_media(request)
                selected = request.selectScreen if screen else request.selectWindow
                selected.assert_called_once()
                request.cancel.assert_not_called()
                self.assertIsNone(self.window._pending_desktop_request)

    def test_media_picker_construction_failure_cancels_request(self):
        request = Mock()
        with patch(
            "browser.window.sites_part.DesktopMediaDialog",
            side_effect=RuntimeError("no picker"),
        ):
            with self.assertRaisesRegex(RuntimeError, "no picker"):
                self.window._pick_desktop_media(request)
        request.cancel.assert_called_once()
        self.assertIsNone(self.window._pending_desktop_request)

    def test_global_cookie_all_profiles_path(self):
        manager = self.window.profile_manager
        cookie = QNetworkCookie(b"session", b"test")
        cookie.setDomain("example.org")
        cookie.setPath("/")
        self.window.config.set("global_cookie_sharing_mode", "all_profiles")
        manager.refresh_settings()
        sharing = manager.registry.sharing
        with patch.object(sharing, "copy") as apply:
            sharing.global_added(cookie)
        apply.assert_called_once()
        self.assertEqual(len(sharing.global_cookies), 1)

    def test_settings_save_once(self):
        dialog = SettingsDialog(self.window.config)
        self.assertTrue(dialog.state["preferences"]["google_login_compatibility"])
        dialog.set_preference("google_login_compatibility", False)
        with patch.object(self.window.config, "save_config") as save:
            dialog.apply()
        save.assert_called_once()
        self.assertFalse(self.window.config.get("google_login_compatibility"))
        dialog.reject()
        dialog.deleteLater()

    def test_ctrl_r_and_f5_reload_active_tab_from_both_focus_locations(self):
        self.window._new_tab(self.local_page)
        active, inactive = self.window.tabs[1], self.window.tabs[0]
        self.window.show()
        self.window.activateWindow()
        self.wait_for(self.window.isActiveWindow)
        with (
            patch.object(active, "reload") as reload,
            patch.object(inactive, "reload") as other,
        ):
            self.window.address_bar.focus_address()
            QTest.keyClick(
                self.window.address_bar.address_input,
                Qt.Key.Key_R,
                Qt.KeyboardModifier.ControlModifier,
            )
            active.setFocus()
            QTest.keyClick(active, Qt.Key.Key_R, Qt.KeyboardModifier.ControlModifier)
            QTest.keyClick(active, Qt.Key.Key_F5)
        self.assertEqual(reload.call_count, 3)
        other.assert_not_called()

    def _find_fixture(self, html="<p>Alpha alpha ALPHA</p>"):
        self.window.show()
        self.window.activateWindow()
        self.wait_for(self.window.isActiveWindow)
        page = self.window.tabs[self.window.current_tab_index].page()
        finished = QSignalSpy(page.loadFinished)
        page.setHtml(
            f"<html><title>Find fixture</title><body>{html}</body></html>",
            QUrl(self.origin),
        )
        self.wait_for(lambda: len(finished) > 0)
        self.window.tabs[self.window.current_tab_index].setFocus()
        QTest.keyClick(
            self.window.tabs[self.window.current_tab_index],
            Qt.Key.Key_F,
            Qt.KeyboardModifier.ControlModifier,
        )
        self.assertTrue(self.window.find_bar.isVisible())
        self.assertTrue(self.window.find_bar.input.hasFocus())
        return self.window.find_bar

    def test_find_in_page_shortcuts_counts_direction_case_and_escape(self):
        bar = self._find_fixture()
        QTest.keyClicks(bar.input, "alpha")
        self.wait_for(lambda: bar.result_label.text() == "1 of 3")
        QTest.keyClick(bar.input, Qt.Key.Key_Return)
        self.wait_for(lambda: bar.result_label.text() == "2 of 3")
        QTest.keyClick(bar.input, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
        self.wait_for(lambda: bar.result_label.text() == "1 of 3")
        QTest.keyClick(bar.input, Qt.Key.Key_F3)
        self.wait_for(lambda: bar.result_label.text() == "2 of 3")
        QTest.keyClick(bar.input, Qt.Key.Key_F3, Qt.KeyboardModifier.ShiftModifier)
        self.wait_for(lambda: bar.result_label.text() == "1 of 3")
        bar.match_case.setChecked(True)
        self.wait_for(lambda: bar.result_label.text() == "1 of 1")
        bar.input.setText("absent-word")
        self.wait_for(lambda: bar.result_label.text() == "No matches")
        bar.input.clear()
        self.assertEqual(bar.result_label.text(), "")
        self.assertFalse(bar.next_button.isEnabled())
        page = self.window.tabs[self.window.current_tab_index]
        page.setFocus()
        QTest.keyClick(page, Qt.Key.Key_Escape)
        self.assertFalse(bar.isVisible())

    def test_find_in_page_follows_active_tab_navigation_and_clears_on_profile_switch(
        self,
    ):
        bar = self._find_fixture()
        bar.input.setText("alpha")
        self.wait_for(lambda: bar.result_label.text() == "1 of 3")
        self.window._new_tab("about:blank")
        page = self.window.tabs[self.window.current_tab_index].page()
        finished = QSignalSpy(page.loadFinished)
        page.setHtml("<p>alpha alpha</p>", QUrl(self.origin))
        self.wait_for(lambda: len(finished) > 0 and bar.result_label.text() == "1 of 2")
        self.window._switch_tab(0)
        self.wait_for(lambda: bar.result_label.text() in ("1 of 3", "2 of 3", "3 of 3"))
        page = self.window.tabs[0].page()
        finished = QSignalSpy(page.loadFinished)
        page.setHtml("<p>No matching text</p>", QUrl(self.origin))
        self.wait_for(
            lambda: len(finished) > 0 and bar.result_label.text() == "No matches"
        )
        self.window._switch_to_profile("search")
        self.assertFalse(bar.isVisible())
        self.assertEqual(bar.input.text(), "")

    def test_find_is_a_small_box_over_the_page_or_a_bar_across_it(self):
        bar = self._find_fixture()
        window = self.window
        page = window.tabs[window.current_tab_index]
        # By default a small box at the page's top right, as in Chrome: the
        # page keeps its place and size.
        self.assertTrue(bar.floating)
        self.assertIs(bar.parentWidget(), window)
        self.assertEqual(window.chrome_layout.indexOf(bar), -1)
        area = window.tab_container
        box = bar.geometry()
        corner = area.mapTo(window, area.rect().topRight())
        self.assertLessEqual(box.width(), 460)
        self.assertLess(abs(box.right() - corner.x()), 40)
        self.assertLess(abs(box.top() - corner.y()), 30)
        self.assertEqual(
            page.mapTo(window, page.rect().topLeft()).y(),
            area.mapTo(window, area.rect().topLeft()).y(),
        )
        self.assertEqual(bar.previous_button.text(), "")
        self.assertEqual(bar.previous_button.accessibleName(), "Previous match")
        # The pages' area narrows (a sidebar): the box follows its corner.
        window.resize(window.width() - 200, window.height())
        self.wait_for(
            lambda: (
                abs(
                    bar.geometry().right()
                    - area.mapTo(window, area.rect().topRight()).x()
                )
                < 40
            )
        )
        # View → Find Bar Across the Page: a bar above the page, as in Firefox.
        window.find_bar_across_action.trigger()
        self.assertEqual(window.config.get("find_bar"), "bar")
        self.assertFalse(bar.floating)
        self.assertGreaterEqual(window.chrome_layout.indexOf(bar), 0)
        self.assertTrue(bar.isVisible())
        self.assertEqual(bar.previous_button.text(), "Previous")
        window.find_bar_across_action.trigger()
        self.assertTrue(bar.floating)
        self.assertTrue(bar.isVisible())

    def test_the_find_box_moves_off_the_match_it_would_cover(self):
        # The find box covered the top of the page (power review, round 9):
        # Chrome-sized, and, as Chrome's does, it moves out of the way when
        # the match you are on is under it, and back once it is not.
        from PyQt6.QtCore import QPoint, QRect

        window = self.window
        window.resize(1100, 700)
        bar = self._find_fixture(
            "<p style='margin:0;text-align:right;font-size:20px'>needle here</p>"
            "<div style='height:1600px'></div><p>needle there</p>"
        )
        self.assertLessEqual(bar.width(), 400)
        tab = window.tabs[window.current_tab_index]

        def match_box():
            found = []
            tab.page().runJavaScript(
                "(r => { const t = document.querySelector('p').firstChild;"
                " r.setStart(t, 0); r.setEnd(t, 6); const b = r.getBoundingClientRect();"
                " return [b.left, b.top, b.width, b.height]; })(document.createRange())",
                found.append,
            )
            self.wait_for(lambda: found)
            x, y, w, h = found[0]
            corner = tab.mapTo(window, QPoint(int(x), int(y)))
            return QRect(corner.x(), corner.y(), int(w) + 1, int(h) + 1)

        right = bar.geometry()
        bar.input.setText("needle")
        self.wait_for(lambda: bar.result_label.text() == "1 of 2")
        self.wait_for(lambda: not bar.geometry().intersects(match_box()))
        self.assertLess(bar.geometry().left(), right.left())
        # On to the match further down (scrolled into view, not under the
        # box): the box goes back to the top right.
        QTest.keyClick(bar.input, Qt.Key.Key_Return)
        self.wait_for(lambda: bar.result_label.text() == "2 of 2")
        self.wait_for(lambda: bar.geometry().left() == right.left())

    def test_find_in_page_hides_for_fullscreen_and_restores_search(self):
        bar = self._find_fixture()
        bar.input.setText("alpha")
        self.wait_for(lambda: bar.result_label.text() == "1 of 3")
        self.window._enter_fullscreen()
        self.assertFalse(bar.isVisible())
        self.window._exit_fullscreen()
        self.assertTrue(bar.isVisible())
        self.wait_for(lambda: bar.result_label.text().endswith("of 3"))

    def test_find_in_page_discards_late_results_after_query_change_and_close(self):
        bar = self._find_fixture()
        callbacks = []

        def delayed(page, text, **options):
            if text:
                callbacks.append((text, options["callback"]))

        with patch.object(self.window.navigation, "find", side_effect=delayed):
            bar.input.setText("first-query")
            bar.find_next()
            bar.input.setText("second-query")
            bar.find_next()
            callbacks[0][1](True)
            self.app.processEvents()
            self.assertEqual(callbacks[-1][0], "second-query")
            self.assertEqual(bar.result_label.text(), "Searching…")
            callbacks[-1][1](False)
            self.app.processEvents()
            self.assertEqual(bar.result_label.text(), "No matches")
            bar.find_next()
            bar.close_find()
            callbacks[-1][1](True)
            self.app.processEvents()
            self.assertEqual(bar.result_label.text(), "")

    def test_zoom_shortcuts_active_tab_limits_reset_and_toolbar(self):
        self.window._new_tab(self.local_page)
        active, inactive = self.window.tabs[1], self.window.tabs[0]
        self.window.show()
        self.window.activateWindow()
        self.wait_for(self.window.isActiveWindow)
        self.window.address_bar.focus_address()
        QTest.keyClick(
            self.window.address_bar.address_input,
            Qt.Key.Key_Equal,
            Qt.KeyboardModifier.ControlModifier,
        )
        self.assertAlmostEqual(active.zoomFactor(), 1.1)
        self.assertEqual(self.window.address_bar.zoom_btn.text(), "110%")
        active.setFocus()
        QTest.keyClick(active, Qt.Key.Key_Plus, Qt.KeyboardModifier.ControlModifier)
        self.assertAlmostEqual(active.zoomFactor(), 1.25)
        QTest.keyClick(active, Qt.Key.Key_Minus, Qt.KeyboardModifier.ControlModifier)
        self.assertAlmostEqual(active.zoomFactor(), 1.1)
        self.assertAlmostEqual(inactive.zoomFactor(), 1.0)
        self.window._switch_tab(0)
        self.assertEqual(self.window.address_bar.zoom_btn.text(), "100%")
        self.window._switch_tab(1)
        self.assertEqual(self.window.address_bar.zoom_btn.text(), "110%")
        active.setFocus()
        QTest.keyClick(active, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
        self.assertAlmostEqual(active.zoomFactor(), 1.0)
        for _ in range(30):
            self.window._zoom(1)
        self.assertAlmostEqual(active.zoomFactor(), 5.0)
        for _ in range(30):
            self.window._zoom(-1)
        self.assertAlmostEqual(active.zoomFactor(), 0.25)
        self.window.address_bar.zoom_btn.click()
        self.assertAlmostEqual(active.zoomFactor(), 1.0)

    def test_history_completion_matches_title_and_enter_navigates_once(self):
        address = self.window.address_bar
        target = "https://history-fixture.example/docs"
        self.window.history.record(target, "Fixture Documentation")
        address.url_changed.disconnect(self.window._navigate_to_url)
        chosen = QSignalSpy(address.url_changed)
        self.window.show()
        self.window.activateWindow()
        address.focus_address()
        self.app.processEvents()
        QTest.keyClicks(address.address_input, "Fixture Doc")
        self.wait_for(lambda: address.completer.popup().isVisible())
        # Row 0 is the typed "Search … for" action; the history page follows.
        address.completer.popup().setCurrentIndex(
            address.completer.completionModel().index(1, 0)
        )
        QTest.keyClick(address.address_input, Qt.Key.Key_Return)
        self.assertEqual(list(chosen), [[target]])
        self.assertEqual(address.address_input.text(), target)

    def test_history_is_shared_between_windows_and_isolated_between_profiles(self):
        history = self.window.history
        target = "https://history-fixture.example/work"
        history.record(target, "Work")
        second = BrowserWindow("default")
        try:
            self.assertIs(second.history, history)
            self.assertEqual(len(second.address_bar.history_entries), 1)
            self.window._switch_to_profile("search")
            self.assertIsNone(self.window.history.path)
            self.assertEqual(len(self.window.address_bar.history_entries), 0)
            self.window.history.record("https://private-fixture.example/", "Private")
            self.assertEqual(len(second.address_bar.history_entries), 1)
            self.window._switch_to_profile("default")
            self.assertIs(self.window.history, history)
            self.assertEqual(len(self.window.address_bar.history_entries), 1)
        finally:
            second.close()

    def test_successful_http_load_adds_history_but_failed_load_does_not(self):
        self.window._new_tab(self.origin + "/history")
        tab = self.window.tabs[self.window.current_tab_index]
        self.wait_for(
            lambda: any(
                entry.url == self.origin + "/history"
                for entry in self.window.history.entries()
            )
        )
        before = self.window.history.entries()
        self.window._on_load_finished(tab, False)
        self.assertEqual(self.window.history.entries(), before)

    def test_autotype_window_title_uses_active_host_not_page_title(self):
        self.window._new_tab(self.local_page)
        active, background = self.window.tabs[1], self.window.tabs[0]
        self.window._on_tab_url_changed(active, QUrl("https://login.example.org/"))
        self.assertEqual(
            self.window.windowTitle(), "Steed - default - login.example.org"
        )
        self.window._on_tab_title_changed(active, "bank.example.com")
        self.window._on_tab_url_changed(background, QUrl("https://bank.example.com/"))
        self.assertEqual(
            self.window.windowTitle(), "Steed - default - login.example.org"
        )
        self.window._switch_tab(0)
        self.assertNotIn("login.example.org", self.window.windowTitle())

    def test_profile_rename_flushes_history_and_reopens_at_new_path(self):
        manager = self.window.profile_manager
        self.assertTrue(manager.create_profile("work"))
        history = manager.registry.get_history("work")
        history.record("https://history-fixture.example/work", "Work")
        old_path = history.path
        self.assertTrue(manager.rename_profile("work", "renamed"))
        self.assertFalse(old_path.parent.exists())
        history.record("https://history-fixture.example/late", "Late")
        history.flush()
        self.assertFalse(old_path.parent.exists())
        restored = manager.registry.get_history("renamed")
        self.assertEqual(restored.entries()[0].title, "Work")
        self.assertEqual(len(restored.entries()), 1)

    def test_shutdown_destroys_pages_before_profiles(self):
        pages = [self.window.tabs[0].page()]
        profiles = [self.window.profile_manager.current_profile]
        self.window._switch_to_profile("search")
        pages.append(self.window.tabs[0].page())
        profiles.append(self.window.profile_manager.current_profile)
        self.window.close()
        self.assertTrue(all(sip.isdeleted(page) for page in pages))
        self.assertTrue(all(sip.isdeleted(profile) for profile in profiles))

    def test_cookie_snapshot_enumerates_persisted_cookies(self):
        """The DevTools snapshot adapter is load-bearing for B2 and B6.

        It is a private-API path, so a Qt upgrade that breaks it must fail
        loudly here instead of silently emptying the cookie viewer.
        """
        manager = self.window.cookie_manager
        self.assertIsNotNone(manager.snapshot, "viewer must use the snapshot path")
        store = manager.cookie_store
        persisted = QNetworkCookie(b"snapshot_probe", b"stored")
        persisted.setDomain(".snapshot-fixture.example")
        persisted.setPath("/")
        store.setCookie(persisted, QUrl("http://snapshot-fixture.example"))
        self.wait_for(lambda: any(c.name == "snapshot_probe" for c in manager.cookies))
        reported = next(c for c in manager.cookies if c.name == "snapshot_probe")
        self.assertEqual(reported.domain, ".snapshot-fixture.example")
        self.assertEqual(reported.value, "stored")
        self.assertEqual(reported.path, "/")

    def test_idle_cookie_snapshot_releases_renderers_and_wakes_on_writes(self):
        from PyQt6.QtWebEngineCore import QWebEnginePage

        registry = self.window.profile_manager.registry
        name = self.window.profile_manager.current_profile_name
        snapshot = registry.snapshots[name]
        manager = self.window.cookie_manager
        self.wait_for(lambda: snapshot.ready)
        snapshot.idle.setInterval(100)
        snapshot.refresh()
        self.wait_for(lambda: snapshot.sleeping)
        self.assertIsNone(snapshot.frontend)
        self.assertIsNone(snapshot.inspected.devToolsPage())
        self.assertEqual(
            snapshot.inspected.lifecycleState(),
            QWebEnginePage.LifecycleState.Discarded,
        )
        snapshot.idle.setInterval(60000)
        cookie = QNetworkCookie(b"wake_probe", b"after_sleep")
        cookie.setDomain(".wake-fixture.example")
        cookie.setPath("/")
        manager.cookie_store.setCookie(cookie, QUrl("http://wake-fixture.example"))
        self.wait_for(lambda: not snapshot.sleeping and snapshot.ready)
        self.assertEqual(
            snapshot.inspected.lifecycleState(), QWebEnginePage.LifecycleState.Active
        )
        snapshot.refresh()
        self.wait_for(lambda: any(c.name == "wake_probe" for c in manager.cookies))
        # Releasing a profile whose snapshot sleeps must not touch a missing page.
        snapshot.idle.setInterval(100)
        snapshot.refresh()
        self.wait_for(lambda: snapshot.sleeping)
        snapshot.dispose()
        self.assertIsNone(snapshot.frontend)

    def test_cookie_viewer_opens_with_stored_cookies(self):
        """Opening the viewer must list existing cookies, not only live ones."""
        store = self.window.cookie_manager.cookie_store
        stored = QNetworkCookie(b"viewer_probe", b"persisted")
        stored.setDomain(".viewer-fixture.example")
        stored.setPath("/")
        store.setCookie(stored, QUrl("http://viewer-fixture.example"))
        manager = self.window.cookie_manager
        self.wait_for(lambda: any(c.name == "viewer_probe" for c in manager.cookies))
        dialog = CookieDialog(manager, self.window)
        self.wait_for(lambda: dialog.table.rowCount() > 0)
        names = {
            dialog.table.item(row, 1).text() for row in range(dialog.table.rowCount())
        }
        self.assertIn("viewer_probe", names)
        dialog.accept()

    def test_closing_twice_preserves_saved_session(self):
        tabs_file = self.window.tab_manager.tabs_file
        self.window.close()
        saved = load_json(tabs_file)
        self.window.close()
        self.assertEqual(load_json(tabs_file), saved)
        self.assertEqual(len(saved["windows"]), 1)
        self.assertEqual(len(saved["windows"][0]), 1)


if __name__ == "__main__":
    unittest.main()
