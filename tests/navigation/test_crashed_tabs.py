"""A tab whose page process dies: a panel with Reload, and the crash log.
A site that refuses Steed: a panel that says so, with another browser a click
away."""

import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, QUrl
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.navigation import crash_log
from browser.window.browser_window import BrowserWindow

# Akamai's answer to a browser its bot check turns away.
ACCESS_DENIED = (
    b"<html><head><title>Access Denied</title></head><body><h1>Access Denied</h1>"
    b"You don't have permission to access this server.<p>"
    b"Reference #18.8eca2c17.1795854270.25f6cdb<p>"
    b"https://errors.edgesuite.net/18.8eca2c17.1795854270.25f6cdb</body></html>"
)


# Reddit's (its network security's) answer to a browser it turns away.
REDDIT_BLOCKED = (
    "<html><body><img alt='' src='data:,'><h1>You\u2019ve been blocked by network"
    " security.</h1><p>If you think you\u2019ve been blocked by mistake, file a"
    " ticket below and we\u2019ll look into it.</p><a href='#'>File a ticket</a>"
    "</body></html>"
).encode()


# Cloudflare's "Just a moment…" page, as a site behind it first answers.
CHALLENGE = (
    b"<html><head><title>Just a moment...</title></head><body>"
    b"<noscript>Enable JavaScript and cookies to continue</noscript>"
    b"<div id='challenge'>Checking your browser</div></body></html>"
)


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"<title>Fine</title><p>fine"
        status = 200
        if self.path == "/denied":
            body, status = ACCESS_DENIED, 403
        elif self.path == "/blocked":
            body, status = REDDIT_BLOCKED, 403
        elif self.path == "/private":
            body, status = b"<title>Forbidden</title><p>Members only.", 403
        elif self.path == "/challenge":
            # Cloudflare's check: a 403 whose page runs the check and then
            # reloads the site (Stack Overflow, power review round 8).
            body, status = CHALLENGE, 403
        self.send_response(status)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class CrashedTabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = HTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/"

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

    def test_a_killed_page_shows_a_panel_and_is_logged(self):
        from browser.navigation.crash_panel import CrashLogDialog

        tab = self.window._new_tab(url=self.url, return_tab=True)
        self.wait(lambda: tab.title() == "Fine" and not tab.page().isLoading())
        self.assertIsNone(tab.crash_panel)
        # Chromium's own way to end a page's process.
        tab.page().setUrl(QUrl("chrome://kill"))
        self.wait(lambda: tab.crash_panel is not None)
        self.assertTrue(tab.crash_panel.isVisible())
        self.assertEqual(tab.crash_panel.geometry(), tab.rect())
        (entry,) = crash_log.entries(self.window.config.config_dir)
        self.assertEqual(entry["reason"], "killed")
        self.assertNotIn("Fine", repr(entry))
        dialog = CrashLogDialog(self.window.config.config_dir, self.window)
        self.assertIn("was stopped", dialog.list.item(0).text())
        dialog.clear()
        self.assertEqual(crash_log.entries(self.window.config.config_dir), [])
        dialog.deleteLater()
        # Loading again takes the panel away.
        tab.setUrl(QUrl(self.url))
        self.wait(lambda: tab.crash_panel is None and tab.title() == "Fine")

    def test_a_site_that_refuses_steed_says_so_with_another_browser(self):
        import os

        from browser.desktop import default_browser

        apps = Path(self.directory.name) / "data" / "applications"
        apps.mkdir(parents=True)
        entry = (
            "[Desktop Entry]\nType=Application\nName={name}\nExec={command} %u\n"
            "MimeType=text/html;x-scheme-handler/http;x-scheme-handler/https;\n{extra}"
        )
        for file, name, command, extra in (
            ("firefox.desktop", "Firefox Web Browser", "firefox", ""),
            ("steed.desktop", "Steed", "steed", ""),  # Not another browser.
            ("old.desktop", "Old", "old", "NoDisplay=true\n"),
        ):
            (apps / file).write_text(
                entry.format(name=name, command=command, extra=extra)
            )
        with (
            patch.dict(
                os.environ,
                {
                    "XDG_DATA_HOME": str(apps.parent),
                    "XDG_DATA_DIRS": str(Path(self.directory.name) / "none"),
                },
            ),
            patch.object(default_browser, "current", return_value=None),
        ):
            self.assertEqual(
                [b["name"] for b in default_browser.other_browsers()], ["Firefox"]
            )
            tab = self.window._new_tab(url=self.url + "denied", return_tab=True)
            self.wait(lambda: tab.crash_panel is not None)
        panel = tab.crash_panel
        self.assertTrue(panel.isVisible())
        self.assertEqual(panel.geometry(), tab.rect())
        self.assertEqual(panel.open.text(), "Open in Firefox")
        with patch("subprocess.Popen") as started:
            panel.open.click()
        self.assertEqual(started.call_args.args[0], ["firefox", self.url + "denied"])
        self.assertEqual(panel.status.text(), "Opened in Firefox.")
        # A page you may not see is the site's own answer: left as it is.
        tab.setUrl(QUrl(self.url + "private"))
        self.wait(lambda: tab.title() == "Forbidden" and not tab.page().isLoading())
        time.sleep(0.3)
        self.app.processEvents()
        self.assertIsNone(tab.crash_panel)
        # The other answer such sites give: the page's connection is reset.
        with patch.object(default_browser, "other_browsers", return_value=[]):
            self.window._load_failed(tab, tab.url(), -337)
        self.assertIsNone(tab.crash_panel.open)  # No other browser to offer.
        tab.setUrl(QUrl(self.url))
        self.wait(lambda: tab.crash_panel is None and tab.title() == "Fine")
        # Reddit's network security says so in its own words.
        tab.setUrl(QUrl(self.url + "blocked"))
        self.wait(lambda: tab.crash_panel is not None)

    def test_a_site_check_page_is_the_site_not_a_load_error(self):
        """A 403 or 503 with a page of its own (Cloudflare's check) shows that
        page: no "Error loading page", no panel over it."""
        tab = self.window._new_tab(url=self.url + "challenge", return_tab=True)
        self.wait(lambda: tab.title() == "Just a moment..." and not tab.is_loading)
        time.sleep(0.3)
        self.app.processEvents()
        self.assertNotEqual(
            self.window.status_bar.currentMessage(), "Error loading page"
        )
        self.assertIsNone(tab.crash_panel)
        # A load that really failed (nothing came back) still says so.
        self.server_down = HTTPServer(("127.0.0.1", 0), Page)
        port = self.server_down.server_port
        self.server_down.server_close()
        tab.setUrl(QUrl(f"http://127.0.0.1:{port}/"))
        self.wait(
            lambda: self.window.status_bar.currentMessage() == "Error loading page"
        )

    def test_other_browsers_start_with_the_address_in_their_place(self):
        from browser.desktop import default_browser

        with patch("subprocess.Popen") as started:
            default_browser.open_in(
                {"exec": "flatpak run org.mozilla.firefox @@u %U @@ --class=%c"},
                "https://shop.example/",
            )
            default_browser.open_in({"exec": "chromium"}, "https://shop.example/")
        self.assertEqual(
            [call.args[0] for call in started.call_args_list],
            [
                [
                    "flatpak",
                    "run",
                    "org.mozilla.firefox",
                    "@@u",
                    "https://shop.example/",
                    "@@",
                    "--class=",
                ],
                ["chromium", "https://shop.example/"],
            ],
        )


if __name__ == "__main__":
    unittest.main()
