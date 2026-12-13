"""A menu's page made ahead (Memory: Menus, Keep one ready). Every menu
started a page process and loaded its page as it opened (about 50 ms on a
quiet computer; the user saw seconds, round 2026-12-13): now one page waits
ready in each window, and a menu opens on it at once."""

import time
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QPoint
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMenu

from browser.engine import memory_modes
from browser.surfaces import html_menu, html_surface
from surfaces.html_menus_support import HtmlMenuFixture


def a_menu(window):
    menu = QMenu(window)
    for text in ("Back", "Forward", "Reload"):
        menu.addAction(text)
    return menu


class ReadyMenuTests(HtmlMenuFixture, unittest.TestCase):
    def ready_page(self, window):
        """The page waiting for the window's next menu, once it is ready."""
        self.wait_for(
            lambda: (
                window._ready_menu is not None
                and window._ready_menu.surface is not None
                and window._ready_menu.surface.ready
            ),
            timeout=15,
        )
        return window._ready_menu.surface

    def right_click(self, window):
        return window._show_html_menu(
            a_menu(window), window.mapToGlobal(QPoint(400, 300)), context=True
        )

    def test_a_menu_opens_on_the_page_made_ahead(self):
        window = self.window()
        surface = self.ready_page(window)
        # It waits for its rows: not drawn, nothing failed, nothing shown,
        # and no "Loading…" (it is not loading anything you asked for).
        self.assertEqual(surface.failure, "")
        self.assertEqual(
            self.value(
                window._ready_menu, "getComputedStyle(document.body).visibility"
            ),
            "hidden",
        )
        QTest.qWait(html_surface.LOADING_MS + 100)
        self.assertFalse(surface.notice.isVisible())
        # It has drawn at a menu's size, not Qt's 100×30 for a hidden page
        # (taken from hiding, it first showed in fragments in that corner).
        drawing = surface.view.focusProxy()
        self.assertEqual(drawing.size(), surface.view.size())
        self.assertGreaterEqual(surface.view.width(), html_menu.WIDTH)
        popup = self.right_click(window)
        self.assertIs(popup.surface, surface)
        self.ready(popup)
        self.assertEqual(
            self.value(
                popup,
                "[...document.querySelectorAll('nav button')].map(b => b.innerText.trim())",
            ),
            ["Back", "Forward", "Reload"],
        )
        popup.close()
        # The next menu's page is made once this one has gone.
        self.assertIsNot(self.ready_page(window), surface)

    def test_memory_saver_keeps_no_menu_ready(self):
        window = self.window()
        self.ready_page(window)
        memory_modes.apply_mode(window.config, "saver")
        window._settings_changed()
        self.assertIsNone(window._ready_menu.surface)
        QTest.qWait(html_menu.READY_MS + 300)
        self.assertIsNone(window._ready_menu.surface)
        # A menu then builds its own page as it opens.
        popup = self.right_click(window)
        self.ready(popup)
        popup.close()

    def test_a_ready_page_that_failed_is_not_used(self):
        window = self.window()
        surface = self.ready_page(window)
        surface._failed("crashed")
        # Its process ended: it goes at once (the next after a menu closes).
        self.wait_for(lambda: window._ready_menu.surface is None)
        popup = self.right_click(window)
        self.assertIsNot(popup.surface, surface)
        self.ready(popup)
        popup.close()

    def test_a_menus_page_failing_leaves_the_next_ready_page_alone(self):
        window = self.window()
        surface = self.ready_page(window)
        popup = self.right_click(window)
        self.assertIs(popup.surface, surface)
        self.ready(popup)
        window._prepare_menu()  # As a change of settings does meanwhile.
        following = self.ready_page(window)
        surface._failed("crashed")  # The open menu's page.
        QTest.qWait(100)
        self.assertIs(window._ready_menu.surface, following)
        self.assertFalse(following.disposed)
        popup.close()

    def test_a_ready_page_waits_through_a_density_change(self):
        # Steed's pages take a new density at once (they draw again): the
        # page made ahead has nothing to draw, and drawing nothing failed.
        from browser.look.layout_preferences import LayoutPreferences

        window = self.window()
        surface = self.ready_page(window)
        for density in ("compact", "airy"):
            preferences = LayoutPreferences()
            preferences.set_density(density)
            window.apply_layout(preferences)
        QTest.qWait(300)
        self.assertTrue(surface.held)
        self.assertEqual(surface.failure, "")
        popup = self.right_click(window)
        self.assertIs(popup.surface, surface)
        self.ready(popup)
        self.assertEqual(
            self.value(popup, "document.documentElement.dataset.density"), "airy"
        )
        popup.close()

    def test_a_menu_made_while_none_is_ready_builds_its_own(self):
        with patch.object(html_menu, "READY_MS", 60000):
            window = self.window()
            started = time.monotonic()
            popup = self.right_click(window)
            self.assertLess(time.monotonic() - started, 5)
            self.assertIsNone(window._ready_menu)
            self.ready(popup)
            popup.close()


if __name__ == "__main__":
    unittest.main()
