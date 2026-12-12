"""The third-party cookie filter: one per cookie store, installed once, its
rules swapped in whole (browser/webengine.py).

The engine calls a cookie store's filter on its IO thread. Replacing the filter
(PyQt's setCookieFilter) freed the Python function the IO thread was about to
call: Steed crashed in PyObject_CallObject under
QWebEngineCookieStorePrivate::canAccessCookies, from
ContentSettingsManagerQt::AllowStorageAccess (three core dumps in full-suite
runs, December 2026). Made-up sites under localhost, a local server.
"""

import subprocess
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

import repo
from PyQt6 import sip
from PyQt6.QtCore import QObject, QUrl
from PyQt6.QtWebEngineWidgets import QWebEngineView
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import webengine

FRAMES = 6


class Sites(BaseHTTPRequestHandler):
    """rp.localhost/ holds frames of idp0..idpN.localhost, which keep reading
    and writing cookies and local storage and asking for storage access; the
    page makes new frames all the while, each a fresh storage-access check."""

    def do_GET(self):
        host = self.headers.get("Host", "").split(":")[0]
        port = self.server.server_port
        path = urlsplit(self.path).path
        if host == "rp.localhost" and path == "/":
            frames = "".join(
                f"'http://idp{n}.localhost:{port}/frame'," for n in range(FRAMES)
            )
            body = (
                "<title>rp</title><script>"
                f"const frames = [{frames}]; let made = 0;"
                "setInterval(() => {"
                " const frame = document.createElement('iframe');"
                " frame.src = frames[made++ % frames.length];"
                " (document.body || document.documentElement).append(frame);"
                " if (document.querySelectorAll('iframe').length > 12)"
                "  document.querySelector('iframe').remove();"
                " window.made = made;"
                "}, 15);</script>"
            )
        elif path == "/frame":
            body = (
                "<script>"
                # Asking as it goes, too.
                "addEventListener('pagehide', () => {"
                " try { localStorage.setItem('bye', '1'); } catch (e) {}"
                " document.cookie = 'bye=1; SameSite=None'; });"
                "setInterval(() => {"
                " document.cookie = 'k=' + Math.random() + '; SameSite=None';"
                " void document.cookie;"
                " try { localStorage.setItem('k', '1'); } catch (e) {}"
                " document.hasStorageAccess().catch(() => {});"
                " fetch('/ping', {credentials: 'include'}).catch(() => {});"
                "}, 5);</script>"
            )
        else:
            body = "pong"
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Set-Cookie", "seen=1; Path=/")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class FakeStore:
    def __init__(self):
        self.filters = []

    def setCookieFilter(self, callback):
        self.filters.append(callback)


class FakeProfile:
    def __init__(self):
        self.store = FakeStore()

    def cookieStore(self):
        return self.store

    def setProperty(self, name, value):
        setattr(self, "_" + name, value)


def request(page, frame, third_party=True):
    return SimpleNamespace(
        firstPartyUrl=QUrl(f"https://{page}/"),
        origin=QUrl(f"https://{frame}/frame"),
        thirdParty=third_party,
    )


class InstalledOnceTests(unittest.TestCase):
    def test_one_filter_per_store_whatever_the_rules_become(self):
        profile = FakeProfile()
        webengine.block_third_party_cookies(profile, True)
        for n in range(200):
            webengine.block_third_party_cookies(
                profile,
                n % 3 != 0,
                [f"site{n}.example"],
                [(f"idp{n}.example", "rp.example")],
            )
        webengine.block_third_party_cookies(
            profile, True, [], [("idp.example", "rp.example")]
        )
        self.assertEqual(len(profile.store.filters), 1)
        (allow,) = profile.store.filters
        # It answers with the latest rules.
        self.assertTrue(allow(request("rp.example", "idp.example")))
        self.assertFalse(allow(request("rp.example", "idp7.example")))
        self.assertFalse(allow(request("site199.example", "ads.example")))
        self.assertTrue(allow(request("ads.example", "ads.example", False)))
        webengine.block_third_party_cookies(profile, False)
        self.assertTrue(allow(request("rp.example", "ads.example")))
        self.assertEqual(len(profile.store.filters), 1)
        # Kept alive for the process's life, even when its profile goes.
        self.assertIn(allow, webengine.COOKIE_FILTERS)

    def test_a_profile_that_never_blocks_has_no_python_filter(self):
        profile = FakeProfile()
        for _ in range(3):
            webengine.block_third_party_cookies(profile, False, ["a.example"])
        self.assertEqual(profile.store.filters, [])


class GrantTests(unittest.TestCase):
    """A frame's grant to use its cookies (Storage Access), as Chrome's: the
    provider's site on the page's site, each its registrable domain by the
    public-suffix list (Qt's own, offline), for 30 days."""

    @staticmethod
    def allow(pairs):
        profile = FakeProfile()
        webengine.block_third_party_cookies(profile, True, [], pairs)
        return profile.store.filters[0]

    def test_a_grant_covers_the_providers_site_on_the_pages_site(self):
        allow = self.allow([("accounts.idp.co.uk", "www.rp.example", time.time() + 60)])
        # A provider signs in from several hosts of its site, and any page of
        # the site may embed it.
        self.assertTrue(allow(request("rp.example", "accounts.idp.co.uk")))
        self.assertTrue(allow(request("rp.example", "apis.idp.co.uk")))
        self.assertTrue(allow(request("shop.rp.example", "idp.co.uk")))
        # Not another site under the same public suffix, nor another site's
        # pages.
        self.assertFalse(allow(request("rp.example", "other.co.uk")))
        self.assertFalse(allow(request("rp.example", "idp.example")))
        self.assertFalse(allow(request("other.example", "accounts.idp.co.uk")))

    def test_a_site_under_a_public_suffix_is_a_site_of_its_own(self):
        until = time.time() + 60
        allow = self.allow([("alice.github.io", "rp.example", until)])
        self.assertTrue(allow(request("rp.example", "www.alice.github.io")))
        self.assertFalse(allow(request("rp.example", "mallory.github.io")))
        # Given to a public suffix itself, it reaches none of the sites under it.
        allow = self.allow([("github.io", "rp.example", until)])
        self.assertTrue(allow(request("rp.example", "github.io")))
        self.assertFalse(allow(request("rp.example", "alice.github.io")))
        # Addresses and one-word names are their own sites.
        allow = self.allow([("127.0.0.1", "localhost", until)])
        self.assertTrue(allow(request("localhost", "127.0.0.1")))
        self.assertFalse(allow(request("localhost", "127.0.0.2")))
        self.assertEqual(webengine.registrable_domain("www.bbc.co.uk"), "bbc.co.uk")
        self.assertEqual(webengine.registrable_domain("a.b.idp.example"), "idp.example")

    def test_a_grant_ends_at_its_time(self):
        now = time.time()
        allow = self.allow([("idp.example", "rp.example", now + 60)])
        self.assertTrue(allow(request("rp.example", "idp.example")))
        with patch("time.time", return_value=now + 61):
            self.assertFalse(allow(request("rp.example", "idp.example")))


class StressTests(unittest.TestCase):
    """Rules changing all the time while frames check cookies and storage
    access on the engine's IO thread: Steed must not crash."""

    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Sites)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_rules_change_while_frames_ask(self):
        directory = TemporaryDirectory(ignore_cleanup_errors=True)
        keep_directory(directory)
        holder = QObject()
        root = Path(directory.name)
        profile = webengine.stored_profile(
            "stress",
            holder,
            storage=root / "storage",
            cache=root / "cache",
            keep_session_cookies=False,
        )
        page = webengine.Page(profile)
        # Shown, so its timers aren't slowed as a hidden page's are.
        view = QWebEngineView()
        view.setPage(page)
        view.resize(900, 700)
        view.show()
        port = self.server.server_port
        # The store tells of cookies on the main thread, so a cookie it hands
        # a slot is only used (and copied, if kept: cookie_manager.CookieInfo)
        # while that thread runs the slot, never by another thread meanwhile.
        threads = set()
        webengine.cookie_store(profile).cookieAdded.connect(
            lambda cookie: threads.add(threading.get_ident())
        )
        page.setUrl(QUrl(f"http://rp.localhost:{port}/"))
        made = []

        def frames_made():
            made.clear()
            page.runJavaScript("window.made || 0", made.append)
            end = time.monotonic() + 2
            while not made and time.monotonic() < end:
                self.app.processEvents()
            return made[0] if made else 0

        end = time.monotonic() + WAIT_SECONDS
        while frames_made() < 20 and time.monotonic() < end:
            time.sleep(0.01)
        self.assertGreaterEqual(frames_made(), 20, "the page made no frames")
        changes, start = 0, time.monotonic()
        while time.monotonic() - start < 8:
            changes += 1
            n = changes % FRAMES
            webengine.block_third_party_cookies(
                profile,
                changes % 7 != 0,
                [f"other{changes}.localhost"] if changes % 2 else [],
                [(f"idp{n}.localhost", "rp.localhost")],
            )
            # Memory a freed filter had is soon another object's.
            junk = [tuple(range(n, n + 16)) for n in range(64)]
            del junk
            # Let the IO thread in between changes.
            self.app.processEvents()
            time.sleep(0.0005)
        self.assertGreater(changes, 1000)
        self.assertGreater(frames_made(), 100)
        self.assertEqual(threads, {threading.get_ident()})
        # Pages first, then the profile, as Steed lets them go.
        view.setPage(None)
        sip.delete(page)
        sip.delete(view)
        webengine.delete_profile(profile)
        self.assertTrue(sip.isdeleted(profile))


class WindowStressTests(unittest.TestCase):
    """Windows closing while their pages ask for cookies and storage access:
    their profiles (each window here has a home, and so a registry, of its
    own) go as the last window of each closes, as in the tests that crashed
    (test_command_palette's tearDown, December 2026)."""

    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Sites)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_windows_close_while_frames_ask(self):
        from unittest.mock import patch

        from PyQt6.QtCore import QCoreApplication, QEvent

        from browser.window.browser_window import BrowserWindow

        port = self.server.server_port
        for round_ in range(6):
            directory = TemporaryDirectory(ignore_cleanup_errors=True)
            keep_directory(directory)
            with patch("pathlib.Path.home", return_value=Path(directory.name)):
                window = BrowserWindow()
                window.config.set("block_third_party_cookies", True)
                window.profile_manager.refresh_settings()
                window.show()
                tabs = [
                    window._new_tab(
                        url=f"http://rp.localhost:{port}/?{round_}-{n}",
                        return_tab=True,
                    )
                    for n in range(4)
                ]
                # A page of the profile that outlives the window's close, as
                # a window's other pages can: it goes with the window, later.
                extra = webengine.Page(window.profile_manager.current_profile, window)
                extra.setUrl(QUrl(f"http://rp.localhost:{port}/?extra{round_}"))
                end = time.monotonic() + 2.5
                while time.monotonic() < end:
                    self.app.processEvents()
                    time.sleep(0.005)
                self.assertTrue(all(tab.title() == "rp" for tab in tabs))
                profile = window.profile_manager.current_profile
                window.close()
                self.assertTrue(sip.isdeleted(profile))
                # Its other page went first: else Qt frees the profile's
                # store only as that page goes, a moment later, as in
                # test_command_palette's tearDown.
                went_first = sip.isdeleted(extra)
                if not went_first:
                    extra.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                # As tests and Steed go on: events, more pages elsewhere.
                end = time.monotonic() + 1
                while time.monotonic() < end:
                    self.app.processEvents()
                    time.sleep(0.005)
                self.assertTrue(went_first)


class PageWatchTests(unittest.TestCase):
    """Pages are noted under their profile through a watcher's own slots,
    never a Python function of the page's: one connected to a page's
    destroyed() ran freed code as the page went (test_routines, full suite,
    December 2026; not reproduced alone)."""

    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def test_pages_going_as_routines_let_them_go_are_counted(self):
        import gc

        from PyQt6.QtCore import QTimer

        directory = TemporaryDirectory(ignore_cleanup_errors=True)
        keep_directory(directory)
        holder = QObject()
        root = Path(directory.name)
        profile = webengine.stored_profile(
            "watched",
            holder,
            storage=root / "storage",
            cache=root / "cache",
            keep_session_cookies=False,
        )
        webengine.block_third_party_cookies(profile, True)
        owner = QObject()
        done = []

        def one():
            # As routines read a page: a background page, let go of from a
            # slot of its own once it has loaded, its wrapper soon unused.
            page = webengine.background_page(profile, owner)

            def finish():
                if not sip.isdeleted(page):
                    page.deleteLater()
                done.append(True)
                gc.collect()

            page.loadFinished.connect(lambda ok: QTimer.singleShot(0, finish))
            page.setUrl(QUrl("data:text/html,<title>read</title>text"))

        for _ in range(60):
            one()
        end = time.monotonic() + WAIT_SECONDS
        while (len(done) < 60 or profile.steed_watch.live) and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.001)
        self.assertEqual(len(done), 60)
        self.assertEqual(profile.steed_watch.live, 0)
        self.assertEqual(profile.steed_watch.left(), [])
        webengine.delete_profile(profile)
        self.assertTrue(sip.isdeleted(profile))


QUIT = r"""
import sys, threading, time
from pathlib import Path
from tempfile import TemporaryDirectory
from http.server import ThreadingHTTPServer
from browser.webengine import prepare_engine_environment
prepare_engine_environment()
from PyQt6 import sip
from PyQt6.QtCore import QObject, QUrl
from PyQt6.QtWidgets import QApplication
from PyQt6.QtWebEngineWidgets import QWebEngineView
from browser import webengine
from browser.engine.qt_cleanup import finish
from profiles.test_cookie_filter import Sites
app = QApplication(["steed-quit-check"])
server = ThreadingHTTPServer(("127.0.0.1", 0), Sites)
threading.Thread(target=server.serve_forever, daemon=True).start()
directory = TemporaryDirectory(ignore_cleanup_errors=True)
holder = QObject()
root = Path(directory.name)
profile = webengine.stored_profile(
    "quit", holder, storage=root / "s", cache=root / "c", keep_session_cookies=False
)
webengine.block_third_party_cookies(profile, True)
page = webengine.Page(profile)
view = QWebEngineView()
view.setPage(page)
view.show()
page.setUrl(QUrl(f"http://rp.localhost:{server.server_port}/"))
end = time.monotonic() + 3
while time.monotonic() < end:
    app.processEvents()
    time.sleep(0.005)
# As Steed quits: pages, then profiles, then the application, while Python
# is whole.
view.setPage(None)
sip.delete(page)
sip.delete(view)
webengine.delete_profile(profile)
sip.delete(holder)
finish(app)
print("engine gone before Python's end:", sip.isdeleted(app), flush=True)
"""


class QuitTests(unittest.TestCase):
    def test_the_engine_goes_before_python_ends(self):
        # The engine's IO thread calls the cookie filters: it must have
        # stopped before the interpreter starts shutting down, or it would
        # call into a Python that is going.
        tests = repo.TESTS
        env = {
            **__import__("os").environ,
            "PYTHONPATH": f"{tests.parent}:{tests}",
            "QT_QPA_PLATFORM": "offscreen",
        }
        done = subprocess.run(
            [sys.executable, "-X", "faulthandler", "-c", QUIT],
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr[-3000:])
        self.assertIn("engine gone before Python's end: True", done.stdout)
