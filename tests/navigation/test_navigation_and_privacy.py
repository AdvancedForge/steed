"""Back/forward follow history; incognito starts fresh; sign-ins survive restarts."""

import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt, QUrl
from PyQt6.QtGui import QKeyEvent, QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWebEngineCore import QWebEngineProfile, qWebEngineChromiumVersion
from PyQt6.QtWidgets import QApplication, QMessageBox, QWidget
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.navigation.mouse_gestures import MouseGestures
from browser.webengine import browser_user_agent, user_agent_mismatch
from browser.window.browser_window import BrowserWindow


def page(title):
    return QUrl(f"data:text/html,<title>{title}</title><h1>{title}</h1>")


class SlowPages(BaseHTTPRequestHandler):
    """Answers after a pause, so a test can act before the page commits."""

    def do_GET(self):
        if self.path == "/favicon.ico":
            self.send_error(404)
            return
        time.sleep(0.6)
        name = self.path.strip("/")
        body = f"<title>{name}</title><p style=height:3000px>{name}</p>".encode()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # The test moved on (or ended) before the answer.

    def log_message(self, *args):
        pass


class NavigationAndPrivacyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home_patch = patch(
            "pathlib.Path.home", return_value=Path(self.directory.name)
        )
        self.home_patch.start()
        self.window = BrowserWindow()
        self.window.resize(900, 600)
        self.window.show()
        self.tab = self.window.tabs[0]

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home_patch.stop()

    def wait(self, predicate, timeout=WAIT_SECONDS):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.app.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def visit(self, title):
        self.tab.setUrl(page(title))
        self.wait(lambda: self.tab.title() == title)

    def buttons(self):
        bar = self.window.address_bar
        return bar.back_btn.isEnabled(), bar.forward_btn.isEnabled()

    def test_buttons_follow_history_after_every_navigation(self):
        self.visit("one")
        self.visit("two")
        self.wait(lambda: self.buttons() == (True, False))
        self.window.address_bar.back_btn.click()
        self.wait(lambda: self.tab.title() == "one")
        self.wait(lambda: self.buttons()[1])
        self.window.address_bar.forward_btn.click()
        self.wait(lambda: self.tab.title() == "two")
        self.wait(lambda: self.buttons() == (True, False))
        # Shortcuts stay enabled so an early key press is never swallowed.
        self.assertTrue(self.window.forward_action.isEnabled())

    def test_the_keyboard_moves_to_the_page_typed_in_once_it_commits(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), SlowPages)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        origin = f"http://127.0.0.1:{server.server_port}"
        self.window.activateWindow()
        field = self.window.address_bar.address_input

        def enter(name):
            self.window.address_bar.focus_address()
            self.wait(field.hasFocus)
            # Set, not typed: the offscreen platform leaves the suggestion
            # list's window active after it closes, which no desktop does.
            field.setText(f"{origin}/{name}")
            QTest.keyClick(field, Qt.Key.Key_Return)

        def in_page():
            return self.tab.isAncestorOf(QApplication.focusWidget())

        enter("first")
        # Until the page commits, Escape or a correction still reach the field.
        end = time.monotonic() + 0.3
        while time.monotonic() < end:
            self.app.processEvents()
        self.assertTrue(field.hasFocus())
        self.wait(in_page)
        self.assertTrue(self.tab.is_loading or self.tab.title() == "first")
        # Space now scrolls the page that was typed in.
        self.wait(lambda: self.tab.title() == "first" and not self.tab.is_loading)
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Space)
        scrolled = []
        self.wait(
            lambda: (
                self.tab.page().runJavaScript("scrollY", scrolled.append)
                or (scrolled and scrolled[-1] > 0)
            )
        )
        # Pressing a key in the address bar before it commits keeps it there.
        enter("second")
        QTest.keyClick(field, Qt.Key.Key_Escape)
        self.wait(lambda: self.tab.title() == "second" and not self.tab.is_loading)
        self.assertTrue(field.hasFocus())
        self.assertFalse(in_page())

    def test_a_typed_data_address_opens_as_in_chrome(self):
        # A typed data: address ran a search for it instead (AI review,
        # round 9); Chrome opens it. Its words are never sent ahead to the
        # search engine as suggestions either.
        from browser.navigation.address_bar import looks_like_address

        text = "data:text/html,<title>Made here</title><h1>Hello there</h1>"
        self.assertTrue(looks_like_address(text))
        self.window._navigate_to_url(text)
        self.wait(lambda: self.tab.title() == "Made here")
        self.assertEqual(self.tab.url().scheme(), "data")
        found = []
        self.tab.page().runJavaScript(
            "document.querySelector('h1').textContent", found.append
        )
        self.wait(lambda: found)
        self.assertEqual(found[0], "Hello there")

    def test_keyboard_and_mouse_side_buttons_navigate_from_the_page(self):
        self.visit("one")
        self.visit("two")

        # Navigation replaces the page's render widget; find the current one.
        def target():
            return self.tab.focusProxy() or self.tab

        QTest.keyClick(target(), Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
        self.wait(lambda: self.tab.title() == "one")
        QTest.keyClick(target(), Qt.Key.Key_Right, Qt.KeyboardModifier.AltModifier)
        self.wait(lambda: self.tab.title() == "two")
        widget = target()
        for kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            QApplication.sendEvent(
                widget,
                QMouseEvent(
                    kind,
                    QPointF(40, 40),
                    QPointF(widget.mapToGlobal(QPoint(40, 40))),
                    Qt.MouseButton.BackButton,
                    Qt.MouseButton.BackButton
                    if kind == QEvent.Type.MouseButtonPress
                    else Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                ),
            )
        self.wait(lambda: self.tab.title() == "one")
        # One click goes back exactly once: "two" is still ahead.
        self.assertTrue(self.tab.history().canGoForward())
        self.assertFalse(self.tab.history().canGoBack())

    def test_side_buttons_and_keys_reach_panels_that_name_their_window(self):
        # Reader, Memory and other panels keep their browser window as
        # .window, which hides QWidget.window(); the window's event filter
        # once called it and raised for every key press on such a panel.
        self.visit("one")
        self.visit("two")
        panel = QWidget(self.window)
        panel.window = self.window
        key = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier, "a"
        )
        self.assertFalse(self.window.eventFilter(panel, key))
        self.assertIsNone(MouseGestures._window_of(panel))  # Not one of its tabs.
        release = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(4, 4),
            QPointF(panel.mapToGlobal(QPoint(4, 4))),
            Qt.MouseButton.BackButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        self.assertTrue(self.window.eventFilter(panel, release))
        self.wait(lambda: self.tab.title() == "one")
        panel.deleteLater()

    def test_session_cookies_are_kept_when_tabs_are_restored(self):
        registry = self.window.profile_manager.registry
        policy = QWebEngineProfile.PersistentCookiesPolicy
        profile = self.window.profile_manager.current_profile
        self.assertEqual(
            profile.persistentCookiesPolicy(), policy.ForcePersistentCookies
        )
        self.window.config.set("restore_tabs_on_startup", False)
        registry.refresh_settings()
        self.assertEqual(
            profile.persistentCookiesPolicy(), policy.AllowPersistentCookies
        )

    def test_third_party_cookies_can_be_blocked(self):
        servers, framed = [], []

        class Site(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                if self.path.startswith("/frame"):
                    framed.append(self.path)
                    # Another site inside the page, as an ad or embed is.
                    self.send_header("Set-Cookie", "embed=1; SameSite=None; Secure")
                    body = b"<p>embedded</p>"
                else:
                    self.send_header("Set-Cookie", "own=1; Path=/")
                    frame = f"http://127.0.0.2:{servers[1].server_port}/frame"
                    body = f'<iframe src="{frame}?{self.path}"></iframe>'.encode()
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        for host in ("127.0.0.1", "127.0.0.2"):
            server = ThreadingHTTPServer((host, 0), Site)
            servers.append(server)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
        stored = []
        store = self.window.profile_manager.current_profile.cookieStore()
        store.cookieAdded.connect(
            lambda c: stored.append((bytes(c.name()).decode(), c.domain()))
        )
        config, registry = self.window.config, self.window.profile_manager.registry
        # Blocked from the start in a new install.
        self.assertIs(config.get("block_third_party_cookies"), True)
        self.tab.setUrl(QUrl(f"http://127.0.0.1:{servers[0].server_port}/one"))
        self.wait(lambda: ("own", "127.0.0.1") in stored and framed)
        end = time.monotonic() + 1
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.02)
        self.assertNotIn(("embed", "127.0.0.2"), stored)
        # Turned off again, the embedded site's cookie is kept as before.
        config.set("block_third_party_cookies", False)
        registry.refresh_settings()
        self.tab.setUrl(QUrl(f"http://127.0.0.1:{servers[0].server_port}/two"))
        self.wait(lambda: ("embed", "127.0.0.2") in stored)

    def test_third_party_cookies_can_be_allowed_on_one_site(self):
        servers = []

        class Site(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                if self.path.startswith("/frame"):
                    # Named after the page it is embedded in.
                    name = "embed_" + self.path.rsplit("/", 1)[-1]
                    self.send_header(
                        "Set-Cookie", f"{name}=1; SameSite=None; Secure; Path=/"
                    )
                    body = b"<p>embedded</p>"
                else:
                    frame = f"http://127.0.0.2:{servers[1].server_port}/frame"
                    body = f'<iframe src="{frame}{self.path}"></iframe>'.encode()
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        for host in ("127.0.0.1", "127.0.0.2"):
            server = ThreadingHTTPServer((host, 0), Site)
            servers.append(server)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
        stored = set()
        store = self.window.profile_manager.current_profile.cookieStore()
        store.cookieAdded.connect(lambda c: stored.add(bytes(c.name()).decode()))
        top = servers[0].server_port

        def settle():
            end = time.monotonic() + 1
            while time.monotonic() < end:
                self.app.processEvents()
                time.sleep(0.02)

        def item():
            self.window._show_site_menu()
            menu = self.window.site_menu
            self.addCleanup(menu.close)
            return next(
                a for a in menu.actions() if a.text() == "Allow third-party cookies"
            )

        # Blocked by default: the embed keeps nothing.
        self.tab.setUrl(QUrl(f"http://127.0.0.1:{top}/news"))
        self.wait(lambda: not self.tab.page().isLoading())
        settle()
        self.assertNotIn("embed_news", stored)
        allow = item()
        self.assertTrue(allow.isEnabled())
        self.assertFalse(allow.isChecked())
        # Allowed on this site: the page reloads and its embed keeps its cookie.
        allow.setChecked(True)
        self.wait(lambda: "embed_news" in stored)
        sites = self.window._site_settings()
        self.assertEqual(
            sites.changed_keys("127.0.0.1"), {"third_party_cookies": "allow"}
        )
        self.assertTrue(item().isChecked())
        # Only on that site: the same embed elsewhere still keeps nothing.
        self.tab.setUrl(QUrl(f"http://localhost:{top}/shop"))
        self.wait(lambda: not self.tab.page().isLoading())
        settle()
        self.assertNotIn("embed_shop", stored)
        # With blocking off in Settings, every site allows them: said, not
        # offered.
        self.window.config.set("block_third_party_cookies", False)
        self.assertFalse(item().isEnabled())
        self.assertTrue(item().isChecked())

    def test_using_global_cookies_for_a_site_asks_in_plain_words(self):
        manager = self.window.profile_manager
        manager.create_profile("work")
        self.window._switch_to_profile("work")
        tab = self.window.tabs[self.window.current_tab_index]
        tab.setUrl(QUrl("http://127.0.0.1:9/"))
        self.wait(lambda: tab.url().host() == "127.0.0.1")
        answer = QMessageBox.StandardButton.No
        with (
            patch(
                "browser.window.browser_window.QMessageBox.question",
                return_value=answer,
            ) as asked,
            patch.object(manager, "use_global_cookies") as used,
        ):
            self.window._use_global_cookies()
        text = asked.call_args.args[2]
        self.assertIn("Global profile's cookies for 127.0.0.1", text)
        self.assertIn("signed in to a different account", text)
        self.assertNotIn("baseline", text)
        used.assert_not_called()

    def test_default_user_agent_matches_the_engine(self):
        agent = self.window.profile_manager.current_profile.httpUserAgent()
        engine = qWebEngineChromiumVersion().split(".")[0]
        self.assertNotIn("QtWebEngine", agent)
        self.assertIn(f"Chrome/{engine}.", agent)
        self.assertEqual(
            browser_user_agent("A QtWebEngine/6.11.2 Chrome/140.0.0.0 B"),
            "A Chrome/140.0.0.0 B",
        )
        self.assertEqual(user_agent_mismatch(agent), "")
        self.assertEqual(user_agent_mismatch(""), "")
        warning = user_agent_mismatch("Mozilla/5.0 Chrome/99.0.0.0 Safari/537.36")
        self.assertIn("Chrome 99", warning)
        self.assertIn(f"Chrome {engine}", warning)

    def test_sites_are_asked_for_your_languages_as_chrome_asks(self):
        from browser.webengine import page_languages

        # Chrome's form: each language, then its base language, in order.
        with patch("PyQt6.QtCore.QLocale.uiLanguages", return_value=["fr-CA", "en-CA"]):
            self.assertEqual(page_languages(), "fr-CA,fr;q=0.9,en-CA;q=0.8,en;q=0.7")
        with patch("PyQt6.QtCore.QLocale.uiLanguages", return_value=["C"]):
            self.assertEqual(page_languages(), "en-US,en;q=0.9")
        # Qt's list names each language's script too: not sent, as Chrome
        # doesn't, unless it is the point (Serbian in Latin letters).
        desktop = ["en-Latn-CA", "en-CA", "en-Latn-US", "en-US", "en-Latn", "en"]
        with patch("PyQt6.QtCore.QLocale.uiLanguages", return_value=desktop):
            self.assertEqual(page_languages(), "en-CA,en;q=0.9,en-US;q=0.8")
        taiwan = ["zh-Hant-TW", "zh-TW", "zh-Hant", "zh"]
        with patch("PyQt6.QtCore.QLocale.uiLanguages", return_value=taiwan):
            self.assertEqual(page_languages(), "zh-TW,zh;q=0.9")
        with patch("PyQt6.QtCore.QLocale.uiLanguages", return_value=["sr-Latn-RS"]):
            self.assertEqual(page_languages(), "sr-Latn-RS,sr;q=0.9")
        self.assertEqual(page_languages("de; en_GB"), "de,en-GB;q=0.9,en;q=0.8")
        # Every page load says so (the engine alone sends no Accept-Language,
        # which sites read as a script, not a person).
        heard = []

        class Echo(BaseHTTPRequestHandler):
            def do_GET(self):
                heard.append(self.headers.get("Accept-Language"))
                body = b"<title>heard</title>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Echo)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/"
        self.tab.setUrl(QUrl(url))
        self.wait(lambda: heard)
        self.assertEqual(heard[0], page_languages())
        # Your own list, from config.json, reaches every profile.
        self.window.config.set("page_languages", "nl, en")
        self.window.profile_manager.refresh_settings()
        self.tab.setUrl(QUrl(url + "again"))
        self.wait(lambda: len(heard) > 1)
        # (The engine leaves out the weights for a list changed while it runs.)
        self.assertTrue(heard[-1].startswith("nl,en"), heard[-1])
        self.assertEqual(
            self.window.profile_manager.registry.search_profile.httpAcceptLanguage(),
            "nl,en;q=0.9",
        )

    def test_incognito_starts_fresh_after_leaving_it(self):
        registry = self.window.profile_manager.registry
        self.window._switch_to_profile("search")
        first = registry.search_profile
        self.assertIs(self.window.profile_manager.current_profile, first)
        self.window._switch_to_profile("global")
        self.wait(lambda: registry.search_profile is not first)
        self.assertIsNone(registry.session(first))
        self.assertTrue(registry.search_profile.isOffTheRecord())
        self.assertIs(
            self.window.profile_manager.search_profile, registry.search_profile
        )
        # The new one is inspected once a window shows it (incognito shares
        # no sign-ins; its cookie list is all inspecting it is for).
        self.assertIsNone(registry.snapshot("search", registry.search_profile))
        self.window._switch_to_profile("search")
        self.assertIs(
            self.window.profile_manager.current_profile, registry.search_profile
        )
        self.wait(
            lambda: registry.snapshot("search", registry.search_profile) is not None
        )

    def test_incognito_is_kept_while_its_window_uses_it(self):
        registry = self.window.profile_manager.registry
        other = BrowserWindow()
        self.addCleanup(other.close)
        other._switch_to_profile("search")
        kept = other.profile_manager.current_profile
        # Switching to incognito here starts a profile of its own, which goes
        # when this window leaves it; the other window's stays.
        self.window._switch_to_profile("search")
        mine = self.window.profile_manager.current_profile
        self.assertIsNot(mine, kept)
        self.window._switch_to_profile("global")
        self.wait(lambda: registry.session(mine) is None)
        end = time.monotonic() + 1
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.02)
        self.assertIsNotNone(registry.session(kept))
        self.assertFalse(registry.reset_search_profile(kept))

    def test_an_incognito_window_opens_at_the_size_of_its_window(self):
        # Opened at the default size and then fitted by a window manager, its
        # New Tab showed a moment at the old width.
        self.window.resize(1000, 640)
        self.app.processEvents()
        private = self.window._open_window("search")
        self.addCleanup(private.close)
        self.assertEqual(private.size(), self.window.size())
        self.assertEqual(private.profile_manager.current_profile_name, "search")

    def test_a_window_opened_incognito_has_no_extensions_button(self):
        self.assertFalse(self.window.address_bar.extensions_box.isHidden())
        private = self.window._open_window("search")
        self.addCleanup(private.close)
        self.assertTrue(private.address_bar.extensions_box.isHidden())


if __name__ == "__main__":
    unittest.main()
