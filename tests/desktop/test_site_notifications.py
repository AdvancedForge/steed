"""Websites' notifications come as Steed's own: where Settings → General →
Notifications says, to the window of the profile showing the site (a click
brings its tab forward), and incognito's never leave its window."""

import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.desktop.desktop_notify import DesktopNotifier
from browser.window.browser_window import BrowserWindow

PAGE = b"""<title>Deals</title><script>
async function notify(tag) {
  if (await Notification.requestPermission() !== 'granted') {
    document.title = 'refused';
    return;
  }
  const note = new Notification('Price drop', {body: 'Kettle now $38', tag});
  note.onshow = () => { document.title = 'shown'; };
  note.onclick = () => { document.title = 'clicked'; };
  window.note = note;
}
</script>"""


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, *args):
        pass


class SiteNotificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = HTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.address = f"http://127.0.0.1:{cls.server.server_port}/deals"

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
        # The site was allowed to notify (the bubble's Allow).
        allowed = patch.object(BrowserWindow, "_ask_permission", return_value=True)
        allowed.start()
        self.addCleanup(allowed.stop)
        self.desktop = []

        def shown(notifier, summary, body="", on_click=None, replaces=0):
            self.desktop.append((summary, body, on_click))
            return len(self.desktop)

        on_desktop = patch.object(DesktopNotifier, "notify", shown)
        on_desktop.start()
        self.addCleanup(on_desktop.stop)

    def tearDown(self):
        for window in reversed(self.windows):
            if not window._closing:
                window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def wait(self, predicate):
        end = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.02)
        self.fail("Timed out")

    def site(self, window):
        tab = window._new_tab(url=self.address, return_tab=True)
        self.wait(lambda: tab.title() == "Deals" and not tab.page().isLoading())
        return tab

    def notify(self, tab, tag=""):
        tab.page().runJavaScript(f"notify({tag!r})")

    def value(self, tab, script):
        found = []
        tab.page().runJavaScript(script, found.append)
        self.wait(lambda: found)
        return found[0]

    def test_inside_steed_in_its_window_and_a_click_brings_its_tab_forward(self):
        self.window.config.set("notifications_where", "steed")
        tab = self.site(self.window)
        self.window._new_tab(url="about:blank")  # Another tab in front.
        self.assertIsNot(self.window.tabs[self.window.current_tab_index], tab)
        self.notify(tab)
        self.wait(lambda: getattr(self.window, "_toasts", None))
        (toast,) = self.window._toasts
        self.assertEqual(toast.title.text(), "Price drop")
        self.assertEqual(toast.body.text(), "127.0.0.1\nKettle now $38")
        self.wait(lambda: tab.title() == "shown")  # The page hears it showed.
        self.assertEqual(self.desktop, [])
        QTest.mouseClick(toast, Qt.MouseButton.LeftButton)
        self.assertIs(self.window.tabs[self.window.current_tab_index], tab)
        self.wait(lambda: tab.title() == "clicked")

    def test_on_the_desktop_by_default_and_none_when_off(self):
        tab = self.site(self.window)
        self.window._new_tab(url="about:blank")
        self.notify(tab)
        self.wait(lambda: self.desktop)
        ((summary, body, on_click),) = self.desktop
        self.assertEqual((summary, body), ("Price drop", "127.0.0.1\nKettle now $38"))
        self.assertFalse(getattr(self.window, "_toasts", None))
        on_click()  # Clicked on the desktop: its tab comes forward.
        self.assertIs(self.window.tabs[self.window.current_tab_index], tab)
        self.assertIs(QApplication.activeWindow(), self.window)
        self.window.config.set("notifications_where", "off")
        self.notify(tab, "again")
        self.wait(lambda: self.value(tab, "window.note.tag") == "again")
        end = time.monotonic() + 0.5
        while time.monotonic() < end:
            self.app.processEvents()
        self.assertEqual(len(self.desktop), 1)
        self.assertFalse(getattr(self.window, "_toasts", None))

    def test_a_newer_one_takes_its_tags_place_and_the_page_can_close_it(self):
        self.window.config.set("notifications_where", "steed")
        tab = self.site(self.window)
        self.notify(tab, "deal")
        self.wait(lambda: len(getattr(self.window, "_toasts", [])) == 1)
        first = self.window._toasts[0]
        self.notify(tab, "deal")  # "3 new messages" after "2 new messages".
        self.wait(lambda: self.window._toasts and self.window._toasts[0] is not first)
        self.assertEqual(len(self.window._toasts), 1)
        tab.page().runJavaScript("window.note.close()")
        self.wait(lambda: not self.window._toasts)

    def test_incognito_ones_stay_inside_its_window_never_on_the_desktop(self):
        self.site(self.window)  # The same site in your own profile too.
        incognito = self.window._open_window("search")
        self.windows.append(incognito)
        tab = self.site(incognito)
        self.notify(tab)
        self.wait(lambda: getattr(incognito, "_toasts", None))
        self.assertEqual(incognito._toasts[0].title.text(), "Price drop")
        self.assertEqual(self.desktop, [])  # Desktop is the setting.
        self.assertFalse(getattr(self.window, "_toasts", None))


if __name__ == "__main__":
    unittest.main()
