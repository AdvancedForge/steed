"""Signing in to sites: staying signed in, other sites' accounts, passkeys.

Made-up accounts on local sites only. rp.localhost (the site you sign in to)
and idp.localhost (the account provider) are two sites to the engine, and
both reach the test's own server: the engine sends *.localhost to this
computer without asking any name server.
"""

import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import webengine
from browser.browser_window import BrowserWindow


class SignInSite(BaseHTTPRequestHandler):
    """A site with "Sign in with IdP" (rp.localhost) and the provider
    (idp.localhost). Every request is noted in the server's seen list."""

    def log_message(self, *args):
        pass

    def send(self, body="", status=200, kind="text/html", headers=()):
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        host = self.headers.get("Host", "").split(":")[0]
        address = urlsplit(self.path)
        query = {k: v[0] for k, v in parse_qs(address.query).items()}
        cookies = self.headers.get("Cookie", "")
        self.server.seen.append((host, address.path, cookies))
        port = self.server.server_port
        rp, idp = f"http://rp.localhost:{port}", f"http://idp.localhost:{port}"
        route = (host, address.path)
        if route == ("rp.localhost", "/"):
            user = next(
                (
                    part.split("=", 1)[1]
                    for part in cookies.split("; ")
                    if part.startswith("rp_session=")
                ),
                "",
            )
            visit = "visit=1" in cookies
            return self.send(
                f"<title>rp:{user or 'signed-out'}:{'visit' if visit else '-'}</title>"
            )
        if route == ("rp.localhost", "/callback"):
            # "Remember me": a cookie kept for 30 days, and one for this visit.
            user = query.get("user", "alice")
            return self.send(
                status=302,
                headers=[
                    (
                        "Set-Cookie",
                        f"rp_session={user}; Max-Age=2592000; Path=/; HttpOnly",
                    ),
                    ("Set-Cookie", "visit=1; Path=/"),
                    ("Location", f"{rp}/"),
                ],
            )
        if route == ("rp.localhost", "/popup"):
            return self.send(
                "<title>rp-popup</title><script>"
                "window.messages = [];"
                "addEventListener('message', e => window.messages.push("
                "{origin: e.origin, data: e.data}));"
                f"window.signIn = () => {{ window.popup = window.open("
                f"'{idp}/authorize', 'signin', 'width=480,height=600'); }};"
                "</script>"
            )
        if route == ("idp.localhost", "/authorize"):
            # The provider answers its opener and closes, as "Sign in with
            # Google/GitHub/Microsoft" pop-ups do.
            return self.send(
                "<title>idp-authorize</title><script>"
                "if (window.opener) window.opener.postMessage("
                f"{{code: 'c1', name: window.name}}, '{rp}');"
                "setTimeout(() => window.close(), 50);"
                "</script>",
                headers=[("Set-Cookie", "idp_session=alice; Path=/")],
            )
        self.send("not here", status=404, kind="text/plain")


class SignInServer:
    def __init__(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), SignInSite)
        self.server.seen = []
        self.port = self.server.server_port
        self.rp = f"http://rp.localhost:{self.port}"
        self.idp = f"http://idp.localhost:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class WindowTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.site = SignInServer()

    @classmethod
    def tearDownClass(cls):
        cls.site.close()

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

    def wait(self, predicate, message="Timed out"):
        end = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail(message)

    def evaluate(self, tab, script):
        found = []
        webengine.run_script(
            tab.page(), script, found.append, world=webengine.PAGE_WORLD
        )
        self.wait(lambda: found)
        return found[0]

    def open(self, url, title):
        tab = self.window._new_tab(url=url, return_tab=True)
        self.wait(lambda: tab.title() == title and not tab.page().isLoading())
        return tab


class PopupSignInTests(WindowTestCase):
    def test_sign_in_popup_answers_its_opener_and_closes_itself(self):
        opener = self.open(self.site.rp + "/popup", "rp-popup")
        # Another tab after it: closing the pop-up must not land there.
        self.open(self.site.rp + "/", "rp:signed-out:-")
        self.window._switch_tab(self.window.tabs.index(opener))
        before = list(self.window.tabs)
        self.evaluate(opener, "window.signIn(), true")
        self.wait(lambda: self.evaluate(opener, "window.messages.length") == 1)
        message = json.loads(
            self.evaluate(opener, "JSON.stringify(window.messages[0])")
        )
        # window.opener and the window's name reached the provider's page,
        # and its answer came from the provider's own address.
        self.assertEqual(message["origin"], self.site.idp)
        self.assertEqual(message["data"], {"code": "c1", "name": "signin"})
        # window.close() closes the pop-up's tab, as in Chrome, and the page
        # that opened it is in front again.
        self.wait(
            lambda: self.window.tabs == before,
            f"The pop-up stayed open: {[t.url().toString() for t in self.window.tabs]}",
        )
        self.assertIs(self.window.tabs[self.window.current_tab_index], opener)


if __name__ == "__main__":
    unittest.main()
