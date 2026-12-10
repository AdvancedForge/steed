"""Steed's own page for a page that couldn't load (browser/navigation/error_page.py): in
Steed's colours, what happened, Try again, Search for it, Ask agent, a site
you know a typo away, an archived copy, the code under Details; no toast."""

import json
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
from browser.navigation import error_page
from browser.window.browser_window import BrowserWindow


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"<title>Fine</title><p>fine"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class ErrorPageWords(unittest.TestCase):
    def test_each_kind_of_failure_says_what_happened_in_a_line(self):
        cases = {
            "net::ERR_NAME_NOT_RESOLVED": ("dns", "Can't find example.test"),
            "net::ERR_CONNECTION_REFUSED": (
                "refused",
                "example.test refused to connect",
            ),
            "net::ERR_CONNECTION_RESET": (
                "reset",
                "The connection to example.test broke",
            ),
            "net::ERR_CONNECTION_TIMED_OUT": (
                "timeout",
                "example.test took too long to answer",
            ),
            "net::ERR_INTERNET_DISCONNECTED": ("offline", "You're offline"),
            "net::ERR_CERT_AUTHORITY_INVALID": (
                "certificate",
                "This connection isn't private",
            ),
            "net::ERR_SSL_PROTOCOL_ERROR": (
                "certificate",
                "This connection isn't private",
            ),
            "net::ERR_SOMETHING_NEW": ("other", "Can't open example.test"),
        }
        url = QUrl("https://www.example.test/page?q=1")
        for name, (kind, title) in cases.items():
            with self.subTest(name):
                page = error_page.describe(url, -1, name, back=True)
                self.assertEqual(page["kind"], kind)
                self.assertEqual(page["title"], title)
                # One line of help, at most a dozen words or so.
                self.assertLessEqual(len(page["help"].split()), 16)
                self.assertEqual(page["code"], name.removeprefix("net::"))
        # The site answered with nothing but an error status.
        page = error_page.describe(url, 502, "")
        self.assertEqual((page["kind"], page["code"]), ("http", "HTTP 502"))
        self.assertIn("502", page["help"])

    def test_what_each_page_offers(self):
        url = QUrl("https://example.test/")
        dns = error_page.describe(url, -105, "net::ERR_NAME_NOT_RESOLVED")
        self.assertEqual(
            dns["actions"],
            [("retry", "Try again"), ("search", "Search for it"), ("ask", "Ask agent")],
        )
        self.assertTrue(dns["archive"])
        # Offline: nothing that needs the network but Try again.
        offline = error_page.describe(url, -106, "net::ERR_INTERNET_DISCONNECTED")
        self.assertEqual(offline["actions"], [("retry", "Try again")])
        self.assertFalse(offline["archive"])
        # A certificate it can't trust: back to safety first, no way past it.
        certificate = error_page.describe(
            url, -202, "net::ERR_CERT_AUTHORITY_INVALID", back=True
        )
        self.assertEqual(
            [action for action, _ in certificate["actions"]], ["back", "retry", "ask"]
        )
        self.assertFalse(certificate["archive"])
        # No agent (incognito, or agent features off): no Ask agent.
        quiet = error_page.describe(
            url, -105, "net::ERR_NAME_NOT_RESOLVED", agents=False
        )
        self.assertNotIn("ask", [action for action, _ in quiet["actions"]])

    def test_did_you_mean_a_site_you_know(self):
        known = error_page.known_hosts(
            [
                "https://www.wikipedia.org/",
                "https://news.example/a",
                "https://news.example/b",
            ]
        )
        self.assertEqual(known[0], "news.example")  # The most visited first.
        self.assertEqual(error_page.suggest("gogle.com", known), "google.com")
        self.assertEqual(error_page.suggest("www.wikipeda.org", known), "wikipedia.org")
        self.assertEqual(error_page.suggest("nwes.example", known), "news.example")
        self.assertEqual(error_page.suggest("google.con", known), "google.com")
        # Too far from anything known, or a short name two edits away.
        self.assertIsNone(error_page.suggest("this-domain-does-not-exist.test", known))
        self.assertIsNone(error_page.suggest("bbx.cm", known))
        url = QUrl("https://gogle.com/search?q=steed")
        page = error_page.describe(url, -105, "net::ERR_NAME_NOT_RESOLVED", known=known)
        self.assertEqual(page["suggestion"], "google.com")
        self.assertEqual(
            error_page.with_host(url, "google.com").toString(),
            "https://google.com/search?q=steed",
        )
        # Only a name that isn't found: a refused site exists as typed.
        refused = error_page.describe(
            url, -102, "net::ERR_CONNECTION_REFUSED", known=known
        )
        self.assertIsNone(refused["suggestion"])
        self.assertEqual(
            error_page.archive_url(url).toString(),
            "https://web.archive.org/web/https://gogle.com/search?q=steed",
        )

    def test_the_page_speaks_only_with_its_token(self):
        line = error_page.PREFIX + json.dumps({"token": "abc", "action": "retry"})
        self.assertEqual(error_page.parse(line), ("abc", "retry"))
        for bad in ("hello", error_page.PREFIX + "{", error_page.PREFIX + "[1]"):
            self.assertIsNone(error_page.parse(bad))


class ErrorPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = HTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/"
        closed = HTTPServer(("127.0.0.1", 0), Page)
        cls.closed = f"http://127.0.0.1:{closed.server_port}/gone"
        closed.server_close()  # Nothing answers there: refused.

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
        self.window.resize(1000, 700)
        self.window.show()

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

    def value(self, tab, script):
        answer = []
        webengine.run_script(
            tab.page(), script, answer.append, world=webengine.STEED_WORLD
        )
        self.wait(lambda: answer)
        return answer[0]

    def failed(self, address):
        messages = []
        self.window.status_bar.messageChanged.connect(messages.append)
        tab = self.window._new_tab(url=address, return_tab=True)
        self.wait(
            lambda: self.value(tab, "!!document.querySelector('body.steed-error h1')")
        )
        return tab, messages

    def test_an_unreachable_site_shows_steeds_page_not_chromiums(self):
        # Both design reviews: a stock Chromium page (white in a dark window,
        # Roboto, a blue Reload, ERR_NAME_NOT_RESOLVED) and a toast.
        self.window.profile_manager.registry.page_style.set_dark(True)
        tab, messages = self.failed(self.closed)
        self.assertEqual(
            self.value(tab, "document.querySelector('h1').textContent"),
            "127.0.0.1 refused to connect",
        )
        self.assertEqual(
            self.value(
                tab,
                "[...document.querySelectorAll('.actions button')]"
                ".map(b => [b.textContent, b.className])",
            ),
            [["Try again", "primary"], ["Search for it", ""], ["Ask agent", ""]],
        )
        # The code under Details, not in the way.
        self.assertEqual(
            self.value(tab, "document.querySelector('details .code').textContent"),
            "ERR_CONNECTION_REFUSED",
        )
        self.assertFalse(self.value(tab, "document.querySelector('details').open"))
        # In Steed's dark colours and type, not Chromium's white page: the
        # background its own pages have, which the cover had too.
        from PyQt6.QtGui import QColor

        background = QColor(tab.error_cover)
        self.assertLess(background.lightness(), 80)
        self.assertEqual(
            self.value(tab, "getComputedStyle(document.body).backgroundColor"),
            f"rgb({background.red()}, {background.green()}, {background.blue()})",
        )
        self.assertIn(
            "Mona Sans", self.value(tab, "getComputedStyle(document.body).fontFamily")
        )
        self.assertEqual(
            self.value(tab, "document.documentElement.dataset.theme"), "dark"
        )
        # The address bar keeps the address, with its warning sign; no toast.
        self.assertEqual(tab.url().toString(), self.closed)
        self.assertEqual(self.window.address_bar.site_kind, "warning")
        self.assertFalse(self.window.status_overlay.label.isVisible())
        self.assertNotEqual(
            self.window.status_overlay.label.text(), "Error loading page"
        )

    def test_its_buttons_try_again_search_and_ask(self):
        tab, _ = self.failed(self.closed)
        press = "document.querySelector('[data-action={}]').click(); true"
        with patch.object(tab, "reload") as reload:
            self.value(tab, press.format("retry"))
            self.wait(lambda: reload.called)
        with patch.object(self.window, "agent_message") as asked:
            self.value(tab, press.format("ask"))
            self.wait(lambda: asked.called)
        self.assertIn(self.closed, asked.call_args.args[0])
        self.assertIn("ERR_CONNECTION_REFUSED", asked.call_args.args[0])
        engine = self.window.config.get("search_engine")
        with patch.object(self.window.navigation, "navigate") as sent:
            self.value(tab, press.format("search"))
            self.wait(lambda: sent.called)
        self.assertEqual(sent.call_args.args[1].toString(), engine + "127.0.0.1")

    def test_a_name_that_isnt_found_offers_the_site_you_meant(self):
        tab, _ = self.failed(self.closed)
        # As the engine reports a name it can't find (no lookup in a test).
        self.window.history.record("https://news.example/today", "News")
        url = QUrl("https://nwes.example/today")
        self.window._show_error_page(tab, url, -105, "net::ERR_NAME_NOT_RESOLVED")
        self.wait(lambda: self.value(tab, "!!document.querySelector('.suggestion')"))
        self.assertEqual(
            self.value(tab, "document.querySelector('.suggestion').textContent"),
            "Did you mean news.example?",
        )
        self.assertEqual(
            self.value(tab, "document.querySelector('h1').textContent"),
            "Can't find nwes.example",
        )
        with patch.object(self.window.navigation, "navigate") as sent:
            self.value(
                tab, "document.querySelector('[data-action=suggestion]').click(); true"
            )
            self.wait(lambda: sent.called)
        self.assertEqual(
            sent.call_args.args[1].toString(), "https://news.example/today"
        )
        with patch.object(self.window.navigation, "navigate") as sent:
            self.value(
                tab, "document.querySelector('[data-action=archive]').click(); true"
            )
            self.wait(lambda: sent.called)
        self.assertEqual(
            sent.call_args.args[1].toString(),
            "https://web.archive.org/web/https://nwes.example/today",
        )

    def test_a_page_cant_press_its_buttons_without_the_token(self):
        tab, _ = self.failed(self.closed)
        with patch.object(tab, "reload") as reload:
            # From the page's own world, which can't see the token.
            tab.page().runJavaScript(
                "console.info("
                + json.dumps(error_page.PREFIX)
                + " + JSON.stringify({token: 'guess', action: 'retry'}))"
            )
            self.window._error_page_action(
                tab, error_page.PREFIX + json.dumps({"token": "x", "action": "retry"})
            )
            time.sleep(0.2)
            self.app.processEvents()
        self.assertFalse(reload.called)

    def test_trying_again_loads_the_page_once_it_answers(self):
        tab, _ = self.failed(self.closed)
        self.assertIsNotNone(tab.error_page)
        tab.setUrl(QUrl(self.url))
        self.wait(lambda: tab.title() == "Fine" and not tab.is_loading)
        self.assertIsNone(tab.error_page)
        self.assertFalse(self.value(tab, "!!document.querySelector('.steed-error')"))


if __name__ == "__main__":
    unittest.main()
