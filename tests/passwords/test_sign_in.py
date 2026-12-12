"""Signing in to sites: staying signed in, other sites' accounts, passkeys.

Made-up accounts on local sites only. rp.localhost (the site you sign in to)
and idp.localhost (the account provider) are two sites to the engine, and
both reach the test's own server: the engine sends *.localhost to this
computer without asking any name server.
"""

import json
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import repo
from PyQt6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PyQt6.QtTest import QTest
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import webengine
from browser.window.browser_window import BrowserWindow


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
        if route == ("rp.localhost", "/storage"):
            # localStorage and IndexedDB kept by the site ("#write" keeps
            # them), read back into window.kept.
            return self.send(
                "<title>storage</title><script>(async () => {"
                "const write = location.hash === '#write';"
                "if (write) localStorage.setItem('remember', 'yes');"
                "const db = await new Promise((done, failed) => {"
                "const open = indexedDB.open('signin', 1);"
                "open.onupgradeneeded = () => open.result.createObjectStore('s');"
                "open.onsuccess = () => done(open.result);"
                "open.onerror = () => failed(open.error); });"
                "if (write) await new Promise(done => {"
                "const t = db.transaction('s', 'readwrite');"
                "t.objectStore('s').put('yes', 'remember'); t.oncomplete = done; });"
                "const kept = await new Promise(done => {"
                "const r = db.transaction('s').objectStore('s').get('remember');"
                "r.onsuccess = () => done(r.result || null); });"
                "window.kept = {local: localStorage.getItem('remember'),"
                " indexed: kept};"
                "document.title = 'storage:done';"
                "})();</script>"
            )
        if route == ("rp.localhost", "/passkey"):
            return self.send("<title>rp-passkey</title><p>Sign in with a passkey")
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
        if route == ("rp.localhost", "/embed"):
            # The provider's frame in the site's page (silent sign-in, one-tap,
            # comment widgets): what it reports goes to window.frame.
            return self.send(
                "<title>rp-embed</title><script>"
                "addEventListener('message', e => {"
                f"if (e.origin === '{idp}') window.frame = JSON.stringify(e.data);"
                "});</script>"
                f"<iframe src='{idp}/frame?{address.query}' style='position: fixed;"
                " left: 0; top: 0; width: 300px; height: 150px; border: 0'></iframe>"
            )
        if route == ("idp.localhost", "/login"):
            # Signed in at the provider itself (its own tab, first party).
            return self.send(
                "<title>idp-signed-in</title>",
                headers=[
                    (
                        "Set-Cookie",
                        "idp_session=alice; Max-Age=3600; Path=/; Secure;"
                        " SameSite=None",
                    )
                ],
            )
        if route == ("idp.localhost", "/frame"):
            # Reports at once, or ("?click") asks when you press its button.
            return self.send(
                "<title>idp-frame</title>"
                "<button style='position: fixed; inset: 0'>Sign in</button>"
                "<script>(async () => {"
                "const seen = {has: await document.hasStorageAccess()};"
                "const report = async () => {"
                "try { await document.requestStorageAccess(); seen.asked = 'granted'; }"
                " catch (e) { seen.asked = e.name; }"
                "const answer = await fetch('/whoami', {credentials: 'include'});"
                "seen.user = await answer.text();"
                "parent.postMessage(seen, '*'); };"
                "if (location.search.includes('click') && !seen.has) {"
                "document.querySelector('button').onclick = report;"
                "parent.postMessage({ready: true}, '*');"
                "} else report();"
                "})();</script>"
            )
        if route == ("idp.localhost", "/whoami"):
            user = "alice" if "idp_session=alice" in cookies else "nobody"
            return self.send(user, kind="text/plain")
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


class RestartTests(unittest.TestCase):
    """Signed in, Steed quits and starts again: each start is a process of
    its own (tests/signin_restart.py) on the same data folder."""

    SCRIPT = repo.TESTS / "signin_restart.py"

    @classmethod
    def setUpClass(cls):
        cls.site = SignInServer()

    @classmethod
    def tearDownClass(cls):
        cls.site.close()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

    def start(self, phase, profiles=("default",), restore="on"):
        result = subprocess.run(
            [
                sys.executable,
                str(self.SCRIPT),
                "--data",
                self.directory.name,
                "--phase",
                phase,
                "--site",
                self.site.rp,
                "--profiles",
                ",".join(profiles),
                "--restore",
                restore,
            ],
            capture_output=True,
            text=True,
            timeout=180,  # A busy machine starts the engine slowly.
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        line = next(
            line for line in result.stdout.splitlines() if line.startswith("RESULT ")
        )
        return json.loads(line.removeprefix("RESULT "))

    def test_each_profile_stays_signed_in_and_incognito_forgets(self):
        profiles = ("default", "global")
        written = self.start("write", profiles)
        for profile in profiles:
            self.assertEqual(written[profile]["page"], f"rp:{profile}-user:visit")
        read = self.start("read", profiles)
        kept = {"local": "yes", "indexed": "yes"}
        for profile in profiles:
            # The "remember me" cookie, and the visit's own cookie too: Steed
            # restores your tabs, so (as Chrome's "Continue where you left
            # off") it keeps their session cookies.
            self.assertEqual(read[profile]["page"], f"rp:{profile}-user:visit")
            self.assertEqual(read[profile]["storage"], kept)
        self.assertEqual(
            read["incognito"],
            {"page": "rp:signed-out:-", "storage": {"local": None, "indexed": None}},
        )

    def test_without_restoring_tabs_the_visit_ends_but_remember_me_stays(self):
        self.start("write", restore="off")
        read = self.start("read", restore="off")
        self.assertEqual(read["default"]["page"], "rp:default-user:-")


class FedCmTests(unittest.TestCase):
    """Qt WebEngine 6.11 has FedCM but no account chooser: a request fetches
    the provider's accounts and is then dismissed (a NetworkError at once)."""

    def flags(self, given):
        from main import configure_chromium_flags

        with patch.dict(os.environ, {"QTWEBENGINE_CHROMIUM_FLAGS": given}):
            configure_chromium_flags()
            return os.environ["QTWEBENGINE_CHROMIUM_FLAGS"].split()

    def test_sites_see_no_fedcm_and_take_their_own_sign_in(self):
        self.assertIn("--disable-features=FedCm", self.flags(""))
        # Merged into features you turned off yourself, once.
        flags = self.flags("--disable-features=Mine")
        self.assertIn("--disable-features=Mine,FedCm", flags)
        self.assertEqual(sum(f.startswith("--disable-features=") for f in flags), 1)

    def test_your_own_flag_keeps_fedcm(self):
        flags = self.flags("--enable-features=FedCm")
        self.assertFalse(any("FedCm" in f for f in flags if "disable" in f))


class PasskeyTests(WindowTestCase):
    """What a site hears about passkeys and security keys (WebAuthn).

    Qt WebEngine 6.11 on Linux has no passkeys of its own and none from a
    phone; Steed keeps passkeys in its vault (browser/passwords/passkeys.py) and hands
    other requests to the engine, which reaches USB security keys."""

    CREATE = (
        "navigator.credentials.create({publicKey: {rp: {name: 'RP'},"
        " user: {id: new Uint8Array([1, 2, 3]), name: 'alice',"
        " displayName: 'Alice'}, challenge: new Uint8Array(16),"
        " pubKeyCredParams: [{type: 'public-key', alg: -7},"
        " {type: 'public-key', alg: -257}], timeout: 3000}})"
        ".then(() => window.failed = 'none', e => window.failed = e.name), true"
    )

    def test_sites_hear_at_once_which_passkeys_steed_offers(self):
        tab = self.open(self.site.rp + "/passkey", "rp-passkey")
        # The engine's own answer never came (Qt 6.11), and sites that ask
        # before offering passkeys waited for ever.
        self.evaluate(
            tab,
            "PublicKeyCredential.getClientCapabilities()"
            ".then(c => window.caps = JSON.stringify(c)), true",
        )
        self.wait(lambda: self.evaluate(tab, "window.caps || ''"))
        caps = json.loads(self.evaluate(tab, "window.caps"))
        self.assertTrue(caps["passkeyPlatformAuthenticator"])
        self.assertTrue(caps["userVerifyingPlatformAuthenticator"])
        self.assertTrue(caps["conditionalGet"])
        self.assertFalse(caps["hybridTransport"])
        self.assertFalse(caps["conditionalCreate"])

    def test_security_keys_still_work_after_a_site_asks(self):
        # Asking the engine broke the page's later requests to it: each failed
        # at once ("NotSupportedError"), so a security key was never asked.
        self.window.config.set("steed_passkeys", False)
        tab = self.open(self.site.rp + "/passkey", "rp-passkey")
        self.evaluate(tab, "PublicKeyCredential.getClientCapabilities(), true")
        self.evaluate(
            tab,
            "window.stop = new AbortController();"
            + self.CREATE.replace(
                "timeout: 3000}", "timeout: 60000}, signal: window.stop.signal"
            ),
        )
        time.sleep(1.5)
        self.app.processEvents()
        self.assertEqual(self.evaluate(tab, "window.failed || ''"), "")
        self.evaluate(tab, "window.stop.abort(), true")
        self.wait(lambda: self.evaluate(tab, "window.failed || ''"))
        self.assertEqual(self.evaluate(tab, "window.failed"), "AbortError")

    def test_a_security_key_request_says_it_waits_and_keeps_the_time_limit(self):
        # The engine showed nothing while it waited for a key, and waited on
        # past the site's time limit (Qt 6.11).
        self.window.config.set("steed_passkeys", False)
        tab = self.open(self.site.rp + "/passkey", "rp-passkey")
        bar = self.window.passkey_bar
        self.evaluate(tab, self.CREATE)
        self.wait(bar.isVisible, "Steed didn't say it waits for a security key")
        self.assertIn("security key", bar.label.text())
        self.assertIn("rp.localhost", bar.label.text())
        self.wait(lambda: self.evaluate(tab, "window.failed || ''"))
        self.assertEqual(self.evaluate(tab, "window.failed"), "NotAllowedError")
        self.wait(lambda: not bar.isVisible())

    def test_cancel_ends_the_wait_for_a_security_key(self):
        self.window.config.set("steed_passkeys", False)
        tab = self.open(self.site.rp + "/passkey", "rp-passkey")
        bar = self.window.passkey_bar
        self.evaluate(tab, self.CREATE.replace("timeout: 3000", "timeout: 60000"))
        self.wait(bar.isVisible)
        self.assertEqual(bar.later.text(), "Cancel")
        bar.later.click()
        self.assertFalse(bar.isVisible())
        self.wait(lambda: self.evaluate(tab, "window.failed || ''"))
        self.assertEqual(self.evaluate(tab, "window.failed"), "NotAllowedError")


class ProviderFrameTests(WindowTestCase):
    """The account provider's frame inside the site's page, with Block
    third-party cookies on (a new install's choice)."""

    def frame_report(self, tab=None):
        if tab is None:
            self.open(self.site.idp + "/login", "idp-signed-in")
            tab = self.open(self.site.rp + "/embed", "rp-embed")
        self.wait(lambda: '"user"' in self.evaluate(tab, "window.frame || ''"))
        return json.loads(self.evaluate(tab, "window.frame"))

    def test_a_frame_asking_after_a_click_offers_to_allow_them(self):
        # As Chrome asks "Allow idp to use cookies on rp?": Steed offers to
        # let that provider use them on that site (only it: the pair, as
        # Chrome grants), and the page loads again.
        self.open(self.site.idp + "/login", "idp-signed-in")
        tab = self.open(self.site.rp + "/embed?click", "rp-embed")
        self.wait(lambda: "ready" in self.evaluate(tab, "window.frame || ''"))
        self.click_frame(tab)
        self.assertEqual(
            self.frame_report(tab),
            {"has": False, "asked": "NotAllowedError", "user": "nobody"},
        )
        self.wait(lambda: self.offers(), "Steed offered nothing")
        offer = self.offers()[0]
        self.assertIn("idp.localhost", offer.title.text())
        self.assertIn("rp.localhost", offer.body.text())
        self.assertIn("only idp.localhost, only on rp.localhost", offer.body.text())
        # For 30 days, as Chrome's grant.
        self.assertIn("for 30 days", offer.body.text())
        self.evaluate(tab, "window.frame = '', true")
        offer.on_click()
        values = self.window._site_settings().get("rp.localhost")
        self.assertEqual(list(values["storage_access"]), ["idp.localhost"])
        self.assertAlmostEqual(
            values["storage_access"]["idp.localhost"],
            time.time() + 30 * 24 * 3600,
            delta=120,
        )
        self.assertEqual(values["third_party_cookies"], "block")
        self.assertEqual(
            self.frame_report(tab), {"has": True, "asked": "granted", "user": "alice"}
        )
        # The site menu lists it, to take it back.
        self.window._switch_tab(self.window.tabs.index(tab))
        self.window._show_site_menu()
        frames = next(
            action.menu()
            for action in self.window.site_menu.actions()
            if action.text() == "Frames allowed their cookies"
        )
        (granted,) = frames.actions()
        self.assertEqual(granted.text(), "idp.localhost")
        self.assertTrue(granted.isChecked())
        # It says until when.
        self.assertTrue(granted.property("steed_detail").startswith("Until "))
        self.assertIn("until", granted.statusTip())
        granted.setChecked(False)
        self.window.site_menu.close()
        self.assertEqual(
            self.window._site_settings().get("rp.localhost")["storage_access"], {}
        )

    def test_no_offer_without_a_click(self):
        # A frame asking on its own (an ad, say) gets no for an answer, and
        # Steed doesn't bother you with it.
        self.frame_report()
        self.app.processEvents()
        self.assertEqual(self.offers(), [])

    def click_frame(self, tab):
        """Click the frame's button (a few times: the first can come before
        the frame takes clicks)."""
        for _ in range(10):
            QTest.mouseClick(
                tab.focusProxy() or tab,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(60, 60),
            )
            end = time.monotonic() + 1
            while time.monotonic() < end:
                self.app.processEvents()
                if '"user"' in self.evaluate(tab, "window.frame || ''"):
                    return
                time.sleep(0.05)

    def offers(self):
        return [
            toast
            for toast in getattr(self.window, "_toasts", [])
            if toast.about == "storage-access"
        ]

    def test_blocked_the_frame_has_no_cookies_and_no_access(self):
        self.assertEqual(
            self.frame_report(),
            {"has": False, "asked": "NotAllowedError", "user": "nobody"},
        )

    def test_allowed_on_the_site_the_frame_has_access_when_it_asks(self):
        # Site menu → Allow third-party cookies: the frame has its cookies,
        # and asking for them (Storage Access API) says yes, as in Chrome.
        # Qt 6.11 refused every request, so sites that ask stayed signed out.
        self.window._site_settings().set("rp.localhost", "third_party_cookies", "allow")
        self.assertEqual(
            self.frame_report(), {"has": True, "asked": "granted", "user": "alice"}
        )


class StorageAccessPairTests(unittest.TestCase):
    """What allowing one provider on one site lets through: its frames'
    cookies on that site's pages, and nothing else."""

    def test_only_the_pair_keeps_its_cookies(self):
        from types import SimpleNamespace

        from PyQt6.QtCore import QUrl

        # A grant names the two sites and when it ends (never, here).
        allow = webengine.CookieFilter(
            (True, frozenset(), frozenset({("idp.example", "rp.example", math.inf)}))
        )

        def asks(page, frame, third_party=True):
            return allow(
                SimpleNamespace(
                    firstPartyUrl=QUrl(f"https://{page}/"),
                    origin=QUrl(f"https://{frame}/frame"),
                    thirdParty=third_party,
                )
            )

        self.assertTrue(asks("rp.example", "idp.example"))
        self.assertTrue(asks("www.rp.example", "accounts.idp.example"))
        self.assertFalse(asks("rp.example", "ads.example"))
        self.assertFalse(asks("other.example", "idp.example"))
        self.assertFalse(asks("rp.example", "notidp.example"))
        self.assertTrue(asks("other.example", "other.example", third_party=False))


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
