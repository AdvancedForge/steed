"""A local site and a page on a profile with ad blocking, for the ad
blocker's tests: pages that imitate ad scripts, served from 127.0.0.1 (and
localhost, another site) on a port of their own."""

import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import QUrl
from PyQt6.QtWebEngineCore import QWebEnginePage
from qt_test_support import WAIT_SECONDS, application

from browser import webengine
from browser.config import Config
from browser.privacy.ad_blocker import AdBlocker


class Site:
    """Serves pages (path: (MIME type, text)); "PORT" in them is the port."""

    def __init__(self, pages):
        self.pages = pages
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                found = site.pages.get(self.path.split("?", 1)[0])
                if found is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                mime, text = found
                body = text.replace("PORT", str(site.port)).encode()
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def url(self, path, host="127.0.0.1"):
        return f"http://{host}:{self.port}{path}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Blocking:
    """An ad blocker (its own temporary home) attached to a fresh profile."""

    def __init__(self):
        self.app = application()
        self.home = tempfile.TemporaryDirectory()
        self._home = patch("pathlib.Path.home", return_value=Path(self.home.name))
        self._home.start()
        self.config = Config()
        self.service = AdBlocker(self.config)
        self.profile = webengine.private_profile()
        self.service.attach(self.profile)
        self.pages = []

    def load(self, url):
        """A page on the profile once it has loaded url."""
        page = QWebEnginePage(self.profile)
        self.pages.append(page)
        loaded = []
        page.loadFinished.connect(loaded.append)
        page.load(QUrl(url))
        self.wait(lambda: loaded)
        return page

    def evaluate(self, page, script):
        answers = []
        page.runJavaScript(script, webengine.PAGE_WORLD, answers.append)
        self.wait(lambda: answers)
        return answers[0]

    def wait_for(self, page, script, expected=True):
        """script's value once it is expected (or the last one seen)."""
        end = time.monotonic() + WAIT_SECONDS
        value = None
        while time.monotonic() < end:
            value = self.evaluate(page, script)
            if value == expected:
                break
            self.pause(0.05)
        return value

    def wait(self, condition):
        end = time.monotonic() + WAIT_SECONDS
        while not condition() and time.monotonic() < end:
            self.pause(0.01)
        if not condition():
            raise AssertionError("timed out")

    def pause(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)

    def close(self):
        # Pages before their profile.
        for page in self.pages:
            if not sip.isdeleted(page):
                page.deleteLater()
        self.pause(0.1)
        self.profile.deleteLater()
        self.pause(0.1)
        self._home.stop()
        self.home.cleanup()
