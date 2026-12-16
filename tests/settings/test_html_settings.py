"""Preferences/profile workflows through the real maintained HTML bridge."""

import json
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QDialog

from browser.config import DEFAULT_SEARCH_ENGINE, Config
from browser.profiles.profile_manager import PRIVATE_NAME
from browser.settings.settings_dialog import DEFAULTS, SettingsDialog
from browser.window.browser_window import BrowserWindow
from settings.html_settings_support import HtmlSettingsFixture


def has_keyboard(field):
    """Script: whether a field has the keyboard, or a select's control does
    (Steed's pages show their own for selects: controls.js)."""
    return (
        f"(f => document.activeElement === f || !!window.steedControls"
        f"?.controlOf(f)?.contains(document.activeElement))({field})"
    )


def themed(window):
    """A dark (or custom) theme is applied, beyond the always-present scroll
    bar rules."""
    return "QWidget {background" in window.styleSheet()


class HtmlSettingsTests(HtmlSettingsFixture, unittest.TestCase):
    def input(self, dialog, key, value):
        self.value(
            dialog,
            f"document.getElementById({json.dumps(key)}).value = {json.dumps(value)}; document.getElementById({json.dumps(key)}).dispatchEvent(new Event('input')); true",
        )
        self.wait_for(lambda: dialog.state["preferences"][key] == value)

    def leave(self, dialog, key, value):
        """Type into a field, then leave it (what saves a typed setting)."""
        self.value(
            dialog,
            f"(() => {{ const f = document.getElementById({json.dumps(key)});"
            f" f.value = {json.dumps(value)}; f.dispatchEvent(new Event('input'));"
            " f.dispatchEvent(new Event('change')); return true; })()",
        )

    def native_command(self, dialog, action, **values):
        dialog._on_command(
            {
                "context": dialog.state["context"],
                "sequence": dialog._last_sequence + 1,
                "action": action,
                **values,
            }
        )

    def profile_row(self, dialog, name):
        return next(p for p in dialog.state["profiles"] if p["name"] == name)

    def profile_click(self, dialog, name, action):
        token = self.profile_row(dialog, name)["id"]
        self.value(
            dialog,
            f'document.querySelector(\'[data-profile="{token}"] button[data-action="{action}"]\').click(); true',
        )

    def test_the_language_is_chosen_here_and_says_when_it_takes_effect(self):
        # Steed's own language (browser/i18n.py): your desktop's by default,
        # or one chosen; it is put in place as Steed starts, and saying so
        # beats a page half in one language.
        from browser import i18n

        window, dialog = self.loaded()
        options = self.value(
            dialog,
            "[...document.getElementById('language').options].map(o => [o.value, o.text])",
        )
        self.assertEqual(options[0][0], "system")
        self.assertIn("Your desktop's language", options[0][1])
        self.assertIn(["en", "English"], options)
        self.assertIn(["fr-CA", "Français (Canada)"], options)
        # The made-up languages for testing Steed are steed:config's.
        self.assertNotIn(i18n.PSEUDO_RTL, [value for value, _ in options])
        self.assertEqual(
            self.value(dialog, "document.getElementById('language').value"), "system"
        )
        self.choose(dialog, "language", "fr-CA")
        self.wait_for(lambda: window.config.get("language") == "fr-CA")
        self.wait_for(lambda: "next time it starts" in dialog.state["notice"])
        self.assertIn("Français (Canada)", dialog.state["notice"])
        # One chosen in steed:config shows here as chosen.
        dialog._draft["language"] = i18n.PSEUDO_LONG
        self.assertIn(i18n.PSEUDO_LONG, [code for code, _ in dialog._languages()])
        dialog._draft["language"] = "fr-CA"
        # Shown in a right-to-left language, Steed's pages run right to left.
        self.assertEqual(self.value(dialog, "document.documentElement.dir"), "ltr")
        try:
            i18n.use(i18n.PSEUDO_RTL)
            dialog.surface.reload()
            self.wait_for(lambda: dialog.surface.ready)
            self.assertEqual(
                self.value(
                    dialog,
                    "[document.documentElement.lang, document.documentElement.dir,"
                    " typeof steedT, steedT.dir]",
                ),
                [i18n.PSEUDO_RTL, "rtl", "function", "rtl"],
            )
        finally:
            i18n.use(i18n.ENGLISH)

    def test_a_setting_jumped_to_wears_the_focus_ring_with_a_glow(self):
        # The palette's jump lit "Dark appearance" with a square 1px outline
        # inside its rounded card (design review): the ring follows the
        # card's corners (radius + 2, 2px of the accent) and glows 1.2 s.
        window, dialog = self.loaded(section="view")
        window._open_settings("view", intent="find:dark_mode")
        found = "document.querySelector('.found')"
        self.wait_for(lambda: self.value(dialog, f"!!{found}"))
        self.assertTrue(
            self.value(
                dialog,
                f"{found}.matches('.settings-card') && {found}.contains($('dark_mode'))",
            )
        )
        style = f"getComputedStyle({found})"
        self.assertEqual(self.value(dialog, f"{style}.outlineStyle"), "solid")
        self.assertEqual(self.value(dialog, f"{style}.outlineWidth"), "2px")
        self.assertEqual(self.value(dialog, f"{style}.outlineOffset"), "2px")
        self.assertEqual(self.value(dialog, f"{style}.borderTopLeftRadius"), "14px")
        self.assertEqual(self.value(dialog, f"{style}.animationName"), "found-glow")
        self.assertEqual(self.value(dialog, f"{style}.animationDuration"), "1.2s")
        # In a card of several settings, its own row, rounded.
        wanted = self.value(
            dialog,
            "[...document.querySelectorAll('.settings-card')].find(card =>"
            " card.querySelectorAll('.toggle-row input[role=switch][id]').length > 1)"
            ".querySelector('.toggle-row input[role=switch][id]').id",
        )
        section = self.value(
            dialog, f"$('{wanted}').closest('[data-panel]').dataset.panel"
        )
        self.wait_for(lambda: not self.value(dialog, f"!!{found}"))
        window._open_settings(section, intent="find:" + wanted)
        self.wait_for(lambda: self.value(dialog, f"!!{found}"))
        self.assertTrue(
            self.value(
                dialog,
                f"{found}.matches('.toggle-row') && {found}.contains($('{wanted}'))",
            )
        )
        self.assertEqual(self.value(dialog, f"{style}.borderTopLeftRadius"), "10px")

    def test_one_density_control_sets_rows_everywhere(self):
        # Density was one "Control spacing" list in Style, for the toolbar
        # alone (design reviews): Compact, Comfortable or Airy, in Settings →
        # View (and Style), sets the rows of the toolbar, tabs, menus and
        # Steed's pages.
        from browser.look.layout_preferences import DENSITIES
        from browser.navigation.address_bar import DENSITY_METRICS

        self.assertEqual(DENSITIES, ("compact", "comfortable", "airy"))
        window, dialog = self.loaded(section="view")
        group = "document.querySelector('[data-for=density]')"
        self.wait_for(lambda: self.value(dialog, f"!!{group}"))
        radios = f"[...{group}.querySelectorAll('[role=radio]')]"
        self.assertEqual(
            self.value(dialog, f"{radios}.map(r => r.textContent)"),
            ["Compact", "Comfortable", "Airy"],
        )
        self.assertEqual(
            self.value(dialog, "document.documentElement.dataset.density"),
            "comfortable",
        )
        self.value(dialog, f"{radios}.at(-1).click(); true")
        self.wait_for(lambda: window.layout_preferences.density == "airy")
        self.wait_for(
            lambda: (
                self.value(dialog, "document.documentElement.dataset.density") == "airy"
            )
        )
        row = "getComputedStyle(document.documentElement).getPropertyValue('--row').trim()"
        self.assertEqual(self.value(dialog, row), "42px")
        self.assertEqual(window.address_bar.density, "airy")
        self.assertEqual(
            window.address_bar.layout().spacing(), DENSITY_METRICS["airy"]["spacing"]
        )
        menu = window._show_html_menu(
            window._layout_menus["tabs"], window.mapToGlobal(QPoint(300, 120))
        )
        self.wait_for(lambda: menu.surface.ready)
        self.wait_for(
            lambda: self.value(menu, "!!document.querySelector('nav button')")
        )
        self.assertEqual(
            self.value(
                menu, "getComputedStyle(document.querySelector('nav button')).height"
            ),
            "38px",
        )
        menu.close()

    def test_search_keywords_are_listed_and_edited_with_the_search_engine(self):
        # `w firefox` went to Wikipedia, but a power user found no list of
        # keywords anywhere. They are under the search engine, and its button
        # opens them to add, change and remove.
        from browser.navigation.search_keywords_dialog import SearchKeywordsDialog

        window, dialog = self.loaded()
        listed = "document.getElementById('search_keywords_list').textContent"
        self.wait_for(lambda: "Wikipedia" in self.value(dialog, listed))
        self.assertIn("gh GitHub", self.value(dialog, listed))
        # Its button opens them.
        with patch.object(window, "_open_search_keywords") as opened:
            self.click(dialog, "search_keywords_edit")
            self.wait_for(lambda: opened.called)
        keywords = SearchKeywordsDialog(
            window.config,
            window,
            on_change=window.profile_manager.registry.settings_changed.emit,
        )
        try:
            # Your own search with a keyword.
            keywords.keyword.setText("mdn")
            keywords.name.setText("MDN")
            keywords.url.setText("https://developer.mozilla.org/search?q={q}")
            keywords.add()
            self.wait_for(lambda: "mdn MDN (yours)" in self.value(dialog, listed))
            # Selecting one fills the fields, to change it.
            row = next(
                r
                for r in range(keywords.table.rowCount())
                if keywords.table.item(r, 0).text() == "w"
            )
            keywords.table.selectRow(row)
            self.assertEqual(keywords.name.text(), "Wikipedia")
            keywords.name.setText("Wikipedia (fr)")
            keywords.url.setText("https://fr.wikipedia.org/w/index.php?search={q}")
            keywords.add()
            self.wait_for(
                lambda: "w Wikipedia (fr) (yours)" in self.value(dialog, listed)
            )
            # Removing a built-in one takes it out of the address bar too.
            row = next(
                r
                for r in range(keywords.table.rowCount())
                if keywords.table.item(r, 0).text() == "gh"
            )
            keywords.table.selectRow(row)
            keywords.remove()
            self.wait_for(lambda: "GitHub" not in self.value(dialog, listed))
            from browser.navigation import search_keywords

            self.assertIsNone(search_keywords.search_url("gh steed", window.config))
            self.assertFalse(keywords.restore_button.isHidden())
            keywords.restore()
            self.wait_for(lambda: "gh GitHub" in self.value(dialog, listed))
            self.assertTrue(keywords.restore_button.isHidden())
        finally:
            keywords.deleteLater()

    def test_sections_initial_values_nonmodal_reuse_and_closing(self):
        window, dialog = self.loaded()
        self.assertEqual(dialog.windowModality(), Qt.WindowModality.NonModal)
        self.assertEqual(
            self.value(
                dialog,
                "[...document.querySelectorAll('.settings-nav [data-section]')]"
                ".map(n => n.textContent)",
            ),
            [
                "General",
                "Profile",
                "Tabs",
                "View",
                "Privacy & security",
                "Agents",
                "All pages",
            ],
        )
        self.assertEqual(set(dialog.state["preferences"]), set(DEFAULTS))
        before = self.config.config_file.read_bytes()
        self.input(dialog, "home_page", "https://unsaved.example.test/")
        window._create_profile()
        self.assertIs(window.settings_dialog, dialog)
        self.assertEqual(dialog.state["section"], "profile")
        self.assertEqual(
            dialog.state["preferences"]["home_page"], "https://unsaved.example.test/"
        )
        # Typing alone saves nothing: leaving the field does.
        dialog.reject()
        self.wait_for(lambda: window.settings_dialog is None)
        self.assertEqual(self.config.config_file.read_bytes(), before)

    def test_all_pages_is_a_site_map_with_icons_and_the_most_used_first(self):
        # Design reviews (2026-12-02): "Everything" was 30 cards of the same
        # weight, its name unclear until opened. All pages: an icon for each
        # page in its group's colour, and the six opened most first.
        from browser.settings.settings_dialog import MOST_USED

        window, dialog = self.loaded(section="everything")
        panel = "document.querySelector('[data-panel=everything]')"
        self.assertEqual(
            self.value(dialog, f"{panel}.querySelector('h2').textContent"), "All pages"
        )
        items = f"[...{panel}.querySelectorAll('.directory:not(.most-used) .directory-item')]"
        self.assertTrue(
            self.value(
                dialog,
                f"{items}.every(i => i.querySelector('svg.directory-icon path')?.getAttribute('d'))",
            )
        )
        # Each group's icons share a colour of their own.
        colours = self.value(
            dialog,
            f"[...new Set({items}.map(i => getComputedStyle(i.querySelector('svg')).stroke))]",
        )
        self.assertGreaterEqual(len(colours), 4)
        most = "[...document.querySelectorAll('#most-used .directory-item')].map(i => i.dataset.page || i.dataset.destination)"
        self.wait_for(lambda: self.value(dialog, most) == list(MOST_USED))
        # Searching finds each page once (Most used steps aside).
        box = "document.getElementById('settings-search')"
        self.value(
            dialog,
            f"{box}.value = 'memory'; {box}.dispatchEvent(new Event('input')); true",
        )
        shown = (
            "[...document.querySelectorAll('.directory-item')]"
            ".filter(i => i.getClientRects().length && i.dataset.page === 'memory').length"
        )
        self.assertEqual(self.value(dialog, shown), 1)
        self.value(
            dialog, f"{box}.value = ''; {box}.dispatchEvent(new Event('input')); true"
        )
        # The pages you open from here come first.
        for _ in range(2):
            self.native_command(dialog, "open_page", page="memory")
            self.wait_for(
                lambda: window.tabs[window.current_tab_index].workspace_name == "memory"
            )
            window._open_settings("everything")
            self.wait_for(lambda: dialog.state["section"] == "everything")
        self.assertEqual(self.config.get("settings_pages_opened"), {"memory": 2})
        self.wait_for(lambda: self.value(dialog, most)[:2] == ["memory", "history"])

    def test_search_finds_import_export_sync_and_sessions(self):
        # Searching Settings for "sync" or "export" found nothing, though the
        # palette found Sync… and Export settings… (power, round 18): All
        # pages lists them, and each opens what its menu entry opens.
        window, dialog = self.loaded(section="general")
        box = "document.getElementById('settings-search')"
        shown = (
            "[...document.querySelectorAll('.directory-item')]"
            ".filter(i => i.getClientRects().length)"
            ".map(i => i.dataset.destination || i.dataset.page)"
        )
        for words, found in (
            ("sync", "sync"),
            ("export", "export_settings"),
            ("export", "passwords"),
            ("import settings", "import_settings"),
            ("import", "import"),
            ("sessions", "sessions"),
            ("session history", "session_history"),
        ):
            self.value(
                dialog,
                f"{box}.value = {json.dumps(words)};"
                f" {box}.dispatchEvent(new Event('input')); true",
            )
            self.assertIn(found, self.value(dialog, shown), words)
        self.value(
            dialog, f"{box}.value = ''; {box}.dispatchEvent(new Event('input')); true"
        )
        dialog.open_section("everything")
        self.wait_for(lambda: dialog.state["section"] == "everything")
        for destination, method in (
            ("sync", "_open_sync"),
            ("export_settings", "export_settings"),
            ("import_settings", "import_settings"),
            ("sessions", "open_sessions"),
            ("session_history", "_open_session_history"),
        ):
            with patch.object(window, method) as opened:
                self.value(
                    dialog,
                    "document.querySelector('[data-panel=everything]"
                    f" .directory:not(.most-used) [data-destination={destination}]')"
                    ".click(); true",
                )
                self.wait_for(lambda opened=opened: opened.called)

    def test_settings_has_one_button_style(self):
        # Design reviews (2026-12-02): "Make Steed your default browser",
        # "Import…" and "Keyboard shortcuts…" each looked different. Every
        # button in Settings is one style: the row's height, as the choice
        # lists are, and the interface's body size.
        window, dialog = self.loaded(section="general")
        styles = (
            "[...document.querySelectorAll('[data-panel]:not([hidden]) button')]"
            ".filter(b => b.getClientRects().length && !b.closest('.directory')"
            " && !b.matches('.more-toggle, .steed-select, [role=radio], .link'))"
            ".map(b => { const s = getComputedStyle(b);"
            " return [b.textContent, Math.round(b.getBoundingClientRect().height),"
            " s.fontSize, s.fontWeight]; })"
        )
        row = self.value(
            dialog,
            "Math.round(parseFloat(getComputedStyle(document.documentElement)"
            ".getPropertyValue('--row')))",
        )
        select = self.value(
            dialog,
            "Math.round(document.querySelector('.steed-select')"
            ".getBoundingClientRect().height)",
        )
        self.assertEqual(select, row)
        for section in ("general", "privacy", "agents", "profile"):
            dialog.open_section(section)
            self.wait_for(lambda s=section: dialog.state["section"] == s)
            shown = self.value(dialog, styles)
            self.assertTrue(shown, section)
            for text, height, size, weight in shown:
                with self.subTest(section=section, button=text):
                    self.assertEqual((height, size, weight), (row, "13px", "600"))

    def test_the_header_says_no_more_and_the_nav_fits_its_names(self):
        # Design reviews (2026-12-02): "All of Steed in one place: every
        # Steed page is under Everything." read like an internal note, and
        # "Privacy & security" wrapped in the 140 px nav: the title alone,
        # and a 200 px nav with every name on one line.
        window, dialog = self.loaded()
        self.assertEqual(
            self.value(dialog, "document.querySelectorAll('.header p').length"), 0
        )
        self.assertGreaterEqual(
            self.value(
                dialog,
                "document.querySelector('.settings-nav').getBoundingClientRect().width",
            ),
            200,
        )
        heights = self.value(
            dialog,
            "[...document.querySelectorAll('.settings-nav [data-section]')]"
            ".map(b => Math.round(b.getBoundingClientRect().height))",
        )
        self.assertEqual(len(set(heights)), 1, heights)

    def test_the_search_box_shows_its_whole_word_in_french(self):
        # "Rechercher dans les paramètres" showed as "Rechercher dans les
        # par" in the 200 px nav (w18 design walk): the box says "Search"
        # (screen readers hear "Search settings"), whole in either width.
        from browser import i18n

        fits = (
            "(f => { const s = getComputedStyle(f);"
            " const c = document.createElement('canvas').getContext('2d');"
            " c.font = s.fontWeight + ' ' + s.fontSize + ' ' + s.fontFamily;"
            " return [c.measureText(f.placeholder).width, f.clientWidth"
            " - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight),"
            " innerWidth, f.placeholder, f.getAttribute('aria-label')]; })"
            "(document.getElementById('settings-search'))"
        )
        i18n.use("fr-CA")
        try:
            window, dialog = self.loaded()
            for width in (1000, 600):
                window.resize(width, 700)
                self.wait_for(lambda w=width: self.value(dialog, "innerWidth") <= w)
                text, room, shown, placeholder, label = self.value(dialog, fits)
                self.assertEqual(label, "Rechercher dans les paramètres")
                self.assertLessEqual(text, room, (shown, placeholder))
        finally:
            i18n.use(i18n.ENGLISH)

    def test_initial_size_fits_a_small_logical_desktop(self):
        window = BrowserWindow()
        self.windows.append(window)
        with patch.object(SettingsDialog, "screen") as screen:
            screen.return_value.availableGeometry.return_value = QRect(0, 0, 800, 600)
            window._open_settings()
        dialog = window.settings_dialog
        self.assertLessEqual(dialog.width(), 752)
        self.assertLessEqual(dialog.height(), 552)

    def test_save_once_updates_all_windows_and_keeps_unknown_preferences(self):
        window, dialog = self.loaded()
        second = BrowserWindow()
        self.windows.append(second)
        self.config.set("custom_future_preference", 42)
        changes = {
            "home_page": "https://home.example.test/",
            "new_tab_page": "steed:welcome",
            "search_engine": "https://search.example.test/?q=",
            "dark_mode": True,
            "restore_tabs_on_startup": False,
            "google_login_compatibility": False,
            "user_agent_override": "SyntheticSteed/1",
            "global_cookie_sharing_mode": "all_profiles",
            "global_cookie_sharing_apply_on_startup": False,
            "default_profile": "work",
        }
        for key, value in changes.items():
            dialog.set_preference(key, value)
        self.wait_for(
            lambda: self.value(dialog, "state.preferences.default_profile === 'work'")
        )
        with patch.object(
            self.config, "save_config", wraps=self.config.save_config
        ) as save:
            dialog.apply()  # Many at once (an agent's proposal) is one write.
        save.assert_called_once()
        for key, value in changes.items():
            self.assertEqual(self.config.get(key), value)
        self.assertEqual(self.config.get("custom_future_preference"), 42)
        self.assertTrue(themed(window))
        self.assertEqual(window.styleSheet(), second.styleSheet())
        self.assertEqual(self.profile.httpUserAgent(), "SyntheticSteed/1")

    def test_search_engine_is_chosen_from_a_list_or_typed(self):
        window, dialog = self.loaded()
        self.assertEqual(
            self.value(dialog, "document.getElementById('search_choice').value"),
            DEFAULT_SEARCH_ENGINE,
        )
        self.assertTrue(
            self.value(dialog, "document.getElementById('search_custom').hidden")
        )
        self.value(
            dialog,
            "const c = document.getElementById('search_choice');"
            "c.value = 'https://www.google.com/search?q=';"
            "c.dispatchEvent(new Event('change')); true",
        )
        self.wait_for(
            lambda: (
                dialog._draft.get("search_engine") == "https://www.google.com/search?q="
            )
        )
        dialog.set_preference("search_engine", "https://search.example.test/?q=")
        self.wait_for(
            lambda: (
                self.value(dialog, "document.getElementById('search_choice').value")
                == "custom"
            )
        )
        self.assertFalse(
            self.value(dialog, "document.getElementById('search_custom').hidden")
        )

    def test_blank_search_engine_restores_the_configured_default(self):
        self.config.set("search_engine", "https://search.example.test/?q=")
        window, dialog = self.loaded()
        self.leave(dialog, "search_engine", " ")
        self.wait_for(lambda: dialog.state["notice"] == "Saved.")
        self.assertEqual(self.config.get("search_engine"), DEFAULT_SEARCH_ENGINE)
        # The field shows what was saved.
        self.wait_for(
            lambda: (
                self.value(dialog, "document.getElementById('search_engine').value")
                == DEFAULT_SEARCH_ENGINE
            )
        )

    def test_developer_tools_dock_side_is_a_saved_preference(self):
        window, dialog = self.loaded()
        with self.assertRaises(ValueError):
            dialog.set_preference("devtools_side", "floating")
        self.choose(dialog, "devtools_side", "bottom")
        self.wait_for(lambda: dialog.state["notice"] == "Saved.")
        self.assertEqual(self.config.get("devtools_side"), "bottom")
        self.wait_for(lambda: window.devtools.side == "bottom")

    def test_failed_disk_write_keeps_saved_values_and_visible_draft(self):
        _, dialog = self.loaded()
        before = self.config.config_file.read_bytes()
        with patch.object(self.config, "save_config", side_effect=OSError("synthetic")):
            self.leave(dialog, "home_page", "https://draft.example.test/")
            self.wait_for(lambda: bool(dialog.state["error"]))
        self.assertEqual(self.config.config_file.read_bytes(), before)
        self.assertEqual(
            dialog.state["preferences"]["home_page"], "https://draft.example.test/"
        )
        self.assertTrue(self.value(dialog, "!document.getElementById('error').hidden"))
        self.assertFalse(dialog._closed)

    def test_conflicting_edits_stop_save_independent_edits_merge(self):
        first_window, first = self.loaded()
        _, second = self.loaded()
        first.set_preference("home_page", "https://first.example.test/")
        second.set_preference("home_page", "https://second.example.test/")
        second.apply()
        with self.assertRaisesRegex(ValueError, "another window"):
            first.apply()
        self.assertEqual(
            first.state["preferences"]["home_page"], "https://first.example.test/"
        )
        self.assertTrue(first.state["external_changes"])
        self.native_command(first, "reset")
        first.set_preference("dark_mode", True)
        second.set_preference("new_tab_page", "steed:welcome")
        second.apply()
        first.apply()
        self.assertEqual(self.config.get("home_page"), "https://second.example.test/")
        self.assertEqual(self.config.get("new_tab_page"), "steed:welcome")
        self.assertTrue(self.config.dark_mode)
        self.assertTrue(themed(first_window))

    def test_changes_save_as_you_make_them_with_no_save_button(self):
        # Two reviewers lost changes to a Save button that other things on
        # the page did not need; Chrome and Firefox save as you go.
        window, dialog = self.loaded(section="view")
        second = BrowserWindow()
        self.windows.append(second)
        for gone in ("save", "cancel", "reset"):
            self.assertTrue(
                self.value(dialog, f"!document.getElementById({json.dumps(gone)})")
            )
        # A switch: saved and applied to every window at once.
        self.assertFalse(self.config.dark_mode)
        self.click(dialog, "dark_mode")
        self.wait_for(lambda: self.config.dark_mode)
        self.assertTrue(themed(window))
        self.assertEqual(window.styleSheet(), second.styleSheet())
        self.wait_for(lambda: dialog.state["notice"] == "Saved.")
        self.assertFalse(dialog.state["dirty"])
        # A choice from a list.
        self.choose(dialog, "visual_effects", "minimal")
        self.wait_for(lambda: self.config.get("visual_effects") == "minimal")
        # A typed field: the draft while typing, saved when you leave it,
        # and its check says so then.
        tick = "!!document.querySelector('label[for=home_page] .steed-saved')"
        self.input(dialog, "home_page", "https://typed.example.test/")
        self.assertTrue(dialog.state["dirty"])
        self.assertFalse(self.value(dialog, tick))
        self.assertNotEqual(self.config.get("home_page"), "https://typed.example.test/")
        self.leave(dialog, "home_page", "https://typed.example.test/")
        self.wait_for(
            lambda: self.config.get("home_page") == "https://typed.example.test/"
        )
        self.assertFalse(dialog.state["dirty"])
        self.wait_for(lambda: self.value(dialog, tick))
        # What another window saves shows here.
        self.config.set("restore_tabs_on_startup", False)
        dialog.refresh()
        self.wait_for(
            lambda: (
                self.value(
                    dialog, "document.getElementById('restore_tabs_on_startup').checked"
                )
                is False
            )
        )

    def shades(self, dialog):
        """(page background, View heading) brightness, 0-255."""
        return self.value(
            dialog,
            "(() => { const l = c => c.match(/[\\d.]+/g).slice(0, 3).map(Number)"
            ".reduce((a, b) => a + b) / 3; return [l(getComputedStyle("
            "document.querySelector('.settings-card')).backgroundColor), l("
            "getComputedStyle(document.querySelector('[data-panel=view] h2'))"
            ".color)]; })()",
        )

    def test_dark_preview_switches_photo_colours_with_the_text(self):
        # A New Tab photo tints Steed's pages; the preview must tint them
        # dark too, not leave light cards under light text.
        with patch.object(
            type(self.registry.start_pages), "theme_tint", return_value="#7d9bb8"
        ):
            _, dialog = self.loaded(section="view")
            background, heading = self.shades(dialog)
            self.assertGreater(background, 180)
            self.assertLess(heading, 100)
            self.click(dialog, "dark_mode")
            self.wait_for(
                lambda: self.value(
                    dialog, "document.documentElement.dataset.theme === 'dark'"
                )
            )
            self.wait_for(lambda: self.shades(dialog)[0] < 80)
            self.assertGreater(self.shades(dialog)[1], 180)

    def test_view_has_where_the_tabs_go(self):
        # Vertical tabs, the setting a power user wanted most, was three
        # steps away (View → Page style → Tabs & toolbar → Tab position).
        from browser.look.layout_preferences import preferences_from_config

        window, dialog = self.loaded(section="view")
        second = BrowserWindow()
        self.windows.append(second)
        position = "document.getElementById('tab_position').value"
        self.wait_for(lambda: self.value(dialog, position) == "top")
        self.choose(dialog, "tab_position", "left")
        self.wait_for(
            lambda: preferences_from_config(self.config).tabs["position"] == "left"
        )
        for each in (window, second):
            self.wait_for(lambda each=each: each.tab_bar.vertical)
        self.wait_for(lambda: dialog.state["notice"] == "Saved.")
        # Changed elsewhere (View → Tabs on the Side), it shows here.
        window.set_side_tabs(False)
        self.wait_for(lambda: self.value(dialog, position) == "top")
        # Settings search finds it by the words people use.
        box = "document.getElementById('settings-search')"
        self.value(
            dialog,
            f"{box}.value = 'vertical tabs'; {box}.dispatchEvent(new Event('input')); true",
        )
        self.assertTrue(
            self.value(
                dialog,
                "!document.getElementById('tab_position')"
                ".closest('.settings-card').classList.contains('search-miss')",
            )
        )
        self.native_command(dialog, "tab_position", position="diagonal")
        self.assertTrue(dialog.state["error"])

    def test_view_offers_neutral_greys_beside_dark(self):
        # Dark was "very brown" (the desert photo's colour) with no neutral
        # choice (power, round 9): View has the colours beside Dark appearance.
        window, dialog = self.loaded(section="view")
        pages = window.profile_manager.registry.start_pages
        profile = window.profile_manager.current_profile_name
        colours = "document.getElementById('browser_colours').value"
        self.wait_for(lambda: self.value(dialog, colours) == "photo")
        self.choose(dialog, "browser_colours", "neutral")
        self.wait_for(lambda: not pages.state(profile)["settings"]["match_theme"])
        self.wait_for(lambda: dialog.state["notice"] == "Saved.")
        # Changed elsewhere (Style, the New Tab's panel), it shows here.
        pages.set_from_page(profile, [("match_theme", "1")])
        self.wait_for(lambda: self.value(dialog, colours) == "photo")
        self.native_command(dialog, "browser_colours", value="sepia")
        self.assertTrue(dialog.state["error"])

    def test_view_shows_the_accent_and_leads_plainly_to_style(self):
        # Power review, round 12: View offered two colours, while the accent,
        # your own CSS and the toolbar's layout were under Everything → Style.
        # View shows the accent (Steed's choices, automatic, your own; saved
        # at once) and starts with a plain "More in Style…".
        window, dialog = self.loaded(section="view")
        styles = window.profile_manager.registry.page_style
        profile = window.profile_manager.current_profile_name
        first = (
            "document.querySelector('[data-panel=view] .section-heading')"
            ".nextElementSibling"
        )
        self.assertEqual(
            self.value(dialog, first + ".querySelector('button').textContent"),
            "More in Style…",
        )
        choice = "document.getElementById('accent_choice').value"
        self.wait_for(lambda: self.value(dialog, choice) == "")
        names = self.value(
            dialog,
            "[...document.getElementById('accent_choice').options]"
            ".map(o => o.textContent)",
        )
        self.assertEqual(names[0], "Automatic: from the colours above")
        self.assertIn("Purple", names)
        self.assertEqual(names[-1], "Your own…")
        self.choose(dialog, "accent_choice", "#7c3aed")
        self.wait_for(lambda: styles.get(profile)["chrome"].get("accent") == "#7c3aed")
        self.wait_for(lambda: dialog.state["notice"] == "Saved.")
        self.wait_for(lambda: window._shown_colors["accent"] == "#7c3aed")
        # Your own, from the colour picker beside it.
        self.leave(dialog, "accent_own", "#123456")
        self.wait_for(lambda: styles.get(profile)["chrome"].get("accent") == "#123456")
        self.wait_for(lambda: self.value(dialog, choice) == "own")
        # Automatic again.
        self.choose(dialog, "accent_choice", "")
        self.wait_for(lambda: "accent" not in styles.get(profile)["chrome"])
        # Changed elsewhere (Style), it shows here.
        style = styles.get(profile)
        styles.save(profile, {**style, "chrome": {"accent": "#dc2626"}})
        self.wait_for(lambda: self.value(dialog, choice) == "#dc2626")
        self.native_command(dialog, "accent", value="red")
        self.assertTrue(dialog.state["error"])
        # More in Style… opens Style.
        self.value(dialog, first + ".querySelector('button').click(); true")
        self.wait_for(lambda: any(t.workspace_name == "style" for t in window.tabs))

    def test_view_chooses_when_the_bookmarks_bar_shows(self):
        # The bookmarks bar showed and hid with no setting for it (power,
        # round 12). View → Bookmarks Bar has Always, On New Tab only and
        # Never; Settings → View offers the same choice, at once.
        window, dialog = self.loaded(section="view")
        mode = "document.getElementById('bookmarks_bar_mode').value"
        # Not chosen yet: on New Tab only, as in Chrome.
        self.wait_for(lambda: self.value(dialog, mode) == "newtab")
        self.choose(dialog, "bookmarks_bar_mode", "always")
        self.wait_for(lambda: self.config.get("bookmarks_bar") is True)
        self.wait_for(lambda: not window.bookmarks_bar.isHidden())
        self.wait_for(lambda: dialog.state["notice"] == "Saved.")
        self.choose(dialog, "bookmarks_bar_mode", "never")
        self.wait_for(lambda: self.config.get("bookmarks_bar") is False)
        self.wait_for(lambda: window.bookmarks_bar.isHidden())
        self.choose(dialog, "bookmarks_bar_mode", "newtab")
        self.wait_for(lambda: self.config.get("bookmarks_bar") == "newtab")
        # Chosen in the View menu, it shows here.
        window.show_bookmarks_bar(True)
        dialog.refresh()
        self.wait_for(lambda: self.value(dialog, mode) == "always")
        self.native_command(dialog, "bookmarks_bar", value="sometimes")
        self.assertTrue(dialog.state["error"])

    def test_one_switch_hides_every_agent_feature(self):
        # A power user found agents everywhere (New Tab errands, the Tabs
        # menu) and no single switch to hide them.
        from PyQt6.QtWidgets import QMenu

        from browser.menus.command_palette import menu_commands

        window, dialog = self.loaded(section="agents")
        pages = window.profile_manager.registry.start_pages
        tab = window.tabs[window.current_tab_index]

        def shown():
            menu = QMenu()
            window._add_ask_agent_item(menu, tab, None)
            commands = {text for _, text, _ in menu_commands(window._layout_menus)}
            with patch.object(type(pages), "assistant_ready", return_value=True):
                newtab = pages.render("global", "newtab").decode()
            found = {
                "agents menu": window._layout_menus["agents"].menuAction().isVisible(),
                "organize": "Organize tabs with agent…" in commands,
                "sidebar": "Agent sidebar" in commands,
                "page menu": any("Ask agent" in a.text() for a in menu.actions()),
                "errands": 'class="errands"' in newtab,
                # (New Tab's own ☰ menu, with its Agents, is gone: the
                # toolbar's ☰ is the one menu, its Agents above.)
                "@": window.address_bar.ask_agents,
            }
            menu.deleteLater()
            return found

        self.assertEqual(set(shown().values()), {True})
        self.click(dialog, "agent_features")
        self.click(dialog, "agents-off-confirm")  # It asks first.
        self.wait_for(lambda: self.config.get("agent_features") is False)
        self.assertEqual(shown(), dict.fromkeys(shown(), False))
        # "@" is an ordinary search then, not a question for an agent.
        blank = window._new_tab(url="about:blank", return_tab=True)
        with (
            patch.object(window, "ask_agent") as asked,
            patch.object(window.navigation, "navigate") as went,
        ):
            window._navigate_tab_to_url(blank, "@hello")
        asked.assert_not_called()
        self.assertIn("hello", went.call_args.args[1].toString())
        self.click(dialog, "agent_features")
        self.wait_for(lambda: self.config.get("agent_features") is True)
        self.assertEqual(set(shown().values()), {True})

    def test_agent_features_says_what_it_covers_and_asks_before_going_off(self):
        # Its text was cut at three lines, then a three-line paragraph (design
        # reviews, 2026-12-02): one line, what pauses behind its ⓘ, and
        # turning it off asks first, in one line, what stops.
        window, dialog = self.loaded(section="agents")
        note = "document.querySelector('label[for=agent_features] small')"
        line = (
            f"(c => {{ c.querySelectorAll('.more').forEach(m => m.remove());"
            f" return c.textContent.trim(); }})({note}.cloneNode(true))"
        )
        self.assertEqual(
            self.value(dialog, line), "Sidebar, Ask agent, @ questions and errands."
        )
        self.assertIn(
            "pause", self.value(dialog, f"{note}.querySelector('.more').textContent")
        )
        overlay = "document.getElementById('agents-off')"
        self.click(dialog, "agent_features")
        self.assertFalse(self.value(dialog, f"{overlay}.hidden"))
        self.assertTrue(self.value(dialog, "$('agent_features').checked"))
        self.assertEqual(
            self.value(dialog, "$('agents-off-title').textContent"),
            "Turn off agent features?",
        )
        said = self.value(dialog, "$('agents-off-said').textContent")
        self.assertIn("The sidebar, Ask agent, @ questions and errands go away", said)
        self.assertIn("Nothing is deleted.", said)
        # Keep them on (or Escape): nothing changes.
        self.click(dialog, "agents-off-keep")
        self.assertTrue(self.value(dialog, f"{overlay}.hidden"))
        self.assertTrue(self.value(dialog, "$('agent_features').checked"))
        self.click(dialog, "agent_features")
        self.value(
            dialog,
            "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'})); true",
        )
        self.assertTrue(self.value(dialog, f"{overlay}.hidden"))
        self.assertIs(self.config.get("agent_features", True), True)
        # Turn off: off, and the switch says Saved.
        self.click(dialog, "agent_features")
        self.click(dialog, "agents-off-confirm")
        self.wait_for(lambda: self.config.get("agent_features") is False)
        self.wait_for(
            lambda: self.value(
                dialog,
                "!!document.querySelector('label[for=agent_features] .steed-saved')",
            )
        )
        # On again needs no question.
        self.click(dialog, "agent_features")
        self.wait_for(lambda: self.config.get("agent_features") is True)
        self.assertTrue(self.value(dialog, f"{overlay}.hidden"))

    def test_agent_features_off_pauses_watches_and_automations(self):
        # The user's call (round 9): off pauses watches and automations by
        # default; ones that would keep running without an agent are offered
        # as "Also pause these".
        from unittest.mock import patch

        window, dialog = self.loaded(section="agents")
        registry = window.profile_manager.registry
        judged = registry.watches.add(
            "https://news.example/", "global", "News", instruction="a new story"
        )
        plain = registry.watches.add("https://shop.example/", "global", "Shop")
        mine = registry.watches.add("https://blog.example/", "global", "Blog")
        registry.watches.pause(mine["id"], True)  # You paused this one.
        brief = registry.automations.add(
            {
                "name": "Brief",
                "trigger": {"kind": "page"},
                "steps": [{"do": "ask", "value": "Sum it up: {last}"}],
            }
        )
        reminder = registry.automations.add(
            {
                "name": "Reminder",
                "trigger": {"kind": "page"},
                "steps": [{"do": "notify", "value": "Stretch"}],
            }
        )

        def paused():
            return {w["title"]: w["paused"] for w in registry.watches.list()} | {
                a["name"]: a["paused"] for a in registry.automations.list()
            }

        asked = []
        with patch.object(
            window,
            "_ask_also_pause",
            side_effect=lambda count, others: asked.append((count, others)) or False,
        ):
            # Settings' own question offers the others, by name.
            dialog.refresh()
            self.click(dialog, "agent_features")
            self.assertFalse(self.value(dialog, "$('agents-off-also-row').hidden"))
            self.assertEqual(
                self.value(dialog, "$('agents-off-also-label').textContent"),
                "Also pause the 2 that don't use an agent",
            )
            self.assertEqual(
                sorted(
                    self.value(dialog, "$('agents-off-also-names').textContent").split(
                        ", "
                    )
                ),
                ["Reminder", "Shop"],
            )
            self.assertIn(
                "the 2 watches and automations that use an agent pause",
                self.value(dialog, "$('agents-off-said').textContent"),
            )
            self.click(dialog, "agents-off-confirm")
            self.wait_for(lambda: paused()["News"] is True)
        self.assertFalse(window.config.get("agent_features", True))
        self.assertEqual(asked, [])  # Answered in Settings: no second question.
        # Those that use an agent are paused; the others were offered.
        self.assertEqual(
            paused(),
            {
                "News": True,
                "Shop": False,
                "Blog": True,
                "Brief": True,
                "Reminder": False,
            },
        )
        # On again: what it paused resumes; the one you paused stays paused.
        self.click(dialog, "agent_features")
        self.wait_for(lambda: paused()["News"] is False)
        self.assertEqual(
            paused(),
            {
                "News": False,
                "Shop": False,
                "Blog": True,
                "Brief": False,
                "Reminder": False,
            },
        )
        # Also pause these: every one pauses, and comes back after.
        self.click(dialog, "agent_features")
        self.click(dialog, "agents-off-also")
        self.click(dialog, "agents-off-confirm")
        self.wait_for(lambda: paused()["Reminder"] is True)
        self.assertEqual(set(paused().values()), {True})
        self.click(dialog, "agent_features")
        self.wait_for(lambda: paused()["Reminder"] is False)
        self.assertEqual(paused()["Blog"], True)
        del judged, plain, brief, reminder

    def test_each_permission_page_has_one_name_everywhere(self):
        # Round 8: "Agent permissions" in Settings opened "Access &
        # permissions", beside "Task permissions" and "Agent tasks &
        # permissions": one clear name for each page, the same everywhere.
        from browser.menus import shortcuts
        from browser.menus.menu_layout import label
        from browser.surfaces.management_pages import page_title

        window, dialog = self.loaded(section="agents")
        self.assertEqual(page_title("access"), "Agent permissions")
        self.assertEqual(page_title("tasks"), "Approvals")
        names = {label(a) for _, a in shortcuts.commands(window)} | {
            label(a) for a in window.findChildren(type(window.auto_approval_action))
        }
        self.assertIn("Agent permissions…", names)
        self.assertIn("Approvals…", names)
        for old in ("Access & Permissions…", "Task Permissions…"):
            self.assertNotIn(old, names)
        words = self.value(dialog, "document.body.textContent")
        for old in ("Access &", "Task permissions", "Task Permissions"):
            self.assertNotIn(old, words)
        self.assertEqual(
            self.value(
                dialog,
                "[...document.querySelectorAll('[data-page=tasks]')]"
                ".map(b => (b.querySelector('strong') || b).textContent)",
            ),
            ["Approvals", "Approvals"],
        )
        # A shortcut set under the old name keeps working.
        window.config.set("shortcuts", {"Access & Permissions…": "Ctrl+Alt+K"})
        self.assertEqual(
            shortcuts.overrides(window.config), {"agent_permissions": "Ctrl+Alt+K"}
        )
        tab = window._new_tab(url="steed:access", return_tab=True)
        self.assertEqual(tab.title(), "Agent permissions")

    def test_private_browsing_says_what_each_choice_does(self):
        # Labelled "Incognito windows" with a value "Use one private
        # profile…", over one line whatever the choice (the walk after
        # round 20).
        window, dialog = self.loaded(section="privacy")
        self.assertEqual(
            self.value(
                dialog,
                "document.querySelector('label[for=incognito_mode]').textContent",
            ),
            "Private browsing",
        )

        def line():
            return self.value(
                dialog, "document.getElementById('incognito_mode_line').textContent"
            )

        self.assertIn("incognito window starts empty", line())
        for mode, words in (
            ("private", "One private profile: its windows share sign-ins"),
            ("both", "the private profile lasts until Steed quits"),
            ("fresh", "incognito window starts empty"),
        ):
            self.value(
                dialog,
                f"(s => {{ s.value = {mode!r}; s.dispatchEvent(new Event('change'));"
                " })(document.getElementById('incognito_mode')); true",
            )
            self.wait_for(lambda words=words: words in line())
            self.wait_for(lambda mode=mode: window.config.get("incognito_mode") == mode)

    def test_forget_private_profile_now_says_why_it_is_greyed_and_when_done(self):
        window, dialog = self.loaded(section="privacy")
        window.config.set("incognito_mode", "private")
        window.profile_manager.registry.settings_changed.emit()
        dialog.refresh()
        title = "document.getElementById('forget_private').title"
        self.wait_for(lambda: "Nothing to forget" in self.value(dialog, title))
        window._pop_out_profile_named(PRIVATE_NAME).close()
        dialog.refresh()
        self.wait_for(lambda: "Closes its windows" in self.value(dialog, title))
        notes = []
        window.status_bar.showMessage = lambda text, *_: notes.append(text)
        self.click(dialog, "forget_private")
        self.wait_for(
            lambda: (
                dialog.state.get("notice")
                == "The private profile is forgotten: its next window starts empty."
            )
        )
        self.assertIsNone(window.profile_manager.registry.private_profile)
        # Said once, here where its button is, not in the window as well
        # (the walk after round 21: at the top and at the bottom).
        self.assertFalse([n for n in notes if "forgotten" in n], notes)

    def test_each_setting_says_what_it_does_in_one_plain_line(self):
        # Nearly every switch had two or three lines of explanation, some of
        # it the browser's insides ("sign-in-host workaround", "closing
        # handlers"); a power user found it tiring. One plain line each, and
        # the rest when you point at it, reach it or search for it.
        window, dialog = self.loaded()
        lines = self.value(
            dialog,
            "[...document.querySelectorAll('.toggle-row small, .settings-card .help')]"
            # What a switch leaves running is said whole (Agent features).
            ".filter(n => !n.matches('.whole'))"
            ".map(n => { const c = n.cloneNode(true);"
            " c.querySelectorAll('.more').forEach(m => m.remove());"
            " return c.textContent.replace(/\\s+/g, ' ').trim(); })",
        )
        self.assertGreater(len(lines), 30)
        self.assertEqual([line for line in lines if len(line) > 100], [])
        shown = " ".join(lines).lower()
        for inside in ("workaround", "handlers", "cookie helper", "mcp", "pypi"):
            with self.subTest(inside=inside):
                self.assertNotIn(inside, shown)
        details = "document.querySelector('label[for=search_suggestions] .more')"
        display = f"getComputedStyle({details}).display"
        self.assertEqual(self.value(dialog, display), "none")
        self.assertIn("without cookies", self.value(dialog, details + ".textContent"))
        # Searching shows a setting whole: the words found may be in it.
        box = "document.getElementById('settings-search')"
        self.value(
            dialog,
            f"{box}.value = 'cookies'; {box}.dispatchEvent(new Event('input')); true",
        )
        self.assertNotEqual(self.value(dialog, display), "none")

    def test_pointing_at_a_setting_never_moves_the_page(self):
        # Power review, round 8: pointing at Resist fingerprinting showed its
        # details (they opened on hover), the Ad blocking card moved down
        # under the pointer and the click missed. The details open with More,
        # a click, and pointing changes nothing.
        from PyQt6.QtTest import QTest

        window, dialog = self.loaded(section="privacy")
        row = "document.querySelector('label[for=resist_fingerprinting]')"
        card = "document.querySelector('button[data-page=adblock]')"
        top = f"{card}.getBoundingClientRect().top"
        middle = self.value(
            dialog,
            f"(() => {{ {row}.scrollIntoView({{block: 'center'}});"
            f" const r = {row}.getBoundingClientRect();"
            " return [r.left + r.width / 3, r.top + r.height / 2]; })()",
        )
        # Settled where it scrolled to (scrolling may glide).
        before, last = None, self.value(dialog, top)
        while before != last:
            time.sleep(0.15)
            before, last = last, self.value(dialog, top)
        view = dialog.surface.view
        QTest.mouseMove(view.focusProxy() or view, QPoint(*map(int, middle)))
        self.wait_for(lambda: self.value(dialog, f"{row}.matches(':hover')"))
        more = f"{row}.querySelector('.more')"
        display = f"getComputedStyle({more}).display"
        self.assertEqual(self.value(dialog, display), "none")
        self.assertEqual(self.value(dialog, top), before)
        # Its ⓘ shows the rest, and leaves the switch as it was.
        toggle = f"{row}.querySelector('.more-toggle')"
        self.assertEqual(self.value(dialog, f"{toggle}.textContent"), "")
        self.assertTrue(self.value(dialog, f"!!{toggle}.querySelector('svg')"))
        self.value(dialog, f"{toggle}.click(); true")
        self.assertNotEqual(self.value(dialog, display), "none")
        self.assertEqual(self.value(dialog, f"{toggle}.ariaExpanded"), "true")
        self.assertFalse(self.value(dialog, "$('resist_fingerprinting').checked"))
        self.assertFalse(dialog.state["preferences"]["resist_fingerprinting"])
        self.value(dialog, f"{toggle}.click(); true")
        self.assertEqual(self.value(dialog, display), "none")

    def test_details_open_from_a_quiet_info_icon_not_a_blue_more(self):
        # Design reviews (2026-12-02): every description ended with a blue
        # "More", and More options were blue too. A quiet ⓘ at the end of the
        # line opens a setting's details; More options is a grey disclosure.
        window, dialog = self.loaded(section="privacy")
        toggle = "document.querySelector('label[for=strip_tracking] .more-toggle')"
        self.assertEqual(self.value(dialog, f"{toggle}.ariaLabel"), "More about this")
        self.assertEqual(
            self.value(dialog, f"getComputedStyle({toggle}, '::after').content"),
            "none",
        )
        accent = self.value(
            dialog,
            "getComputedStyle(document.documentElement).getPropertyValue('--accent')"
            ".trim()",
        )
        colour = (
            "(n => { const c = document.createElement('canvas').getContext('2d');"
            " c.fillStyle = getComputedStyle(n).color; return c.fillStyle; })(%s)"
        )
        self.assertNotEqual(self.value(dialog, colour % toggle), accent)
        summary = "document.querySelector('.card-more > summary')"
        self.assertNotEqual(self.value(dialog, colour % summary), accent)
        self.assertEqual(
            self.value(dialog, f"getComputedStyle({summary}, '::after').content"),
            '""',
        )
        # Opened, it says so in the accent's soft tint.
        self.value(dialog, f"{toggle}.click(); true")
        self.assertEqual(self.value(dialog, f"{toggle}.ariaExpanded"), "true")

    def test_rarely_used_fields_wait_behind_more_options(self):
        # Too much text (all three reviewers, round 8): the cookie banner card
        # showed four fields and a home-folder path, the tracking card three.
        # Their rarely used fields wait behind More options; searching finds
        # them and opens it.
        window, dialog = self.loaded(section="privacy")
        hidden = "(id => !document.getElementById(id).checkVisibility())"
        for field in (
            "cookie_banners_agents",
            "cookie_banner_skip",
            "cookie_banner_rules_file",
            "link_rules_extra",
        ):
            with self.subTest(field=field):
                self.assertTrue(self.value(dialog, f"{hidden}('{field}')"))
        for field in ("cookie_banners", "link_rules"):  # The choice itself shows.
            self.assertFalse(self.value(dialog, f"{hidden}('{field}')"))
        self.assertNotIn(
            "/home/you",
            self.value(
                dialog,
                "document.getElementById('cookie_banner_rules_file').placeholder",
            ),
        )
        box = "document.getElementById('settings-search')"
        self.value(
            dialog,
            f"{box}.value = 'leave these sites'; {box}.dispatchEvent(new Event('input'));"
            " true",
        )
        self.assertFalse(self.value(dialog, f"{hidden}('cookie_banner_skip')"))
        self.value(
            dialog, f"{box}.value = ''; {box}.dispatchEvent(new Event('input')); true"
        )
        self.assertTrue(self.value(dialog, f"{hidden}('cookie_banner_skip')"))
        # A click on More options shows them.
        self.value(
            dialog,
            "document.getElementById('cookie_banner_skip').closest('details')"
            ".querySelector('summary').click(); true",
        )
        self.assertFalse(self.value(dialog, f"{hidden}('cookie_banner_skip')"))

    def test_saving_keeps_the_settings_tab_open(self):
        window, dialog = self.loaded(section="view")
        tab = window.tabs[window.current_tab_index]
        self.click(dialog, "dark_mode")
        self.wait_for(lambda: self.config.dark_mode)
        self.wait_for(lambda: dialog.state["notice"] == "Saved.")
        for _ in range(20):  # A closing workspace leaves on the next turn.
            self.app.processEvents()
            time.sleep(0.01)
        self.assertIs(window.settings_dialog, dialog)
        self.assertFalse(dialog._closed)
        self.assertIs(tab.workspace_controller, dialog)
        self.assertEqual(dialog.state["section"], "view")
        self.assertFalse(dialog.state["dirty"])
        # Moving on to another section leaves "Saved." behind.
        self.value(
            dialog, "document.querySelector('[data-section=tabs]').click(); true"
        )
        self.wait_for(lambda: dialog.state["section"] == "tabs")
        self.assertEqual(dialog.state["notice"], "")

    def test_opening_a_section_ends_a_search_and_saved_stays_out_of_the_way(self):
        window, dialog = self.loaded(section="view")
        box = "document.getElementById('settings-search')"
        shown = (
            "[...document.querySelectorAll('[data-panel]')]"
            ".filter(p => !p.hidden).map(p => p.dataset.panel)"
        )
        self.click(dialog, "dark_mode")
        self.wait_for(lambda: dialog.state["notice"] == "Saved.")
        # "Saved." is said beside the switch, never over the page.
        self.wait_for(
            lambda: self.value(
                dialog,
                "!!document.querySelector('.toggle-row[for=dark_mode] .steed-saved')",
            )
        )
        self.value(
            dialog,
            f"{box}.value = 'memory'; {box}.dispatchEvent(new Event('input')); true",
        )
        self.assertNotEqual(self.value(dialog, shown), ["profile"])
        # New Profile… shows the profile form, not the earlier search.
        window._create_profile()
        self.wait_for(lambda: dialog.state["section"] == "profile")
        self.wait_for(lambda: self.value(dialog, box + ".value") == "")
        self.assertEqual(self.value(dialog, shown), ["profile"])
        self.assertEqual(dialog.state["notice"], "")
        self.wait_for(
            lambda: (
                self.value(dialog, "document.activeElement.id") == "new-profile-name"
            )
        )

    def test_saved_is_a_check_beside_the_setting_for_a_moment(self):
        # "Saved." stayed in one section's bar and was missing from the
        # others; then the design reviews (2026-12-02) found that ~10 px
        # footer hard to read and far from the control: each setting saves as
        # you change it and says so beside itself for 1.5 s, the same in
        # every section, with no bar at the foot.
        window, dialog = self.loaded(section="view")
        self.assertFalse(
            self.value(dialog, "!!document.querySelector('footer, .settings-footer')")
        )
        tick = "document.querySelector('%s .steed-saved')"
        for section, switch, name in (
            ("view", "dark_mode", ".toggle-row[for=dark_mode] strong"),
            ("privacy", "strip_tracking", ".toggle-row[for=strip_tracking] strong"),
        ):
            with self.subTest(section=section):
                dialog.open_section(section)
                self.wait_for(lambda s=section: dialog.state["section"] == s)
                self.click(dialog, switch)
                shown = tick % name
                self.wait_for(lambda s=shown: self.value(dialog, f"!!{s}"))
                self.assertEqual(self.value(dialog, f"{shown}.dataset.words"), "Saved")
                self.assertEqual(
                    self.value(dialog, f"{shown}.getAttribute('role')"), "status"
                )
                # Then it goes.
                self.wait_for(lambda s=shown: not self.value(dialog, f"!!{s}"))
                self.assertEqual(dialog.state["notice"], "Saved.")
        # A choice from a list: beside its name.
        dialog.open_section("view")
        self.choose(dialog, "visual_effects", "minimal")
        self.wait_for(
            lambda: self.value(dialog, f"!!{tick % 'label[for=visual_effects]'}")
        )

    def test_what_a_profile_action_did_shows_in_a_toast(self):
        # With no bar at the foot, what a bigger action did (here: making
        # Steed the default browser) is said in a quiet toast.
        with (
            patch(
                "browser.desktop.default_browser.make_default",
                return_value="Steed opens links from other apps now.",
            ),
            patch("browser.desktop.default_browser.is_default", return_value=False),
        ):
            window, dialog = self.loaded(section="general")
            self.click(dialog, "make-default")
            toast = "document.querySelector('.steed-toast .steed-toast-text')"
            self.wait_for(lambda: self.value(dialog, f"!!{toast}"))
        self.assertEqual(
            self.value(dialog, f"{toast}.textContent"),
            "Steed opens links from other apps now.",
        )
        self.assertEqual(
            self.value(
                dialog, "document.querySelector('.steed-toast').getAttribute('role')"
            ),
            "status",
        )

    def test_each_setting_says_which_profiles_it_applies_to(self):
        # "Settings say both 'every profile' and 'this profile's windows'. I
        # couldn't tell what applies where" (design reviews, 2026-12-02): a
        # quiet badge after each setting's name, in the words Style uses.
        from browser.newtab.start_pages import SCOPE_EVERY, SCOPE_THIS

        window, dialog = self.loaded(section="view")
        badge = (
            "(id => { const f = document.getElementById(id);"
            " const n = f.closest('.toggle-row')?.querySelector('strong')"
            " || f.labels[0]; return [...n.querySelectorAll('.steed-scope')]"
            ".map(b => b.dataset.words); })(%r)"
        )
        self.wait_for(lambda: self.value(dialog, badge % "dark_mode") == [SCOPE_EVERY])
        for field, words in (
            ("browser_colours", SCOPE_THIS),
            ("accent_choice", SCOPE_THIS),
            ("tab_position", SCOPE_EVERY),
            ("search_suggestions", SCOPE_EVERY),
            ("cookie_banners", SCOPE_EVERY),
            ("agent_mode", SCOPE_EVERY),
        ):
            with self.subTest(field=field):
                self.assertEqual(self.value(dialog, badge % field), [words])
        # Every setting in every section has one; the profile list has none.
        missing = self.value(
            dialog,
            "[...document.querySelectorAll('[data-panel] :is(select,"
            " input[data-pref], input[role=switch])')]"
            ".filter(f => !f.id.startsWith('new-profile')"
            " && !f.closest('#profile-list, #rename-form'))"
            ".filter(f => !(f.closest('.toggle-row')?.querySelector('strong')"
            " || f.labels?.[0])?.querySelector('.steed-scope')).map(f => f.id)",
        )
        self.assertEqual(missing, [])
        self.assertFalse(
            self.value(dialog, "!!document.querySelector('#profile-list .steed-scope')")
        )
        # Its words are drawn, not text: a setting's name (and what search
        # reads) stays its own.
        self.assertEqual(
            self.value(
                dialog,
                "document.querySelector('label[for=dark_mode] strong').textContent",
            ),
            "Dark appearance",
        )
        quiet = "getComputedStyle(document.querySelector('label[for=dark_mode] .steed-scope'))"
        self.assertEqual(self.value(dialog, quiet + ".fontSize"), "12px")
        self.assertEqual(
            self.value(dialog, quiet.replace("))", "), '::before').content")),
            '"Every profile"',
        )

    def test_cookies_section_in_plain_words_with_blocking_and_the_list(self):
        window, dialog = self.loaded(section="cookies")
        # Cookies is part of Privacy & security now; its old name opens it.
        self.assertEqual(dialog.state["section"], "privacy")
        text = self.value(
            dialog, "document.querySelector('[data-panel=privacy]').innerText"
        )
        for jargon in ("baseline", "Reconcile", "Global cookie sharing", "global-"):
            self.assertNotIn(jargon, text)
        self.assertIn("Block third-party cookies", text)
        self.assertIn("sign-ins", text)
        # On from the start in a new install, and it can be turned off.
        checked = "document.getElementById('block_third_party_cookies').checked"
        self.assertTrue(self.value(dialog, checked))
        self.click(dialog, "block_third_party_cookies")
        self.wait_for(lambda: self.config.get("block_third_party_cookies") is False)
        # The cookies sites keep are one click away, site by site.
        with patch.object(window, "_new_tab") as opened:
            self.value(
                dialog,
                "document.querySelector('[data-panel=privacy] "
                "[data-page=cookies]').click(); true",
            )
            self.wait_for(lambda: opened.called)
        opened.assert_called_once_with(url="steed:cookies")

    def test_privacy_and_security_gathers_cookies_blocking_and_permissions(self):
        window, dialog = self.loaded(section="privacy")
        panel = "document.querySelector('[data-panel=privacy]')"
        fields = self.value(
            dialog,
            f"[...{panel}.querySelectorAll('[data-pref]')].map(f => f.dataset.pref)",
        )
        for key in (
            "block_third_party_cookies",
            "global_cookie_sharing_mode",
            "cookie_banners",
            "strip_tracking",
            "resist_fingerprinting",
            "https_first",
            "safe_browsing",
            "secure_dns",
        ):
            self.assertIn(key, fields)
        general = self.value(
            dialog,
            "[...document.querySelectorAll('[data-panel=general] [data-pref]')]"
            ".map(f => f.dataset.pref)",
        )
        self.assertNotIn("resist_fingerprinting", general)  # In one place only.
        pages = self.value(
            dialog,
            f"[...{panel}.querySelectorAll('[data-page]')].map(b => b.dataset.page)",
        )
        self.assertEqual(set(pages), {"cookies", "adblock", "permissions", "passwords"})
        with patch.object(window, "_open_clear_data") as cleared:
            self.value(
                dialog,
                f"{panel}.querySelector('[data-destination=clear_data]').click(); true",
            )
            self.wait_for(lambda: cleared.called)

    def test_secure_dns_says_what_it_does_as_it_is_set(self):
        # "Your network can't see…" showed while Secure DNS was Off (power,
        # round 9).
        _, dialog = self.loaded(section="privacy")
        said = "document.getElementById('secure_dns_said').textContent"
        self.wait_for(lambda: self.value(dialog, said).startswith("Off:"))
        self.assertIn("can see", self.value(dialog, said))
        self.choose(dialog, "secure_dns", "strict")
        self.wait_for(lambda: self.config.get("secure_dns") == "strict")
        self.assertEqual(
            self.value(dialog, said),
            "Your network can't see or change which sites you look up.",
        )
        self.choose(dialog, "secure_dns", "automatic")
        self.wait_for(lambda: "unless" in self.value(dialog, said))
        self.choose(dialog, "secure_dns", "off")
        self.wait_for(lambda: self.value(dialog, said).startswith("Off:"))

    def test_shortcuts_it_mentions_are_the_ones_commands_have_now(self):
        from browser.menus import shortcuts

        window, dialog = self.loaded()
        read = '[data-keys="Search what you\'ve read…"]'
        devtools = '[data-keys="Toggle developer tools"]'

        def shown(selector):
            return self.value(
                dialog, f"document.querySelector({json.dumps(selector)}).textContent"
            )

        self.wait_for(lambda: shown(read) == " (Ctrl+Shift+F)")
        shortcuts.change(window, "Search what you've read…", "Ctrl+Alt+F")
        shortcuts.change(window, "Toggle developer tools", "")
        dialog._publish()
        self.wait_for(lambda: shown(read) == " (Ctrl+Alt+F)")
        self.assertEqual(shown(devtools), "View → Developer tools")
        shortcuts.reset(window)

    def test_agent_permissions_are_found_beside_website_ones(self):
        window, dialog = self.loaded()
        box = "document.getElementById('settings-search')"
        shown = (
            "[...document.querySelectorAll('[data-panel]')]"
            ".filter(p => !p.hidden).map(p => p.dataset.panel)"
        )
        access = "document.querySelector('[data-panel=agents] [data-page=access]')"

        def search(text):
            return self.value(
                dialog,
                f"(() => {{ {box}.value = {json.dumps(text)}; "
                f"{box}.dispatchEvent(new Event('input')); return {shown}; }})()",
            )

        # Searching "permissions" finds what agents may do as well as what
        # websites may, and says which is which.
        found = search("permissions")
        self.assertIn("privacy", found)
        self.assertIn("agents", found)
        self.assertTrue(self.value(dialog, access + ".offsetParent !== null"))
        self.assertIn("agents", search("approve"))
        words = self.value(
            dialog, "document.querySelector('[data-panel=agents]').textContent"
        )
        for name in ("Agent permissions", "Approvals", "Enable local agent access"):
            self.assertIn(name, words)
        # Everything names the page for what it is.
        self.assertIn(
            "Agent permissions",
            self.value(
                dialog,
                "document.querySelector('[data-panel=everything] "
                "[data-page=access]').textContent",
            ),
        )
        with patch.object(window, "_new_tab") as opened:
            self.value(dialog, access + ".click(); true")
            self.wait_for(lambda: opened.called)
        self.assertEqual(opened.call_args.kwargs["url"], "steed:access")

    def test_quick_jobs_use_your_sidebar_agent_unless_you_pick_another(self):
        from browser.agents.providers import agent_once

        with (
            patch.object(agent_once, "installed_agents", lambda: ["codex", "claude"]),
            patch("shutil.which", return_value="/usr/bin/agent"),
            # No model on this computer (test_local_models has those).
            patch("browser.agents.providers.local_models.SERVERS", ()),
        ):
            window, dialog = self.loaded(section="agents")
            window.config.set("new_chat_agent", "claude")  # Chosen in Welcome.
            dialog.refresh()
            self.wait_for(
                lambda: (
                    self.value(
                        dialog,
                        "[...$('quick_jobs').options].map(o => o.value + '=' + o.text)"
                        ".join('|')",
                    )
                    == "=Your sidebar agent (Claude Code)|codex=Codex|claude=Claude Code"
                    "|local:own=Your own endpoint…"
                )
            )
            self.assertEqual(self.value(dialog, "$('quick_jobs').value"), "")
            self.choose(dialog, "quick_jobs", "codex")
            self.wait_for(lambda: window.config.get("watch_agent") == "codex")
            self.assertEqual(agent_once.agent_command(window.config)[0], "codex")
            self.choose(dialog, "quick_jobs", "")
            self.wait_for(lambda: window.config.get("watch_agent") == "")
            self.assertEqual(agent_once.agent_command(window.config)[0], "claude")
            # How hard they think: as each agent is set until you choose
            # (round 13: lower effort costs less, and may answer less well).
            self.assertEqual(self.value(dialog, "$('quick_effort').value"), "")
            self.assertIn(
                "Briefly (low effort, costs less)",
                self.value(dialog, "$('quick_effort').textContent"),
            )
            self.choose(dialog, "quick_effort", "low")
            self.wait_for(lambda: window.config.get("quick_job_effort") == "low")
            self.assertEqual(
                agent_once.agent_command(window.config)[-2:], ["--effort", "low"]
            )
            self.choose(dialog, "quick_effort", "")
            self.wait_for(lambda: window.config.get("quick_job_effort") == "")
            # And chats (round 13): each agent's own until you choose.
            for key, choice in (("chat_effort", "low"), ("chat_replies", "short")):
                self.assertEqual(self.value(dialog, f"$('{key}').value"), "")
                self.choose(dialog, key, choice)
                self.wait_for(lambda k=key, c=choice: window.config.get(k) == c)
                self.choose(dialog, key, "")
                self.wait_for(lambda k=key: window.config.get(k) == "")
            self.assertIn(
                "Short (a few sentences, costs less)",
                self.value(dialog, "$('chat_replies').textContent"),
            )

    def test_new_chats_are_chosen_in_settings_not_the_sidebar(self):
        # Round 14 (both design reviews): the agent sidebar's "Settings and
        # tools" read like a debug console. What a new chat starts with has
        # its one home here: Agents → New chats.
        from browser.agents.providers import agent_models

        window, dialog = self.loaded(section="agents")
        providers = window.profile_manager.registry.agent_providers
        both = [("codex", "Codex"), ("claude", "Claude Code")]
        options = "id => [...$(id).options].map(o => o.value + '=' + o.text).join('|')"
        with patch.object(providers, "agent_choices", return_value=both, create=True):
            dialog.refresh()
            self.wait_for(
                lambda: (
                    self.value(dialog, f"({options})('new_chat_agent')")
                    == "codex=Codex|claude=Claude Code"
                )
            )
            self.choose(dialog, "new_chat_agent", "claude")
            self.wait_for(lambda: window.config.get("new_chat_agent") == "claude")
            self.wait_for(
                lambda: (
                    "haiku=Haiku"
                    in self.value(dialog, f"({options})('new_chat_model')")
                )
            )
            self.choose(dialog, "new_chat_model", "haiku")
            self.wait_for(
                lambda: agent_models.chosen(window.config, "claude") == "haiku"
            )
            self.wait_for(
                lambda: (
                    self.value(dialog, "$('new_chat_model_hint').textContent")
                    == "Fast and light, uses the least."
                )
            )
            # What Claude Code and Codex bring: fewer tools cost less.
            self.assertFalse(self.value(dialog, "$('new_chat_claude_row').hidden"))
            self.choose(dialog, "new_chat_claude_tools", "all")
            self.wait_for(lambda: window.config.get("claude_code_tools") == "all")
            with patch(
                "browser.surfaces.prompts.InputDialog.getText",
                return_value=("Bash, Read, Skill", True),
            ):
                self.choose(dialog, "new_chat_claude_tools", "__own")
                self.wait_for(
                    lambda: (
                        window.config.get("claude_code_tools")
                        == ["Bash", "Read", "Skill"]
                    )
                )
            self.wait_for(
                lambda: (
                    self.value(
                        dialog, "$('new_chat_claude_tools').selectedOptions[0].text"
                    )
                    == "Yours: Bash, Read, Skill"
                )
            )
            self.choose(dialog, "new_chat_codex_extras", "all")
            self.wait_for(lambda: window.config.get("codex_extras") == "all")
            # The page you're on, and when an unused agent stops.
            self.choose(dialog, "new_chat_page", "attach")
            self.wait_for(lambda: window.config.get("agent_page_offer") == "attach")
            self.assertEqual(
                self.value(dialog, "[...$('new_chat_rest').options].map(o => o.text)"),
                [
                    "After 5 minutes",
                    "After 10 minutes (default)",
                    "After 30 minutes",
                    "After an hour",
                    "Never",
                ],
            )
            self.choose(dialog, "new_chat_rest", "0")
            self.wait_for(lambda: window.config.get("agent_rest_minutes") == 0)
            window.config.set("agent_rest_minutes", 45)  # Yours, in config.json.
            dialog.refresh()
            self.wait_for(
                lambda: (
                    self.value(dialog, "$('new_chat_rest').selectedOptions[0].text")
                    == "After 45 minutes (yours)"
                )
            )
            # The agent sidebar starts new chats with them.
            window.agent_sidebar_action.trigger()
            self.wait_for(lambda: window.agent_sidebar is not None)
            sidebar = window.agent_sidebar
            sidebar._publish()
            self.assertEqual(
                (sidebar.state["new_agent"], sidebar.state["new_model"]),
                ("claude", "haiku"),
            )
            self.choose(dialog, "new_chat_model", "sonnet")
            self.wait_for(lambda: sidebar.state["new_model"] == "sonnet")
        # Without Claude Code set up, nothing of it to choose.
        with patch.object(
            providers, "agent_choices", return_value=both[:1], create=True
        ):
            dialog.refresh()
            self.wait_for(lambda: self.value(dialog, "$('new_chat_claude_row').hidden"))
        for key, value in (
            ("claude_code_tools", "browsing"),
            ("codex_extras", "browsing"),
            ("agent_page_offer", "offer"),
            ("agent_rest_minutes", 10),
        ):
            window.config.set(key, value)

    def test_spending_has_one_place_for_both_amounts(self):
        # The amount a chat may reach before Steed asks was a small link
        # under each chat; the day's alert was on Agent activity. Settings →
        # Agents → Spending shows and sets both, as Agent activity does.
        from browser.agents.chat.activity_page import ActivityDialog

        window, dialog = self.loaded(section="agents")
        self.assertEqual(self.value(dialog, "$('chat_cost_ask').value"), "0")
        self.assertEqual(self.value(dialog, "$('day_cost_alert').value"), "5")
        self.assertIn("Never", self.value(dialog, "$('chat_cost_ask').textContent"))
        self.choose(dialog, "chat_cost_ask", "2")
        self.wait_for(lambda: window.config.get("agent_chat_cost_ask") == 2.0)
        self.choose(dialog, "day_cost_alert", "10")
        self.wait_for(lambda: window.config.get("agent_cost_alert") == 10.0)
        with patch(
            "browser.surfaces.prompts.InputDialog.getText", return_value=("$3.50", True)
        ):
            self.choose(dialog, "chat_cost_ask", "__other")
            self.wait_for(lambda: window.config.get("agent_chat_cost_ask") == 3.5)
        self.wait_for(lambda: self.value(dialog, "$('chat_cost_ask').value") == "3.5")
        self.assertIn(
            "$3.50 (yours)", self.value(dialog, "$('chat_cost_ask').textContent")
        )
        with patch(
            "browser.surfaces.prompts.InputDialog.getText", return_value=("lots", True)
        ):
            self.native_command(dialog, "spending", kind="chat", value="__other")
        self.assertIn("above $0", dialog.state["error"])
        self.assertEqual(window.config.get("agent_chat_cost_ask"), 3.5)
        # A chat's "Ask me before it passes an amount…" opens it here.
        window._open_settings("agents", intent="spending")
        self.wait_for(lambda: self.value(dialog, has_keyboard("$('chat_cost_ask')")))
        # Agent activity: the same two, set there too.
        page = ActivityDialog(self.service, window, config=window.config)
        self.assertEqual(page.limits["chat"].currentData(), "3.5")
        self.assertEqual(page.limits["day"].currentData(), "10")
        page.limits["day"].setCurrentIndex(page.limits["day"].findData("20"))
        self.assertEqual(window.config.get("agent_cost_alert"), 20.0)
        dialog.refresh()
        self.wait_for(lambda: self.value(dialog, "$('day_cost_alert').value") == "20")
        page.deleteLater()

    def test_spending_chooses_when_a_long_chat_says_so(self):
        # Round 13 (the user's call): a one-time note in a chat that passes
        # a size, 250k tokens until you choose; a list, Never, or your own.
        window, dialog = self.loaded(section="agents")
        self.assertEqual(self.value(dialog, "$('long_chat_note').value"), "250000")
        self.assertEqual(
            self.value(
                dialog, "[...$('long_chat_note').options].map(o => o.textContent)"
            ),
            [
                "Never",
                "100k tokens",
                "250k tokens",
                "500k tokens",
                "1.0M tokens",
                "Other amount…",
            ],
        )
        self.choose(dialog, "long_chat_note", "0")
        self.wait_for(lambda: window.config.get("agent_long_chat_note") == 0)
        with patch(
            "browser.surfaces.prompts.InputDialog.getText", return_value=("300k", True)
        ):
            self.choose(dialog, "long_chat_note", "__other")
            self.wait_for(lambda: window.config.get("agent_long_chat_note") == 300000)
        self.wait_for(
            lambda: self.value(dialog, "$('long_chat_note').value") == "300000"
        )
        self.assertIn(
            "300k tokens (yours)", self.value(dialog, "$('long_chat_note').textContent")
        )
        with patch(
            "browser.surfaces.prompts.InputDialog.getText", return_value=("lots", True)
        ):
            self.native_command(dialog, "spending", kind="note", value="__other")
        self.assertIn("number of tokens", dialog.state["error"])
        self.assertEqual(window.config.get("agent_long_chat_note"), 300000)
        window.config.set("agent_long_chat_note", 250000)

    def test_notes_for_agents_one_for_each_topic_with_its_room_said(self):
        # Bring-your-own guidance: a plain note for each topic of Steed's
        # guide and one for every topic, which agents read with the guide.
        from browser.agents.guide import guide_notes

        window, dialog = self.loaded(section="agents")
        card = "document.getElementById('agent-notes')"
        self.assertEqual(
            self.value(
                dialog,
                "document.querySelector('label[for=agent_note_topic] strong')"
                ".textContent",
            ),
            "Notes for agents",
        )
        self.assertIn(
            "Agents read these with Steed's guide when they work on that topic.",
            self.value(dialog, card + ".textContent"),
        )
        # Guidance, said where the person reads more.
        self.assertIn(
            "your permissions and approvals still decide",
            self.value(dialog, card + ".querySelector('.more').textContent"),
        )
        options = "[...$('agent_note_topic').options].map(o => [o.value, o.text])"
        self.wait_for(lambda: self.value(dialog, options))
        shown = self.value(dialog, options)
        self.assertEqual([v for v, _ in shown], list(guide_notes.NOTE_TOPICS))
        self.assertEqual(shown[0], ["everywhere", "Everywhere"])
        self.assertEqual(shown[1], ["style", "Style and look"])
        # Empty until you write one.
        self.assertEqual(self.value(dialog, "$('agent-note-text').value"), "")
        self.assertEqual(guide_notes.notes(window.config), {})
        # Written for a topic and left: saved, for that topic alone.
        self.choose(dialog, "agent_note_topic", "style")
        self.leave(dialog, "agent-note-text", "  I like muted greens.  ")
        self.wait_for(
            lambda: (
                guide_notes.notes(window.config) == {"style": "I like muted greens."}
            )
        )
        self.wait_for(
            lambda: (
                ["style", "Style and look (has a note)"] in self.value(dialog, options)
            )
        )
        self.assertEqual(dialog.state["notice"], "Saved.")
        self.choose(dialog, "agent_note_topic", "everywhere")
        self.assertEqual(self.value(dialog, "$('agent-note-text').value"), "")
        self.choose(dialog, "agent_note_topic", "style")
        self.assertEqual(
            self.value(dialog, "$('agent-note-text').value"), "I like muted greens."
        )
        # Its room: what is used, and the most a note holds once it is reached.
        count = "$('agent-note-count').textContent"
        self.assertEqual(self.value(dialog, "$('agent-note-text').maxLength"), 2000)
        self.assertEqual(self.value(dialog, count), "20 of 2,000 characters")
        self.value(
            dialog,
            "(() => { const f = $('agent-note-text'); f.value = 'x'.repeat(2000);"
            " f.dispatchEvent(new Event('input')); return true; })()",
        )
        self.assertEqual(
            self.value(dialog, count),
            "That's the most a note holds: 2,000 characters.",
        )
        self.assertTrue(
            self.value(dialog, "$('agent-note-count').classList.contains('warning')")
        )
        # A longer one is refused all the same, in plain words, and what was
        # saved stays.
        self.native_command(dialog, "agent_note", topic="style", value="x" * 2001)
        self.assertEqual(
            dialog.state["error"], "A note holds at most 2,000 characters."
        )
        self.assertEqual(
            guide_notes.notes(window.config), {"style": "I like muted greens."}
        )
        self.native_command(dialog, "agent_note", topic="nowhere", value="Hi.")
        self.assertEqual(dialog.state["error"], "Choose a topic for the note.")
        # Emptied, it is gone.
        self.native_command(dialog, "agent_note", topic="style", value="")
        self.assertEqual(guide_notes.notes(window.config), {})
        # steed:config and the palette find it here.
        from browser.settings import config_settings

        self.assertEqual(
            config_settings.link(config_settings.BY_KEY["agent_guide_notes"])["where"],
            "Settings → Agents → Notes for agents",
        )

    def test_notes_for_agents_are_for_all_of_steed_as_agents_settings_are(self):
        # Like How much agents ask first: one set of notes, whichever
        # profile a window shows; a private window shows them too, and a
        # change there applies to all of Steed, as its notice says.
        from browser.agents.guide import guide_notes

        window, dialog = self.loaded(section="agents")
        self.native_command(
            dialog, "agent_note", topic="tabs", value="Leave my pinned tabs alone."
        )
        self.choose(dialog, "agent_note_topic", "tabs")
        text = "$('agent-note-text').value"
        self.wait_for(lambda: self.value(dialog, text) == "Leave my pinned tabs alone.")
        window._switch_to_profile("work")
        self.wait_for(lambda: dialog.state["current_profile"] == "work")
        self.wait_for(lambda: self.value(dialog, "!!state"))
        self.choose(dialog, "agent_note_topic", "tabs")
        self.wait_for(lambda: self.value(dialog, text) == "Leave my pinned tabs alone.")
        window._switch_to_profile(PRIVATE_NAME)
        self.wait_for(lambda: dialog.state["private"])
        self.wait_for(
            lambda: self.value(
                dialog, "!!state && !document.getElementById('private').hidden"
            )
        )
        self.choose(dialog, "agent_note_topic", "tabs")
        self.wait_for(lambda: self.value(dialog, text) == "Leave my pinned tabs alone.")
        self.native_command(
            dialog, "agent_note", topic="everywhere", value="Short replies."
        )
        self.assertEqual(
            guide_notes.notes(Config()),
            {"everywhere": "Short replies.", "tabs": "Leave my pinned tabs alone."},
        )

    def test_search_finds_settings_by_their_words_in_every_section(self):
        window, dialog = self.loaded()
        box = "document.getElementById('settings-search')"
        shown = (
            "[...document.querySelectorAll('[data-panel]')]"
            ".filter(p => !p.hidden).map(p => p.dataset.panel)"
        )

        def search(text):
            return self.value(
                dialog,
                f"(() => {{ {box}.value = {json.dumps(text)}; "
                f"{box}.dispatchEvent(new Event('input')); return {shown}; }})()",
            )

        def visible(identifier):
            return self.value(
                dialog,
                f"document.getElementById({json.dumps(identifier)}).offsetParent "
                "!== null",
            )

        self.assertEqual(search("fingerprint"), ["privacy"])
        self.assertTrue(visible("resist_fingerprinting"))
        self.assertFalse(visible("strip_tracking"))  # The same card's other switch.
        # Changed from the results, it is a draft like any other, and the
        # results stay.
        self.click(dialog, "resist_fingerprinting")
        self.wait_for(lambda: dialog.state["preferences"]["resist_fingerprinting"])
        self.assertEqual(self.value(dialog, shown), ["privacy"])
        # Words a setting goes by, as well as its own.
        self.assertIn("view", search("dark mode"))
        # Style's and Layout's options lead to their pages: the look the tour
        # names (liquid glass), side tabs, the address bar's buttons.
        for words in ("glass", "liquid glass", "vertical tabs", "compact mode"):
            with self.subTest(words=words):
                self.assertIn("view", search(words))
        self.assertIn("view", search("address bar buttons"))
        self.assertIn("everything", search("glass"))
        self.assertEqual(search("zzqx nothing"), [])
        self.assertFalse(
            self.value(dialog, "document.getElementById('search-none').hidden")
        )
        # Enter opens the first match's section, at it.
        self.assertEqual(search("secure dns"), ["privacy"])
        self.value(
            dialog,
            f"{box}.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter'}})); true",
        )
        self.wait_for(lambda: dialog.state["section"] == "privacy")
        self.assertEqual(self.value(dialog, box + ".value"), "")
        self.assertEqual(self.value(dialog, shown), ["privacy"])
        self.assertTrue(visible("strip_tracking"))
        # A section's name in the results opens it too.
        search("spell")
        self.value(
            dialog,
            "document.querySelector('[data-panel=general] .section-heading h2')"
            ".click(); true",
        )
        self.wait_for(lambda: dialog.state["section"] == "general")

    def test_agents_choose_whether_approvals_wait_in_the_sidebar(self):
        # An agent's question waits in the agent sidebar, with a
        # notification, until you open it (the default), or opens beside
        # your page at once: Settings → Agents, found by the words people
        # use for it.
        from browser.settings import config_settings

        self.assertEqual(DEFAULTS["agent_approvals"], "sidebar")
        setting = config_settings.BY_KEY["agent_approvals"]
        self.assertEqual(setting.default, "sidebar")
        self.assertEqual(
            [value for value, _ in config_settings.choices(setting)],
            ["sidebar", "page"],
        )
        window, dialog = self.loaded(section="agents")
        field = "document.getElementById('agent_approvals')"
        self.assertEqual(self.value(dialog, field + ".value"), "sidebar")
        self.assertEqual(
            self.value(
                dialog,
                f"[...{field}.options].map(o => [o.value, o.textContent])",
            ),
            [
                ["sidebar", "Wait in the agent sidebar, with a notification"],
                ["page", "Open beside your page at once"],
            ],
        )
        # Its name in bold, as its neighbour's (How much agents ask first).
        self.assertEqual(
            self.value(
                dialog,
                "document.querySelector('label[for=agent_approvals] > strong')"
                "?.textContent",
            ),
            "When an agent asks for approval",
        )
        self.choose(dialog, "agent_approvals", "page")
        self.wait_for(lambda: window.config.get("agent_approvals") == "page")
        self.choose(dialog, "agent_approvals", "sidebar")
        self.wait_for(lambda: window.config.get("agent_approvals") == "sidebar")
        box = "document.getElementById('settings-search')"
        shown = (
            "[...document.querySelectorAll('[data-panel]')]"
            ".filter(p => !p.hidden).map(p => p.dataset.panel)"
        )
        for words in ("approval", "popup", "notification", "agent asks"):
            with self.subTest(words=words):
                found = self.value(
                    dialog,
                    f"(() => {{ {box}.value = {json.dumps(words)}; "
                    f"{box}.dispatchEvent(new Event('input')); return {shown}; }})()",
                )
                self.assertIn("agents", found)
                self.assertTrue(self.value(dialog, field + ".offsetParent !== null"))
        # steed:config and agents' settings.capabilities say where it is.
        self.assertEqual(
            config_settings.settings_place(setting)[:2], ("agents", "agent_approvals")
        )

    def test_where_approvals_wait_is_in_french(self):
        from browser import i18n

        i18n.use("fr-CA")
        try:
            window, dialog = self.loaded(section="agents")
            said = self.value(
                dialog,
                "[document.querySelector('label[for=agent_approvals]').textContent,"
                " ...[...document.getElementById('agent_approvals').options]"
                ".map(o => o.textContent)]",
            )
        finally:
            i18n.use(i18n.ENGLISH)
        self.assertEqual(len(said), 3)
        for english in (
            "When an agent asks for approval",
            "Wait in the agent sidebar, with a notification",
            "Open beside your page at once",
        ):
            self.assertNotIn(english, said)
        self.assertTrue(all(said), said)

    def test_keyboard_shortcuts_are_found_where_people_look(self):
        # Searching Settings for "shortcut" found nothing, and Everything had
        # no way to the shortcut editor, so a power user thought there was none.
        window, dialog = self.loaded()
        box = "document.getElementById('settings-search')"
        shown = (
            "[...document.querySelectorAll('[data-panel]')]"
            ".filter(p => !p.hidden).map(p => p.dataset.panel)"
        )

        def search(text):
            return self.value(
                dialog,
                f"(() => {{ {box}.value = {json.dumps(text)}; "
                f"{box}.dispatchEvent(new Event('input')); return {shown}; }})()",
            )

        for words in ("shortcut", "keyboard shortcuts", "keymap", "hotkey", "keys"):
            with self.subTest(words=words):
                found = search(words)
                self.assertIn("general", found)
                self.assertIn("everything", found)
        card = "document.getElementById('shortcuts-card')"
        self.assertTrue(self.value(dialog, card + ".offsetParent !== null"))
        # It says how to find any command, with the key it has now.
        self.wait_for(
            lambda: "Ctrl+Shift+P" in self.value(dialog, card + ".textContent")
        )
        self.assertIn("command palette", self.value(dialog, card + ".textContent"))
        with patch.object(window, "edit_shortcuts") as opened:
            # Its own button (its line's More is a button too).
            self.value(
                dialog, card + ".querySelector('button[data-action]').click(); true"
            )
            self.wait_for(lambda: opened.called)
        search("")
        with patch.object(window, "edit_shortcuts") as opened:
            self.value(
                dialog,
                "document.querySelector('[data-panel=everything] "
                "[data-destination=shortcuts]').click(); true",
            )
            self.wait_for(lambda: opened.called)

    def test_settings_agents_lists_what_left_the_agents_menu(self):
        # The Agents menu keeps its everyday items; the rest is here.
        window, dialog = self.loaded(section="agents")
        panel = "document.querySelector('[data-panel=agents]')"
        listed = self.value(
            dialog,
            f"[...{panel}.querySelectorAll('[data-page], [data-destination],"
            " .directory-item[data-section]')]"
            ".map(b => b.dataset.page || b.dataset.destination || b.dataset.section)"
            ".join(' ')",
        ).split()
        for name in (
            "skills",
            "panels",
            "web_chats",
            "add_assistant",
            "connections",
            "library",
            "access",
            "tasks",
            "setup",
            "agents",
        ):
            self.assertIn(name, listed)
        # Website chats is a page of Agents' own, not a menu floating over
        # the cards with "Open in Settings ↗" (design reviews, 2026-12-02).
        with patch.object(window, "_show_html_menu") as shown:
            self.value(
                dialog,
                f"{panel}.querySelector('[data-section=web_chats]').click(); true",
            )
            self.wait_for(lambda: dialog.state["section"] == "web_chats")
        shown.assert_not_called()
        lit = "document.querySelector('.settings-nav [aria-current=page]').dataset.section"
        self.assertEqual(self.value(dialog, lit), "agents")
        sites = (
            "[...document.querySelectorAll('#web-chat-sites .directory-item')]"
            ".map(b => [b.querySelector('strong').textContent, b.dataset.url])"
        )
        from browser.agents.chat.website_chats import WEB_CHATS

        self.wait_for(
            lambda: self.value(dialog, sites) == [list(i) for i in WEB_CHATS.items()]
        )
        with patch.object(window, "_open_website_assistant") as opened:
            self.value(
                dialog,
                "document.querySelector('#web-chat-sites .directory-item').click(); true",
            )
            self.wait_for(lambda: opened.called)
        opened.assert_called_once_with(next(iter(WEB_CHATS.values())))
        with patch.object(window, "_open_chatbot_relay") as relay:
            self.value(
                dialog, "document.querySelector('[data-tool=relay]').click(); true"
            )
            self.wait_for(lambda: relay.called)
        # And back to Agents.
        self.value(dialog, "document.querySelector('.back-link').click(); true")
        self.wait_for(lambda: dialog.state["section"] == "agents")
        with patch.object(window, "_add_assistant") as added:
            self.value(
                dialog,
                f"{panel}.querySelector('[data-destination=add_assistant]')"
                ".click(); true",
            )
            self.wait_for(lambda: added.called)

    def test_your_own_pages_packs_and_panels_say_what_they_are(self):
        # A power reviewer couldn't tell what Packs, Your pages, Data panels
        # (now Agent dashboards) and Panel apps were from their names.
        window, dialog = self.loaded(section="everything")

        def said(page):
            return self.value(
                dialog,
                "document.querySelector('[data-panel=everything] "
                f"[data-page={page}] small').textContent",
            )

        self.assertIn("steed:", said("pages"))
        self.assertIn("one file", said("packs"))
        self.assertIn("agent keeps up to date", said("panels"))
        entry = "document.querySelector('[data-panel=everything] [data-page=panels]')"
        self.assertEqual(
            self.value(dialog, entry + ".querySelector('strong').textContent"),
            "Agent dashboards",
        )
        # Searching by the old name still finds them.
        box = "document.getElementById('settings-search')"
        self.value(
            dialog,
            f"{box}.value = 'data panels'; {box}.dispatchEvent(new Event('input')); true",
        )
        self.assertFalse(
            self.value(dialog, entry + ".classList.contains('search-miss')")
        )
        self.value(
            dialog, f"{box}.value = ''; {box}.dispatchEvent(new Event('input')); true"
        )
        self.assertIn("apps of your own", said("apps"))
        from browser.menus.menu_layout import label

        actions = {
            label(a): a
            for menu in window._layout_menus.values()
            for a in [
                *menu.actions(),
                *(b for a in menu.actions() if a.menu() for b in a.menu().actions()),
            ]
        }
        for name, words in (
            ("Your pages…", "steed:"),
            ("Packs…", "one file"),
            ("Agent dashboards", "agent keeps up to date"),
            ("App panel", "apps of your own"),
        ):
            with self.subTest(name=name):
                self.assertIn(words, actions[name].statusTip())

    def test_fingerprinting_says_what_test_sites_will_show(self):
        # browserleaks called the canvas 99.97% unique and nothing said
        # whether that was the protection working (each site sees its own).
        # Round 12: Cover Your Tracks said "unique fingerprint" with the
        # protection on, and Settings' note didn't say why (power).
        window, dialog = self.loaded(section="privacy")
        row = "document.querySelector('label[for=resist_fingerprinting] > span')"
        shown = self.value(
            dialog,
            f"(() => {{ const c = {row}.cloneNode(true);"
            " c.querySelectorAll('.more').forEach(m => m.remove());"
            " return c.textContent; })()",
        )
        # What tests show, and why, without opening More.
        self.assertIn("Test sites still call your canvas unique", shown)
        self.assertIn("it differs per site", shown)
        self.assertIn("can't be matched across sites", shown)
        more = self.value(dialog, f"{row}.querySelector('.more').textContent")
        self.assertIn("Cover Your Tracks", more)
        self.assertIn("randomized by first party domain", more)
        self.assertIn("four of its values change", more)

    def test_importing_has_a_home_in_settings(self):
        window, dialog = self.loaded()
        box = "document.getElementById('settings-search')"
        shown = (
            "[...document.querySelectorAll('[data-panel]')]"
            ".filter(p => !p.hidden).map(p => p.dataset.panel)"
        )
        for words in ("import", "chrome", "firefox bookmarks", "passwords csv"):
            with self.subTest(words=words):
                found = self.value(
                    dialog,
                    f"(() => {{ {box}.value = {json.dumps(words)}; "
                    f"{box}.dispatchEvent(new Event('input')); return {shown}; }})()",
                )
                self.assertIn("general", found)
        self.assertTrue(
            self.value(
                dialog, "document.getElementById('import-card').offsetParent !== null"
            )
        )
        # Its button opens the importer: browsers found here, a bookmarks
        # file, and the way to passwords.
        with patch.object(window, "_open_import") as opened:
            self.value(
                dialog,
                "document.querySelector('#import-card button[data-action]').click();"
                " true",
            )
            self.wait_for(lambda: opened.called)

    def test_sign_in_sharing_says_in_plain_words_what_it_does(self):
        # "Sign-in sharing" read as jargon and "Global" puzzled people (power
        # and everyday, round 11): the setting says what it does, and Global
        # says which profile that is when you point at it.
        window, dialog = self.loaded(section="privacy")
        label = "document.querySelector('label[for=global_cookie_sharing_mode]')"
        self.assertEqual(
            " ".join(self.value(dialog, label + ".textContent").split()),
            "Use your Global profile's sign-ins in your other profiles",
        )
        self.assertEqual(
            self.value(dialog, label + ".querySelector('.term').title"),
            "Global is the profile Steed comes with.",
        )
        # The profile list's Global too.
        named = (
            "[...document.querySelectorAll('#profile-list strong')]"
            ".filter(s => s.textContent === 'Global').map(s => s.title).join('|')"
        )
        self.wait_for(lambda: self.value(dialog, named))
        self.assertEqual(
            self.value(dialog, named), "Global is the profile Steed comes with."
        )
        # Its row says what it is, and a setting this profile keeps for
        # itself says so in its badge.
        helps = "[...document.querySelectorAll('#profile-list .help')].map(p => p.textContent)"
        self.assertIn(
            "The profile Steed comes with: it can't be renamed or deleted.",
            self.value(dialog, helps),
        )
        colours = (
            "document.querySelector('label[for=browser_colours] .steed-scope')"
            ".dataset.words"
        )
        self.assertEqual(self.value(dialog, colours), "This profile only")

    def test_a_new_install_shares_no_sign_ins_until_you_choose(self):
        window, dialog = self.loaded(section="privacy")
        mode = "document.getElementById('global_cookie_sharing_mode')"
        self.assertEqual(self.value(dialog, mode + ".value"), "off")
        self.assertIn(
            "Never: each profile keeps its own sign-ins",
            self.value(dialog, mode + ".selectedOptions[0].textContent"),
        )
        # When Steed starts only matters while sign-ins are shared.
        startup = "document.getElementById('sharing_startup_row').hidden"
        self.assertTrue(self.value(dialog, startup))
        self.value(
            dialog,
            f"{mode}.value = 'on_switch'; {mode}.dispatchEvent(new Event('change')); true",
        )
        self.wait_for(
            lambda: (
                dialog.state["preferences"]["global_cookie_sharing_mode"] == "on_switch"
            )
        )
        self.assertFalse(self.value(dialog, startup))

    def test_create_opens_a_new_window_once_and_keeps_this_windows_tabs(self):
        window, dialog = self.loaded(section="profile")
        before = window.profile_manager.current_profile_name
        tabs = list(window.tabs)
        dialog.set_preference("home_page", "https://not-saved.example.test/")
        self.value(
            dialog,
            "document.getElementById('new-profile-name').value = 'Research'; true",
        )
        with patch.object(
            window.profile_manager,
            "create_profile",
            wraps=window.profile_manager.create_profile,
        ) as create:
            self.value(
                dialog,
                "document.getElementById('create-profile').click(); document.getElementById('create-profile').click(); true",
            )
            self.wait_for(lambda: bool(window._child_windows))
        create.assert_called_once_with("Research")
        child = window._child_windows[-1]
        self.windows.append(child)
        self.assertEqual(child.profile_manager.current_profile_name, "Research")
        # This window is as it was: its profile and its tabs.
        self.assertEqual(window.profile_manager.current_profile_name, before)
        self.assertEqual(window.tabs, tabs)
        self.assertEqual(
            dialog.state["notice"], "Created Research and opened it in a new window."
        )
        # The new window says it is one, in front of this one (power review,
        # round 13: it looked like this window switching and losing its tabs).
        (toast,) = child._toasts
        self.assertEqual(toast.title.text(), "Research opened in a new window")
        self.assertIn("Global window is still open", toast.body.text())
        self.assertIn("Research", window.profile_manager.list_profiles())
        self.assertEqual(
            dialog.state["preferences"]["home_page"], "https://not-saved.example.test/"
        )
        dialog.reject()
        self.assertEqual(self.config.get("home_page"), "about:blank")
        self.assertIn("Research", window.profile_manager.list_profiles())

    def test_create_and_switch_this_window_keeps_its_tabs_for_switching_back(self):
        window, dialog = self.loaded(section="profile")
        window._new_tab(url="https://example.org/kept", index=len(window.tabs))
        tabs = [t.url().toString() or t.pending_url.toString() for t in window.tabs]
        self.value(
            dialog,
            "document.getElementById('new-profile-name').value = 'Research'; true",
        )
        said = []
        window.status_bar.messageChanged.connect(said.append)
        self.click(dialog, "create-profile-here")
        self.wait_for(lambda: window.profile_manager.current_profile_name == "Research")
        self.assertEqual(window._child_windows, [])
        # Said as it switched (a New Tab's "Loading…" may follow at once).
        self.assertTrue(any("Global's" in message for message in said), said)
        self.assertIn("Global's tabs are kept", dialog.state["notice"])
        window._switch_to_profile("global")
        self.assertEqual(
            [t.url().toString() or t.pending_url.toString() for t in window.tabs],
            tabs,
        )

    def test_creating_in_this_incognito_window_claims_no_tabs_kept(self):
        window, dialog = self.loaded(section="profile")
        window._switch_to_profile("search")
        self.wait_for(lambda: dialog.state.get("private"))
        self.value(
            dialog,
            "document.getElementById('new-profile-name').value = 'Research'; true",
        )
        self.click(dialog, "create-profile-here")
        self.wait_for(lambda: window.profile_manager.current_profile_name == "Research")
        self.assertEqual(
            dialog.state["notice"], "Created Research and switched this window to it."
        )

    def test_enter_in_a_new_profiles_name_creates_it(self):
        # Power review, round 12: Enter in the name did nothing; Create was
        # below, out of sight. Enter presses it, as in a dialog; the rename
        # form's Enter reviews the rename.
        window, dialog = self.loaded(section="profile")
        with patch.object(
            window.profile_manager,
            "create_profile",
            wraps=window.profile_manager.create_profile,
        ) as create:
            self.value(
                dialog,
                "const field = document.getElementById('new-profile-name');"
                " field.focus(); field.value = 'Research';"
                " field.dispatchEvent(new KeyboardEvent('keydown',"
                " {key: 'Enter', bubbles: true, cancelable: true})); true",
            )
            self.wait_for(lambda: bool(window._child_windows))
        create.assert_called_once_with("Research")
        self.windows.append(window._child_windows[-1])
        # A setting's own field keeps its Enter (it saves), pressing nothing.
        with patch.object(window.profile_manager, "create_profile") as again:
            self.value(
                dialog,
                "const home = document.getElementById('home_page');"
                " home.dispatchEvent(new KeyboardEvent('keydown',"
                " {key: 'Enter', bubbles: true, cancelable: true})); true",
            )
            self.app.processEvents()
        again.assert_not_called()

    def test_a_new_profile_starts_with_this_windows_look_or_steeds(self):
        # A Work profile opened with Steed's look beside a window with its own
        # colours and CSS, then took the photo's red (power, round 10).
        window, dialog = self.loaded(section="profile")
        registry = window.profile_manager.registry
        here = window.profile_manager.current_profile_name
        mine = {
            **registry.page_style.get(here),
            "css": ":root { --accent: #ff7a1a; }",
            "glass": True,
        }
        registry.page_style.save(here, mine)
        registry.start_pages.set_from_page(here, [("match_theme", "0")])
        self.assertTrue(
            self.value(dialog, "document.getElementById('new-profile-look').checked")
        )
        for name, look in (("Alike", True), ("Plain", False)):
            with self.subTest(look=look):
                self.value(
                    dialog,
                    f"document.getElementById('new-profile-name').value = '{name}';"
                    f" document.getElementById('new-profile-look').checked = {str(look).lower()};"
                    " document.getElementById('create-profile').click(); true",
                )
                self.wait_for(
                    lambda n=name: n in window.profile_manager.list_profiles()
                )
                self.wait_for(lambda: dialog.state["notice"].startswith("Created"))
                self.windows.append(window._child_windows[-1])
                style = registry.page_style.get(name)
                settings = registry.start_pages.state(name)["settings"]
                if look:
                    self.assertEqual(style["css"], mine["css"])
                    self.assertTrue(style["glass"])
                    self.assertFalse(settings["match_theme"])  # Neutral greys.
                    self.assertIn("with this window's look", dialog.state["notice"])
                else:
                    self.assertEqual(style["css"], "")
                    self.assertTrue(settings["match_theme"])
                    self.assertNotIn("look", dialog.state["notice"])
        # Its window wears it.
        child = window._child_windows[-2]
        self.assertEqual(child.profile_manager.current_profile_name, "Alike")
        # The card says what profiles share and what the colours follow.
        card = self.value(
            dialog,
            "document.getElementById('create-profile').closest('.settings-card')"
            ".textContent",
        )
        self.assertIn("Tabs, layout and spacing are the same in every profile", card)
        self.assertIn("New Tab's photo", card)
        # Profile → New Profile in New Window (Ctrl+Alt+N) starts alike too.
        from browser.window import profiles_part

        with patch.object(
            profiles_part.QInputDialog, "getText", return_value=("Quick", True)
        ):
            window._new_profile_window()
        self.windows.append(window._child_windows[-1])
        self.assertEqual(registry.page_style.get("Quick")["css"], mine["css"])

    def test_profile_switch_and_new_window_keep_shared_engine_ownership(self):
        window, dialog = self.loaded(section="profile")
        self.profile_click(dialog, "work", "switch")
        self.wait_for(lambda: window.profile_manager.current_profile_name == "work")
        self.wait_for(lambda: self.value(dialog, "state.current_profile === 'work'"))
        self.profile_click(dialog, "work", "open_window")
        self.wait_for(lambda: bool(window._child_windows))
        child = window._child_windows[-1]
        self.windows.append(child)
        self.assertIs(
            child.profile_manager.current_profile,
            window.profile_manager.current_profile,
        )
        self.assertEqual(child.profile_manager.current_profile_name, "work")

    def test_rename_review_can_be_cancelled_then_consumed_once(self):
        _, dialog = self.loaded(section="profile")
        identity = self.registry.approval_profile_key("existing:work", create=True)
        self.profile_click(dialog, "work", "rename_form")
        self.value(
            dialog, "document.getElementById('rename-name').value = 'Renamed'; true"
        )
        self.click(dialog, "review-rename")
        self.wait_for(lambda: dialog.state["review"] is not None)
        self.assertIn("work", self.manager.list_profiles())
        self.click(dialog, "cancel-review")
        self.wait_for(lambda: dialog.state["review"] is None)
        self.click(dialog, "review-rename")
        self.wait_for(lambda: dialog.state["review"] is not None)
        review_id = dialog.state["review"]["id"]
        self.click(dialog, "confirm-review")
        self.wait_for(lambda: "Renamed" in self.manager.list_profiles())
        self.assertNotIn("work", self.manager.list_profiles())
        self.assertEqual(
            self.registry.approval_profile_key("existing:Renamed"), identity
        )
        self.native_command(dialog, "confirm", review=review_id)
        self.assertTrue(dialog.state["error"])
        self.assertIn("Renamed", self.manager.list_profiles())

    def test_an_old_note_does_not_come_back_with_a_later_question(self):
        # Round 21's second walk: "Created Work and opened it in a new
        # window…" came back five minutes later when Delete "Home"? opened,
        # and stayed after Keep profile: each command kept the last note, and
        # the page shows a note again for each new answer.
        window, dialog = self.loaded(section="profile")
        self.native_command(
            dialog, "create", name="Fresh", look=False, extensions=False, where="window"
        )
        self.wait_for(lambda: "Created Fresh" in dialog.state["notice"])
        for child in list(window._child_windows):
            child.close()
        self.profile_click(dialog, "work", "archive")
        self.wait_for(lambda: dialog.state["review"] is not None)
        self.assertEqual(dialog.state["notice"], "")
        self.native_command(dialog, "cancel_review")
        self.assertIsNone(dialog.state["review"])
        self.assertEqual(dialog.state["notice"], "")

    def test_archive_is_reviewed_and_recoverable(self):
        window, dialog = self.loaded(section="profile")
        marker = self.manager.get_profile_path("work") / "synthetic-marker"
        marker.write_text("recover me")
        # One word for one thing: the profile menu's Delete Profile… is
        # Settings' Delete, and both say the data is kept (Settings said
        # Archive: power, round 9).
        token = self.profile_row(dialog, "work")["id"]
        row = (
            f'document.querySelector(\'[data-profile="{token}"]'
            " button[data-action=archive]').textContent"
        )
        self.assertEqual(self.value(dialog, row), "Delete")
        menu = next(
            a for a in window.findChildren(QAction) if a.text() == "Delete profile…"
        )
        self.assertIn("data is kept", menu.statusTip())
        self.profile_click(dialog, "work", "archive")
        self.wait_for(lambda: dialog.state["review"] is not None)
        self.assertTrue(marker.exists())
        said = self.value(
            dialog,
            "[...['review-title', 'review-description', 'confirm-review']]"
            ".map(id => document.getElementById(id).textContent)",
        )
        self.assertEqual(said[0], "Delete “work”?")
        self.assertIn("data (history, cookies, passwords, extensions) is kept", said[1])
        self.assertEqual(said[2], "Delete profile")
        self.assertNotIn("rchive", " ".join(said))
        self.click(dialog, "confirm-review")
        self.wait_for(lambda: "work" not in self.manager.list_profiles())
        self.assertIn("Its data is kept", dialog.state["notice"])
        recovered = list(
            (self.config.config_dir / "deleted_profiles").glob(
                "work-*/synthetic-marker"
            )
        )
        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered[0].read_text(), "recover me")

    def test_retired_engine_writes_cannot_reopen_or_contaminate_a_recreated_profile(
        self,
    ):
        _, dialog = self.loaded(section="profile")
        old_storage = Path(self.profile.persistentStoragePath())
        self.profile_click(dialog, "work", "archive")
        self.wait_for(lambda: dialog.state["review"] is not None)
        self.click(dialog, "confirm-review")
        self.wait_for(lambda: "work" not in self.manager.list_profiles())
        old_storage.mkdir(parents=True, exist_ok=True)
        (old_storage / "late-engine-fixture").write_text("old identity")
        self.assertNotIn("work", self.manager.list_profiles())
        with self.assertRaisesRegex(ValueError, "renamed or deleted"):
            self.registry.get("work")
        self.assertTrue(self.manager.create_profile("work"))
        fresh = self.registry.get("work")
        self.assertNotEqual(Path(fresh.persistentStoragePath()), old_storage)
        self.assertFalse(
            (Path(fresh.persistentStoragePath()) / "late-engine-fixture").exists()
        )
        self.assertIn("work", self.manager.list_profiles())

    def test_other_window_opening_profile_blocks_pending_archive(self):
        _, dialog = self.loaded(section="profile")
        self.profile_click(dialog, "work", "archive")
        self.wait_for(lambda: dialog.state["review"] is not None)
        other = BrowserWindow(profile_name="work")
        self.windows.append(other)
        self.click(dialog, "confirm-review")
        self.wait_for(lambda: "Open in 1 window. Switch it" in dialog.state["error"])
        self.assertIn("work", self.manager.list_profiles())

    def test_stale_profile_and_startup_choice_do_not_retarget_recreated_name(self):
        _, dialog = self.loaded(section="profile")
        token = self.profile_row(dialog, "work")["id"]
        dialog.set_preference("default_profile", "work")
        self.native_command(dialog, "archive", profile=token)
        review = dialog.state["review"]["id"]
        self.assertTrue(self.manager.rename_profile("work", "Original"))
        self.assertTrue(self.manager.create_profile("work"))
        self.native_command(dialog, "confirm", review=review)
        self.assertIn("changed", dialog.state["error"])
        with self.assertRaisesRegex(ValueError, "startup profile changed"):
            dialog.apply()
        self.assertEqual(self.config.default_profile, "global")
        self.assertIn("work", self.manager.list_profiles())

    def test_builtin_active_default_and_task_profiles_explain_mutation_blocks(self):
        _, dialog = self.loaded(section="profile")
        for name in ("global", "search"):
            row = self.profile_row(dialog, name)
            self.assertFalse(row["can_rename"] or row["can_delete"])
        self.config.set("default_profile", "work")
        dialog.refresh()
        self.assertIn("startup profile", self.profile_row(dialog, "work")["reason"])
        self.config.set("default_profile", "global")
        self.registry.task_profiles["work"] = "synthetic-task"
        try:
            dialog.refresh()
            self.assertIn("agent task", self.profile_row(dialog, "work")["reason"])
        finally:
            self.registry.task_profiles.pop("work")

    def test_the_startup_profile_can_be_renamed_but_not_deleted(self):
        # Settings refused to rename the startup profile ("choose another
        # first"); a rename carries default_profile to the new name, so it is
        # offered, and Steed starts in it by its new name. Deleting it is
        # still refused: Steed would have no profile to start in.
        window, dialog = self.loaded(section="profile")
        self.choose(dialog, "default_profile", "work")
        self.wait_for(lambda: self.config.default_profile == "work")
        self.wait_for(lambda: self.profile_row(dialog, "work")["default"])
        row = self.profile_row(dialog, "work")
        self.assertTrue(row["can_rename"])
        self.assertFalse(row["can_delete"])
        self.assertIn("startup profile", row["reason"])
        self.assertNotIn("renam", row["reason"])
        buttons = (
            f"[...document.querySelectorAll('[data-profile=\"{row['id']}\"] button')]"
            ".filter(b => !b.disabled).map(b => b.dataset.action)"
        )
        self.wait_for(lambda: "rename_form" in self.value(dialog, buttons))
        self.assertNotIn("archive", self.value(dialog, buttons))
        self.profile_click(dialog, "work", "rename_form")
        self.value(
            dialog, "document.getElementById('rename-name').value = 'Office'; true"
        )
        self.click(dialog, "review-rename")
        self.wait_for(lambda: dialog.state["review"] is not None)
        self.click(dialog, "confirm-review")
        self.wait_for(lambda: "Office" in self.manager.list_profiles())
        self.assertNotIn("work", self.manager.list_profiles())
        self.assertEqual(dialog.state["error"], "")
        self.assertIn("Renamed work to Office", dialog.state["notice"])
        for saved in (self.config, Config()):
            self.assertEqual(saved.default_profile, "Office")
        # The page says so: its Startup badge and the startup choice.
        self.assertTrue(self.profile_row(dialog, "Office")["default"])
        self.wait_for(
            lambda: (
                self.value(dialog, "document.getElementById('default_profile').value")
                == "Office"
            )
        )
        # A setting saved afterwards keeps it, and saying nothing went wrong.
        self.choose(dialog, "devtools_side", "bottom")
        self.wait_for(lambda: self.config.get("devtools_side") == "bottom")
        self.assertEqual(dialog.state["error"], "")
        self.assertEqual(Config().default_profile, "Office")
        # Deleting it is still refused, by its button and by a command.
        office = self.profile_row(dialog, "Office")
        self.assertFalse(office["can_delete"])
        self.native_command(dialog, "archive", profile=office["id"])
        self.assertIn("startup profile", dialog.state["error"])
        self.assertIsNone(dialog.state["review"])
        # So is a delete reviewed before the profile became the startup one.
        self.assertTrue(self.manager.create_profile("Spare"))
        dialog.refresh()
        self.native_command(
            dialog, "archive", profile=self.profile_row(dialog, "Spare")["id"]
        )
        review = dialog.state["review"]["id"]
        self.choose(dialog, "default_profile", "Spare")
        self.wait_for(lambda: self.config.default_profile == "Spare")
        self.native_command(dialog, "confirm", review=review)
        self.assertIn("startup profile", dialog.state["error"])
        self.assertIn("Spare", self.manager.list_profiles())
        self.choose(dialog, "default_profile", "Office")
        self.wait_for(lambda: self.config.default_profile == "Office")
        self.assertIn("Office", self.manager.list_profiles())
        # The next start, without a profile chosen, opens it.
        second = BrowserWindow()
        self.windows.append(second)
        self.assertEqual(second.profile_manager.current_profile_name, "Office")

    def test_malformed_commands_do_not_write_or_create_profiles(self):
        _, dialog = self.loaded()
        before = self.config.config_file.read_bytes()
        common = {"context": dialog.state["context"], "sequence": 1}
        for sequence, command in enumerate(
            (
                {**common, "action": "create", "name": "Never", "extra": True},
                {
                    **common,
                    "action": "edit",
                    "key": "unknown",
                    "value": True,
                    "version": 1,
                },
                {
                    **common,
                    "action": "edit",
                    "key": "dark_mode",
                    "value": "true",
                    "version": 1,
                },
                {**common, "action": "create", "name": "../outside"},
                {**common, "action": ["save"]},
                {**common, "context": -1, "action": "create", "name": "Never"},
            ),
            1,
        ):
            command["sequence"] = sequence
            dialog._on_command(command)
        self.assertEqual(self.config.config_file.read_bytes(), before)
        self.assertNotIn("Never", self.manager.list_profiles())
        self.assertEqual(dialog.state["preferences"]["dark_mode"], False)

    def test_reload_keeps_preferences_drops_review_and_rejects_old_document(self):
        _, dialog = self.loaded(section="profile")
        dialog.set_preference("home_page", "https://draft.example.test/")
        self.native_command(
            dialog, "archive", profile=self.profile_row(dialog, "work")["id"]
        )
        self.assertIsNotNone(dialog.state["review"])
        generation = dialog.surface.generation
        context = dialog.state["context"]
        dialog.surface._failed()
        dialog.surface.reload()
        self.wait_for(lambda: dialog.surface.ready)
        self.wait_for(
            lambda: self.value(
                dialog,
                "document.getElementById('home_page').value === 'https://draft.example.test/'",
            )
        )
        self.assertIsNone(dialog.state["review"])
        dialog.surface._dispatch(
            json.dumps(
                {
                    "generation": generation,
                    "context": context,
                    "sequence": 100,
                    "action": "create",
                    "name": "Never",
                }
            )
        )
        self.assertNotIn("Never", self.manager.list_profiles())
        self.assertEqual(self.config.get("home_page"), "about:blank")

    def test_private_transition_preserves_global_draft_with_clear_scope_notice(self):
        window, dialog = self.loaded()
        self.input(dialog, "home_page", "https://draft.example.test/")
        window._switch_to_profile("search")
        self.assertIs(dialog.surface.stack.currentWidget(), dialog.surface.fallback)
        self.wait_for(
            lambda: self.value(dialog, "!document.getElementById('private').hidden")
        )
        self.assertEqual(
            dialog.state["preferences"]["home_page"], "https://draft.example.test/"
        )
        self.assertEqual(self.config.get("home_page"), "about:blank")

    def test_window_shutdown_disposes_dialog_page_and_keeps_the_shared_profile(self):
        window, dialog = self.loaded()
        page, profile = dialog.surface.page, dialog.surface.profile
        window.close()
        self.assertIsNone(window.settings_dialog)
        self.assertTrue(sip.isdeleted(page))
        # Steed's pages share one profile until Steed quits.
        self.assertFalse(sip.isdeleted(profile))
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)

    def test_cancelling_yolo_shows_the_mode_that_is_set(self):
        # Settings → Agents → YOLO → Cancel left the menu reading YOLO, with
        # "Nothing asks…" under it: only a reload showed it wasn't saved.
        from browser.agents.access import access_levels

        window, dialog = self.loaded(section="agents")
        menu = "document.getElementById('agent_mode')"
        self.wait_for(lambda: self.value(dialog, menu + ".value") == "public")
        with patch.object(window, "_confirm_yolo", return_value=None) as asked:
            # As a person picks it: the menu keeps the keyboard afterwards.
            self.value(
                dialog,
                f"(() => {{ const f = {menu}; f.focus(); f.value = 'yolo';"
                " f.dispatchEvent(new Event('change')); return true; })()",
            )
            self.wait_for(lambda: asked.called)
        self.assertEqual(access_levels.agent_mode(window.config), "public")
        self.wait_for(lambda: self.value(dialog, menu + ".value") == "public")
        # (On its control: Steed's pages show their own, controls.js.)
        self.assertTrue(self.value(dialog, has_keyboard(menu)))
        self.assertEqual(
            self.value(
                dialog, "document.getElementById('agent_mode_help').textContent"
            ),
            access_levels.MODES["public"][1],
        )
        # Agreeing turns it on, and the menu says so.
        with patch.object(window, "_confirm_yolo", return_value="on"):
            self.choose(dialog, "agent_mode", "yolo")
            self.wait_for(lambda: access_levels.agent_mode(window.config) == "yolo")
        self.wait_for(lambda: self.value(dialog, menu + ".value") == "yolo")
        window.set_agent_mode("public")
