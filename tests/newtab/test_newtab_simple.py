"""The simple new tab page, its photos, hidden bars and the tab hover card."""

import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import (
    QBuffer,
    QByteArray,
    QCoreApplication,
    QEvent,
    QIODevice,
    QPoint,
    Qt,
    QUrl,
)
from PyQt6.QtGui import QColor, QImage
from qt_test_support import WAIT_SECONDS, application, keep_directory

import browser.newtab.newtab_photo as photos
from browser import webengine
from browser.window.browser_window import BrowserWindow


def jpeg():
    image = QImage(64, 36, QImage.Format.Format_RGB32)
    image.fill(0x3366AA)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "JPEG")
    return bytes(data)


class Picsum(BaseHTTPRequestHandler):
    """Stands in for Lorem Picsum's list and image addresses."""

    asked = []

    def do_GET(self):
        Picsum.asked.append(self.path)
        if self.path.startswith("/list"):
            body = json.dumps(
                [
                    {
                        "id": "7",
                        "author": "Ada <B>",
                        "url": "https://unsplash.com/photos/x",
                    }
                ]
            ).encode()
            kind = "application/json"
        else:
            body, kind = jpeg(), "image/jpeg"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class SimpleNewTabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Picsum)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.patches = [
            patch("pathlib.Path.home", return_value=Path(self.directory.name)),
            patch.object(photos, "LIST_URL", self.origin + "/list?page={page}"),
            patch.object(photos, "IMAGE_URL", self.origin + "/id/{id}.jpg"),
        ]
        for item in self.patches:
            item.start()
        Picsum.asked = []
        self.window = BrowserWindow()
        self.window.resize(1100, 700)
        self.window.show()
        self.pages = self.window.profile_manager.registry.start_pages

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        for item in reversed(self.patches):
            item.stop()

    def wait(self, predicate):
        end = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def loaded(self, tab):
        """Wait until the tab's page has committed and finished loading."""
        # Steed reloads its pages shortly after a change (coalesced).
        timer = getattr(self.window, "_steed_pages_timer", None)
        if timer is not None:
            self.wait(lambda: not timer.isActive() and not tab.is_loading)
        self.wait(
            lambda: (
                tab.history().count() > 0
                and tab.title() == "New tab"
                and not tab.page().isLoading()
            )
        )

    def settle(self, seconds=0.5):
        """Let the new window finish showing (activating it closes popups)."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def run_in(self, page, script):
        found = []
        webengine.run_script(page, script, found.append, world=webengine.PAGE_WORLD)
        self.wait(lambda: found)
        return found[0]

    def js(self, tab, script):
        found = []
        webengine.run_script(
            tab.page(), script, found.append, world=webengine.PAGE_WORLD
        )
        self.wait(lambda: found)
        return found[0]

    def test_light_mode_keeps_new_tab_light_over_a_photo(self):
        # In light mode New Tab stayed dark navy beside a white sidebar
        # (design review): over a photo or a dark colour it takes a pale
        # scrim and dark text; in dark mode, the dark scrim and white text.
        settings = self.pages.state("global")["settings"]
        self.pages.configure(
            "global", {**settings, "background": "color", "color": "#000000"}
        )
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        self.assertEqual(
            self.js(tab, "document.documentElement.dataset.theme"), "light"
        )
        self.assertTrue(self.js(tab, "document.body.classList.contains('scrim')"))
        ink = self.js(tab, "getComputedStyle(document.body).color")
        self.assertEqual(
            ink,
            self.js(
                tab,
                "(() => { const p = document.createElement('i'); p.style.color ="
                " 'var(--ink)'; document.body.append(p); const c ="
                " getComputedStyle(p).color; p.remove(); return c; })()",
            ),
        )
        # The words read over it at 4.5:1, even over black (measured on the
        # page itself: test_light_mode_reads_over_a_black_or_white_photo…).
        self.window.profile_manager.registry.page_style.set_dark(True)
        dark = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(dark)
        self.wait(
            lambda: self.js(dark, "document.documentElement.dataset.theme") == "dark"
        )
        self.assertEqual(
            self.js(dark, "getComputedStyle(document.body).color"), "rgb(255, 255, 255)"
        )

    def test_light_mode_reads_over_a_black_or_white_photo_and_shows_the_rest(self):
        # Light mode's pale scrim lay over the whole photo and washed it
        # almost white (round 14's walk): a band of light sits behind the
        # column of words only. Over a black photo and a white one, every
        # word over the photo reads at 4.5:1 (the name, the sites' names,
        # the photo's credit, the profile's name), the pencil at 3:1, and
        # away from the words the photo shows as it is, also with the
        # customize panel open.
        import re

        from PyQt6.QtGui import QColor

        from browser.look.contrast import contrast

        history = self.window.history
        for number in range(6):
            for visit in range(2):
                history.record(f"https://site{number}.example/{visit}", "Page")
        settings = self.pages.state("global")["settings"]
        words = ".wordmark, .top-sites .name, .credit, .profile-note"

        def hex_of(color):
            return "#" + "".join(f"{v:02x}" for v in color.getRgb()[:3])

        def worst(image, box, ink, opacity, step=2):
            """The least contrast of ink on what is under a box's words (its
            middle, where the letters are: the line's top and foot reach
            the search box's shadow)."""
            left, top, right, bottom = box
            top, bottom = top + (bottom - top) * 0.2, bottom - (bottom - top) * 0.2
            left, top, right, bottom = (round(v) for v in (left, top, right, bottom))
            lowest = 21.0
            for x in range(max(0, left), min(image.width(), right), step):
                for y in range(max(0, top), min(image.height(), bottom), step):
                    under = QColor(image.pixel(x, y))
                    shown = QColor(
                        *(
                            round(opacity * a + (1 - opacity) * b)
                            for a, b in zip(
                                ink.getRgb()[:3], under.getRgb()[:3], strict=True
                            )
                        )
                    )
                    lowest = min(lowest, contrast(hex_of(shown), hex_of(under)))
            return lowest

        for fill in ("#000000", "#ffffff"):
            picture = QImage(320, 200, QImage.Format.Format_RGB32)
            picture.fill(QColor(fill))
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            picture.save(buffer, "PNG")
            data = bytes(buffer.data().toBase64()).decode()
            self.pages.configure(
                "global",
                {
                    **settings,
                    "background": "image",
                    "image": "data:image/png;base64," + data,
                },
            )
            tab = self.window._new_tab(url="steed:newtab", return_tab=True)
            self.loaded(tab)
            self.wait(lambda t=tab: self.js(t, "document.fonts.status") == "loaded")
            self.assertTrue(self.js(tab, "document.body.classList.contains('scrim')"))
            # A photo from the web's credit, and a second profile's name.
            self.js(
                tab,
                "(() => { document.getElementById('steed-credit').innerHTML ="
                " '<a class=credit href=#>Photo: Ada Lovelace · Unsplash</a>';"
                " document.body.insertAdjacentHTML('afterbegin',"
                " '<p class=profile-note>Work</p>'); return true; })()",
            )
            self.wait(
                lambda t=tab: (
                    self.js(t, "document.querySelectorAll('.top-sites .name').length")
                    >= 6
                )
            )
            for panel in (False, True):
                if panel:  # The page makes room for it; the band follows.
                    self.js(
                        tab,
                        "document.querySelector('.corner > .customize').open = true;"
                        " document.body.style.transition = 'none'; true",
                    )
                self.settle()
                # Where the words themselves are (inside a pill's padding),
                # and the pencil.
                found = self.js(
                    tab,
                    f"[...document.querySelectorAll('{words}')].map(e => {{"
                    " const r = document.createRange(); r.selectNodeContents(e);"
                    " const b = r.getBoundingClientRect(), s = getComputedStyle(e);"
                    " return [e.className, b.left, b.top, b.right, b.bottom,"
                    " s.color, +s.opacity]; }).concat([...document.querySelectorAll("
                    "'.customize-button svg')].map(e => { const b ="
                    " e.getBoundingClientRect(), s = getComputedStyle(e.parentElement);"
                    " return ['customize-button', b.left, b.top, b.right, b.bottom,"
                    " s.color, 1]; }))",
                )
                # The words go; what is under them stays (their glow too).
                self.js(
                    tab,
                    "(() => { const s = document.createElement('style');"
                    " s.id = 'hidden-words'; s.textContent ="
                    f" '{words} {{ color: transparent !important; }}"
                    " .customize-button svg { visibility: hidden; }';"
                    " document.head.append(s); return true; })()",
                )
                self.settle(0.3)
                shot = tab.grab().toImage()
                self.js(tab, "document.getElementById('hidden-words').remove(); true")
                for name, *box, color, opacity in found:
                    if panel and "customize-button" in name:
                        continue  # Open, it is the panel's own.
                    ink = QColor(*(int(v) for v in re.findall(r"[\d.]+", color)[:3]))
                    least = 3 if "customize-button" in name else 4.5
                    self.assertGreaterEqual(
                        worst(shot, box, ink, opacity), least, (fill, panel, name)
                    )
                if fill == "#000000" and not panel:
                    # Away from the words the photo is as it is: black.
                    for x, y in (
                        (6, shot.height() // 2),
                        (shot.width() - 6, shot.height() // 2),
                    ):
                        self.assertLess(
                            QColor(shot.pixel(x, y)).lightness(), 40, (x, y)
                        )
            self.js(
                tab,
                "document.querySelector('.corner > .customize').open = false; true",
            )

    def test_the_search_box_and_errands_keep_their_place_however_many_sites(self):
        # After a click the New Tab buttons sat at a different height in
        # each window (power review, round 9): the page was centred, so two
        # rows of top sites lifted it. As in Chrome, the search box and the
        # errands under it stay put; the sites only add rows below.
        history = self.window.history
        # Where they are laid out (offsetTop): not the focused box's lift or
        # its arrival, which come and go.
        places = (
            "[document.querySelector('.search').offsetTop,"
            " document.querySelector('.errands')?.offsetTop ?? -1]"
        )

        def where():
            tab = self.window._new_tab(url="steed:newtab", return_tab=True)
            self.loaded(tab)
            self.wait(lambda: self.js(tab, "document.fonts.status") == "loaded")
            self.settle()
            return self.js(tab, places)

        empty = where()
        for number in range(9):
            for visit in range(3):
                history.record(f"https://site{number}.example/{visit}", "Page")
        many = where()
        self.assertEqual(many, empty)

    def test_the_name_a_search_box_and_a_photo_that_changes(self):
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: tab.title() == "New tab" and not tab.page().isLoading())
        self.assertEqual(
            self.js(tab, "document.querySelector('.wordmark').textContent"), "Steed"
        )
        # The box says what it is for (reviewers in three rounds found an
        # empty box over the photo); More options hides the hint.
        self.assertEqual(
            self.js(tab, "document.querySelector('#query').placeholder"),
            "Search or enter a web address",
        )
        self.assertTrue(
            self.js(tab, "!!document.querySelector('.corner a[href*=customize]')")
        )
        self.assertEqual(
            self.js(tab, "document.querySelectorAll('header, footer, .card').length"), 0
        )
        # The first photo arrives in the background; the open new tab shows it.
        self.wait(lambda: self.pages.photos.current() is not None)
        self.wait(
            lambda: (
                not tab.page().isLoading()
                and self.js(tab, "!!document.querySelector('.credit')")
            )
        )
        credit = self.js(tab, "document.querySelector('.credit').textContent")
        self.assertEqual(credit, "Photo: Ada <B> · Unsplash")
        self.assertTrue(self.js(tab, "document.body.classList.contains('scrim')"))
        html = self.pages.render("global", "newtab").decode()
        self.assertIn("data:image/jpeg;base64,", html)
        self.assertNotIn("Ada <B>", html)  # Escaped.
        # Not due again for 6 hours; with "every new tab", always due.
        self.assertFalse(self.pages.photos.due("6h"))
        self.assertTrue(self.pages.photos.due("new_tab"))
        asked = len(Picsum.asked)
        self.pages.photos.refresh("6h")
        self.assertEqual(len(Picsum.asked), asked)
        from browser.newtab.start_pages import customize_panel

        settings = self.pages.state("global")["settings"]
        more = customize_panel(settings).split('class="more-options"', 1)[1]
        self.assertIn("search_hint=0", more)
        self.pages.set_from_page("global", [("search_hint", "0")])
        self.assertFalse(self.pages.state("global")["settings"]["search_hint"])
        self.assertIn(
            '<input id="query" name="q" autocomplete',
            self.pages.render("global", "newtab").decode(),
        )
        # Incognito's box keeps its hint either way.
        self.pages.set_from_page("search", [("search_hint", "0")])
        self.assertIn(
            'placeholder="Search or enter a web address"',
            self.pages.render("search", "newtab").decode(),
        )
        # All New Tab settings has the same switch.
        from browser.newtab.start_page_dialog import StartPageDialog

        dialog = StartPageDialog(self.pages, "global", self.window)
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog.search_hint.isChecked())
        dialog.search_hint.setChecked(True)
        dialog.save()
        self.assertTrue(self.pages.state("global")["settings"]["search_hint"])

    def test_choosing_photo_fetches_it_and_shows_a_photo_like_placeholder(self):
        settings = self.pages.state("global")["settings"]
        self.pages.configure("global", {**settings, "background": "color"})
        self.assertFalse(self.pages.photos.fetching)
        # No photo yet: Photo's own dusk colours under light text, not
        # Colour's pale wash (which looked like the other choice).
        with patch.object(photos.NewTabPhotos, "refresh"):
            self.pages.configure("global", {**settings, "background": "photo"})
            html = self.pages.render("global", "newtab").decode()
        self.assertIn("#f3a66b, #6a4c93 60%, #1d3557", html)
        self.assertNotIn("#eef2f8", html)
        self.assertIn('class="scrim', html)
        # Choosing Photo (on Welcome, or in the panel) starts getting it at
        # once, before any New Tab asks.
        self.pages.configure("global", {**settings, "background": "color"})
        self.pages.set_from_page("global", [("background", "photo")])
        self.assertTrue(self.pages.photos.fetching)
        self.wait(lambda: self.pages.photos.current() is not None)

    def test_a_colour_instead_and_the_classic_page(self):
        settings = self.pages.state("global")["settings"]
        self.pages.configure(
            "global", {**settings, "background": "color", "color": "#112233"}
        )
        html = self.pages.render("global", "newtab").decode()
        self.assertIn("--newtab-color: #112233", html)
        self.assertIn('class="scrim"', html)  # Light text on a dark colour.
        self.assertEqual(Picsum.asked, [])  # No photo asked for.
        self.pages.configure(
            "global", {**settings, "background": "color", "color": "#f0f0f0"}
        )
        self.assertIn('<body class="">', self.pages.render("global", "newtab").decode())
        with self.assertRaises(ValueError):
            self.pages.configure("global", {**settings, "color": "red"})
        # Classic is the same page (the name, the search box, the corner
        # buttons, the background) with your sections under the search box.
        self.pages.configure(
            "global",
            {
                **settings,
                "layout": "classic",
                "background": "color",
                "color": "#112233",
            },
        )
        classic = self.pages.render("global", "newtab").decode()
        for shared in (
            '<h1 class="wordmark">Steed</h1>',
            'class="search"',
            'class="customize"',
            "--newtab-color: #112233",
            'class="scrim"',
        ):
            self.assertIn(shared, classic)
        self.assertIn('<main class="simple with-sections">', classic)
        self.assertIn("<h2>Bookmarks</h2>", classic)
        for other in ("Your space.", "<header>", "<footer>"):
            self.assertNotIn(other, classic)

    def test_card_headers_have_icon_buttons(self):
        # "Add · Manage all" were underlined 13 px links squeezed into the
        # Bookmarks card's header (design review, 2026-12-02): icon buttons
        # (+, ⋯), named on hover and to screen readers; News's ↻ too.
        settings = self.pages.state("global")["settings"]
        self.pages.configure(
            "global",
            {
                **settings,
                "layout": "classic",
                "modules": ["search", "bookmarks", "recent", "news"],
            },
        )
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        buttons = self.js(
            tab,
            "[...document.querySelectorAll('.section-actions a')].map(a => {"
            " const r = a.getBoundingClientRect(); return [a.getAttribute("
            "'aria-label'), a.title, a.getAttribute('href'), a.textContent.trim(),"
            " !!a.querySelector('svg[aria-hidden=true]'), Math.round(r.width),"
            " Math.round(r.height)]; })",
        )
        self.assertEqual(
            buttons,
            [
                [label, label, "steed://action/" + action, "", True, 28, 28]
                for label, action in (
                    ("Add a bookmark", "bookmark"),
                    ("Manage all bookmarks", "bookmarks"),
                    ("Refresh the news", "refresh-news"),
                )
            ],
        )
        with patch.object(self.window, "_edit_bookmark") as add:
            self.window._start_page_action(tab, QUrl("steed://action/bookmark"))
        add.assert_called_once()

    def test_new_tab_arrives_quickly_and_never_blurred(self):
        self.window.config.set("visual_effects", "full")
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        self.wait(lambda: self.js(tab, "!!document.querySelector('.wordmark')"))
        # How long each part takes to arrive (its first animation, with its
        # delay), in seconds.
        longest = self.js(
            tab,
            "Math.max(...['.wordmark', '.search', '.corner'].map(s => {"
            " const style = getComputedStyle(document.querySelector(s));"
            " return parseFloat(style.animationDuration)"
            " + parseFloat(style.animationDelay); }))",
        )
        self.assertGreater(longest, 0)  # It does arrive (full effects)…
        self.assertLessEqual(longest, 0.45)  # …quickly.
        # And the name is never drawn blurred on its way in.
        keyframes = self.js(
            tab,
            "[...document.styleSheets].flatMap(sheet => [...sheet.cssRules])"
            ".filter(rule => rule instanceof CSSKeyframesRule)"
            ".map(rule => rule.cssText).join(' ')",
        )
        self.assertIn("mark-in", keyframes)
        self.assertNotIn("blur", keyframes)

    def test_the_photo_credit_stays_off_the_cards_in_a_narrow_window(self):
        settings = self.pages.state("global")["settings"]
        self.pages.configure("global", {**settings, "layout": "classic"})
        for number in range(12):  # A Bookmarks card reaching the bottom.
            self.pages.add_bookmark(
                "global", f"https://site{number}.example/", f"Site {number}"
            )
        # As with the agent panel open beside the page.
        self.window.resize(940, 820)
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: self.pages.photos.current() is not None)
        self.loaded(tab)
        self.wait(lambda: self.js(tab, "!!document.querySelector('.credit')"))
        self.assertTrue(self.js(tab, "document.querySelectorAll('.card').length > 0"))
        # Wherever the page is scrolled, the credit is never on a card.
        overlaps = (
            "(() => { const hits = [];"
            " for (let y = 0; y <= document.documentElement.scrollHeight; y += 40) {"
            " scrollTo(0, y); const c = document.querySelector('.credit')"
            ".getBoundingClientRect();"
            " if ([...document.querySelectorAll('.card')].some(card => {"
            " const b = card.getBoundingClientRect();"
            " return c.left < b.right && b.left < c.right"
            " && c.top < b.bottom && b.top < c.bottom; })) hits.push(y); }"
            " scrollTo(0, 0); return hits; })()"
        )
        self.assertEqual(self.js(tab, overlaps), [])

    def test_a_status_note_stands_out_in_light_and_dark(self):
        # Everyday review, round 8: "Hid the cookie banner" was a small dark
        # box in the bottom-left corner of a dark window. The note wears the
        # toolbar's colours the other way round, at the bottom middle.
        import re

        from browser.look.contrast import contrast

        window = self.window
        label = window.status_overlay.label
        for dark in (False, True):
            with self.subTest(dark=dark):
                window.config.set("dark_mode", dark)
                window.apply_dark_mode()
                colors = window.address_bar.colors
                window.status_bar.showMessage("Hid the cookie banner")
                self.assertTrue(label.isVisible())
                background = re.search(
                    r"background: (#[0-9a-fA-F]{6})", label.styleSheet()
                )
                self.assertIsNotNone(background)
                for around in (colors["toolbar"], colors["field"]):
                    self.assertGreaterEqual(contrast(background[1], around), 4.5)
                middle = label.geometry().center().x()
                self.assertLessEqual(abs(middle - window.width() // 2), 2)
                self.assertGreater(label.height(), 28)  # Not a small box.
                window.status_bar.clearMessage()

    def test_a_long_status_note_is_read_whole_in_a_narrow_window(self):
        # Round 18 check (ai): the note cut anything longer than half the
        # window ("Local agent access turned off: … Chats in the agent
        # sidebar keep g…"). A long one wraps; a short one stays one line.
        window = self.window
        window.resize(640, 600)
        label = window.status_overlay.label
        window.status_bar.showMessage("Saved the page.")
        self.assertEqual(label.text(), "Saved the page.")
        self.assertFalse(label.wordWrap())
        one_line = label.height()
        said = (
            "Local agent access turned off: outside agents' tasks were cancelled. "
            "Chats in the agent sidebar keep going."
        )
        window.status_bar.showMessage(said)
        self.assertTrue(label.isVisible())
        self.assertEqual(label.text(), said)
        self.assertTrue(label.wordWrap())
        self.assertGreater(label.height(), one_line)  # More than one line,
        self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()))
        # within the window.
        self.assertGreaterEqual(label.x(), 8)
        self.assertLessEqual(label.geometry().right(), window.width() - 8)
        self.assertLessEqual(
            abs(label.geometry().center().x() - window.width() // 2), 2
        )
        window.status_bar.clearMessage()

    def test_bars_hidden_by_default_and_the_tab_card(self):
        window = self.window
        self.assertTrue(window.menuBar().isHidden())
        self.assertTrue(window.status_bar.isHidden())
        window.status_bar.showMessage("Saved the page.")
        label = window.status_overlay.label
        self.assertTrue(label.isVisible())
        self.assertEqual(label.text(), "Saved the page.")
        window.status_bar.clearMessage()
        self.assertFalse(label.isVisible())
        window.status_bar.showMessage("Loading... 40%")  # Routine: not shown.
        self.assertFalse(label.isVisible())
        # Nor which tab of how many is selected, on every tab switch.
        window._new_tab(url="about:blank")
        window._switch_tab(0)
        self.assertEqual(window.status_bar.currentMessage(), "Tab 1 of 2")
        self.assertFalse(label.isVisible())
        window.status_bar.showMessage("Saved again.")
        window.status_overlay.timer.timeout.emit()  # Gone after a while.
        self.assertFalse(label.isVisible())
        window._set_bar("status_bar", True)
        window.status_bar.showMessage("Shown in the bar.")
        self.assertFalse(label.isVisible())

        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: not tab.page().isLoading())
        window._show_tab_preview(window.tabs.index(tab), QPoint(10, 10))
        card = window.tab_preview
        self.assertTrue(card.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        from browser.tabs.tab_preview import WIDTH

        self.assertEqual(card.card.width(), WIDTH + 20)
        window.config.set("tab_card_fixed_width", False)
        window.config.set("tab_previews", False)  # Text only: as wide as it.
        window._show_tab_preview(window.tabs.index(tab), QPoint(10, 10))
        self.assertLess(card.card.width(), WIDTH + 20)

    def test_the_corner_panel_changes_the_page_and_stays_open(self):
        pages, window = self.pages, self.window
        html = pages.render("global", "newtab").decode()
        self.assertIn('<details class="customize">', html)
        self.assertIn("steed://action/newtab-set?background=color", html)
        self.assertIn("steed://action/newtab-photo", html)
        self.assertIn("steed://action/customize", html)
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        window._start_page_action(
            tab, QUrl("steed://action/newtab-set?background=color&color=%231f3a5f")
        )
        settings = pages.state("global")["settings"]
        self.assertEqual(
            (settings["background"], settings["color"]), ("color", "#1f3a5f")
        )
        # The page that comes back after a choice keeps the panel open, also
        # when it renders twice in quick succession; later, it starts closed.
        html = pages.render("global", "newtab").decode()
        self.assertIn('<details class="customize kept" open>', html)
        self.assertIn('class="swatch on" style="background:#1f3a5f"', html)
        self.assertIn(
            '<details class="customize kept" open>',
            pages.render("global", "newtab").decode(),
        )
        pages.keep_open.marked["global"] -= pages.keep_open.seconds
        self.assertIn(
            '<details class="customize">', pages.render("global", "newtab").decode()
        )
        # Anything the panel does not offer is refused and changes nothing.
        for bad in (
            "background=file",
            "color=red",
            "image=data:x",
            "html=%3Cscript%3E",
            "match_theme=yes",
        ):
            window._start_page_action(tab, QUrl("steed://action/newtab-set?" + bad))
            self.assertEqual(pages.state("global")["settings"], settings, bad)
        with self.assertRaises(ValueError):
            pages.set_from_page("global", [])
        # Custom HTML pages cannot use it.
        pages.configure("global", settings, "<p>mine</p>")
        window._start_page_action(tab, QUrl("steed://action/newtab-set?layout=classic"))
        self.assertEqual(pages.state("global")["settings"]["layout"], "simple")

    def test_browser_colours_follow_the_photo(self):
        self.assertEqual(photos.theme_color(QImage()), None)
        blue = photos.theme_color(QImage.fromData(jpeg()))
        self.assertTrue(QColor(blue).blue() > QColor(blue).red() + 60, blue)
        grey = QImage(20, 20, QImage.Format.Format_RGB32)
        grey.fill(0x808080)
        self.assertEqual(photos.theme_color(grey), "#808080")

        window = self.window
        plain = window.address_bar.colors["toolbar"]
        tab = window._new_tab(url="steed:newtab", return_tab=True)  # Asks for one.
        self.wait(lambda: self.pages.photos.current() is not None)
        self.app.processEvents()
        tint = self.pages.theme_tint("global")
        self.assertIsNotNone(tint)
        toolbar = QColor(window.address_bar.colors["toolbar"])
        self.assertNotEqual(toolbar.name(), plain)
        self.assertGreater(toolbar.blue(), toolbar.red())
        self.assertNotEqual(window.address_bar.colors["accent"], "#355ed6")
        # Turned off in the panel: the usual colours come back.
        self.loaded(tab)
        window._start_page_action(tab, QUrl("steed://action/newtab-set?match_theme=0"))
        self.assertIsNone(self.pages.theme_tint("global"))
        self.assertEqual(window.address_bar.colors["toolbar"], plain)
        # A plain colour background never tints the browser.
        settings = self.pages.state("global")["settings"]
        self.pages.configure(
            "global", {**settings, "match_theme": True, "background": "color"}
        )
        self.assertIsNone(self.pages.theme_tint("global"))

    def test_new_photo_now_changes_the_open_new_tab_in_place(self):
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: self.pages.photos.current() is not None)
        fetched = self.pages.photos.current()["fetched"]
        self.loaded(tab)
        self.wait(lambda: self.js(tab, "!!document.querySelector('.credit')"))
        live = "document.getElementById('steed-live').textContent"
        asked = len(Picsum.asked)
        self.js(
            tab,
            "window.steedMark = 1;"
            " document.getElementById('steed-live').textContent = 'stale'; true",
        )
        self.window._start_page_action(tab, QUrl("steed://action/newtab-photo"))
        self.wait(lambda: len(Picsum.asked) >= asked + 2)
        self.wait(lambda: self.pages.photos.current()["fetched"] > fetched)
        # The picture changes on the open page; the page itself stays.
        self.wait(lambda: self.js(tab, live) != "stale")
        self.assertEqual(self.js(tab, "window.steedMark"), 1)

    def test_errands_under_the_search_box_start_with_your_assistant(self):
        from browser.newtab.start_pages import StartPages

        # None until an assistant is set up: they would only lead to an error.
        with patch.object(StartPages, "assistant_ready", return_value=False):
            self.assertNotIn(
                "Watch a price", self.pages.render("global", "newtab").decode()
            )
        ready = patch.object(StartPages, "assistant_ready", return_value=True)
        ready.start()
        self.addCleanup(ready.stop)
        html = self.pages.render("global", "newtab").decode()
        for label in (
            "Watch a price",
            "Summarise my tabs",
            "Fill a form for me",
        ):
            self.assertIn(label, html)
        # Round 11 (ai): no "notes" Steed has no place for.
        self.assertNotIn("from my notes", html)
        self.assertNotIn(
            "Watch a price", self.pages.render("search", "newtab").decode()
        )
        # Customize → More options hides them.
        self.pages.set_from_page("global", [("errands", "0")])
        self.assertNotIn(
            "Watch a price", self.pages.render("global", "newtab").decode()
        )
        self.pages.set_from_page("global", [("errands", "1")])
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        with patch.object(self.window, "start_errand") as errand:
            self.window._start_page_action(
                tab, QUrl("steed://action/errand?name=price")
            )
        errand.assert_called_once_with("price")
        with patch.object(self.window, "compare_tabs") as compare:
            self.window._start_page_action(tab, QUrl("steed://action/errand?name=tabs"))
            self.window._start_page_action(tab, QUrl("steed://action/errand?name=x"))
        compare.assert_called_once_with(summarise=True)

    def test_top_sites_from_history_are_offered_and_removable(self):
        from browser.history.browsing_history import HistoryEntry
        from browser.newtab.start_pages import customize_panel, top_sites

        history = self.window.profile_manager.registry.get_history("global")
        # On from the start: with no history yet it says what will show there
        # (reviewers kept finding New Tab bare).
        self.assertIn(
            "The sites you visit most will appear here.",
            self.pages.render("global", "newtab").decode(),
        )
        for url in (
            "https://news.example/a",
            "https://www.docs.example/guide",
            "https://news.example/b",
            "https://docs.example/api",
            "https://news.example/a",
        ):
            history.record(url, "Page")
        # Counted visits: a page visited again counts again; reloading the
        # page just visited does not.
        history.record("https://news.example/a", "Page")
        visits = {e.url: e.visits for e in history.entries()}
        self.assertEqual(visits["https://news.example/a"], 2)
        # Sites, most visited first, opening at their front page.
        self.assertEqual(
            top_sites(history.entries()),
            [
                ("news.example", "https://news.example/"),
                ("docs.example", "https://docs.example/"),
            ],
        )
        self.assertEqual(
            top_sites([HistoryEntry("https://x.example/", "X", 5.0, 9)], {"x.example"}),
            [],
        )
        # Shown by default; Customize turns it off beside Liquid glass.
        settings = self.pages.state("global")["settings"]
        self.assertTrue(settings["top_sites"])
        self.assertIn("top_sites=0", customize_panel(settings))
        self.pages.set_from_page("global", [("top_sites", "0")])
        self.assertNotIn(
            'class="top-sites"', self.pages.render("global", "newtab").decode()
        )
        self.pages.set_from_page("global", [("top_sites", "1")])
        html = self.pages.render("global", "newtab").decode()
        self.assertIn('href="https://news.example/"', html)
        self.assertLess(html.index("news.example"), html.index("docs.example"))
        self.assertIn('aria-label="Remove news.example from top sites"', html)
        self.assertIn('<span class="name">News</span>', html)  # Its short name.
        # Removing one leaves it out (its history stays); none in incognito.
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        self.window._start_page_action(
            tab, QUrl("steed://action/topsite-remove?site=news.example")
        )
        self.assertEqual(
            self.pages.state("global")["settings"]["hidden_sites"], ["news.example"]
        )
        html = self.pages.render("global", "newtab").decode()
        self.assertNotIn('href="https://news.example/"', html)
        self.assertIn('href="https://docs.example/"', html)
        self.assertTrue(any("news.example" in e.url for e in history.entries()))
        self.pages.set_from_page("search", [("top_sites", "1")])
        self.assertNotIn(
            'class="top-sites"', self.pages.render("search", "newtab").decode()
        )
        # All New Tab settings keeps it, and what it doesn't show.
        from browser.newtab.start_page_dialog import StartPageDialog

        self.pages.set_from_page("global", [("errands", "0")])
        dialog = StartPageDialog(self.pages, "global", self.window)
        self.addCleanup(dialog.deleteLater)
        self.assertTrue(dialog.top_sites.isChecked())
        dialog.save()
        saved = self.pages.state("global")["settings"]
        self.assertEqual(
            (saved["top_sites"], saved["errands"], saved["hidden_sites"]),
            (True, False, ["news.example"]),
        )

    def test_top_sites_kept_off_from_the_old_default_are_offered_once(self):
        # Profiles that saved New Tab's settings before November 30 (top
        # sites off by default then) keep "top_sites": false, which can't be
        # told from a choice: New Tab offers them once rather than turning
        # them on behind your back, or never saying they exist.
        from browser.utils import save_json

        def from_before():
            settings = dict(self.pages.state("global")["settings"])
            settings.pop("top_sites_offered", None)  # Unknown then.
            save_json(
                self.pages.path("global"),
                {"version": 1, "settings": {**settings, "top_sites": False}},
            )
            self.pages._states.clear()

        offer = 'class="top-sites-offer"'
        # A new profile: on, nothing to offer; turned off, never asked.
        self.assertNotIn(offer, self.pages.render("global", "newtab").decode())
        self.pages.set_from_page("global", [("top_sites", "0")])
        self.assertNotIn(offer, self.pages.render("global", "newtab").decode())
        from_before()
        html = self.pages.render("global", "newtab").decode()
        self.assertIn(offer, html)
        self.assertIn("Show the sites you visit most here?", html)
        self.assertNotIn(offer, self.pages.render("search", "newtab").decode())
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        self.assertEqual(
            self.js(
                tab,
                "[...document.querySelectorAll('.top-sites-offer a')].map(a =>"
                " [a.textContent, a.offsetHeight > 0])",
            ),
            [["Show them", True], ["No thanks", True]],
        )
        # No thanks: they stay off, and it isn't asked again (All New Tab
        # settings keeps the answer).
        self.window._start_page_action(
            tab, QUrl("steed://action/topsites-offer?show=0")
        )
        settings = self.pages.state("global")["settings"]
        self.assertEqual(
            (settings["top_sites"], settings["top_sites_offered"]), (False, True)
        )
        self.assertNotIn(offer, self.pages.render("global", "newtab").decode())
        from browser.newtab.start_page_dialog import StartPageDialog

        dialog = StartPageDialog(self.pages, "global", self.window)
        self.addCleanup(dialog.deleteLater)
        dialog.save()
        self.assertTrue(self.pages.state("global")["settings"]["top_sites_offered"])
        # Show them: on, the tiles' place shows at once.
        from_before()
        self.window._start_page_action(
            tab, QUrl("steed://action/topsites-offer?show=1")
        )
        settings = self.pages.state("global")["settings"]
        self.assertEqual(
            (settings["top_sites"], settings["top_sites_offered"]), (True, True)
        )
        html = self.pages.render("global", "newtab").decode()
        self.assertNotIn(offer, html)
        self.assertIn('class="top-sites ghosts"', html)

    def test_until_you_visit_sites_six_ghost_tiles_wait_for_them(self):
        # "The sites you visit most will appear here." was a lonely line of
        # text (design review, 2026-12-02): six ghost tiles show what will
        # fill in, a gentle shimmer passing over them (none with less motion).
        said = "The sites you visit most will appear here."
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        ghosts = (
            "(() => { const row = document.querySelector('.top-sites.ghosts');"
            " if (!row) return null; const tiles = [...row.querySelectorAll("
            "'.ghost-tile')]; return [row.getAttribute('role'),"
            " row.getAttribute('aria-label'), row.innerText.trim(), tiles.length,"
            " tiles.every(t => t.querySelector('.face').offsetWidth >= 48),"
            " getComputedStyle(tiles[0].querySelector('.face'), '::after')"
            ".animationName]; })()"
        )
        self.assertEqual(
            self.js(tab, ghosts), ["img", said, "", 6, True, "ghost-shimmer"]
        )
        # With less motion they stay still.
        self.window.config.set("visual_effects", "minimal")
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        self.assertEqual(self.js(tab, ghosts)[5], "none")
        # Your sites take their place.
        self.window.history.record("https://news.example/a", "News")
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        self.assertIsNone(self.js(tab, ghosts))
        self.assertTrue(self.js(tab, "!!document.querySelector('.top-sites .site')"))

    def test_a_top_site_can_be_pinned_first_and_unpinned(self):
        # New Tab's tiles were only recent history, with no way to keep a
        # site there (everyday review, r11). A tile's Pin keeps it, first.
        history = self.window.profile_manager.registry.get_history("global")
        for url in ("https://news.example/a", "https://news.example/b"):
            history.record(url, "Page")
        history.record("https://docs.example/guide", "Guide - Docs Example")
        self.pages.set_from_page("global", [("top_sites", "1")])
        html = self.pages.render("global", "newtab").decode()
        self.assertLess(
            html.index('data-site="news.example"'), html.index("docs.example")
        )
        self.assertIn('aria-label="Pin docs.example to New Tab"', html)
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        self.window._start_page_action(
            tab,
            QUrl(
                "steed://action/topsite-pin?site=docs.example"
                "&address=https%3A%2F%2Fdocs.example%2F"
            ),
        )
        settings = self.pages.state("global")["settings"]
        self.assertEqual(
            settings["pinned_sites"], [["docs.example", "https://docs.example/"]]
        )
        html = self.pages.render("global", "newtab").decode()
        # First, marked pinned, and offering Unpin; once only.
        self.assertLess(
            html.index('data-site="docs.example"'), html.index("news.example")
        )
        self.assertEqual(html.count('data-site="docs.example"'), 1)
        self.assertIn(
            '<li class="pinned"><a class="site" href="https://docs.example/"', html
        )
        self.assertIn('aria-label="Unpin docs.example from New Tab"', html)
        # A pinned site stays even without visits (a name from its address).
        self.window._start_page_action(
            tab,
            QUrl(
                "steed://action/topsite-pin?site=weather.example"
                "&address=https%3A%2F%2Fweather.example%2F"
            ),
        )
        html = self.pages.render("global", "newtab").decode()
        self.assertIn('<span class="name">Weather</span>', html)
        # Only http(s) addresses, and never a forged extra value.
        for forged in (
            "topsite-pin?site=x.example&address=javascript%3Aalert(1)",
            "topsite-pin?site=x.example",
            "topsite-pin?site=x.example&address=https%3A%2F%2Fx.example%2F&x=1",
        ):
            self.window._start_page_action(tab, QUrl("steed://action/" + forged))
        pinned = self.pages.state("global")["settings"]["pinned_sites"]
        self.assertEqual(
            [site for site, _ in pinned], ["docs.example", "weather.example"]
        )
        # Unpinned, it goes back to its place by visits.
        self.window._start_page_action(
            tab, QUrl("steed://action/topsite-unpin?site=docs.example")
        )
        html = self.pages.render("global", "newtab").decode()
        self.assertLess(
            html.index("news.example"), html.index('data-site="docs.example"')
        )
        # Removing a pinned one unpins it too.
        self.window._start_page_action(
            tab, QUrl("steed://action/topsite-remove?site=weather.example")
        )
        settings = self.pages.state("global")["settings"]
        self.assertEqual(settings["pinned_sites"], [])
        self.assertIn("weather.example", settings["hidden_sites"])

    def test_top_sites_are_one_tile_per_site_with_a_name_people_know(self):
        # Everyday review: wikipedia.org and en.wikipedia.org were two tiles,
        # and tiles read as cut-off bare domains ("duckduck…").
        from browser.history.browsing_history import HistoryEntry
        from browser.newtab.start_pages import site_group, top_sites, top_sites_row

        entries = [
            HistoryEntry(
                "https://en.wikipedia.org/wiki/Horse", "Horse - Wikipedia", 9.0, 3
            ),
            HistoryEntry("https://www.wikipedia.org/", "Wikipedia", 8.0, 1),
            HistoryEntry(
                "https://duckduckgo.com/?q=bbc+news", "bbc news at DuckDuckGo", 7.0, 2
            ),
            HistoryEntry("https://news.ycombinator.com/", "Hacker News", 6.0, 2),
            HistoryEntry("https://m.youtube.com/watch?v=1", "Video - YouTube", 5.0, 1),
            HistoryEntry("https://www.bbc.co.uk/news", "Home - BBC News", 4.0, 1),
            HistoryEntry("https://archlinux.org/", "Arch Linux", 3.0, 1),
        ]
        self.assertEqual(
            [site_group(s) for s in ("en.wikipedia.org", "bbc.co.uk", "m.youtube.com")],
            ["wikipedia.org", "bbc.co.uk", "youtube.com"],
        )
        found = top_sites(entries)
        # One Wikipedia, opening the edition you read most.
        self.assertEqual(found[0], ("wikipedia.org", "https://en.wikipedia.org/"))
        self.assertEqual([site for site, _ in found].count("wikipedia.org"), 1)
        self.assertIn(("youtube.com", "https://m.youtube.com/"), found)
        row = top_sites_row({"top_sites": True}, entries, False)
        names = [
            part.split("</span>")[0] for part in row.split('<span class="name">')[1:]
        ]
        self.assertEqual(
            names,
            ["Wikipedia", "DuckDuckGo", "Hacker News", "YouTube", "BBC", "Arch Linux"],
        )
        # Hiding the site hides every edition of it.
        hidden = top_sites(entries, {"wikipedia.org"})
        self.assertNotIn("wikipedia.org", [site for site, _ in hidden])

    def test_top_sites_show_the_sites_icons_when_known(self):
        from unittest.mock import patch

        from PyQt6.QtGui import QIcon, QPixmap

        from browser.newtab.start_pages import site_hue
        from browser.tabs.tab_strip import icon_data

        history = self.window.profile_manager.registry.get_history("global")
        history.record("https://news.example/story", "Story")
        self.pages.set_from_page("global", [("top_sites", "1")])
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        tile = (
            "document.querySelector("
            "'.top-sites a.site[data-site=\"news.example\"] .letter')"
        )
        # Its first letter while its icon is unknown, on a colour of its own
        # (a grey "W" read as unfinished: design review, 2026-12-02)...
        self.assertEqual(self.js(tab, tile + ".textContent"), "N")
        hue = site_hue("news.example")
        self.assertEqual(
            self.js(tab, tile + ".style.getPropertyValue('--hue')").strip(), str(hue)
        )
        self.assertNotEqual(
            self.js(tab, f"getComputedStyle({tile}).backgroundColor"),
            self.js(
                tab,
                "(() => { const plain = document.createElement('span');"
                " plain.className = 'letter';"
                " document.querySelector('.top-sites').append(plain);"
                " const colour = getComputedStyle(plain).backgroundColor;"
                " plain.remove(); return colour; })()",
            ),
        )
        self.assertNotEqual(site_hue("news.example"), site_hue("wikipedia.org"))
        # ...and its icon once a tab of the site has shown it, in place.
        pixmap = QPixmap(16, 16)
        pixmap.fill(QColor("#d24a3c"))
        icon = QIcon(pixmap)
        page = self.window._new_tab(url="about:blank", return_tab=True)
        with patch.object(page, "url", return_value=QUrl("https://news.example/a")):
            self.window._on_tab_icon(page, icon)
        self.window._switch_tab(self.window.tabs.index(tab))
        self.wait(lambda: self.js(tab, f"!!{tile}.querySelector('img')"))
        self.assertFalse(self.js(tab, f"{tile}.classList.contains('initial')"))
        # A New Tab drawn later has it from the start, after a restart too.
        self.pages.save_icons()
        self.pages.site_icons.clear()
        html = self.pages.render("global", "newtab").decode()
        self.assertIn(
            'data-site="news.example"><span class="letter" aria-hidden="true">'
            '<img src="data:image/png;base64,',
            html,
        )
        # Incognito keeps none.
        self.pages.remember_icon("search", "https://news.example/", icon_data(icon))
        self.assertNotIn("search", self.pages.site_icons)
        # Clearing history forgets them, on disk too.
        history.clear()
        self.assertEqual(self.pages.icons("global"), {})
        self.pages.site_icons.clear()
        self.assertEqual(self.pages.icons("global"), {})

    def test_incognito_windows_are_purple_without_the_profiles_photo(self):
        from browser.look.page_style import INCOGNITO_ACCENT, INCOGNITO_TOOLBAR

        window = self.window
        window._new_tab(url="steed:newtab")  # Asks for a photo.
        self.wait(lambda: self.pages.photos.current() is not None)
        self.assertIsNotNone(self.pages.theme_tint("global"))
        self.assertIn(
            "--newtab-image: url(", self.pages.render("global", "newtab").decode()
        )
        # Incognito's New Tab: its own colour, no photo, no photo credit, and
        # what incognito means under the search box.
        html = self.pages.render("search", "newtab").decode()
        self.assertNotIn("--newtab-image: url(", html)
        self.assertNotIn("Photo:", html)
        self.assertIn("--newtab-color: #1d1630", html)
        # One line (design reviews: five centred lines), and what is kept
        # behind a disclosure.
        self.assertIn(
            '<p class="incognito-line">Nothing from this window is saved.</p>', html
        )
        note = html.split('<div class="incognito-note">')[1].split("</div>")[0]
        kept = note.split('<details class="incognito-kept">')[1]
        self.assertIn("<summary>What’s kept?</summary>", kept)
        for words in ("forgets its cookies", "Extensions don't run here"):
            self.assertIn(words, kept)
            self.assertNotIn(words, note.split("<details")[0])
        # Its plain search box says what it is for.
        self.assertIn('placeholder="Search or enter a web address"', html)
        self.assertIsNone(self.pages.theme_tint("search"))
        # The window: dark and purple, not the photo's colours; others keep theirs.
        private = window._open_window("search")
        try:
            colors = private.address_bar.colors
            self.assertEqual(colors["toolbar"], INCOGNITO_TOOLBAR)
            self.assertEqual(colors["accent"], INCOGNITO_ACCENT)
            self.assertTrue(colors["dark"])
            self.assertFalse(colors["glass"])
            self.assertNotEqual(window.address_bar.colors["toolbar"], INCOGNITO_TOOLBAR)
            styles = window.profile_manager.registry.page_style
            self.assertFalse(styles.get("search")["lumen"]["follow_site"])
            self.assertEqual(styles.get("global")["chrome"], {})
        finally:
            private.close()

    def test_liquid_glass_mode(self):
        window, pages = self.window, self.pages
        styles = window.profile_manager.registry.page_style
        self.assertFalse(styles.get("global")["glass"])
        self.assertFalse(window.address_bar.colors["glass"])
        self.assertNotIn("qlineargradient", window.address_bar.styleSheet())
        html = pages.render("global", "newtab").decode()
        self.assertNotIn("steed-refract", html)
        self.assertIn("steed://action/newtab-set?glass=1", html)

        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        window._start_page_action(tab, QUrl("steed://action/newtab-set?glass=1"))
        self.assertTrue(styles.get("global")["glass"])
        self.assertTrue(window.glass_action.isChecked())
        self.assertTrue(window.address_bar.colors["glass"])
        self.assertIn("qlineargradient", window.address_bar.styleSheet())
        self.assertTrue(window.tab_bar.chrome["glass"])
        self.assertRegex(window.tab_bar.chrome["glow"], "^#[0-9a-f]{6}$")
        page = window.tab_bar.surface.page
        found = []
        self.wait(
            lambda: (
                webengine.run_script(
                    page,
                    "document.documentElement.classList.contains('glass')",
                    found.append,
                    world=webengine.PAGE_WORLD,
                )
                or (found and found[-1])
            )
        )
        window._show_tab_preview(window.tabs.index(tab), QPoint(10, 10))
        self.assertIn("rgba(", window.tab_preview.styleSheet())
        # The new tab comes back in glass, with the panel still open.
        self.loaded(tab)
        self.wait(lambda: self.js(tab, "document.body.classList.contains('glass')"))
        self.assertTrue(self.js(tab, "document.querySelector('.customize').open"))
        self.assertTrue(self.js(tab, "!!document.getElementById('steed-refract')"))
        self.assertIn(
            "blur(",
            self.js(
                tab,
                "getComputedStyle(document.querySelector('.search')).backdropFilter",
            ),
        )
        # The View menu turns it off again.
        window.glass_action.trigger()
        self.assertFalse(styles.get("global")["glass"])
        self.assertFalse(window.tab_bar.chrome["glass"])
        self.assertIn('<body class="', pages.render("global", "newtab").decode())
        self.assertNotIn(
            "glass", pages.render("global", "newtab").decode().split("<body")[1][:30]
        )

    def test_more_options_reads_on_a_photo_and_pills_say_on_or_off(self):
        # More options was grey on the panel's glass over a dark photo, and
        # its pills looked alike on and off (everyday review).
        window = self.window
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        window._start_page_action(tab, QUrl("steed://action/newtab-set?glass=1"))
        self.loaded(tab)
        self.wait(lambda: self.js(tab, "document.body.classList.contains('glass')"))
        found = json.loads(
            self.js(
                tab,
                """JSON.stringify((() => {
                  const panel = document.querySelector('.customize .panel');
                  const summary = document.querySelector('.more-options > summary');
                  const choices = [...panel.querySelectorAll('.steed-segmented > a')];
                  const look = p => getComputedStyle(p).backgroundColor;
                  const on = p => p.getAttribute('aria-checked') === 'true';
                  return {
                    roles: choices.every(p => p.getAttribute('role') === 'radio'
                      && p.hasAttribute('aria-checked')),
                    on: [...new Set(choices.filter(on).map(look))],
                    off: [...new Set(choices.filter(p => !on(p)).map(look))],
                    ink: getComputedStyle(summary).color === getComputedStyle(panel).color,
                    backed: getComputedStyle(summary).backgroundColor,
                  };
                })())""",
            )
        )
        self.assertTrue(found["roles"])
        # What is on stands out from what is off, the same way everywhere.
        self.assertEqual(len(found["on"]), 1, found)
        self.assertNotIn(found["on"][0], found["off"])
        self.assertTrue(found["ink"])  # The panel's own ink, not grey.
        self.assertNotEqual(found["backed"], "rgba(0, 0, 0, 0)")

    def test_every_choice_in_the_panel_is_one_segmented_control(self):
        # The panel mixed ✓ pills ("Liquid glass"), Shown/Hidden pairs and
        # stacked radios that wrapped onto two lines (design review,
        # 2026-12-02): every choice is one segmented control, on one line,
        # the design system's own (controls.css).
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        found = self.js(
            tab,
            """(() => {
              document.querySelector('.customize').open = true;
              document.querySelector('.more-options').open = true;
              const panel = document.querySelector('.customize .panel');
              return {
                pills: panel.querySelectorAll('a.pill[href*="newtab-set"]').length,
                groups: [...panel.querySelectorAll('.steed-segmented')].map(g => [
                  document.getElementById(g.getAttribute('aria-labelledby'))
                    .textContent,
                  g.getAttribute('role'),
                  [...g.children].every(a => a.getAttribute('role') === 'radio'),
                  [...g.children].filter(a =>
                    a.getAttribute('aria-checked') === 'true').length,
                  Math.round(g.getBoundingClientRect().height),
                  getComputedStyle(g).borderTopLeftRadius,
                ]),
              };
            })()""",
        )
        self.assertEqual(found["pills"], 0)
        self.assertEqual(
            [group[0] for group in found["groups"]],
            [
                "Liquid glass",
                "Top sites",
                "Above the search box",
                "Photos from",
                "Photo",
                "New photo every",
                "Browser colours",
                "Suggestions",
                "Hint in the search box",
                "Layout",
                "Show settings button",
            ],
        )
        # Browser colours in the words Settings → View and Style use.
        from browser.look.page_style import BROWSER_COLOURS

        self.assertEqual(
            self.js(
                tab,
                "[...document.querySelectorAll('[aria-labelledby=nt-match_theme] > a')]"
                ".map(a => a.textContent)",
            ),
            [label for _, label in BROWSER_COLOURS],
        )
        for label, role, radios, checked, height, radius in found["groups"]:
            with self.subTest(label):
                self.assertEqual((role, radios, checked), ("radiogroup", True, 1))
                self.assertLessEqual(height, 36)  # One line.
                self.assertEqual(radius, "10px")  # --radius-control.
        # The arrows move along a control (Steed's script in the page).
        layout = "document.querySelector('[aria-labelledby=nt-layout]')"
        self.wait(
            lambda: (
                self.js(
                    tab,
                    "(() => { document.querySelector('.customize').open = true;"
                    " document.querySelector('.more-options').open = true;"
                    f" {layout}.querySelector('[aria-checked=true]').focus();"
                    " document.activeElement.dispatchEvent(new KeyboardEvent('keydown',"
                    " {key: 'ArrowRight', bubbles: true}));"
                    " return document.activeElement.textContent; })()",
                )
                == "Classic"
            )
        )
        address = self.js(tab, f"{layout}.querySelector('a:last-child').href")
        self.window._start_page_action(tab, QUrl(address))
        self.assertEqual(self.pages.state("global")["settings"]["layout"], "classic")

    def test_dark_mode_tint_reaches_the_page_and_is_visible(self):
        styles = self.window.profile_manager.registry.page_style
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: self.pages.photos.current() is not None)
        styles.save("global", {**styles.get("global"), "theme": "dark"})
        self.loaded(tab)
        toolbar = QColor(self.window.address_bar.colors["toolbar"])
        self.assertGreater(toolbar.blue() - toolbar.red(), 20)  # Not just grey.
        html = self.pages.render("global", "newtab").decode()
        self.assertIn(":root { --surface:", html)
        self.wait(
            lambda: (
                self.js(
                    tab,
                    "getComputedStyle(document.documentElement)"
                    ".getPropertyValue('--surface').trim()",
                )
                == self.window.address_bar.colors["toolbar"]
            )
        )

    def test_own_css_has_the_last_word_over_the_photo_colours(self):
        styles = self.window.profile_manager.registry.page_style
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: self.pages.photos.current() is not None)
        styles.save(
            "global",
            {
                **styles.get("global"),
                "theme": "dark",
                "css": ":root { --accent: #e86f51; --surface: #203040; }",
            },
        )
        self.loaded(tab)
        html = self.pages.render("global", "newtab").decode()
        self.assertEqual(html.count("--accent: #e86f51"), 1)  # Said once.
        for token, mine in (("--accent", "#e86f51"), ("--surface", "#203040")):
            self.wait(
                lambda token=token, mine=mine: (
                    self.js(
                        tab,
                        "getComputedStyle(document.documentElement)"
                        f".getPropertyValue('{token}').trim()",
                    )
                    == mine
                )
            )

    def test_a_change_reloads_the_new_tab_shown_and_others_when_shown(self):
        first = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(first)
        second = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(second)
        started = []
        first.loadStarted.connect(lambda: started.append("first"))
        second.loadStarted.connect(lambda: started.append("second"))
        rows = "!!document.querySelector('.top-sites, .top-sites-empty')"
        self.assertTrue(self.js(second, rows))  # Top sites are on by default.
        self.pages.set_from_page("global", [("top_sites", "0")])
        self.wait(lambda: "second" in started)
        self.loaded(second)
        self.assertFalse(self.js(second, rows))
        # The one out of sight did not reload with it (every open New Tab
        # reloaded at once)...
        end = time.monotonic() + 1
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertNotIn("first", started)
        # ...it shows the change once you go to it.
        self.window._switch_tab(self.window.tabs.index(first))
        self.wait(lambda: "first" in started)
        self.loaded(first)
        self.assertFalse(self.js(first, rows))

    def test_a_click_elsewhere_or_escape_closes_the_gear_panel(self):
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        gear = "document.querySelector('.customize')"
        elsewhere = "document.querySelector('main').click();"
        escape = (
            "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}));"
        )
        # As a popup closes: a click elsewhere, or Escape (each tried until
        # Steed's own script is in the page, which may load again meanwhile).
        for details, action in ((gear, elsewhere), (gear, escape)):
            self.wait(
                lambda details=details, action=action: self.js(
                    tab, f"{details}.open = true; {action} !{details}.open"
                )
            )
        # A click inside the panel (its choices) keeps it open.
        inside = f"{gear}.querySelector('.panel').click(); {gear}.open"
        self.wait(lambda: self.js(tab, f"{gear}.open = true; {inside}"))

    def contrast_over_pictures(self, script):
        """The lowest contrast of the texts script finds ([[css colour,
        opacity, x, y], …], x and y a point of the text's own background
        where nothing is written), over a white and a black picture, in
        light and dark, with glass or not: {(shade, theme, glass): ratio}."""
        import base64
        import re

        from PyQt6.QtCore import QBuffer, QIODevice

        from browser.look.contrast import contrast

        styles = self.window.profile_manager.registry.page_style
        found = {}
        for shade in ("#ffffff", "#000000"):
            picture = QImage(64, 64, QImage.Format.Format_RGB32)
            picture.fill(QColor(shade))
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            picture.save(buffer, "PNG")
            data = "data:image/png;base64," + base64.b64encode(
                bytes(buffer.data())
            ).decode("ascii")
            settings = self.pages.state("global")["settings"]
            self.pages.configure(
                "global", {**settings, "background": "image", "image": data}
            )
            for theme in ("light", "dark"):
                for glass in (False, True):
                    styles.save(
                        "global",
                        {**styles.get("global"), "theme": theme, "glass": glass},
                    )
                    tab = self.window._new_tab(url="steed:newtab", return_tab=True)
                    self.loaded(tab)
                    self.wait(
                        lambda tab=tab: (
                            self.js(tab, "document.fonts.status") == "loaded"
                        )
                    )
                    self.settle(1.0)  # Arrivals, and the glass.
                    texts = self.js(tab, script)
                    self.assertTrue(texts)
                    shot = tab.grab().toImage()
                    scale = shot.width() / self.js(tab, "innerWidth")
                    ratios = []
                    for color, opacity, x, y in texts:
                        under = shot.pixelColor(int(x * scale), int(y * scale))
                        red, green, blue, *alpha = (
                            float(n) for n in re.findall(r"[\d.]+", color)
                        )
                        if color.startswith("color(srgb"):  # A mix: 0 to 1.
                            red, green, blue = (255 * n for n in (red, green, blue))
                        alpha = (alpha[0] if alpha else 1.0) * float(opacity)
                        seen = QColor(
                            *(
                                round(alpha * part + (1 - alpha) * back)
                                for part, back in (
                                    (red, under.red()),
                                    (green, under.green()),
                                    (blue, under.blue()),
                                )
                            )
                        )
                        ratios.append(contrast(seen.name(), under.name()))
                    found[(shade, theme, glass)] = round(min(ratios), 2)
        return found

    def test_the_search_hint_reads_over_any_picture(self):
        # The hint was pale grey on a busy photo, barely readable (design
        # review, 2026-12-02): over a white or a black picture, in light or
        # dark, with glass or not, it reads at 4.5:1 or more on the pill.
        found = self.contrast_over_pictures(
            "(() => { const s = getComputedStyle(document.querySelector("
            "'.search input'), '::placeholder'), r = document.querySelector("
            "'.search').getBoundingClientRect(); return [[s.color, s.opacity,"
            # The pill's own colour at its right end (nothing written).
            " r.right - 40, r.top + r.height / 2]]; })()"
        )
        weak = {key: ratio for key, ratio in found.items() if ratio < 4.5}
        self.assertEqual(weak, {}, found)

    def test_suggestion_chips_are_glass_with_an_icon_and_read_on_any_photo(self):
        # On a dark photo the errands were flat grey pills at about 3:1
        # (design review, 2026-12-02): glass chips, an icon each, 13 px
        # semibold and 32 px tall, that read on a light or a dark photo.
        from browser.newtab.start_pages import StartPages

        ready = patch.object(StartPages, "assistant_ready", return_value=True)
        ready.start()
        self.addCleanup(ready.stop)
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        chips = self.js(
            tab,
            "[...document.querySelectorAll('.errands a')].map(a => { const s ="
            " getComputedStyle(a); return [a.textContent.trim(), s.fontSize,"
            " s.fontWeight, Math.round(a.getBoundingClientRect().height),"
            " !!a.querySelector('svg[aria-hidden=true]'), s.backdropFilter]; })",
        )
        self.assertEqual(
            [chip[:5] for chip in chips],
            [
                [label, "13px", "600", 32, True]
                for label in (
                    "Watch a price",
                    "Summarise my tabs",
                    "Fill a form for me",
                )
            ],
        )
        self.assertTrue(all("blur" in chip[5] for chip in chips), chips)
        found = self.contrast_over_pictures(
            "[...document.querySelectorAll('.errands a')].map(a => { const s ="
            " getComputedStyle(a), r = a.getBoundingClientRect(); return"
            # The chip's own colour inside its right end (nothing written).
            " [s.color, '1', r.right - 5, r.top + r.height / 2]; })"
        )
        weak = {key: ratio for key, ratio in found.items() if ratio < 4.5}
        self.assertEqual(weak, {}, found)

    def test_classic_cards_fit_a_1280_by_800_window(self):
        # At 1280×800 the Bookmarks and Recently closed cards were cut off
        # by the bottom edge under a centred 112 px name (both design
        # reviews, 2026-12-02): the name is smaller and higher, the sites one
        # row, and each card shows the rows the window has room for.
        from types import SimpleNamespace

        window, pages = self.window, self.pages
        for number in range(24):
            pages.add_bookmark(
                "global", f"https://example{number}.org/", f"Bookmark {number}"
            )
        for number in range(8):
            for visit in range(3):
                window.history.record(f"https://site{number}.example/{visit}", "Page")
        closed = [
            SimpleNamespace(
                state=SimpleNamespace(
                    title=f"Closed {number}",
                    url=f"https://closed{number}.example/",
                    tab_id=f"tab{number}",
                )
            )
            for number in range(10)
        ]
        registry = window.profile_manager.registry
        entries = patch.object(registry.closed_tabs, "entries", return_value=closed)
        entries.start()
        self.addCleanup(entries.stop)
        settings = pages.state("global")["settings"]
        pages.configure("global", {**settings, "layout": "classic"})
        window.resize(1280, 800)
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        self.wait(lambda: self.js(tab, "document.fonts.status") == "loaded")
        self.settle()
        layout = self.js(
            tab,
            "(() => { const cards = [...document.querySelectorAll('.card')];"
            " return [innerWidth, innerHeight, Math.max(...cards.map(c =>"
            " c.getBoundingClientRect().bottom)), cards.map(c => [...c"
            ".querySelectorAll('.links li')].filter(l => l.offsetHeight).length),"
            " document.querySelector('.wordmark').getBoundingClientRect().height,"
            " new Set([...document.querySelectorAll('.top-sites li')].map(l =>"
            " Math.round(l.getBoundingClientRect().top))).size]; })()",
        )
        width, height, bottom, rows, name, lines = layout
        self.assertGreater(width, 1200, layout)
        self.assertLess(height, 700, layout)  # As 1280×800 leaves the page.
        self.assertLessEqual(bottom, height, layout)
        self.assertEqual(len(rows), 2, layout)
        self.assertTrue(all(count >= 5 for count in rows), layout)
        self.assertLessEqual(name, 72, layout)
        self.assertEqual(lines, 1, layout)

    def test_the_customize_panel_never_covers_the_search_box_or_chips(self):
        # The gear's panel opened over the search box and the errands you
        # were tuning (design review, 2026-12-02): it opens beside the page,
        # which makes room for it (from below in a narrow window).
        from browser.newtab.start_pages import StartPages

        ready = patch.object(StartPages, "assistant_ready", return_value=True)
        ready.start()
        self.addCleanup(ready.stop)
        # (Opened again if the page was drawn again meanwhile.)
        covered = (
            "(() => { const d = document.querySelector('.customize'); d.open ="
            " true; const p = d.querySelector('.panel')"
            ".getBoundingClientRect(); return [...document.querySelectorAll("
            "'.wordmark, .search, .errands a')].filter(e => { const r ="
            " e.getBoundingClientRect(); return r.left < p.right && p.left <"
            " r.right && r.top < p.bottom && p.top < r.bottom; })"
            ".map(e => e.className || e.textContent); })()"
        )
        for width in (1100, 760, 600):
            with self.subTest(width=width):
                self.window.resize(width, 700)
                tab = self.window._new_tab(url="steed:newtab", return_tab=True)
                self.loaded(tab)
                self.assertTrue(self.js(tab, "!!document.querySelector('.errands a')"))
                self.wait(lambda tab=tab: self.js(tab, covered) == [])
                # Still on the page, whole.
                self.assertEqual(
                    self.js(
                        tab,
                        "(() => { const r = document.querySelector("
                        "'.customize > .panel').getBoundingClientRect(); return"
                        " r.left >= 0 && r.right <= innerWidth && r.height > 100; })()",
                    ),
                    True,
                )

    def test_a_clock_a_greeting_or_your_words_instead_of_the_name(self):
        # The giant name was the hero of every New Tab (design review,
        # 2026-12-02): Steed's name stays the default, and Customize offers
        # the time, a greeting or your own words instead (none: nothing).
        import re

        from browser.newtab.start_pages import hero_html

        pages, window = self.pages, self.window
        html = pages.render("global", "newtab").decode()
        self.assertIn('<h1 class="wordmark">Steed</h1>', html)
        self.assertIn('aria-labelledby="nt-hero"', html)
        pages.set_from_page("global", [("hero", "clock")])
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        hero = "document.querySelector('h1.wordmark')"
        self.assertEqual(self.js(tab, f"{hero}.className"), "wordmark clock")
        # Steed keeps it on time (its script in the page).
        self.js(tab, f"{hero}.textContent = 'stale'; true")
        self.wait(
            lambda: re.fullmatch(
                r"\d{1,2}:\d{2}( [AP]M)?", self.js(tab, f"{hero}.textContent")
            )
        )
        # As the desktop's clock shows it: 24 hours, or AM and PM.
        for twelve, morning, afternoon in (
            (False, "07:05", "15:30"),
            (True, "7:05 AM", "3:30 PM"),
        ):
            with patch("browser.newtab.start_pages.twelve_hour", return_value=twelve):
                for hour, minute, said in ((7, 5, morning), (15, 30, afternoon)):
                    at = time.struct_time((2026, 12, 2, hour, minute, 0, 2, 336, 0))
                    self.assertIn(f">{said}<", hero_html({"hero": "clock"}, at))
        for hour, said in (
            (7, "Good morning"),
            (14, "Good afternoon"),
            (22, "Good evening"),
        ):
            at = time.struct_time((2026, 12, 2, hour, 0, 0, 2, 336, 0))
            self.assertIn(f">{said}<", hero_html({"hero": "greeting"}, at))
        # Your words, as plain text; none leaves the space above the box empty.
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        window._start_page_action(
            tab,
            QUrl("steed://action/newtab-set?hero=words&hero_text=Ride+on%2C+%3CAda%3E"),
        )
        settings = pages.state("global")["settings"]
        self.assertEqual(
            (settings["hero"], settings["hero_text"]), ("words", "Ride on, <Ada>")
        )
        html = pages.render("global", "newtab").decode()
        self.assertIn('<h1 class="wordmark words">Ride on, &lt;Ada&gt;</h1>', html)
        self.assertIn('name="hero_text" value="Ride on, &lt;Ada&gt;"', html)
        for bad in ("x" * 41, "two\nlines"):
            with self.assertRaises(ValueError):
                pages.set_from_page("global", [("hero_text", bad)])
        with self.assertRaises(ValueError):
            pages.set_from_page("global", [("hero", "banner")])
        pages.set_from_page("global", [("hero_text", "")])
        self.assertNotIn('class="wordmark', pages.render("global", "newtab").decode())

    def test_one_customize_button_names_itself_and_the_menu_is_the_toolbars(self):
        # The gear and a ☰ of New Tab's own (Tools, Profile, Tabs… again)
        # sat side by side (design review, 2026-12-02): one Customize button,
        # a pencil that says its name as you point at it or open it; the ☰
        # menu is the toolbar's, the same on every page.
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        corner = (
            "(() => { const corner = document.querySelector('.corner'), b ="
            " corner.querySelector('.customize-button'), l = b.querySelector("
            "'.customize-label'); return [corner.children.length,"
            " b.getAttribute('aria-label'), b.title, !!b.querySelector('svg'),"
            " l.textContent, Math.round(l.getBoundingClientRect().width),"
            " getComputedStyle(l).opacity,"
            " !!document.querySelector('.browser-menu, [href^=\"steed://action/menu\"]')]; })()"
        )
        found = self.js(tab, corner)
        self.assertEqual(
            found[:5], [1, "Customize New Tab", "Customize New Tab", True, "Customize"]
        )
        self.assertEqual(found[5:], [0, "0", False])  # Only its pencil, at rest.
        # Open, it says its name (opened again if the page was drawn again).
        opened = "document.querySelector('.customize').open = true; " + corner
        self.wait(
            lambda: self.js(tab, opened)[5] > 40 and self.js(tab, opened)[6] == "1"
        )
        html = self.pages.render("global", "newtab").decode()
        self.assertNotIn("browser-menu", html)
        self.assertNotIn("newtab-menus", html)
        # Style's "Show browser menu dropdown on New Tab" went with it; a
        # style saved with it still loads.
        styles = self.window.profile_manager.registry.page_style
        self.assertNotIn("newtab_menu", styles.get("global"))
        self.window.config.set(
            "page_style",
            {
                "version": 1,
                "default": {**styles.get("global"), "newtab_menu": False},
                "profiles": {},
            },
        )
        self.assertNotIn("newtab_menu", styles.get("global"))
        self.assertTrue(styles.get("global")["status_bar"] is False)
        # So does a theme made with it.
        from browser.agents.proposals.start_page_format import parse_page

        theme = parse_page(
            json.dumps(
                {
                    "version": 1,
                    "name": "older",
                    "page": "style",
                    "mode": "theme",
                    "style": {"newtab_menu": False, "glass": True},
                }
            )
        )
        self.assertTrue(theme.candidate(styles.get("global"))["glass"])

    def test_customize_opens_in_place_from_the_menu_with_its_button_hidden(self):
        # Show settings button: Hidden leaves the corner bare; ☰ → Tools →
        # Customize New Tab… opens the same panel in place (the gear used to
        # move into New Tab's own ☰ menu, now gone).
        pages, window = self.pages, self.window
        html = pages.render("global", "newtab").decode()
        self.assertIn("steed://action/newtab-set?gear_in_menu=1", html)
        pages.set_from_page("global", [("gear_in_menu", "1")])
        self.assertTrue(pages.state("global")["settings"]["gear_in_menu"])
        html = pages.render("global", "newtab").decode()  # Opened by the choice.
        self.assertIn('<details class="customize kept hidden-button" open>', html)
        with self.assertRaises(ValueError):
            pages.set_from_page("global", [("gear_in_menu", "maybe")])
        pages.keep_open.marked["global"] -= pages.keep_open.seconds
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        state = (
            "[document.querySelector('.customize-button').offsetWidth,"
            " document.querySelector('.customize').open]"
        )
        self.assertEqual(self.js(tab, state), [0, False])
        count = len(window.tabs)
        window._customize_new_tab()
        self.wait(lambda: self.js(tab, state) == [0, True])
        self.assertEqual(len(window.tabs), count)
        # Anywhere else, it is All New Tab settings (and so is the panel's
        # own link to them).
        with patch.object(window, "_open_management") as opened:
            window._start_page_action(tab, QUrl("steed://action/customize"))
            window._new_tab(url="about:blank")
            window._customize_new_tab()
        self.assertEqual(
            opened.call_args_list, [(("newtab-settings",),), (("newtab-settings",),)]
        )

    def test_menus_are_compact_and_in_the_browser_colours(self):
        from browser.surfaces.html_menu import WIDTH

        self.settle()

        window = self.window
        colors = window.address_bar.colors
        self.assertIn(colors["toolbar"], window.browser_menu.styleSheet())
        self.assertIn(colors["toolbar"], window._layout_menus["general"].styleSheet())
        popup = window._show_html_menu(
            window._layout_menus["tabs"], window.mapToGlobal(QPoint(300, 120))
        )
        self.assertEqual(popup.width(), WIDTH)
        # As tall as its rows, within the screen (none cut short at 460 px).
        screen = popup.screen().availableGeometry()
        self.assertTrue(screen.contains(popup.geometry()))
        self.assertEqual(popup._colors()["menu"], colors["menu"])
        script = (
            "getComputedStyle(document.documentElement)"
            ".getPropertyValue('--surface').trim()"
        )
        self.wait(lambda: self.run_in(popup.surface.page, script) == colors["menu"])
        popup.close()

    def test_a_photo_arriving_changes_a_busy_new_tab_without_disturbing_it(self):
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: self.pages.photos.current() is not None)
        self.loaded(tab)
        self.wait(lambda: self.js(tab, "!!document.querySelector('.credit')"))
        self.js(
            tab,
            "window.steedMark = 1; document.querySelector('.customize').open = true;"
            " document.getElementById('steed-live').textContent = 'stale'; true",
        )
        self.pages.photos.changed.emit(True)
        self.wait(
            lambda: (
                self.js(tab, "document.getElementById('steed-live').textContent")
                != "stale"
            )
        )
        # Not reloaded: the open panel and the page's state are as they were.
        self.assertEqual(self.js(tab, "window.steedMark"), 1)
        self.assertTrue(self.js(tab, "document.querySelector('.customize').open"))

    def test_your_own_css_colours_reach_the_tabs_toolbar_and_window(self):
        # :root { --bg; --surface; --accent } saved in Style recoloured
        # Steed's pages but not the tab strip, toolbar or window (power, r9).
        window = self.window
        styles = window.profile_manager.registry.page_style
        css = ":root { --bg: #16181d; --surface: #1f232a; --accent: #5ab0ff; }"
        styles.save("global", {**styles.get("global"), "css": css})
        colors = window.address_bar.colors
        self.assertEqual(colors["toolbar"], "#16181d")
        self.assertEqual(colors["accent"], "#5ab0ff")
        self.assertEqual(window.tab_bar.chrome["toolbar"], "#16181d")
        self.assertTrue(window.tab_bar.chrome["dark"])  # Light text on it.
        self.assertIn("background:#16181d", window.styleSheet())
        # Only :root (or html) speaks for the browser: a page's own rule
        # doesn't, and the palette's fields still work as before.
        styles.save(
            "global",
            {
                **styles.get("global"),
                "css": ".search { --bg: #ff0000; }",
                "colors": {"bg": "#203040"},
            },
        )
        self.assertEqual(window.address_bar.colors["toolbar"], "#203040")
        # An accent alone changes the accent, not the rest.
        styles.save(
            "global",
            {
                **styles.get("global"),
                "css": ":root { --accent: #2f9e44; }",
                "colors": {},
            },
        )
        from browser.look.contrast import hsl

        # Its hue, made as light or dark as the bar needs to read.
        shown = hsl(window.address_bar.colors["accent"])[0]
        self.assertAlmostEqual(shown, hsl("#2f9e44")[0], delta=0.02)
        self.assertNotIn("background:#", window.styleSheet().split("QScrollBar")[0])

    def test_every_browser_colour_can_be_fixed_and_kept(self):
        window, pages = self.window, self.pages
        styles = window.profile_manager.registry.page_style
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: pages.photos.current() is not None)
        self.loaded(tab)
        automatic = dict(window.automatic_colors)
        from browser.look.page_style import CHROME_FIELDS

        self.assertLessEqual(set(CHROME_FIELDS), set(automatic))
        # Fix a few: they apply everywhere; the rest still follow the photo.
        chosen = {
            "strip": "#102030",
            "accent": "#ff7a59",
            "menu": "#203040",
            "card": "#304050",
        }
        styles.save("global", {**styles.get("global"), "chrome": chosen})
        colors = window.address_bar.colors
        self.assertEqual(colors["accent"], "#ff7a59")
        self.assertEqual(colors["toolbar"], automatic["toolbar"])
        self.assertEqual(window.automatic_colors["accent"], automatic["accent"])
        chrome = window.tab_bar.chrome
        self.assertEqual(chrome["palette"]["strip"], "#102030")
        self.assertEqual(chrome["chosen"], sorted(chosen))
        self.assertIn("#203040", window.browser_menu.styleSheet())
        window._show_tab_preview(window.tabs.index(tab), QPoint(10, 10))
        self.assertIn("#304050", window.tab_preview.styleSheet())
        popup = window._show_html_menu(
            window._layout_menus["tabs"], window.mapToGlobal(QPoint(300, 120))
        )
        self.assertEqual(popup._colors()["menu"], "#203040")
        popup.close()
        self.assertIn("--accent: #ff7a59", pages.render("global", "newtab").decode())
        # Keep these colours: all of them fixed, so the photo no longer moves them.
        kept = {key: window.automatic_colors[key] for key in CHROME_FIELDS}
        styles.save("global", {**styles.get("global"), "chrome": kept})
        before = dict(window.address_bar.colors)
        pages.set_from_page("global", [("match_theme", "0")])
        self.assertNotEqual(window.automatic_colors["toolbar"], kept["toolbar"])
        for key in CHROME_FIELDS:
            self.assertEqual(window.address_bar.colors.get(key), before.get(key), key)
        from browser.look.page_style import clean_style

        with self.assertRaises(ValueError):
            clean_style({**styles.get("global"), "chrome": {"toolbar": "red"}})
        with self.assertRaises(ValueError):
            clean_style({**styles.get("global"), "chrome": {"page": "#000000"}})

    def test_menu_panels_open_beside_and_in_glass(self):
        from PyQt6.QtCore import QRect

        self.settle()

        window = self.window
        screen = window.screen().availableGeometry()
        # A dropdown at the right edge: the panel opens to its left.
        beside = QRect(screen.right() - 220, screen.top() + 60, 200, 300)
        popup = window._show_html_menu(
            window._layout_menus["tabs"],
            QPoint(beside.right(), beside.top() + 30),
            beside=beside,
        )
        self.assertFalse(popup.geometry().intersects(beside))
        self.assertLess(popup.x(), beside.left())
        # Lumen menus are frosted, rounded panels too; with Minimal effects,
        # plain ones.
        self.assertTrue(popup.glass)
        popup.close()
        window.config.set("visual_effects", "minimal")
        window.apply_dark_mode()
        popup = window._show_html_menu(
            window._layout_menus["tabs"], window.mapToGlobal(QPoint(300, 120))
        )
        self.assertFalse(popup.motion)
        popup.close()
        window._set_bar("glass", True)
        self.settle()  # Switching reloads Steed's pages, which closes popups.
        popup = window._show_html_menu(
            window._layout_menus["tabs"], window.mapToGlobal(QPoint(300, 120))
        )
        self.assertTrue(popup.glass)
        # No see-through window needed (not every desktop draws one): the
        # panel paints what is behind it, frosted inside its rounded shape.
        self.assertFalse(
            popup.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        )
        self.assertTrue(popup.mask().isEmpty())
        self.assertTrue(popup.surface.transparent)
        # Before its page draws, the placeholder is see-through too.
        self.wait(lambda: popup.surface._last_payload)
        self.assertIn("transparent", popup.surface.fallback.styleSheet())
        self.assertEqual(popup.backdrop.size(), popup.size())
        self.assertEqual(popup.frosted.size(), popup.size())
        self.wait(lambda: popup.surface._last_payload)
        self.assertIn('"glass": true', popup.surface._last_payload)
        popup.close()
        # Native glass menus: opaque, square, glossy (no box behind a curve).
        sheet = window.browser_menu.styleSheet()
        self.assertIn("qlineargradient", sheet)
        self.assertNotIn("border-radius: 12px", sheet)
        self.assertFalse(
            window.browser_menu.testAttribute(
                Qt.WidgetAttribute.WA_TranslucentBackground
            )
        )

    def test_steed_pages_follow_the_photo_unless_turned_off(self):
        styles = self.window.profile_manager.registry.page_style
        self.assertNotIn("--bg:", styles.css("global"))  # No photo yet.
        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: self.pages.photos.current() is not None)
        self.loaded(tab)
        css = styles.css("global")
        self.assertIn("--bg:", css)
        self.assertIn("--surface:", css)
        self.assertIn("--accent:", css)
        # Hand-picked page colours and custom CSS still come after (win).
        styles.save(
            "global",
            {**styles.get("global"), "colors": {"bg": "#123456"}, "css": "p{}"},
        )
        css = styles.css("global")
        self.assertLess(css.index("--bg: #"), css.index("--bg: #123456"))
        self.assertTrue(css.endswith("p{}"))
        styles.save("global", {**styles.get("global"), "pages_match_browser": False})
        self.assertNotIn("--surface:", styles.css("global"))

    def test_glass_bars_are_frosted_over_the_picture(self):
        window = self.window
        styles = window.profile_manager.registry.page_style
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: self.pages.photos.current() is not None)
        self.loaded(tab)
        self.assertNotIn("frost", window.tab_bar.chrome)  # Not without glass.
        self.assertNotIn("border-image", window.address_bar.styleSheet())
        window._set_bar("glass", True)
        frost = window.tab_bar.chrome["frost"]
        self.assertTrue(frost.startswith("data:image/jpeg;base64,"))
        sheet = window.address_bar.styleSheet()
        self.assertIn("border-image", sheet)
        path = sheet.split('url("', 1)[1].split('")', 1)[0]
        self.assertTrue(Path(path).is_file())
        self.assertEqual(Path(path).parent, window.config.config_dir / "frost")
        # One picture behind the whole window: the page starts below the bars.
        content = window.tab_container.mapTo(window, QPoint(0, 0))
        x, y, width, height = self.pages.canvas
        self.assertEqual((x, y, width), (content.x(), content.y(), window.width()))
        self.assertIn(
            f"body::before {{ left: -{x}px; top: -{y}px; width: {width}px;"
            f" height: {height}px;",
            self.pages.render("global", "newtab").decode(),
        )
        from PyQt6.QtGui import QImage as Image

        toolbar = Image(path)
        self.assertEqual(toolbar.width(), window.width())
        self.assertEqual(toolbar.height(), window.address_bar.height())
        # A glass panel's corners show the window behind it, not a box.
        self.settle()
        popup = window._show_html_menu(
            window._layout_menus["tabs"], window.mapToGlobal(QPoint(300, 120))
        )
        # Compared once the menu's page has drawn: until then its "Loading…"
        # placeholder fills the panel (a busy machine can take a while).
        self.wait(lambda: popup.surface.stack.currentWidget() is popup.surface.view)
        self.settle()
        corner = popup.grab().toImage().pixelColor(1, 1)
        self.assertEqual(corner, popup.backdrop.toImage().pixelColor(1, 1))
        popup.close()
        # A strip or toolbar colour chosen by hand wins over the picture.
        styles.save(
            "global", {**styles.get("global"), "chrome": {"toolbar": "#334455"}}
        )
        self.assertNotIn("frost", window.tab_bar.chrome)
        self.assertNotIn("border-image", window.address_bar.styleSheet())

    def test_until_the_photo_draws_the_page_shows_its_colour_not_grey(self):
        import re

        tab = self.window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: self.pages.photos.current() is not None)
        self.loaded(tab)
        html = self.pages.render("global", "newtab").decode()
        rule = re.search(r"body \{ --newtab-image: url\(\"data:image/jpeg[^}]*\}", html)
        self.assertIsNotNone(rule)
        tone = re.search(r"--newtab-color: (#[0-9a-fA-F]{6});", rule.group(0))
        self.assertIsNotNone(tone, "the page's grey showed before every photo")
        self.assertEqual(tone.group(1), self.pages.theme_tint("global"))
        # The page's background is that colour while the picture decodes.
        self.wait(
            lambda: (
                self.js(
                    tab,
                    "getComputedStyle(document.body).getPropertyValue('--newtab-color')"
                    ".trim()",
                )
                == tone.group(1)
            )
        )

    def test_glass_tabs_on_the_side_are_frosted_to_the_bottom(self):
        import base64

        from PyQt6.QtGui import QImage as Image

        from browser.look.layout_preferences import LayoutPreferences

        window = self.window
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: self.pages.photos.current() is not None)
        self.loaded(tab)
        preferences = LayoutPreferences()
        preferences.set_tabs({"position": "left"})
        window.apply_layout(preferences)
        window._set_bar("glass", True)
        self.settle()
        window._resized()  # As once a resize settles.
        frost = window.tab_bar.chrome["frost"]
        strip = Image.fromData(base64.b64decode(frost.split(",", 1)[1]))
        bottom = window.tab_bar.mapTo(window, QPoint(0, window.tab_bar.height()))
        # The strip runs below the page's card: its picture does too, never
        # a black band where the picture used to end (at the page).
        self.assertGreater(
            bottom.y(),
            window.tab_container.mapTo(
                window, QPoint(0, window.tab_container.height())
            ).y(),
        )
        self.assertEqual(strip.height(), window.tab_bar.height())
        for y in (strip.height() - 1, strip.height() - 3):
            self.assertGreater(
                strip.pixelColor(strip.width() // 2, y).lightnessF(), 0.3
            )

    def test_sub_menus_open_beside_their_panel(self):
        window = self.window
        self.settle()
        panel = window._show_html_menu(
            window._layout_menus["general"], window.mapToGlobal(QPoint(40, 60))
        )
        self.wait(lambda: panel.surface._last_payload)
        token = next(
            key for key, action in panel.entries.items() if action.menu() is not None
        )
        sub = panel.entries[token].menu()
        panel.command(
            {
                "context": panel.context,
                "sequence": 1,
                "action": "hover",
                "id": token,
                "x": 10,
                "y": 40,
            }
        )
        child = panel.child
        self.assertIsNotNone(child)
        self.assertIs(child.stack[0], sub)
        self.assertIs(child.parent_menu, panel)
        self.assertFalse(panel.closed)
        self.assertFalse(child.geometry().intersects(panel.geometry()))
        panel.close()  # Closing the panel closes its sub-menu too.
        self.assertTrue(child.closed)

    def test_colours_fade_cards_frost_and_previews_stay_fresh(self):
        window = self.window
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: self.pages.photos.current() is not None)
        self.loaded(tab)
        self.settle()
        # A new photo's colours: the toolbar eases into them.
        old = dict(window.address_bar.colors)
        target = {**old, "toolbar": "#204060", "accent": "#e0a030"}
        window._fade_colors(old, target, duration=300)
        self.assertEqual(window.address_bar.colors["toolbar"], "#204060")
        self.settle(0.12)
        middle = window.address_bar.styleSheet()
        self.assertNotIn("#204060", middle.split("#SteedToolbar {", 1)[1][:80])
        self.settle(0.5)
        self.assertIn("background: #204060", window.address_bar.styleSheet())
        self.assertIsNone(window._fade)
        # The hover card: frosted over the window with Liquid Glass.
        window._set_bar("glass", True)
        self.settle()
        window._show_tab_preview(window.tabs.index(tab), QPoint(40, 40))
        card = window.tab_preview
        self.assertTrue(card.glass)
        self.assertIsNotNone(card.frosted)
        self.assertEqual(card.frosted.size(), card.size())
        self.assertTrue(card.image.isVisible())  # The tab you are on, live.
        # A page that finishes loading while shown refreshes its preview.
        tab.preview = None
        window._refresh_preview(tab)
        self.assertTrue(tab.preview)

    def test_compact_mode_floats_the_bars_over_the_page(self):
        window = self.window
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.loaded(tab)
        layout = window.chrome_layout
        self.assertGreater(window.tab_container.mapTo(window, QPoint(0, 0)).y(), 0)
        window.compact_action.trigger()
        self.settle()
        compact = window.compact
        self.assertTrue(compact.active)
        self.assertTrue(window.compact_action.isChecked())
        self.assertLess(layout.indexOf(window.address_bar), 0)
        self.assertLess(layout.indexOf(window.tab_bar), 0)
        self.assertFalse(compact.overlay.isVisible())
        # The page has the whole window: it starts at the top.
        self.assertEqual(window.tab_container.mapTo(window, QPoint(0, 0)).y(), 0)
        # Even while a page loads (the loading bar takes no room).
        tab.is_loading = True
        window._update_loading_indicator()
        self.settle()
        self.assertFalse(window.loading_indicator.isVisible())
        self.assertEqual(window.tab_container.mapTo(window, QPoint(0, 0)).y(), 0)
        tab.is_loading = False
        # Typing an address (or pointing at the top) brings the bars back.
        window.address_bar.focus_address()
        self.wait(lambda: compact.overlay.isVisible())
        self.assertEqual(compact.overlay.width(), window.chrome_column.width())
        tab.setFocus()
        compact.conceal()
        self.assertFalse(compact.overlay.isVisible())
        # Side tabs stay beside the page; only the toolbar floats.
        appearance = dict(window.tab_bar.appearance)
        window.tab_bar.appearance = {**appearance, "position": "left"}
        window._place_tab_strip("left")
        self.assertEqual(compact.moved, [window.address_bar])
        self.assertGreaterEqual(window.chrome_row.indexOf(window.tab_bar), 0)
        window.tab_bar.appearance = appearance
        window._place_tab_strip("top")
        self.assertEqual(compact.moved, [window.tab_bar, window.address_bar])
        # Off: both are back above the page, in order.
        window.compact_action.trigger()
        self.settle()
        self.assertFalse(compact.active)
        self.assertEqual(layout.indexOf(window.tab_bar), 0)
        self.assertEqual(layout.indexOf(window.address_bar), 1)
        self.assertGreater(window.tab_container.mapTo(window, QPoint(0, 0)).y(), 0)

    def test_compact_glass_bars_are_frosted_over_the_page(self):
        window = self.window
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(lambda: self.pages.photos.current() is not None)
        self.loaded(tab)
        window._set_bar("glass", True)
        window._set_bar("compact", True)
        self.settle(0.6)
        x, y, width, height = self.pages.canvas
        self.assertEqual((x, y), (0, 0))  # The picture starts behind the bars.
        self.assertTrue(window.tab_bar.chrome["frost"].startswith("data:image/jpeg"))


class TileNameTests(unittest.TestCase):
    def test_a_part_of_a_larger_site_goes_by_its_own_name(self):
        # The Chrome Web Store showed as a "Google" tile (power review, r11).
        from browser.history.browsing_history import HistoryEntry
        from browser.newtab.start_pages import top_sites_row

        entries = [
            HistoryEntry(
                "https://chromewebstore.google.com/detail/ublock-origin-lite/x",
                "uBlock Origin Lite - Chrome Web Store",
                9.0,
                3,
            ),
            HistoryEntry(
                "https://docs.google.com/document/d/1", "Budget - Google Docs", 8.0, 2
            ),
            HistoryEntry("https://news.ycombinator.com/", "Hacker News", 7.0, 2),
            HistoryEntry(
                "https://www.google.com/search?q=steed", "steed - Google Search", 6.0, 1
            ),
            HistoryEntry("https://www.bbc.co.uk/news", "Home - BBC News", 5.0, 1),
        ]
        row = top_sites_row({"top_sites": True}, entries, False)
        names = [
            part.split("</span>")[0] for part in row.split('<span class="name">')[1:]
        ]
        self.assertEqual(
            names, ["Chrome Web Store", "Google Docs", "Hacker News", "Google", "BBC"]
        )


if __name__ == "__main__":
    unittest.main()
