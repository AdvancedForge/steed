"""What Steed's popups show before their page has drawn. A right-click menu
flashed a white box saying "Loading…", then an empty "Browser menu" panel,
before its rows (the user, round 2026-12-13): under its glass the engine's
white showed while the page loaded. Now a popup shows only its glass (the
window behind it, frosted) or its theme's colour until its page can show
what it holds."""

import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QEvent, QObject, QPoint, QUrl
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMenu

from browser.surfaces import html_surface
from browser.surfaces.html_surface import HtmlSurface
from surfaces.html_menus_support import HtmlMenuFixture

# A page darker than any menu, to see a menu's glass against.
DARK_PAGE_COLOUR = "#203040"
DARK_PAGE = (
    f"<!doctype html><body style='margin:0; background:{DARK_PAGE_COLOUR}'></body>"
)


def a_menu(window):
    """A right-click menu as a page's: a few rows and separators."""
    menu = QMenu(window)
    for text in ("Back", "Forward", "Reload", None, "Save Page As…", "Print…"):
        if text is None:
            menu.addSeparator()
        else:
            menu.addAction(text)
    return menu


def white_share(image):
    """The share of an image's pixels that are (nearly) pure white."""
    white = count = 0
    for y in range(0, image.height(), 3):
        for x in range(0, image.width(), 3):
            color = image.pixelColor(x, y)
            count += 1
            if min(color.red(), color.green(), color.blue()) >= 250:
                white += 1
    return white / max(1, count)


class Painted(QObject):
    """Notes that a widget has painted (a new window's first frame is its
    own once it has)."""

    def __init__(self, widget):
        super().__init__(widget)
        self.painted = False
        widget.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Paint:
            self.painted = True
        return False


class FirstFrameTests(HtmlMenuFixture, unittest.TestCase):
    def look(self, dark, page=None, ready=False):
        """A window in the dark or light look; page: the HTML its tab shows;
        ready: with a menu page made ahead (Memory: Menus), else each menu
        makes its own as it opens."""
        self.config.set("dark_mode", dark)
        self.config.set("keep_menu_ready", ready)
        window = self.window()
        manager = window.profile_manager
        self.assertEqual(
            manager.registry.page_style.dark(manager.current_profile_name), dark
        )
        if page is not None:
            path = Path(self.directory.name) / "behind.html"
            path.write_text(page, encoding="utf-8")
            loaded = []
            window.tabs[0].loadFinished.connect(loaded.append)
            window.tabs[0].load(QUrl.fromLocalFile(str(path)))
            self.wait_for(lambda: loaded)
            # Drawn, not only loaded: the menu's glass is a copy of it.
            spot = window.mapFromGlobal(window.mapToGlobal(QPoint(400, 300)))
            self.wait_for(
                lambda: (
                    window.grab().toImage().pixelColor(spot).name() == DARK_PAGE_COLOUR
                )
            )
        if ready:
            self.wait_for(
                lambda: (
                    window._ready_menu is not None
                    and window._ready_menu.surface is not None
                    and window._ready_menu.surface.ready
                ),
                timeout=15,
            )
        return window

    def right_click(self, window):
        return window._show_html_menu(
            a_menu(window), window.mapToGlobal(QPoint(400, 300)), context=True
        )

    def frames(self, popup, after=6):
        """The screen where the menu is, every few milliseconds from its
        first paint until a few frames after its page has drawn: (what
        shows, what is behind it, whether its rows were in)."""
        frames = []
        painted = Painted(popup)
        end = time.monotonic() + 10
        while time.monotonic() < end and after:
            drawn = popup.surface.stack.currentWidget() is popup.surface.view
            if not painted.painted:
                QTest.qWait(1)
                continue
            area = popup.geometry()
            shown = popup.screen().grabWindow(
                0, area.x(), area.y(), area.width(), area.height()
            )
            frames.append((shown.toImage(), popup.backdrop.toImage(), drawn))
            after -= drawn
            QTest.qWait(4)
        return frames

    def test_a_right_click_menu_shows_only_its_glass_until_its_rows(self):
        for dark, ready in ((True, False), (False, False), (True, True)):
            with self.subTest(dark=dark, ready=ready):
                # Over a dark page, so its glass is dark whatever the look.
                window = self.look(dark, DARK_PAGE, ready)
                popup = self.right_click(window)
                if ready:
                    self.assertIs(popup.surface.held, False)
                frames = self.frames(popup)
                if not ready:
                    self.assertFalse(frames[0][2], "no frame before the rows")
                for shown, behind, drawn in frames:
                    # Its rounded corners show the window behind, not a box.
                    for x, y in ((1, 1), (shown.width() - 2, shown.height() - 2)):
                        self.assertEqual(
                            shown.pixelColor(x, y), behind.pixelColor(x, y)
                        )
                    if dark or not drawn:
                        # No white: the engine's page before it had drawn.
                        self.assertLess(white_share(shown), 0.01)
                self.ready(popup)
                popup.close()

    def test_a_page_wears_its_look_before_it_loads(self):
        window = self.look(True)  # Each menu makes its own page.
        # A see-through page (a menu's glass) is clear from the start.
        popup = self.right_click(window)
        self.assertEqual(popup.surface.page.backgroundColor().alpha(), 0)
        popup.close()
        # Another is its theme's colour (as the window's Steed pages), not white.
        surface = HtmlSurface("dialog", window, label="dialog")
        self.assertEqual(surface.page.backgroundColor(), window._page_base_color())
        self.assertNotEqual(surface.page.backgroundColor().name(), "#ffffff")
        surface.dispose()

    def test_a_menus_page_shows_nothing_of_its_own_until_it_has_its_rows(self):
        # Before its rows it said "Browser menu" and "Open in Settings", even
        # for a right-click menu (which has neither), for a frame or two.
        self.config.set("keep_menu_ready", False)  # It makes its own page.
        window = self.window()
        loaded = []
        with patch.object(HtmlSurface, "_ready"):  # It never gets its rows.
            popup = self.right_click(window)
            popup.surface.page.loadFinished.connect(loaded.append)
            self.wait_for(lambda: loaded)
            self.assertEqual(
                self.value(popup, "getComputedStyle(document.body).visibility"),
                "hidden",
            )
            popup.close()
        popup = self.right_click(window)
        self.ready(popup)
        self.assertEqual(
            self.value(popup, "getComputedStyle(document.body).visibility"),
            "visible",
        )
        popup.close()

    def test_loading_is_said_only_once_a_page_takes_a_while(self):
        # "Loading…" came and went in a blink before every menu's rows.
        self.config.set("keep_menu_ready", False)  # It makes its own page.
        window = self.window()
        with patch.object(HtmlSurface, "_ready"):
            popup = self.right_click(window)
            surface = popup.surface
            started = time.monotonic()
            self.assertEqual(surface.notice.text(), "Loading…")
            self.assertFalse(surface.notice.isVisible())
            self.wait_for(lambda: surface.notice.isVisible())
            self.assertGreaterEqual(
                time.monotonic() - started, html_surface.LOADING_MS / 1000 - 0.05
            )
            popup.close()

    def test_the_tab_strip_says_nothing_while_it_loads(self):
        # Its one row has no room for words: its stand-in shows instead.
        window = self.window()
        with patch.object(HtmlSurface, "_ready"):
            surface = HtmlSurface("tabs", window, label="tab strip")
            surface.notices = False
            surface.resize(400, 40)
            surface.show()
            QTest.qWait(html_surface.LOADING_MS + 200)
            self.assertFalse(surface.notice.isVisible())
            surface._failed("load")
            self.assertFalse(surface.notice.isVisible())
            surface.dispose()


if __name__ == "__main__":
    unittest.main()
