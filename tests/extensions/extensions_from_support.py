"""Profiles, windows and marker extensions for tests that bring extensions in
from other profiles."""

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
from extensions.extension_support import Pages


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

    def marked(self, tab):
        """What the marker's copy wrote on tab's page as it is, without
        loading it again ("" while it hasn't run there)."""
        found = []
        tab.page().runJavaScript(
            "document.documentElement.dataset.first || ''", found.append
        )
        end = time.monotonic() + 2
        while not found and time.monotonic() < end:
            self.app.processEvents()
        return found[0] if found else ""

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
