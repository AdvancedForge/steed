"""Tracking parameters, HTTPS first, forgetting sites, fingerprinting resistance."""

import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, QUrl
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import webengine
from browser.privacy import privacy
from browser.window.browser_window import BrowserWindow


class Config(dict):
    def get(self, key, default=None):
        return super().get(key, default)


# Google's answer to a search from an address it has flagged (recorded
# 2026-11-29): the search redirects to its bot check, whose continue= holds
# the search unencoded, and the check answers 429 with its captcha page.
SORRY = (
    "/sorry/index?continue=http://127.0.0.1:{port}/search%3Fq%3Dsony%2Bwh-1000xm6"
    "%26sei%3DUHQLa7OfN4SNruEPmv2CuA0&q=EhAmB_6o9KM7AArDC8WjS2yhGNHordgGIjCPE"
)
SEARCH_HINTS = (
    "Sec-CH-Prefers-Color-Scheme, Downlink, RTT, Sec-CH-UA-Form-Factors, "
    "Sec-CH-UA-Platform, Sec-CH-UA-Platform-Version, Sec-CH-UA-Full-Version, "
    "Sec-CH-UA-Arch, Sec-CH-UA-Model, Sec-CH-UA-Bitness, "
    "Sec-CH-UA-Full-Version-List, Sec-CH-UA-WoW64"
)
CAPTCHA = (
    b"<html><head><title>https://www.google.com/search?q=sony</title></head>"
    b"<body><div id=infoDiv>Our systems have detected unusual traffic from your"
    b" computer network.</div><form id=captcha-form action=index method=post>"
    b"<div id=recaptcha class=g-recaptcha></div></form></body></html>"
)


class Site(BaseHTTPRequestHandler):
    paths = []

    def do_GET(self):
        Site.paths.append(self.path)
        if self.path.startswith("/search"):
            self.send_response(302)
            port = self.server.server_port
            self.send_header("Location", SORRY.format(port=port))
            self.send_header("Accept-CH", SEARCH_HINTS)
            self.send_header("Set-Cookie", "AEC=abc; Path=/; HttpOnly; SameSite=lax")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path == "/go":
            self.redirect("/landing?id=1&utm_source=news")
            return
        if self.path == "/framed":
            # Empty frames in the page itself: browserleaks.com's runs no
            # scripts (sandboxed), so no copy of Steed's runs in it either.
            self.page(
                b"<title>Site</title><p>hi<iframe id=f></iframe>"
                b"<iframe id=s sandbox=allow-same-origin></iframe>"
            )
            return
        if self.path == "/send":
            body = (
                b"<title>Send</title><form method=post action=/sent>"
                b"<input name=a value=1></form>"
                b"<script>document.forms[0].submit()</script>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/sorry/"):
            self.send_response(429)
            self.send_header("Content-Type", "text/html")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.send_header("Server", "scaffolding on HTTPServer2")
            self.send_header("Content-Length", str(len(CAPTCHA)))
            self.end_headers()
            self.wfile.write(CAPTCHA)
            return
        body = b"<title>Site</title><p>hi"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Set-Cookie", "visit=1; Path=/; Max-Age=3600")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        Site.paths.append("POST " + self.path)
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.redirect("/landing?id=2&utm_source=mail", 303)

    def page(self, body):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def redirect(self, location, status=302):
        self.send_response(status)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


class RuleTests(unittest.TestCase):
    def tearDown(self):
        privacy.http_only.clear()

    def test_addresses_are_cleaned_and_upgraded(self):
        on = Config()
        self.assertEqual(
            privacy.navigation("http://example.com/a?utm_source=x&id=1&fbclid=z", on),
            "https://example.com/a?id=1",
        )
        for local in (
            "http://localhost/",
            "http://127.0.0.1/",
            "http://printer/",
            "http://box.local/",
            "http://example.com:8080/",
            "http://[::1]/",
        ):
            self.assertEqual(privacy.navigation(local, on), local, local)
        off = Config(strip_tracking=False, https_first=False)
        self.assertEqual(
            privacy.navigation("http://example.com/?utm_source=x", off),
            "http://example.com/?utm_source=x",
        )
        self.assertEqual(
            privacy.fallback("https://example.com/a", "http://example.com/a"),
            "http://example.com/a",
        )
        # Remembered: not upgraded again this session.
        self.assertEqual(
            privacy.navigation("http://example.com/b", on), "http://example.com/b"
        )
        self.assertIsNone(privacy.fallback("https://a.com/", "http://b.com/"))
        self.assertEqual(privacy.site_of("www.Example.com"), "example.com")


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        Site.paths = []
        self.window = BrowserWindow()
        self.window.resize(1000, 700)
        self.window.show()

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()
        privacy.http_only.clear()

    def wait(self, predicate):
        end = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def evaluate(self, tab, script):
        found = []
        webengine.run_script(
            tab.page(), script, found.append, world=webengine.PAGE_WORLD
        )
        self.wait(lambda: found)
        return found[0]

    def open(self, url):
        tab = self.window._new_tab(url=url, return_tab=True)
        self.wait(lambda: tab.title() == "Site" and not tab.page().isLoading())
        return tab

    def test_tracking_https_fallback_forgetting_and_fingerprints(self):
        # Tracking parameters never reach the site.
        tab = self.open(self.origin + "/page?utm_source=mail&id=7&gclid=abc")
        self.assertEqual(Site.paths[-1], "/page?id=7")
        self.assertEqual(tab.url().toString(), self.origin + "/page?id=7")

        # An upgraded address the site cannot serve over HTTPS loads as asked:
        # a failed upgraded load (as the engine reports it) falls back.
        secure = self.origin.replace("http:", "https:") + "/plain"
        tab.page().site_compatibility.upgraded = (secure, self.origin + "/plain")
        self.window._on_load_finished(tab, False)
        # The tab shows the new address, the old page's title and no loading
        # the moment the load is asked for, before anything reaches the site:
        # wait for the site to be asked, then for the page to finish.
        self.wait(lambda: "/plain" in Site.paths)
        self.wait(
            lambda: (
                tab.url().toString() == self.origin + "/plain"
                and tab.title() == "Site"
                and not tab.page().isLoading()
            )
        )
        self.assertIn("127.0.0.1", privacy.http_only)

        # A site set to be forgotten loses its cookies with its last tab.
        manager = self.window.cookie_manager
        self.wait(lambda: manager.get_cookies_for_domain("127.0.0.1"))
        self.window._site_settings().set("127.0.0.1", "forget", "forget")
        self.window._close_tab(self.window.tabs.index(tab))
        self.wait(lambda: not manager.get_cookies_for_domain("127.0.0.1"))

        # Fingerprinting resistance, once switched on, for new pages.
        tab = self.open(self.origin + "/before")
        cores = "navigator.hardwareConcurrency"
        self.window.config.set("resist_fingerprinting", True)
        self.window.profile_manager.refresh_settings()
        guarded = self.open(self.origin + "/after")
        # What bot checks read stays as Chrome reports it: an empty plugin
        # list or made-up hardware values get a browser refused by them.
        for value in (
            cores,
            "navigator.deviceMemory",
            "navigator.plugins.length",
            "navigator.mimeTypes.length",
            "navigator.languages.join()",
        ):
            self.assertEqual(
                self.evaluate(guarded, value), self.evaluate(tab, value), value
            )
        canvas = (
            "(() => { const c = document.createElement('canvas'); c.width = c.height = 64;"
            " const x = c.getContext('2d'); x.fillStyle = '#808080';"
            " x.fillRect(0, 0, 64, 64); return [...x.getImageData(0, 0, 64, 64).data]"
            ".filter((v, i) => i % 4 === 0 && v !== 128).length; })()"
        )
        self.assertGreater(self.evaluate(guarded, canvas), 0)
        self.assertEqual(self.evaluate(tab, canvas), 0)
        # A picture read twice is the same both times (it used to come back
        # changed and unchanged in turn, giving the real one away), and
        # reading it leaves the page's own canvas alone.
        drawn = (
            "(() => { const c = document.createElement('canvas'); c.width = c.height = 64;"
            " const x = c.getContext('2d'); x.fillStyle = '#808080';"
            " x.fillRect(0, 0, 64, 64); x.fillStyle = '#f60';"
            " x.fillText('Steed', 4, 30); const first = c.toDataURL();"
            " const pixels = () => [...x.getImageData(0, 0, 64, 64).data].join();"
            " const before = pixels(); const second = c.toDataURL();"
            " return [first === second, before === pixels(), first]; })()"
        )
        same, untouched, picture = self.evaluate(guarded, drawn)
        self.assertTrue(same)
        self.assertTrue(untouched)
        self.assertNotEqual(picture, self.evaluate(tab, drawn)[2])
        # Each site gets a picture of its own, so a test site finding this
        # one unique is the protection working (Settings says so).
        other = self.open(self.origin.replace("127.0.0.1", "localhost") + "/after")
        self.assertNotEqual(self.evaluate(other, drawn)[2], picture)
        # Rendered sound changes too, inaudibly, the same on every read.
        audio = (
            "(() => { window.steedAudio = null;"
            " const c = new OfflineAudioContext(1, 5000, 44100);"
            " const o = c.createOscillator(); o.type = 'triangle';"
            " o.frequency.value = 10000; o.connect(c.destination); o.start(0);"
            " c.startRendering().then(b => { const sum = () => { let a = 0;"
            " const d = b.getChannelData(0);"
            " for (let i = 4500; i < 5000; i++) a += Math.abs(d[i]); return a; };"
            " const copied = new Float32Array(5000); b.copyFromChannel(copied, 0);"
            " window.steedAudio = [sum(), sum(), copied[4600] === b.getChannelData(0)[4600]]; });"
            " return true; })()"
        )

        def rendered(page):
            self.evaluate(page, audio)
            found = []
            self.wait(
                lambda: (
                    found.append(self.evaluate(page, "window.steedAudio")) or found[-1]
                )
            )
            return found[-1]

        plain = rendered(tab)
        first, again, same = rendered(guarded)
        self.assertEqual(first, again)
        self.assertTrue(same)
        self.assertNotEqual(first, plain[0])
        self.window.config.set("resist_fingerprinting", False)
        self.window.profile_manager.refresh_settings()

    def test_fingerprint_noise_reaches_the_frames_a_page_makes(self):
        # browserleaks.com/canvas draws on a canvas from an empty frame of its
        # page, whose drawing functions Steed's script never reached: its
        # signature was Chrome's own, shared with 73 others (power, round 12).
        reads = (
            "(() => { const draw = c => { c.width = c.height = 64;"
            " const x = c.getContext('2d'); x.fillStyle = '#808080';"
            " x.fillRect(0, 0, 64, 64); x.fillStyle = '#f60';"
            " x.fillText('Steed', 4, 30); return c; };"
            " const changed = data => [...data]"
            ".filter((v, i) => i % 4 === 0 && v !== 128).length;"
            " const own = draw(document.createElement('canvas'));"
            " const gray = document.createElement('canvas').getContext('2d');"
            " gray.fillStyle = '#808080'; gray.fillRect(0, 0, 64, 64);"
            " const parsed = document.getElementById('f').contentDocument;"
            " const sandboxed = document.getElementById('s').contentDocument;"
            " const made = document.createElement('iframe');"
            " document.body.appendChild(made);"
            # window[n] reaches a frame without asking its element for it.
            " const added = document.createElement('iframe');"
            " document.body.append(added);"
            " const indexed = window[window.length - 1];"
            " const offscreen = new OffscreenCanvas(64, 64).getContext('2d');"
            " offscreen.fillStyle = '#808080'; offscreen.fillRect(0, 0, 64, 64);"
            " return {own: own.toDataURL(),"
            " parsed: draw(parsed.createElement('canvas')).toDataURL(),"
            " sandboxed: draw(sandboxed.createElement('canvas')).toDataURL(),"
            " made: made.contentWindow.HTMLCanvasElement.prototype"
            ".toDataURL.call(own),"
            " indexed: indexed.HTMLCanvasElement.prototype.toDataURL.call(own),"
            " pixels: changed(indexed.CanvasRenderingContext2D.prototype"
            ".getImageData.call(gray, 0, 0, 64, 64).data),"
            " offscreen: changed(offscreen.getImageData(0, 0, 64, 64).data)}; })()"
        )
        plain = self.evaluate(self.open(self.origin + "/framed"), reads)
        self.window.config.set("resist_fingerprinting", True)
        self.window.profile_manager.refresh_settings()
        guarded = self.evaluate(self.open(self.origin + "/framed"), reads)
        self.window.config.set("resist_fingerprinting", False)
        self.window.profile_manager.refresh_settings()
        # Unguarded, every way reads the same picture, unchanged.
        for way in ("parsed", "sandboxed", "made", "indexed"):
            self.assertEqual(plain[way], plain["own"], way)
        self.assertEqual((plain["pixels"], plain["offscreen"]), (0, 0))
        # Guarded, every way reads the page's own changed picture: no way
        # round the change, and no two answers to compare.
        self.assertNotEqual(guarded["own"], plain["own"])
        for way in ("parsed", "sandboxed", "made", "indexed"):
            self.assertEqual(guarded[way], guarded["own"], way)
        self.assertGreater(guarded["pixels"], 0)
        self.assertGreater(guarded["offscreen"], 0)

    def page_text(self, tab):
        found = []
        tab.page().toPlainText(found.append)
        self.wait(lambda: found)
        return found[0]

    def test_a_search_turned_to_googles_bot_check_shows_the_check(self):
        # It used to show "This site can't be reached" (ERR_FAILED) instead.
        tab = self.window._new_tab(url=self.origin + "/search?q=sony", return_tab=True)
        finished = []
        tab.loadFinished.connect(finished.append)
        self.wait(lambda: finished and "/sorry/" in tab.url().path())
        self.assertIn("unusual traffic", self.page_text(tab))
        # At the address Google gave, as written.
        sorry = self.origin + SORRY.format(port=self.server.server_port)
        self.assertEqual(tab.url().toString(), sorry)

    def test_a_redirect_to_a_tracking_address_loads_it_cleaned(self):
        # Changing a redirect's address as the engine followed it failed the
        # page ("This site can't be reached", ERR_FAILED).
        tab = self.window._new_tab(url=self.origin + "/go", return_tab=True)
        self.wait(lambda: tab.title() == "Site" and not tab.page().isLoading())
        self.assertEqual(tab.url().toString(), self.origin + "/landing?id=1")
        # The tracking address never reached the site.
        self.assertEqual(Site.paths, ["/go", "/landing?id=1"])
        # After a form is sent the redirect is followed as it is (loading it
        # afresh would lose the form): the page still loads.
        Site.paths = []
        tab.setUrl(QUrl(self.origin + "/send"))
        self.wait(lambda: "/landing?id=2&utm_source=mail" in Site.paths)
        self.wait(lambda: tab.title() == "Site" and not tab.page().isLoading())
        self.assertEqual(Site.paths.count("POST /sent"), 1)

    def test_a_new_incognito_session_resists_fingerprinting_too(self):
        # Closing the last incognito window starts a fresh incognito profile;
        # it used to come without the guard until settings were saved again.
        self.window.config.set("resist_fingerprinting", True)
        self.window.profile_manager.refresh_settings()
        registry = self.window.profile_manager.registry
        self.assertTrue(registry.reset_search_profile())
        names = [script.name() for script in registry.search_profile.scripts().toList()]
        self.assertIn("steed-fingerprint", names)


if __name__ == "__main__":
    unittest.main()
