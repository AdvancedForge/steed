"""Steed's own pages share one private profile, made once and kept until
Steed quits (webengine.interface_profile): closing a window or a page deletes
no engine profile. Deleting one runs the engine's ready work everywhere, so
closing a window held the other windows while one of their pages kept the
engine busy (1.6 to 2 s with a page logging in a loop)."""

import json
import os
import re
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import repo
from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent, QUrl
from PyQt6.QtWebEngineCore import QWebEngineDownloadRequest
from PyQt6.QtWidgets import QVBoxLayout, QWidget
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import i18n, webengine
from browser.surfaces.html_surface import HtmlSurface
from browser.window.browser_window import BrowserWindow

ROOT = repo.ROOT


class Knocks(socketserver.BaseRequestHandler):
    """Counts every connection, http or https alike, and answers nothing."""

    seen = []

    def handle(self):
        Knocks.seen.append(self.client_address)


class InterfaceProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        self.windows = []

    def tearDown(self):
        for window in self.windows:
            if not sip.isdeleted(window):
                window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def wait(self, predicate, timeout=WAIT_SECONDS):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def settle(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def surfaces(self, window):
        """The window's Steed pages, not a menu's page made ahead (it waits,
        drawing nothing, until a menu opens on it)."""
        return [
            s for s in window.findChildren(HtmlSurface) if not s.disposed and not s.held
        ]

    def window(self, pages=True):
        """A window with its tab strip, and with pages: its command palette
        and steed:memory too, every one shown."""
        window = BrowserWindow()
        window.resize(1000, 700)
        window.show()
        self.windows.append(window)
        if pages:
            window._open_palette()
            window._new_tab(url="steed:memory")
        self.wait(
            lambda: (
                self.surfaces(window)
                and all(surface.opened for surface in self.surfaces(window))
            )
        )
        return window

    def value(self, page, script):
        found = []
        webengine.run_script(page, script, found.append, world=webengine.PAGE_WORLD)
        self.wait(lambda: found)
        return found[0]

    def test_every_steed_page_in_every_window_shares_one_profile(self):
        first, second = self.window(), self.window()
        surfaces = self.surfaces(first) + self.surfaces(second)
        self.assertEqual(
            sorted(surface.label for surface in surfaces),
            sorted(["tab strip", "command palette", "memory"] * 2),
        )
        # And each window's next menu's page, made ahead.
        for window in (first, second):
            self.wait(
                lambda window=window: (
                    window._ready_menu is not None
                    and window._ready_menu.surface is not None
                )
            )
            surfaces.append(window._ready_menu.surface)
        shared = webengine.interface_profile()
        for surface in surfaces:
            self.assertIs(surface.profile, shared)
            self.assertIs(surface.page.profile(), shared)
        self.assertTrue(shared.isOffTheRecord())
        # Not a profile of yours: none of your sign-ins, cookies or storage.
        self.assertIsNot(shared, first.profile_manager.current_profile)

    def test_closing_a_window_or_a_page_deletes_no_engine_profile(self):
        first, second = self.window(), self.window()
        profiles = [surface.profile for surface in self.surfaces(first)]
        pages = [surface.page for surface in self.surfaces(first)]
        palette = second._palette.surface
        palette.dispose()
        self.assertTrue(sip.isdeleted(palette.page))
        self.assertFalse(sip.isdeleted(palette.profile))
        first.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertTrue(all(map(sip.isdeleted, pages)))
        self.assertEqual([p for p in profiles if sip.isdeleted(p)], [])
        # The next window's pages use it again.
        third = self.window(pages=False)
        self.assertIs(self.surfaces(third)[0].page.profile(), profiles[0])

    def test_a_steed_page_reaches_no_website_even_past_its_own_policy(self):
        # Each page's Content-Security-Policy is its first lock; under it the
        # profile lets nothing but the page's own data: document through.
        server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Knocks)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        Knocks.seen = []
        port = server.server_address[1]
        translate = i18n.translate_html

        def no_policy(html):
            return re.sub(
                r'<meta http-equiv="Content-Security-Policy"[^>]*>', "", translate(html)
            )

        host = QWidget()
        self.addCleanup(host.deleteLater)
        QVBoxLayout(host)
        with patch.object(i18n, "translate_html", no_policy):
            surface = HtmlSurface("memory", host, label="memory")
        self.addCleanup(surface.dispose)
        host.layout().addWidget(surface)
        host.show()
        self.wait(lambda: surface.generation and not surface.page.isLoading())
        self.assertIsNone(
            self.value(
                surface.page,
                "document.querySelector('meta[http-equiv]')",
            )
        )
        tries = [
            f"fetch('http://127.0.0.1:{port}/fetch')",
            f"fetch('https://127.0.0.1:{port}/fetch')",
            f"image('http://127.0.0.1:{port}/image.png')",
            f"image('https://127.0.0.1:{port}/image.png')",
            f"fetch('http://localhost:{port}/fetch')",
        ]
        self.value(
            surface.page,
            "window.__tries = 0; const image = src => new Promise((ok, no) => {"
            " const i = new Image(); i.onload = ok; i.onerror = no; i.src = src; });"
            + "".join(
                f"{each}.catch(() => {{}}).then(() => __tries++);" for each in tries
            )
            + "1",
        )
        self.wait(lambda: self.value(surface.page, "__tries") == len(tries))
        self.settle(0.3)
        # The server answers nothing: a request let through still knocks.
        self.assertEqual(Knocks.seen, [])

    def test_an_answer_after_a_steed_pages_widgets_went_does_nothing(self):
        # A render check's answer came after the window holding the page had
        # gone without disposing it (its widgets deleted with it, its page
        # answering what it still owed): it reached for the deleted
        # QStackedLayout inside the engine's callback
        # (profiles.test_incognito_modes under load, December 12). Answers
        # arriving then do nothing.
        host = QWidget()
        QVBoxLayout(host)
        surface = HtmlSurface("memory", host, label="memory")
        host.layout().addWidget(surface)
        host.show()
        self.wait(lambda: surface.ready)
        answers = []
        real = webengine.run_in

        def keep(target, source, *arguments):
            if arguments and callable(arguments[-1]):
                answers.append(webengine._answer(arguments[-1]))
            else:
                real(target, source, *arguments)

        with patch.object(webengine, "run_in", keep):
            surface.publish({"answer": "late"}, force=True)
            surface._context_menu(surface.rect().center())
        answers.append(webengine._answer(surface._match_background))
        self.assertEqual(len(answers), 3)
        sip.delete(host)
        self.assertTrue(sip.isdeleted(surface))
        for answer in answers:
            for value in (False, True, None, ["Copy"], "rgb(1, 2, 3)"):
                answer(value)  # Nothing raised, nothing shown.
        # A load or the page's process ending, reported then, does nothing
        # either.
        surface._loaded(False)
        surface._renderer_ended(None)

    def test_a_download_from_a_steed_page_is_cancelled_whoever_accepts_it(self):
        window = self.window(pages=False)
        page = self.surfaces(window)[0].page
        profile = page.profile()
        folder = Path(self.directory.name) / "downloads"
        folder.mkdir()
        asked = []

        def accept(download):
            # As a part of Steed that takes every download would.
            download.setDownloadDirectory(str(folder))
            download.accept()
            asked.append(download)

        profile.downloadRequested.connect(accept)
        try:
            page.download(QUrl("data:text/plain,steed"), "steed.txt")
            self.wait(lambda: asked)
            self.settle(0.5)
            state = asked[0].state()
        finally:
            profile.downloadRequested.disconnect(accept)
        self.assertEqual(
            state, QWebEngineDownloadRequest.DownloadState.DownloadCancelled
        )
        self.assertEqual(list(folder.iterdir()), [])

    def test_steed_pages_share_no_storage(self):
        # Their documents (setHtml with about:blank) have opaque origins, each
        # its own: no storage, cookies or channel one could read or write
        # for another, now that they share a profile.
        window = self.window()
        first, second = self.surfaces(window)[:2]
        checks = (
            "localStorage.length",
            "sessionStorage.length",
            "indexedDB.open('steed') && 1",
            "document.cookie",
        )
        for surface in (first, second):
            self.assertEqual(self.value(surface.page, "self.origin"), "null")
            for check in checks:
                self.assertEqual(
                    self.value(
                        surface.page,
                        f"(() => {{ try {{ {check}; return 'open'; }}"
                        " catch (e) { return e.name; } })()",
                    ),
                    "SecurityError",
                    check,
                )
        self.value(
            first.page,
            "window.__heard = []; window.__channel = new BroadcastChannel('steed');"
            " __channel.onmessage = event => __heard.push(event.data); 1",
        )
        self.value(second.page, "new BroadcastChannel('steed').postMessage('hi'); 1")
        self.settle(0.5)
        self.assertEqual(self.value(first.page, "__heard"), [])


# A Steed of its own, its pages in one renderer process (as the engine shares
# one between pages of a profile once it has started as many as it allows).
CRASH = """
import json, os, signal, sys, time
sys.path[:0] = [{tests!r}, {root!r}]
from qt_test_support import application
app = application()
from browser.window.browser_window import BrowserWindow
from browser.surfaces.html_surface import HtmlSurface

def wait(predicate, seconds=60):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return False

window = BrowserWindow()
window.resize(1000, 700)
window.show()
window._open_palette()
window._new_tab(url="steed:memory")
surfaces = lambda: [s for s in window.findChildren(HtmlSurface) if not s.disposed and not s.held]
report = {{"opened": wait(lambda: surfaces() and all(s.opened for s in surfaces()))}}
report["labels"] = [s.label for s in surfaces()]
pids = {{s.page.renderProcessPid() for s in surfaces()}}
report["shared"] = len(pids) == 1
os.kill(next(iter(pids)), signal.SIGKILL)
report["failed"] = wait(lambda: all(s.failure for s in surfaces()))
report["failures"] = [s.failure for s in surfaces()]
report["retry_shown"] = [not s.retry.isHidden() for s in surfaces()]
for surface in surfaces():
    surface.retry.click()
report["back"] = wait(
    lambda: all(s.opened and s.ready and not s.failure for s in surfaces())
)
report["new_process"] = all(
    s.page.renderProcessPid() not in pids | {{0}} for s in surfaces()
)
print("REPORT " + json.dumps(report), flush=True)
window.close()
"""

# As CRASH, with the palette and steed:memory hidden when the process goes.
HIDDEN = """
import json, os, signal, sys, time
sys.path[:0] = [{tests!r}, {root!r}]
from qt_test_support import application
app = application()
from browser.window.browser_window import BrowserWindow
from browser.surfaces.html_surface import HtmlSurface

def wait(predicate, seconds=60):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return False

window = BrowserWindow()
window.resize(1000, 700)
window.show()
window._open_palette()
window._new_tab(url="steed:memory")
memory_tab = window.current_tab_index
surfaces = lambda: [s for s in window.findChildren(HtmlSurface) if not s.disposed and not s.held]
report = {{"opened": wait(lambda: surfaces() and all(s.opened for s in surfaces()))}}
by = {{s.label: s for s in surfaces()}}
strip, palette, memory = by["tab strip"], by["command palette"], by["memory"]
window._palette.hide()
window._switch_tab(0)
wait(lambda: not palette.isVisible() and not memory.isVisible(), 10)
report["shown"] = [s.isVisible() for s in (strip, palette, memory)]
pids = {{s.page.renderProcessPid() for s in (strip, palette, memory)}}
report["shared"] = len(pids) == 1
os.kill(next(iter(pids)), signal.SIGKILL)
report["failed"] = wait(lambda: all(s.failure for s in (strip, palette, memory)))
# Shown again: each comes back by itself, with no Try again pressed.
window._switch_tab(memory_tab)
window._open_palette()
report["back"] = wait(
    lambda: all(s.opened and s.ready and not s.failure for s in (palette, memory))
)
# The page in view when it went still says so, and waits for Try again.
app.processEvents()
report["strip"] = [
    strip.failure,
    not strip.retry.isHidden(),
    strip.stack.currentWidget() is strip.fallback,
]
print("REPORT " + json.dumps(report), flush=True)
window.close()
"""

# A Steed of its own quitting: the order its engine objects go in.
QUIT = """
import gc, json, sys, time
sys.path[:0] = [{tests!r}, {root!r}]
from qt_test_support import application
app = application()
from PyQt6 import sip
from PyQt6.QtCore import QObject, pyqtSlot
from browser.engine import qt_cleanup; from browser import webengine
from browser.window.browser_window import BrowserWindow
from browser.surfaces.html_surface import HtmlSurface

went = []

class Watch(QObject):
    @pyqtSlot()
    def gone(self):
        went.append(self.objectName())

def watch(item, name):
    watcher = Watch(app)  # Not a leftover itself: it sees them all go.
    watcher.setObjectName(name)
    item.destroyed.connect(watcher.gone)
    return watcher

def wait(predicate, seconds=60):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return False

profile = webengine.interface_profile()
gc.collect()
# A page on it that nothing holds: Python lists it after the profile, and
# both after the window and its parts, made later.
stray = webengine.Page(profile)
gc.collect()
window = BrowserWindow()
window.show()
window._open_palette()
surfaces = [s for s in window.findChildren(HtmlSurface) if not s.disposed and not s.held]
wait(lambda: all(s.opened for s in surfaces))
watchers = [watch(profile, "profile"), watch(stray, "stray page")] + [
    watch(s.page, s.label) for s in surfaces
]
# As Steed quits: its windows close, then what is left goes (main.py).
window.close()
qt_cleanup.release_leftovers(app)
print("REPORT " + json.dumps({{"went": went, "deleted": sip.isdeleted(profile)}}), flush=True)
"""


class InterfaceProfileProcessTests(unittest.TestCase):
    """Steeds of their own: a renderer limit set as the engine starts, and
    quitting."""

    def run_child(self, source, flags=""):
        with tempfile.TemporaryDirectory() as scratch:
            script = Path(scratch) / "child.py"
            script.write_text(
                source.format(tests=str(ROOT / "tests"), root=str(ROOT)),
                encoding="utf-8",
            )
            home = Path(scratch) / "home"
            home.mkdir()
            env = {
                **os.environ,
                "HOME": str(home),  # A Steed of its own: none of yours.
                "QT_QPA_PLATFORM": "offscreen",
                "QTWEBENGINE_CHROMIUM_FLAGS": (
                    os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "") + " " + flags
                ).strip(),
            }
            done = subprocess.run(
                [sys.executable, str(script)],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=240,
            )
        lines = [
            line for line in done.stdout.splitlines() if line.startswith("REPORT ")
        ]
        self.assertTrue(lines, done.stdout[-3000:] + done.stderr[-3000:])
        return json.loads(lines[-1][len("REPORT ") :]), done

    def test_a_renderer_crash_brings_back_every_steed_page_it_took_down(self):
        # With one profile, the engine may put several of Steed's pages in
        # one process (here at once: a limit of one); its crash takes them
        # all down, and each says so and comes back with Try again.
        report, _ = self.run_child(CRASH, "--renderer-process-limit=1")
        self.assertTrue(report["opened"], report)
        self.assertEqual(
            sorted(report["labels"]), ["command palette", "memory", "tab strip"]
        )
        self.assertTrue(report["shared"], report)
        self.assertTrue(report["failed"], report)
        self.assertEqual(report["failures"], ["killed"] * 3)
        self.assertEqual(report["retry_shown"], [True] * 3)
        self.assertTrue(report["back"], report)
        self.assertTrue(report["new_process"], report)

    def test_steed_pages_hidden_when_their_renderer_went_come_back_when_shown(self):
        # Pages hidden when their shared process went (taken down with
        # another) load again by themselves when next shown; the one in view
        # says it stopped, with Try again, so nothing reloads under your eyes.
        report, _ = self.run_child(HIDDEN, "--renderer-process-limit=1")
        self.assertTrue(report["opened"], report)
        self.assertEqual(report["shown"], [True, False, False], report)
        self.assertTrue(report["shared"], report)
        self.assertTrue(report["failed"], report)
        self.assertTrue(report["back"], report)
        self.assertEqual(report["strip"], ["killed", True, True], report)

    def test_the_shared_profile_goes_last_at_quit(self):
        report, done = self.run_child(QUIT)
        self.assertTrue(report["deleted"], report)
        self.assertEqual(report["went"][-1], "profile", report)
        self.assertEqual(
            sorted(report["went"]),
            sorted(["profile", "stray page", "tab strip", "command palette"]),
        )
        self.assertNotIn("still not deleted", done.stderr, done.stderr[-3000:])


if __name__ == "__main__":
    unittest.main()
