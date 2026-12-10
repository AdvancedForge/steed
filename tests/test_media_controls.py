"""Media controls: state, play/pause, the toolbar button, Mini Player and MPRIS."""

import io
import math
import struct
import tempfile
import threading
import time
import unittest
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import webengine
from browser.page_tools import media_controls
from browser.window.browser_window import BrowserWindow


def tone():
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(8000)
        frames = b"".join(
            struct.pack("<h", int(8000 * math.sin(n / 8000 * 440 * 2 * math.pi)))
            for n in range(8000 * 20)
        )
        out.writeframes(frames)
    return buffer.getvalue()


PAGE = b"<title>Player</title><video id=v src='/tone.wav' loop></video>"
# A video site: a fixed header over the player, inside a transformed box.
SITE = (
    b"<title>Player</title><header id=top style='position:fixed;top:0;left:0;"
    b"right:0;height:60px;z-index:2020;background:red'>Site</header>"
    b"<div style='margin-top:80px;transform:translateZ(0);width:320px'>"
    b"<video id=v src='/tone.wav' loop width=320 height=180></video></div>"
)


class Server(BaseHTTPRequestHandler):
    sound = b""

    def do_GET(self):
        body = (
            self.sound
            if self.path == "/tone.wav"
            else SITE
            if self.path == "/site"
            else PAGE
        )
        self.send_response(200)
        self.send_header(
            "Content-Type", "audio/wav" if self.path == "/tone.wav" else "text/html"
        )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class MediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        Server.sound = tone()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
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
        self.window = BrowserWindow()
        self.window.resize(900, 600)
        self.window.show()
        self.media = media_controls.controller()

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

    def js(self, tab, source):
        out = []
        webengine.run_script(tab.page(), source, out.append, world=webengine.PAGE_WORLD)
        self.wait(lambda: out)
        return out[0]

    def playing_tab(self, path="/"):
        tab = self.window._new_tab(url=self.origin + path, return_tab=True)
        self.wait(lambda: tab.title() == "Player" and not tab.page().isLoading())
        self.js(tab, "document.getElementById('v').play().then(() => 1, () => 0); 1")
        self.wait(lambda: self.js(tab, "!document.getElementById('v').paused"))
        self.media.refresh_tab(self.window, tab)
        self.wait(lambda: self.media.tab is tab and self.media.playing)
        return tab

    def test_the_media_button_is_a_chip_with_room_and_the_key_says_passwords(self):
        # Everyday review, round 8: "▶ Sony WH-1000X…" was squeezed between
        # the key and extensions icons and didn't read as a button; the key
        # itself was taken for agent permissions.
        from browser.look.contrast import contrast

        bar = self.window.address_bar
        bar.show_media("▶ Sony WH-1000XM6 review", "Paused: Sony WH-1000XM6 review")
        self.app.processEvents()
        button = bar.media_btn
        self.assertEqual(button.objectName(), "MediaButton")
        self.assertIn("QPushButton#MediaButton", bar.styleSheet())
        # A fill of its own, not the bare toolbar, inside a margin that keeps
        # its neighbours off it.
        image = bar.grab().toImage()
        box, middle = button.geometry(), button.geometry().center().y()
        inside = image.pixelColor(box.right() - 12, middle)
        self.assertGreater(contrast(inside.name(), bar.colors["toolbar"]), 1.05)
        for edge in (box.left() + 2, box.right() - 2):  # In its margin.
            self.assertNotEqual(image.pixelColor(edge, middle).name(), inside.name())
        # The key says what it is, and its menu is titled.
        self.assertTrue(bar.passwords_btn.toolTip().startswith("Passwords:"))
        tab = self.window._new_tab(url=self.origin + "/", return_tab=True)
        self.wait(lambda: not tab.page().isLoading())
        assistant = self.window.password_assistant
        with patch.object(assistant, "_vault", return_value=None):  # No unlock.
            menu = assistant.menu()
        self.assertTrue(menu.title().startswith("Passwords for 127.0.0.1"))
        self.assertTrue(menu.property("steed_titled"))
        bar.hide_media()

    def test_state_toggle_and_toolbar(self):
        tab = self.playing_tab()
        self.assertEqual(self.media.status()[0], "Playing")
        bar = self.window.address_bar
        button = bar.media_btn
        self.assertFalse(button.isHidden())
        self.assertTrue(bar.media_playing)  # Its pause icon leads.
        self.media.toggle()
        self.wait(lambda: not self.media.playing)
        self.assertTrue(self.js(tab, "document.getElementById('v').paused"))
        self.wait(lambda: not bar.media_playing)  # Its play icon now.
        self.assertFalse(button.text().startswith(("▶", "⏸")))
        self.media.play()
        self.wait(lambda: self.media.playing)
        self.window._close_tab(self.window.tabs.index(tab))
        self.assertIsNone(self.media.tab)
        self.assertTrue(button.isHidden())

    def test_the_button_names_the_pages_video_not_an_ad(self):
        # YouTube's media title was its ad's ("RogersWGY26 Poc…") and the
        # button kept a title after pausing (everyday review, r11).
        from browser.page_tools.media_controls import media_name

        self.assertEqual(
            media_name("RogersWGY26 Pocket", "Sony WH-1000XM6 Review - YouTube"),
            "Sony WH-1000XM6 Review - YouTube",
        )
        self.assertEqual(
            media_name("Sony WH-1000XM6 Review", "Sony WH-1000XM6 Review - YouTube"),
            "Sony WH-1000XM6 Review",
        )
        self.assertEqual(media_name("", "Player"), "Player")
        self.assertEqual(media_name("Song", ""), "Song")
        tab = self.playing_tab()
        bar = self.window.address_bar
        self.js(
            tab,
            "navigator.mediaSession.metadata = new MediaMetadata("
            "{title: 'RogersWGY26 Pocket', artist: 'Rogers'}); 1",
        )
        self.media.refresh()
        self.wait(lambda: self.media.title == "Player")
        self.assertEqual(self.media.artist, "")
        self.assertEqual(bar.media_btn.text(), "Player")
        self.js(
            tab,
            "document.title = 'The Dreamer - Videos';"
            " navigator.mediaSession.metadata = new MediaMetadata("
            "{title: 'The Dreamer', artist: 'Someone'}); 1",
        )
        self.wait(lambda: tab.title() == "The Dreamer - Videos")
        self.media.refresh()
        self.wait(lambda: self.media.title == "The Dreamer")
        self.assertEqual(self.media.artist, "Someone")
        self.assertEqual(bar.media_btn.text(), "The Dreamer")
        # Paused, it says so, and stays small.
        self.media.toggle()
        self.wait(lambda: not self.media.playing)
        self.wait(lambda: bar.media_btn.text() == "Paused")
        self.assertTrue(bar.media_btn.toolTip().startswith("Paused: The Dreamer"))

    def test_paused_media_settles_to_its_play_icon_alone(self):
        # Everyday review, round 12: a "Paused" pill stayed in the toolbar
        # for a video stopped long before. Paused a while, or in a tab behind
        # the one shown, it is the play icon alone, as Chrome's media button.
        from browser.window.browser_window import MEDIA_PAUSED_QUIET

        tab = self.playing_tab()
        bar = self.window.address_bar
        button = bar.media_btn
        self.media.toggle()
        self.wait(lambda: not self.media.playing)
        self.wait(lambda: button.text() == "Paused")
        self.assertTrue(self.window._media_quiet_timer.isActive())
        # Another tab in front: its icon alone, still there to resume it.
        other = self.window._new_tab(url="about:blank", return_tab=True)
        self.assertIs(self.window.tabs[self.window.current_tab_index], other)
        self.assertEqual(button.text(), "")
        self.assertFalse(button.isHidden())
        self.assertFalse(button.icon().isNull())
        self.assertTrue(button.toolTip().startswith("Paused: Player"))
        # Back on its tab: "Paused", until it has been paused a while.
        self.window._switch_tab(self.window.tabs.index(tab))
        self.assertEqual(button.text(), "Paused")
        self.media.paused_since -= MEDIA_PAUSED_QUIET
        self.window._media_quiet_timer.timeout.emit()
        self.assertEqual(button.text(), "")
        # Playing again: what plays.
        self.media.play()
        self.wait(lambda: self.media.playing)
        self.wait(lambda: button.text() == "Player")
        self.assertIsNone(self.media.paused_since)

    def test_paused_media_names_itself_on_hover_and_its_tooltip_says_where(self):
        # Everyday review, round 13: paused a while, the button was a bare
        # play icon with nothing saying what it would play. Pointing at it
        # brings the title back, and its tooltip names the title and site.
        from PyQt6.QtCore import QEvent, QPointF
        from PyQt6.QtGui import QEnterEvent
        from PyQt6.QtWidgets import QApplication

        from browser.window.browser_window import MEDIA_PAUSED_QUIET

        tab = self.playing_tab()
        bar = self.window.address_bar
        button = bar.media_btn
        self.media.toggle()
        self.wait(lambda: not self.media.playing)
        self.media.paused_since -= MEDIA_PAUSED_QUIET
        self.window._media_quiet_timer.timeout.emit()
        self.assertEqual(button.text(), "")
        self.assertEqual(button.toolTip().splitlines()[0], "Paused: Player · 127.0.0.1")
        self.assertIn("Paused: Player", button.accessibleDescription())
        point = QPointF(button.rect().center())
        QApplication.sendEvent(
            button, QEnterEvent(point, point, QPointF(button.mapToGlobal(point)))
        )
        self.assertEqual(button.text(), "Player")
        QApplication.sendEvent(button, QEvent(QEvent.Type.Leave))
        self.assertEqual(button.text(), "")
        # On its own tab, paused a moment: "Paused", and the title on hover.
        self.media.paused_since = time.monotonic()
        self.assertIs(self.window.tabs[self.window.current_tab_index], tab)
        self.window._media_changed()
        self.assertEqual(button.text(), "Paused")
        QApplication.sendEvent(
            button, QEnterEvent(point, point, QPointF(button.mapToGlobal(point)))
        )
        self.assertEqual(button.text(), "Player")
        QApplication.sendEvent(button, QEvent(QEvent.Type.Leave))
        self.assertEqual(button.text(), "Paused")

    def test_the_mini_player_keeps_you_on_the_tab_and_selecting_it_brings_it_back(
        self,
    ):
        tab = self.playing_tab()
        self.assertIs(self.window.tabs[self.window.current_tab_index], tab)
        player = self.window.open_mini_player(tab)
        self.assertIs(tab.mini_player, player)
        self.assertIs(self.window.open_mini_player(tab), player)  # Only one.
        self.wait(lambda: tab.parent() is player and player.isVisible())
        # No jump to another tab: you stay on this one, and its place says
        # the video plays in the Mini Player.
        self.assertIs(self.window.tabs[self.window.current_tab_index], tab)
        self.assertTrue(player.placeholder.isVisible())
        self.assertEqual(player.placeholder.note.text(), "Playing in the mini player")
        self.wait(
            lambda: self.js(tab, "document.querySelector('[data-steed-mini]') !== null")
        )
        # Its Back to tab button brings the video back into its place.
        player.placeholder.button.click()
        self.wait(lambda: tab.parent() is self.window.tab_container)
        self.assertTrue(tab.isVisible())
        # From another tab: that tab shows, then selecting this one brings it back.
        player = self.window.open_mini_player(tab)
        self.wait(lambda: tab.parent() is player)
        other = self.window._new_tab(url="about:blank", return_tab=True)
        self.assertIs(self.window.tabs[self.window.current_tab_index], other)
        self.assertIsNone(player.placeholder)
        self.assertIs(tab.parent(), player)
        self.window._switch_tab(self.window.tabs.index(tab))
        self.wait(lambda: tab.parent() is self.window.tab_container)
        self.assertIsNone(tab.mini_player)
        self.assertTrue(tab.isVisible())
        self.wait(
            lambda: self.js(tab, "document.querySelector('[data-steed-mini]') === null")
        )

    def test_the_mini_player_opens_even_if_the_page_does_not_say_where(self):
        tab = self.playing_tab()
        real = media_controls.run

        def unanswered(target, source, callback=None):
            if source != media_controls.VIDEO_BOX:  # The question gets no answer.
                real(target, source, callback)

        with patch.object(media_controls, "run", unanswered):
            player = self.window.open_mini_player(tab)
            self.wait(lambda: tab.parent() is player and player.isVisible())
        self.assertTrue(player.poster.isHidden())  # No picture to show first.

    def test_the_mini_player_can_be_moved_and_resized(self):
        from PyQt6.QtCore import QPoint, QSize, Qt
        from PyQt6.QtTest import QTest

        tab = self.playing_tab("/site")
        player = self.window.open_mini_player(tab)
        self.wait(lambda: tab.parent() is player and player.isVisible())
        # It opens at the video's shape (16:9 here).
        self.assertEqual(player.size(), QSize(400, 225))
        # Dragged from anywhere on it (no frame of its own)…
        before = player.pos()
        grip = player.grip
        middle = QPoint(grip.width() // 2, grip.height() // 3)
        QTest.mousePress(grip, Qt.MouseButton.LeftButton, pos=middle)
        QTest.mouseMove(grip, middle + QPoint(-120, -80))
        QTest.mouseRelease(grip, Qt.MouseButton.LeftButton, pos=middle)
        self.assertEqual(player.pos(), before + QPoint(-120, -80))
        # …and resized from a corner.
        corner = QPoint(grip.width() - 2, grip.height() - 2)
        QTest.mousePress(grip, Qt.MouseButton.LeftButton, pos=corner)
        QTest.mouseMove(grip, corner + QPoint(100, 60))
        QTest.mouseRelease(grip, Qt.MouseButton.LeftButton, pos=corner)
        self.assertEqual(player.size(), QSize(500, 285))
        self.assertEqual(tab.size(), player.size())

    def test_the_mini_player_shows_only_the_video_with_its_own_controls(self):
        from PyQt6.QtCore import QPointF
        from PyQt6.QtGui import QEnterEvent
        from PyQt6.QtWidgets import QApplication

        tab = self.playing_tab("/site")
        player = self.window.open_mini_player(tab)
        self.wait(
            lambda: self.js(tab, "document.querySelector('[data-steed-mini]') !== null")
        )
        # Its picture shows until the page shows the video by itself.
        self.wait(lambda: player.poster.isHidden())
        # The site's header is hidden and the video fills the window, even
        # inside a transformed box.
        self.assertEqual(
            self.js(tab, "getComputedStyle(document.getElementById('top')).visibility"),
            "hidden",
        )
        self.wait(
            lambda: self.js(
                tab,
                "Math.abs(document.getElementById('v').getBoundingClientRect().width"
                " - innerWidth) < 2",
            )
        )
        # Pointing at it shows play/pause, back to the tab and close.
        self.assertFalse(player.controls.isVisible())
        point = QPointF(10, 10)
        QApplication.sendEvent(player, QEnterEvent(point, point, point))
        self.assertTrue(player.controls.isVisible())
        QApplication.sendEvent(player, QEvent(QEvent.Type.Leave))
        self.assertFalse(player.controls.isVisible())
        player.toggle_button.click()
        self.wait(lambda: self.js(tab, "document.getElementById('v').paused"))
        self.wait(lambda: player.toggle_button.text() == "▶ Play")
        player.toggle_button.click()
        self.wait(lambda: not self.js(tab, "document.getElementById('v').paused"))
        # Back to the tab: shown in its window, still playing.
        player.back_button.click()
        self.wait(lambda: tab.parent() is self.window.tab_container)
        self.assertIs(self.window.tabs[self.window.current_tab_index], tab)
        self.assertFalse(self.js(tab, "document.getElementById('v').paused"))
        self.assertEqual(
            self.js(tab, "getComputedStyle(document.getElementById('top')).visibility"),
            "visible",
        )
        # Close: the player goes and the video keeps playing in its tab.
        player = self.window.open_mini_player(tab)
        self.wait(lambda: tab.parent() is player)
        player.close_button.click()
        self.wait(lambda: tab.mini_player is None)
        self.assertIs(tab.parent(), self.window.tab_container)
        self.assertFalse(self.js(tab, "document.getElementById('v').paused"))

    def bus(self, *arguments):
        """Ask over the session bus from another process, as the desktop does."""
        import shutil
        import subprocess

        if shutil.which("gdbus") is None:
            self.skipTest("gdbus is not installed")
        process = subprocess.Popen(
            [
                "gdbus",
                "call",
                "--session",
                "--dest",
                self.media.mpris.service,
                "--object-path",
                "/org/mpris/MediaPlayer2",
                *arguments,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        self.wait(lambda: process.poll() is not None)
        return process.stdout.read()

    def status(self):
        return self.bus(
            "--method",
            "org.freedesktop.DBus.Properties.Get",
            "org.mpris.MediaPlayer2.Player",
            "PlaybackStatus",
        )

    def test_desktop_media_keys_through_mpris(self):
        if not media_controls.mpris_available():
            self.skipTest("No session bus")
        tab = self.playing_tab()
        self.media.start_desktop()
        self.assertTrue(self.media.mpris.registered)
        self.assertIn("Playing", self.status())
        identity = self.bus(
            "--method",
            "org.freedesktop.DBus.Properties.Get",
            "org.mpris.MediaPlayer2",
            "Identity",
        )
        self.assertIn("Steed", identity)
        self.bus("--method", "org.mpris.MediaPlayer2.Player.PlayPause")
        self.wait(lambda: not self.media.playing)
        self.assertTrue(self.js(tab, "document.getElementById('v').paused"))
        self.assertIn("Paused", self.status())

    def test_the_desktop_hears_about_changes(self):
        import subprocess

        if not media_controls.mpris_available():
            self.skipTest("No session bus")
        tab = self.playing_tab()
        self.media.start_desktop()
        self.status()  # gdbus present; skips otherwise
        monitor = subprocess.Popen(
            ["gdbus", "monitor", "--session", "--dest", self.media.mpris.service],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            end = time.monotonic() + 1
            while time.monotonic() < end:
                self.app.processEvents()
                time.sleep(0.02)
            self.media.toggle()
            self.wait(lambda: not self.media.playing)
            end = time.monotonic() + 1
            while time.monotonic() < end:
                self.app.processEvents()
                time.sleep(0.02)
        finally:
            monitor.terminate()
        output = monitor.communicate(timeout=10)[0]
        self.assertIn("PropertiesChanged", output)
        self.assertIn("'PlaybackStatus': <'Paused'>", output)
        self.assertIn("Player", output)
        self.assertTrue(tab is self.media.tab)


if __name__ == "__main__":
    unittest.main()
