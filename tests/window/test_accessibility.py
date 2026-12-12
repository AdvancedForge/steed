"""Steed's own interface for someone on the keyboard alone or with a screen
reader: every control on Steed's pages has a role and a name, can take the
keyboard (or sits in a widget that moves it with the arrows), shows where the
keyboard is, and lets Tab move on; text reads at 4.5:1 (3:1 when large) in
light and dark; the window's own Qt controls have names.

The audit (fixtures/accessibility_audit.js) runs on every page below, so a new
page or control that misses one of these fails here. docs/accessibility.md
says what works and what is left."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import repo
from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QAbstractButton, QApplication, QLabel, QWidget
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import webengine
from browser.menus.shortcuts import commands
from browser.settings.settings_dialog import SECTIONS
from browser.surfaces.management_pages import PAGES
from browser.window.browser_window import BrowserWindow

AUDIT = (repo.FIXTURES / "accessibility_audit.js").read_text(encoding="utf-8")

REFLOW = (repo.FIXTURES / "reflow_audit.js").read_text(encoding="utf-8")
# Reflow (WCAG 1.4.10): how wide a page is, in CSS pixels, at 300% on a
# 960-pixel view.
NARROW = 320
# Gaps found and not fixed yet, by page: the kinds of issue the audit may
# still find there. Take an entry out when its gap is fixed (a gap listed
# here that the audit no longer finds fails too, so the list stays true).
KNOWN = {}
DARK = "document.documentElement.dataset.theme === 'dark'"
# Qt controls known to have no name yet (by class).
KNOWN_QT = set()

# Where the keyboard is, and whether it shows; each element focused once is
# tagged so the same one twice in a row (a trap) is told from two alike.
FOCUS = """window.__steedFocus = window.__steedFocus || (() => {
  const look = el => { const s = getComputedStyle(el); return [s.outlineStyle,
    s.outlineWidth, s.outlineColor, s.boxShadow, s.borderTopColor,
    s.borderBottomColor, s.backgroundColor, s.color, s.textDecorationLine].join('|'); };
  const around = el => [el, el.parentElement, el.parentElement?.parentElement]
    .filter(Boolean).map(look);
  const before = new Map();
  let serial = 0;
  return {
    snapshot() {
      before.clear();
      for (const el of document.querySelectorAll('*')) if (el.tabIndex >= 0) before.set(el, around(el));
      return before.size;
    },
    current() {
      const el = document.activeElement;
      if (!el || el === document.body || el === document.documentElement) return null;
      if (!el.dataset.auditFocus) el.dataset.auditFocus = String(++serial);
      const s = getComputedStyle(el);
      const ring = (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0)
        || s.boxShadow !== 'none';
      const old = before.get(el);
      const changed = old ? around(el).some((value, i) => value !== old[i]) : null;
      const text = (el.getAttribute('aria-label') || el.textContent || '').trim();
      return {id: el.dataset.auditFocus, shows: ring || changed !== false,
        where: el.localName + (el.id ? '#' + el.id : '') + ' "' + text.slice(0, 40) + '"'};
    },
  };
})(); true"""


def qt_name(widget):
    """A Qt control's accessible name, as Qt gives it to screen readers: its
    accessible name, a button's text, a window's title or its label's (buddy)."""
    if widget.accessibleName():
        return widget.accessibleName()
    if isinstance(widget, QAbstractButton) and widget.text().replace("&", "").strip():
        return widget.text()
    if widget.isWindow() and widget.windowTitle():
        return widget.windowTitle()
    for label in widget.window().findChildren(QLabel):
        if label.buddy() is widget and label.text():
            return label.text()
    return ""


class AccessibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        self.window = BrowserWindow()
        self.window.resize(1200, 800)
        self.window.show()
        self.wait(lambda: self.window.tab_bar.surface.ready)
        self.found, self.audited = [], set()

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def wait(self, predicate, timeout=WAIT_SECONDS):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def settle(self, seconds=0.4):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)

    def run_js(self, page, script, world=None):
        found = []
        if world is None:
            page.runJavaScript(script, found.append)
        else:
            webengine.run_script(page, script, found.append, world=world)
        self.wait(lambda: bool(found))
        return found[0]

    def drawn(self, surface):
        """A Steed page that has shown and drawn its state."""
        self.wait(lambda: surface.ready)
        self.wait(lambda: surface.stack.currentWidget() is surface.view)
        self.wait(
            lambda: self.run_js(surface.page, "typeof state !== 'undefined' && !!state")
        )
        self.settle()

    def dark(self, on):
        self.window.profile_manager.registry.page_style.set_dark(on)
        self.window._apply_dark_mode()

    def audit(self, name, page, world=None, *, themes=True):
        """Audit a page in light, then (themes) in dark."""
        for dark in (False, True) if themes else (False,):
            if dark:
                self.dark(True)
                self.wait(lambda: self.run_js(page, DARK, world))
                self.settle(0.3)
            result = self.run_js(page, AUDIT, world)
            self.assertIsInstance(result, dict, f"{name}: the audit didn't run")
            shown = name + (" (dark)" if dark else "")
            self.found += [(name, shown, issue) for issue in result["issues"]]
        if themes:
            self.dark(False)
        self.audited.add(name)

    def report(self):
        unknown = [
            f"{shown}: {issue['kind']}: {issue['what']} at {issue['where']}"
            for name, shown, issue in self.found
            if issue["kind"] not in KNOWN.get(name, ())
        ]
        seen = {(name, issue["kind"]) for name, _, issue in self.found}
        fixed = [
            f"{name}: no {kind} any more: take it out of KNOWN"
            for name in sorted(self.audited & KNOWN.keys())
            for kind in sorted(KNOWN[name])
            if (name, kind) not in seen
        ]
        self.assertEqual(unknown + fixed, [], "\n" + "\n".join(unknown + fixed))

    def in_tab(self, name):
        tab = self.window._new_tab(url="steed:" + name, return_tab=True)
        host = tab.workspace_controller
        self.assertIsNotNone(host, name)
        self.drawn(host.surface)
        return tab, host

    def test_every_settings_section(self):
        tab, host = self.in_tab("settings")
        for section in SECTIONS:
            self.run_js(
                host.surface.page,
                f"document.querySelector('[data-section={section}]').click(); true",
            )
            self.settle(0.3)
            self.audit("settings " + section, host.surface.page)
        self.report()

    def test_steeds_own_pages(self):
        for name in (
            "style",
            "config",
            "memory",
            "features",
            "userscripts",
            "access",
            "apps",
        ):
            tab, host = self.in_tab(name)
            self.audit(name, host.surface.page)
            self.window._close_tab_object(tab)
        self.report()

    def test_management_pages(self):
        for name in PAGES:
            tab, host = self.in_tab(name)
            self.audit(name, host.surface.page)
            self.window._close_tab_object(tab)
        self.report()

    def test_new_tab_and_welcome(self):
        for name in ("newtab", "welcome"):
            tab = self.window._new_tab(url="steed:" + name, return_tab=True)
            self.wait(
                lambda t=tab: t.url().scheme() == "steed" and not t.page().isLoading()
            )
            self.settle(0.8)
            self.audit(name, tab.page(), webengine.PAGE_WORLD)
            self.window._close_tab_object(tab)
        self.report()

    def test_a_chosen_rows_quiet_words_still_read(self):
        # A chosen row of History (or any list) is tinted in the accent: its
        # time and site, in the quietest ink, read at 3.9:1 there. They take
        # the secondary ink while chosen.
        for address, title in (
            ("https://one.example/", "One"),
            ("https://two.example/", "Two"),
        ):
            self.window.history.record(address, title)
        tab, host = self.in_tab("history")
        page = host.surface.page
        rows = "[...document.querySelectorAll('tr[data-row]')]"
        self.wait(lambda: self.run_js(page, rows + ".length") == 2)
        self.run_js(page, rows + "[0].click(); true")
        self.wait(lambda: self.run_js(page, rows + "[0].ariaSelected") == "true")
        self.audit("history", page)
        self.report()

    def test_lists_of_rows_say_which_are_chosen(self):
        # History, Downloads, Bookmarks… were plain tables whose rows said
        # aria-selected, which screen readers announce only in a grid: they
        # are grids now (treegrids where folders open), named by their page,
        # and where Ctrl+click chooses several, how many is said aloud.
        history = self.window.history
        for address, title in (
            ("https://one.example/", "One"),
            ("https://two.example/", "Two"),
            ("https://three.example/", "Three"),
        ):
            history.record(address, title)
        tab, host = self.in_tab("history")
        page = host.surface.page
        rows = "[...document.querySelectorAll('tr[data-row]')]"
        self.wait(lambda: self.run_js(page, rows + ".length") == 3)
        grid = "document.querySelector('table')"
        self.assertEqual(self.run_js(page, grid + ".getAttribute('role')"), "grid")
        self.assertEqual(
            self.run_js(page, grid + ".getAttribute('aria-multiselectable')"), "true"
        )
        self.assertEqual(
            self.run_js(page, grid + ".getAttribute('aria-labelledby')"), "title"
        )
        said = "document.getElementById('steed-announce')?.textContent ?? null"
        self.assertEqual(self.run_js(page, said), "")
        self.run_js(page, rows + "[0].click(); true")
        self.wait(lambda: self.run_js(page, rows + "[0].ariaSelected") == "true")
        self.run_js(
            page,
            rows + "[1].dispatchEvent(new MouseEvent('click',"
            " {bubbles: true, ctrlKey: true})); true",
        )
        self.wait(lambda: self.run_js(page, said) == "2 selected")
        self.assertEqual(
            self.run_js(page, rows + ".map(r => r.ariaSelected)"),
            ["true", "true", "false"],
        )
        self.audit("history", page, themes=False)
        self.window._close_tab_object(tab)
        # Bookmarks' folders: a treegrid whose rows say their depth and
        # whether they are open.
        pages = self.window.profile_manager.registry.start_pages
        profile = self.window.profile_manager.current_profile_name
        pages.add_bookmark(profile, "https://bbc.example/", "BBC", folder="News")
        tab, host = self.in_tab("bookmarks")
        page = host.surface.page
        folders = "document.querySelector('[role=treegrid]')"
        self.wait(lambda: self.run_js(page, "!!" + folders))
        self.assertEqual(
            self.run_js(page, folders + ".getAttribute('aria-label')"),
            "Bookmark folders",
        )
        self.assertEqual(
            self.run_js(
                page,
                f"[...{folders}.querySelectorAll('tr[aria-expanded]')]"
                ".map(r => [r.getAttribute('aria-level'), r.ariaExpanded])",
            )[0],
            ["1", "true"],
        )
        self.audit("bookmarks", page, themes=False)
        self.report()

    def narrow(self, surface):
        """A page zoomed until it is NARROW CSS pixels wide (300% here)."""
        surface.page.setZoomFactor(surface.view.width() / NARROW)
        self.wait(lambda: abs(self.run_js(surface.page, "innerWidth") - NARROW) <= 2)
        self.settle(0.4)

    def reflows(self, name, page):
        return [
            f"{name}: {issue['what']} at {issue['where']}"
            for issue in self.run_js(page, REFLOW)
        ]

    def test_steeds_pages_reflow_at_300_percent(self):
        # At 300% on a narrow window, a few rows (Style's accents,
        # steed:config's rows, an empty list's message) were cut off at the
        # right: nothing on Steed's pages may make them scroll sideways or
        # be cut off by its box (wide tables scroll in their own box).
        self.window.resize(1000, 800)
        self.settle(0.3)
        problems = []
        tab, host = self.in_tab("settings")
        self.narrow(host.surface)
        for section in SECTIONS:
            self.run_js(
                host.surface.page,
                f"document.querySelector('[data-section={section}]').click(); true",
            )
            self.settle(0.3)
            problems += self.reflows("settings " + section, host.surface.page)
        self.window._close_tab_object(tab)
        for name in (
            "style",
            "config",
            "memory",
            "features",
            "userscripts",
            "access",
            "apps",
            *PAGES,
        ):
            tab, host = self.in_tab(name)
            self.narrow(host.surface)
            problems += self.reflows(name, host.surface.page)
            self.window._close_tab_object(tab)
        for name in ("newtab", "welcome"):
            tab = self.window._new_tab(url="steed:" + name, return_tab=True)
            self.wait(
                lambda t=tab: t.url().scheme() == "steed" and not t.page().isLoading()
            )
            tab.setZoomFactor(tab.width() / NARROW)
            self.wait(
                lambda t=tab: abs(self.run_js(t.page(), "innerWidth") - NARROW) <= 2
            )
            self.settle(0.6)
            problems += [
                f"{name}: {issue['what']} at {issue['where']}"
                for issue in self.run_js(tab.page(), REFLOW, webengine.PAGE_WORLD)
            ]
            self.window._close_tab_object(tab)
        self.assertEqual(problems, [], "\n" + "\n".join(problems))

    def test_text_size_follows_the_desktop_and_reaches_steeds_pages(self):
        # Steed's pages were set in pixels (13 px body text) whatever the
        # desktop's text size: Settings → View → Text size (Chrome's Font
        # size), by default as large as the desktop's text, sizes the words
        # on Steed's pages, panels and menus, New Tab too.
        from PyQt6.QtGui import QFont, QGuiApplication

        from browser.look import lumen

        window = self.window
        app = QApplication.instance()
        # The desktop's text against the usual 10 points (Qt reads it).
        with patch.object(QGuiApplication, "platformName", return_value="xcb"):
            for points, scale in ((10, 1.0), (11, 1.1), (8, 0.8), (20, 2.0), (6, 0.75)):
                with patch.object(
                    app, "desktop_font", QFont("Sans", points), create=True
                ):
                    self.assertEqual(lumen.desktop_text_scale(), scale, points)
        # No desktop to follow (offscreen): Steed's own size.
        self.assertEqual(lumen.text_scale(window.config), 1.0)
        tab, host = self.in_tab("memory")
        page = host.surface.page
        size = "getComputedStyle(document.documentElement).fontSize"
        self.assertEqual(self.run_js(page, size), "13px")
        with patch.object(lumen, "desktop_text_scale", return_value=1.1):
            window._settings_changed()
            self.wait(lambda: self.run_js(page, size) == "14.3px")
        window.config.set("text_size", "150")
        window._settings_changed()
        self.wait(lambda: self.run_js(page, size) == "19.5px")
        # Its own sizes too, not only the shared ones (Memory's heading).
        self.assertEqual(
            self.run_js(
                page, "getComputedStyle(document.querySelector('h1')).fontSize"
            ),
            "45px",
        )
        # Panels and menus: the agent sidebar and the browser menu.
        window.agent_sidebar_action.trigger()
        self.wait(lambda: window.agent_sidebar is not None)
        self.drawn(window.agent_sidebar.surface)
        self.wait(
            lambda: self.run_js(window.agent_sidebar.surface.page, size) == "19.5px"
        )
        window.agent_sidebar_action.trigger()
        QTest.mouseClick(window.address_bar.menu_btn, Qt.MouseButton.LeftButton)
        self.wait(lambda: window._html_menu is not None)
        menu = window._html_menu
        self.drawn(menu.surface)
        self.assertEqual(self.run_js(menu.surface.page, size), "19.5px")
        menu.close()
        # New Tab (a page of its own).
        newtab = window._new_tab(url="steed:newtab", return_tab=True)
        self.wait(
            lambda: newtab.url().scheme() == "steed" and not newtab.page().isLoading()
        )
        self.assertEqual(
            self.run_js(
                newtab.page(),
                "getComputedStyle(document.documentElement)"
                ".getPropertyValue('--text-scale').trim()",
                webengine.PAGE_WORLD,
            ),
            "1.5",
        )
        window._close_tab_object(newtab)
        # Settings → View → Text size: the desktop's (how large it is now),
        # then Steed's sizes; a choice is saved and applied at once.
        tab, host = self.in_tab("settings")
        settings = host.surface.page
        options = (
            "[...document.getElementById('text_size').options]"
            ".map(o => [o.value, o.textContent])"
        )
        self.wait(lambda: len(self.run_js(settings, options)) == 8)
        self.assertEqual(
            self.run_js(settings, options)[:3],
            [
                ["auto", "Follow the desktop (100%)"],
                ["90", "90%"],
                ["100", "100% (Steed's standard)"],
            ],
        )
        self.run_js(
            settings,
            "(s => { s.value = '130'; s.dispatchEvent(new Event('change',"
            " {bubbles: true})); })(document.getElementById('text_size')); true",
        )
        self.wait(lambda: window.config.get("text_size") == "130")
        self.wait(lambda: self.run_js(settings, size) == "16.9px")

    def test_the_tab_strip_follows_text_size(self):
        # The tab strip kept 12.5 px titles in rows of Style's Tab size
        # whatever Text size said: its words follow it now, and its rows
        # (and the strip) grow with them so a title is never cut.
        window = self.window
        strip = window.tab_bar
        window._new_tab(url="about:blank")
        page = strip.surface.page
        title = "document.querySelector('.tab .title')"
        self.wait(lambda: self.run_js(page, "!!" + title))
        base, height = strip._row_height(), strip.height()
        self.assertEqual(
            self.run_js(page, f"getComputedStyle({title}).fontSize"), "12.5px"
        )
        window.config.set("text_size", "200")
        window._settings_changed()
        self.wait(
            lambda: self.run_js(page, f"getComputedStyle({title}).fontSize") == "25px"
        )
        self.assertGreater(strip._row_height(), base)
        self.assertEqual(strip.height() - height, strip._row_height() - base)
        # The whole line of a title shows in its tab.
        self.wait(
            lambda: self.run_js(
                page,
                f"(t => t.closest('.tab').getBoundingClientRect().height"
                f" >= t.scrollHeight && t.scrollHeight >= 25)({title})",
            )
        )
        window.config.set("text_size", "100")
        window._settings_changed()
        self.wait(lambda: strip._row_height() == base and strip.height() == height)

    def test_the_palettes_hint_fits_at_larger_text(self):
        # Sandbox walk, round 19: at Text size 150% the command palette's
        # field said "…commands and settings, or @ to a": the palette, 640 px
        # wide, grows with the text (up to the screen), so its hint fits.
        # (130% here: the offscreen screen is 800 px wide.)
        window = self.window
        window.config.set("text_size", "130")
        window._settings_changed()
        window._open_palette("")
        palette = window._palette
        self.wait(lambda: palette.isVisible())
        self.drawn(palette.surface)
        fits = (
            "(i => { const s = getComputedStyle(i);"
            " const pen = document.createElement('canvas').getContext('2d');"
            " pen.font = s.fontWeight + ' ' + s.fontSize + ' ' + s.fontFamily;"
            " const room = i.clientWidth - parseFloat(s.paddingLeft)"
            " - parseFloat(s.paddingRight);"
            " return [s.fontSize, pen.measureText(i.placeholder).width <= room]; })"
            "(document.getElementById('query'))"
        )
        self.wait(lambda: self.run_js(palette.surface.page, fits)[0] == "19.5px")
        self.assertTrue(self.run_js(palette.surface.page, fits)[1])
        self.assertLessEqual(palette.width(), window.width())
        palette.hide()

    def test_a_chosen_text_size_reaches_the_windows_own_parts(self):
        # Sandbox walk, round 19: at Text size 150% the address bar, the
        # bookmarks bar and New Tab's tip stayed at 100%. A size you choose
        # (not Follow the desktop) reaches Steed's own Qt parts of the window
        # too: 150% is 15 points (20 px), as Steed's pages are 150% of 10.
        from PyQt6.QtGui import QFontInfo

        from browser.window.tips import TipBubble

        window = self.window
        field = window.address_bar.address_input
        bar = window.bookmarks_bar.import_button
        desktop, link = (QFontInfo(w.font()).pixelSize() for w in (field, bar))

        def tip_px():
            tip = TipBubble(window, "customize", window.address_bar)
            words = tip.findChild(QLabel)
            # Its words all show (the bubble grows with them).
            self.assertLessEqual(words.heightForWidth(words.width()), words.height())
            size = QFontInfo(words.font()).pixelSize()
            tip.deleteLater()
            return size

        def note_px():
            window.status_overlay.show_message("Saved to your bookmarks")
            return QFontInfo(window.status_overlay.label.font()).pixelSize()

        tip, note = tip_px(), note_px()
        window.config.set("text_size", "150")
        window._settings_changed()
        self.settle(0.2)
        self.assertEqual(QFontInfo(field.font()).pixelSize(), 20)
        self.assertAlmostEqual(QFontInfo(bar.font()).pixelSize(), link * 1.5, delta=1)
        self.assertEqual(tip_px(), round(tip * 1.5))
        self.assertEqual(note_px(), round(note * 1.5))
        # The address field grows to hold its words.
        self.assertGreaterEqual(field.height(), field.fontMetrics().height())
        # Following the desktop: the desktop's own font again.
        window.config.set("text_size", "auto")
        window._settings_changed()
        self.settle(0.2)
        self.assertEqual(QFontInfo(field.font()).pixelSize(), desktop)
        self.assertEqual(tip_px(), tip)

    def test_a_desktop_font_change_applies_while_steed_runs(self):
        # Left after round 21: a desktop font change (its family or size, in
        # GNOME's or Cinnamon's settings) applied only at Steed's next start.
        # Qt says so with a theme change: Steed's own parts follow it now,
        # and the fonts you chose in Steed stay as chosen.
        from PyQt6.QtGui import QFont, QFontDatabase, QFontInfo, QGuiApplication

        from browser.look import lumen
        from browser.webengine import UI_FONT

        window = self.window
        app = QApplication.instance()
        lumen.apply_font(app, "mona")
        before_app, before_desktop = QFont(app.font()), QFont(app.desktop_font)

        def restore():
            app.desktop_font = before_desktop
            app.setFont(before_app)

        self.addCleanup(restore)
        field = window.address_bar.address_input
        tab, host = self.in_tab("memory")
        page = host.surface.page
        size = "getComputedStyle(document.documentElement).fontSize"
        self.assertEqual(self.run_js(page, size), "13px")
        larger = QFont(before_desktop)
        larger.setFamily("DejaVu Serif")
        larger.setPointSizeF(15)

        def desktop_changed():
            QApplication.sendEvent(window, QEvent(QEvent.Type(210)))  # ThemeChange
            self.settle(0.3)

        with (
            patch.object(QFontDatabase, "systemFont", return_value=larger),
            patch.object(QGuiApplication, "platformName", return_value="xcb"),
        ):
            desktop_changed()
            # Text size follows the desktop: 15 points, in Steed's typeface.
            self.assertEqual(app.desktop_font.pointSizeF(), 15)
            self.assertEqual(app.font().family(), UI_FONT)
            self.assertEqual(app.font().pointSizeF(), 15)
            self.assertEqual(QFontInfo(field.font()).pixelSize(), 20)
            scale = lumen.desktop_text_scale()
            self.assertGreater(scale, 1)
            self.wait(lambda: self.run_js(page, size) == f"{round(13 * scale, 2):g}px")
            # The desktop's typeface, where Style says to use it.
            lumen.apply_font(app, "system")
            self.assertEqual(app.font().family(), "DejaVu Serif")
            lumen.apply_font(app, "mona")
            # A text size you chose stays.
            window.config.set("text_size", "130")
            window._settings_changed()
            smaller = QFont(larger)
            smaller.setPointSizeF(9)
            with patch.object(QFontDatabase, "systemFont", return_value=smaller):
                desktop_changed()
                self.assertEqual(app.desktop_font.pointSizeF(), 9)
                self.assertEqual(app.font().pointSizeF(), 13)
                self.assertEqual(app.font().family(), UI_FONT)
                self.assertEqual(self.run_js(page, size), "16.9px")
        window._close_tab_object(tab)

    def test_a_chosen_text_size_grows_the_toolbar_and_tab_icons(self):
        # Sandbox walk, round 19: at Text size 150% the toolbar's and tabs'
        # icons stayed small, and the tab strip's + looked tiny beside the
        # larger titles. A size you choose grows them with the text; Follow
        # the desktop keeps them as they are.
        from unittest.mock import patch

        from browser.look import lumen
        from browser.navigation.address_bar import BUTTON_ICONS

        window = self.window
        window._new_tab(url="about:blank")
        bar, strip = window.address_bar, window.tab_bar
        button = next(
            bar.buttons[name]
            for name in BUTTON_ICONS
            if name in bar.buttons and bar.buttons[name].isVisible()
        )
        page = strip.surface.page
        # A favicon at rest: a tab still loading shows a 14 px spinner, which
        # stops later on its own (it measured 14, then 16, under load).
        sizes = (
            "[document.querySelector('.new-tab').getBoundingClientRect().width,"
            " document.querySelector('.tab .favicon').getBoundingClientRect().width]"
        )
        self.wait(
            lambda: self.run_js(
                page,
                "!!document.querySelector('.tab .favicon')"
                " && !document.querySelector('.tab .favicon.loading')",
            )
        )

        def shown():
            return [
                button.iconSize().width(),
                button.height(),
                *self.run_js(page, sizes),
            ]

        before = shown()
        with patch.object(lumen, "desktop_text_scale", return_value=1.1):
            window._settings_changed()
            self.settle(0.5)
            self.assertEqual(shown(), before)  # Following the desktop.
        window.config.set("text_size", "150")
        window._settings_changed()
        self.wait(lambda: shown()[2] > before[2])
        self.settle(0.3)
        self.assertEqual(shown(), [round(n * 1.5) for n in before])

    def test_a_tabs_close_ring_grows_with_the_text(self):
        # Left after round 21: following a desktop with larger text, a tab's
        # x grew with the words but its hover ring stayed 20 px around it.
        from browser.look import lumen

        window = self.window
        window._new_tab(url="about:blank")
        page = window.tab_bar.surface.page
        # The ring as drawn, once its tab has settled: a new tab grows in
        # from 94% (tab-in), and read meanwhile under load it measured 18.8.
        ring = (
            "(b => { if (!b) return null;"
            " if (b.closest('.tab').getAnimations().some(a =>"
            " a.playState === 'running' || a.pending)) return null;"
            " const box = b.getBoundingClientRect();"
            " return [Math.round(box.width * 10) / 10,"
            " Math.round(box.height * 10) / 10,"
            " parseFloat(getComputedStyle(b).fontSize)]; })"
            "(document.querySelector('.tab.active .close'))"
        )

        def settled():
            found = []
            self.wait(lambda: found.append(self.run_js(page, ring)) or found[-1])
            return found[-1]

        self.assertEqual(settled(), [20, 20, 15])
        with patch.object(lumen, "desktop_text_scale", return_value=1.5):
            window._settings_changed()
            self.wait(lambda: settled()[2] == 22.5)
            self.assertEqual(settled(), [30, 30, 22.5])
        # A size you choose, as before, smaller ones too.
        window.config.set("text_size", "150")
        window._settings_changed()
        self.wait(lambda: settled() == [30, 30, 22.5])
        window.config.set("text_size", "90")
        window._settings_changed()
        self.wait(lambda: settled()[2] == 13.5)
        self.assertEqual(settled()[:2], [18, 18])

    def test_steeds_pages_keep_their_layout_at_200_percent_text(self):
        # Text size up to 200%: nothing on Steed's pages scrolls sideways,
        # is cut off by its box, or pinned over much of the window.
        self.window.config.set("text_size", "200")
        self.window._settings_changed()
        problems = []
        tab, host = self.in_tab("settings")
        for section in SECTIONS:
            self.run_js(
                host.surface.page,
                f"document.querySelector('[data-section={section}]').click(); true",
            )
            self.settle(0.3)
            problems += self.reflows("settings " + section, host.surface.page)
        self.window._close_tab_object(tab)
        for name in (
            "style",
            "config",
            "memory",
            "features",
            "userscripts",
            "access",
            "apps",
            *PAGES,
        ):
            tab, host = self.in_tab(name)
            self.assertEqual(
                self.run_js(
                    host.surface.page,
                    "getComputedStyle(document.documentElement).fontSize",
                ),
                "26px",
                name,
            )
            problems += self.reflows(name, host.surface.page)
            self.window._close_tab_object(tab)
        # Panels and menus: the agent sidebar, the command palette, the
        # browser menu and a dialog.
        window = self.window
        window.agent_sidebar_action.trigger()
        self.wait(lambda: window.agent_sidebar is not None)
        self.drawn(window.agent_sidebar.surface)
        problems += self.reflows("agent sidebar", window.agent_sidebar.surface.page)
        window.agent_sidebar_action.trigger()
        window._open_palette("")
        self.wait(lambda: window._palette.isVisible())
        self.drawn(window._palette.surface)
        problems += self.reflows("command palette", window._palette.surface.page)
        window._palette.hide()
        QTest.mouseClick(window.address_bar.menu_btn, Qt.MouseButton.LeftButton)
        self.wait(lambda: window._html_menu is not None)
        self.drawn(window._html_menu.surface)
        problems += self.reflows("menu", window._html_menu.surface.page)
        window._html_menu.close()
        before = list(window._html_dialogs)
        window._open_clear_data()
        self.wait(lambda: [h for h in window._html_dialogs if h not in before])
        host = [h for h in window._html_dialogs if h not in before][-1]
        self.drawn(host.surface)
        problems += self.reflows("clear data", host.surface.page)
        host.close()
        self.assertEqual(problems, [], "\n" + "\n".join(problems))

    def test_window_surfaces(self):
        window = self.window
        window._new_tab(url="about:blank")
        self.audit("tab strip", window.tab_bar.surface.page)
        window.agent_sidebar_action.trigger()
        self.wait(lambda: window.agent_sidebar is not None)
        self.drawn(window.agent_sidebar.surface)
        self.audit("agent sidebar", window.agent_sidebar.surface.page)
        window.agent_sidebar_action.trigger()
        window.tab_map_action.trigger()
        tab_map = window._tab_map
        self.wait(lambda: tab_map.isVisible())
        self.drawn(tab_map.surface)
        self.audit("tab map", tab_map.surface.page, themes=False)
        tab_map.hide()
        window.raise_()
        window.activateWindow()
        self.settle(0.5)
        window._open_palette("")
        palette = window._palette
        self.wait(lambda: palette.isVisible())
        self.drawn(palette.surface)
        self.audit("command palette", palette.surface.page, themes=False)
        palette.hide()
        self.settle(0.3)
        QTest.mouseClick(window.address_bar.menu_btn, Qt.MouseButton.LeftButton)
        self.wait(lambda: window._html_menu is not None)
        self.drawn(window._html_menu.surface)
        self.audit("menu", window._html_menu.surface.page, themes=False)
        window._html_menu.close()
        self.report()

    def test_dialogs(self):
        for opener in (
            "_open_clear_data",
            "_open_search_keywords",
            "edit_shortcuts",
            "open_read_aloud_settings",
            "open_dictation_settings",
            "_open_sync",
        ):
            before = list(self.window._html_dialogs)
            getattr(self.window, opener)()
            self.wait(
                lambda b=before: [h for h in self.window._html_dialogs if h not in b]
            )
            host = [h for h in self.window._html_dialogs if h not in before][-1]
            self.drawn(host.surface)
            self.audit(opener, host.surface.page)
            host.close()
            self.settle(0.2)
        self.report()

    def walk(self, name, view, page, world=None):
        """Tab through a page from its start: each stop shows where the
        keyboard is, none holds it (the same control twice), and Tab leaves
        the page or comes round again."""
        view.window().activateWindow()
        view.setFocus()
        self.settle(0.3)
        stops = self.run_js(page, FOCUS + "; __steedFocus.snapshot()", world)
        keys = view.focusProxy() or view
        problems, seen, last = [], [], None
        # Pages that redraw while open (Memory's figures) replace what was
        # focused, so coming round is told by the first stop's words too.
        for _ in range(2 * stops + 10):
            QTest.keyClick(keys, Qt.Key.Key_Tab)
            self.settle(0.05)
            now = self.run_js(page, "__steedFocus.current()", world)
            if now is None or (seen and now["id"] in {s["id"] for s in seen[:-1]}):
                break  # Left the page, or came round again.
            if seen and now["where"] == seen[0]["where"] and len(seen) > 2:
                break
            if last is not None and now["id"] == last:
                problems.append(f"{name}: Tab stays on {now['where']}")
                break
            if not now["shows"]:
                problems.append(f"{name}: no sign of focus on {now['where']}")
            seen.append(now)
            last = now["id"]
        else:
            stops = " → ".join(s["where"] for s in seen[-6:])
            problems.append(f"{name}: Tab never leaves the page ({stops})")
        return problems

    def test_tab_moves_through_each_page_and_shows_where_it_is(self):
        problems = []
        for name in ("settings", "style", "config", "memory", "access", "bookmarks",
                     "newtab-settings", "packs", "adblock", "history"):  # fmt: skip
            tab, host = self.in_tab(name)
            problems += self.walk(name, host.surface.view, host.surface.page)
            self.window._close_tab_object(tab)
        window = self.window
        window._new_tab(url="about:blank")
        problems += self.walk(
            "tab strip", window.tab_bar.surface.view, window.tab_bar.surface.page
        )
        window.agent_sidebar_action.trigger()
        self.wait(lambda: window.agent_sidebar is not None)
        sidebar = window.agent_sidebar.surface
        self.drawn(sidebar)
        problems += self.walk("agent sidebar", sidebar.view, sidebar.page)
        before = list(window._html_dialogs)
        window._open_clear_data()
        self.wait(lambda: [h for h in window._html_dialogs if h not in before])
        host = [h for h in window._html_dialogs if h not in before][-1]
        self.drawn(host.surface)
        problems += self.walk("clear data", host.surface.view, host.surface.page)
        host.close()
        self.assertEqual(problems, [], "\n" + "\n".join(problems))

    def test_f6_moves_the_keyboard_between_the_parts_of_the_window(self):
        # Without a mouse there was no way to the tabs or the agent sidebar:
        # F6 (Shift+F6 back) goes from the address bar to the page, the
        # sidebar and the tabs, and round again, as in Chrome.
        window = self.window
        tab = window._new_tab(url="about:blank", return_tab=True)
        window.agent_sidebar_action.trigger()
        self.wait(lambda: window.agent_sidebar is not None)
        sidebar = window.agent_sidebar
        self.drawn(sidebar.surface)
        window.activateWindow()
        window.address_bar.focus_address()
        self.wait(
            lambda: QApplication.focusWidget() is window.address_bar.address_input
        )

        def inside(holder):
            focused = QApplication.focusWidget()
            return focused is not None and (
                focused is holder or holder.isAncestorOf(focused)
            )

        self.assertEqual(window.next_pane_action.shortcut().toString(), "F6")
        for holder in (tab, sidebar, window.tab_bar, window.address_bar):
            QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_F6)
            self.wait(lambda h=holder: inside(h))
        # In the tab strip, the keyboard is on the tab you are on.
        window.previous_pane_action.trigger()
        self.wait(lambda: inside(window.tab_bar))
        self.wait(
            lambda: self.run_js(
                window.tab_bar.surface.page,
                "document.activeElement?.getAttribute('aria-selected') === 'true'",
            )
        )
        window.previous_pane_action.trigger()
        self.wait(lambda: inside(sidebar))
        # The site button's menu has a command too (no mouse needed).
        self.assertIn(
            window.site_menu_action,
            [action for _, action in commands(window)],
        )

    def test_more_contrast_makes_quiet_text_and_lines_full_strength(self):
        # Qt WebEngine never reports the desktop's high contrast to pages
        # (prefers-contrast and forced-colors stay off, even with Chromium's
        # --force-high-contrast): Settings → View → Contrast does it, and
        # by default follows the desktop's setting through Qt.
        from browser.look import lumen

        window = self.window
        tab, host = self.in_tab("memory")
        page = host.surface.page
        quiet = (
            "(() => { const p = document.querySelector('.memory-shell p');"
            " return getComputedStyle(p).color; })()"
        )
        self.assertEqual(
            self.run_js(page, "document.documentElement.dataset.contrast"), "standard"
        )
        before = self.run_js(page, quiet)
        window.config.set("contrast", "more")
        window._settings_changed()
        self.wait(
            lambda: (
                self.run_js(page, "document.documentElement.dataset.contrast") == "more"
            )
        )
        self.assertNotEqual(self.run_js(page, quiet), before)
        found = self.run_js(page, AUDIT)
        self.assertEqual([i for i in found["issues"] if i["kind"] == "contrast"], [])
        style = "getComputedStyle(document.documentElement)"
        self.assertEqual(
            self.run_js(
                page, f"{style}.getPropertyValue('--focus-ring').trim()"
            ).split()[0],
            "3px",
        )
        # Following the desktop: its high contrast is Steed's More.
        window.config.set("contrast", "auto")
        with patch.object(lumen, "desktop_contrast", return_value="more"):
            self.assertEqual(lumen.contrast(window.config), "more")
            QApplication.sendEvent(window, QEvent(QEvent.Type(210)))  # ThemeChange
            self.wait(
                lambda: (
                    self.run_js(page, "document.documentElement.dataset.contrast")
                    == "more"
                )
            )
            # New Tab too (a page of its own, not a Steed surface).
            newtab = window._new_tab(url="steed:newtab", return_tab=True)
            self.wait(
                lambda: (
                    newtab.url().scheme() == "steed" and not newtab.page().isLoading()
                )
            )
            self.wait(
                lambda: (
                    self.run_js(
                        newtab.page(),
                        "document.documentElement.dataset.contrast",
                        webengine.PAGE_WORLD,
                    )
                    == "more"
                )
            )
            window._close_tab_object(newtab)  # Memory's page in front again.
        QApplication.sendEvent(window, QEvent(QEvent.Type(210)))  # ThemeChange
        self.wait(
            lambda: (
                self.run_js(page, "document.documentElement.dataset.contrast")
                == "standard"
            )
        )
        # Standard stays standard whatever the desktop says.
        window.config.set("contrast", "standard")
        with patch.object(lumen, "desktop_contrast", return_value="more"):
            self.assertEqual(lumen.contrast(window.config), "standard")

    def test_more_contrast_reaches_the_toolbar_and_the_tabs(self):
        # Contrast: More changed Steed's pages, not the window's own bars:
        # the toolbar's quiet text, the address field's edge (none) and the
        # tab strip, whose colours come from the toolbar's, stayed standard.
        from browser.look.contrast import contrast

        window = self.window
        window._new_tab(url="about:blank")
        strip = window.tab_bar.surface.page
        muted = (
            "getComputedStyle(document.documentElement)"
            ".getPropertyValue('--muted').trim()"
        )
        self.wait(lambda: bool(self.run_js(strip, muted)))
        before, sheet = self.run_js(strip, muted), window.address_bar.styleSheet()
        window.config.set("contrast", "more")
        window._settings_changed()
        colors = window._shown_colors
        self.assertGreaterEqual(contrast(colors["muted"], colors["toolbar"]), 7)
        self.assertGreaterEqual(contrast(colors["border"], colors["field"]), 3)
        more = window.address_bar.styleSheet()
        self.assertIn(f"border: 1px solid {colors['border']}", more)
        self.assertIn(f"border: 3px solid {colors['accent']}", more)
        self.wait(lambda: self.run_js(strip, muted) == colors["muted"])
        self.assertNotEqual(before, colors["muted"])
        window.config.set("contrast", "standard")
        window._settings_changed()
        self.assertEqual(window.address_bar.styleSheet(), sheet)
        self.wait(lambda: self.run_js(strip, muted) == before)

    def drawn_words(self, field):
        """How the words drawn in a field (its hint when empty) read against
        its fill: the strongest ink inside its edge, past its magnifier."""
        from browser.look.contrast import contrast

        image = field.grab(field.contentsRect().adjusted(4, 4, -4, -4)).toImage()
        colours = {}
        for y in range(image.height()):
            for x in range(36, image.width() // 2):
                colour = image.pixelColor(x, y).name()
                colours[colour] = colours.get(colour, 0) + 1
        fill = max(colours, key=colours.get)
        return max(contrast(colour, fill) for colour in colours)

    def test_the_address_bars_hint_reads_at_standard_contrast(self):
        # Steed's text reads at 4.5:1 everywhere, but the empty address bar's
        # "Enter URL or search…" drew in Qt's half-faded ink: about 3.3:1.
        # It takes the toolbar's quiet colour, still lighter than what you
        # type, in light and dark.
        window = self.window
        window._new_tab(url="about:blank")
        field = window.address_bar.address_input
        for dark in (False, True):
            self.dark(dark)
            field.clear()
            window.tabs[0].setFocus()
            self.settle(0.3)
            hint = self.drawn_words(field)
            self.assertGreaterEqual(hint, 4.5, "dark" if dark else "light")
            field.setText(field.placeholderText())  # The same words, typed.
            self.settle(0.2)
            self.assertGreater(self.drawn_words(field), hint)
        self.dark(False)

    def test_more_contrast_reaches_resting_tabs_and_the_address_hint(self):
        # Sandbox walk, round 19: with Contrast More the resting tabs'
        # titles and the empty address bar's "Enter URL or search…" looked
        # as they did with Standard. Both reach the More level (7:1).
        from PyQt6.QtGui import QColor

        from browser.look.contrast import contrast
        from browser.tabs.tab_strip import inactive_ink

        window = self.window
        window._new_tab(url="about:blank")
        window._new_tab(url="about:blank")
        strip = window.tab_bar
        page = strip.surface.page
        resting = (
            "getComputedStyle(document.querySelector('.tab:not(.active) .title')).color"
        )
        self.wait(
            lambda: bool(
                self.run_js(
                    page, "!!document.querySelector('.tab:not(.active) .title')"
                )
            )
        )
        field = window.address_bar.address_input
        field.clear()
        window.tabs[0].setFocus()
        self.settle(0.3)

        def hint():
            return self.drawn_words(field)

        def title():
            red, green, blue = (
                int(n) for n in self.run_js(page, resting)[4:-1].split(",")
            )
            return QColor(red, green, blue).name()

        standard_title, standard_hint = title(), hint()
        window.config.set("contrast", "more")
        window._settings_changed()
        more = inactive_ink(strip.chrome)
        self.wait(lambda: title() == more)
        behind = strip.chrome["palette"]["strip"]
        self.assertGreaterEqual(contrast(more, behind), 7)
        self.assertGreater(contrast(more, behind), contrast(standard_title, behind))
        self.settle(0.3)
        self.assertGreater(hint(), standard_hint)
        self.assertGreaterEqual(hint(), 4.5)

    def test_the_desktops_less_motion_reaches_steeds_pages(self):
        # "Steed also follows your desktop's reduce-motion setting" (Settings
        # → View) wasn't so: the engine never reports it to Steed's pages.
        # Steed reads it from the desktop's settings portal: animations off
        # there are Minimal here, whatever Animations and effects says.
        from browser.look import lumen

        self.assertEqual(lumen.level(self.window.config), "full")
        with patch.object(lumen, "_desktop_motion", True):
            self.assertEqual(lumen.level(self.window.config), "minimal")
            tab, host = self.in_tab("memory")
            self.assertEqual(
                self.run_js(
                    host.surface.page, "document.documentElement.dataset.effects"
                ),
                "minimal",
            )
            style = "getComputedStyle(document.documentElement)"
            self.assertEqual(
                self.run_js(
                    host.surface.page,
                    f"{style}.getPropertyValue('--popover-scale').trim()",
                ),
                "1",
            )
        # The portal's answers, as GNOME, Cinnamon and KDE give them.
        self.assertEqual(
            [off for _, _, off in lumen.MOTION_SETTINGS], [False, False, 0]
        )

    def test_the_windows_own_controls_have_names(self):
        # What a screen reader says for each toolbar control (Qt's name).
        self.settle(1)

        def described(widget):
            tip = widget.toolTip() or widget.objectName()
            return type(widget).__name__ + (f" ({tip})" if tip else "")

        controls = [
            widget
            for widget in self.window.findChildren(QWidget)
            if widget.isVisible()
            and not isinstance(widget.parent(), QWebEngineView)
            and (
                widget.focusPolicy() & Qt.FocusPolicy.TabFocus
                or isinstance(widget, QAbstractButton)
            )
        ]
        missing = sorted({described(w) for w in controls if not qt_name(w)})
        self.assertEqual(sorted(set(missing) - KNOWN_QT), [])
        self.assertEqual(
            sorted(KNOWN_QT - set(missing)), [], "Named now: take out of KNOWN_QT"
        )


if __name__ == "__main__":
    unittest.main()
