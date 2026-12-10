"""Maintained page routing, shared CSS, hidden bars and active-tab progress."""

import json
import unittest
from unittest.mock import patch

from agents.tasks import test_task_profiles as task_fixtures
from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMessageBox
from settings import test_html_settings as fixtures

from browser.look.page_style import DEFAULTS
from browser.newtab.start_pages import image_data
from browser.window.browser_window import BrowserWindow


class HtmlPageTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.HtmlSettingsTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.HtmlSettingsTests.tearDownClass.__func__)
    setUp = fixtures.HtmlSettingsTests.setUp
    tearDown = fixtures.HtmlSettingsTests.tearDown
    wait_for = fixtures.HtmlSettingsTests.wait_for
    value = fixtures.HtmlSettingsTests.value
    click = fixtures.HtmlSettingsTests.click
    command = task_fixtures.TaskProfileTests.command

    def loaded(self, name="style"):
        window = BrowserWindow()
        self.windows.append(window)
        window.show()
        tab = window._new_tab(url="steed:" + name, return_tab=True)
        controller = tab.workspace_controller
        self.wait_for(lambda: controller.surface.ready)
        self.wait_for(lambda: self.value(controller, "!!state"))
        return window, tab, controller

    def test_save_changes_stays_put_when_unsaved_changes_appears(self):
        # "Unsaved changes" grew the bar at the foot, so Save changes moved
        # up under the pointer and the first click missed (power, round 9).
        window, _, controller = self.loaded()
        # Only your own CSS can be unsaved now (the rest saves at once).
        where = (
            "(r => [r.x, r.y - $('css').getBoundingClientRect().y, r.width])"
            "($('save').getBoundingClientRect())"
        )
        edit = "$('css').value = %r; $('css').dispatchEvent(new Event('input')); true"
        self.wait_for(lambda: self.value(controller, "$('dirty').hidden") is True)
        before = self.value(controller, where)
        self.value(controller, edit % ":root { --muted: #777777; }")
        self.wait_for(lambda: self.value(controller, "$('dirty').hidden") is False)
        self.assertEqual(self.value(controller, where), before)
        self.value(controller, edit % "")
        self.wait_for(lambda: self.value(controller, "$('dirty').hidden") is True)
        self.assertEqual(self.value(controller, where), before)

    def test_the_browser_can_be_neutral_grey_whatever_the_photo(self):
        # Dark was "very brown" (the desert photo's colour) with no neutral
        # choice (power, round 9): Style offers neutral greys beside Theme.
        window, _, controller = self.loaded()
        pages = window.profile_manager.registry.start_pages
        photo = {"color": "#8a5a3c", "path": "/nonexistent/photo.jpg"}
        with patch.object(pages.photos, "current", return_value=photo):
            controller.styles.set_dark(True)
            window._apply_dark_mode()
            self.assertNotEqual(window.address_bar.colors["toolbar"], "#1e1e1e")
            self.wait_for(
                lambda: self.value(controller, "$('colours').value") == "photo"
            )
            self.value(
                controller,
                "$('colours').value = 'neutral';"
                " $('colours').dispatchEvent(new Event('change')); true",
            )
            self.wait_for(lambda: not pages.state("global")["settings"]["match_theme"])
            self.assertEqual(window.address_bar.colors["toolbar"], "#1e1e1e")
            self.assertIn("Neutral greys", controller.notice)
            # The other way, and the New Tab's own choice shows here too.
            pages.set_from_page("global", [("match_theme", "1")])
            self.wait_for(
                lambda: self.value(controller, "$('colours').value") == "photo"
            )
            self.assertNotEqual(window.address_bar.colors["toolbar"], "#1e1e1e")

    def test_your_css_says_saved_beside_save_css_and_unsaved_after_a_change(self):
        # One status for your CSS, in its card: "Saved" beside Save CSS for a
        # moment, then "Your CSS isn't saved yet" after a new change, with
        # Save CSS staying where it is (power, rounds 9 and 10; design
        # reviews, 2026-12-02: the bar at the foot is gone).
        window, _, controller = self.loaded()
        self.value(controller, "$('advanced-colours').open = true; true")
        where = (
            "(r => [r.x, r.y - $('css').getBoundingClientRect().y, r.width])"
            "($('save').getBoundingClientRect())"
        )
        self.wait_for(lambda: self.value(controller, "$('dirty').hidden") is True)
        before = self.value(controller, where)
        self.value(
            controller,
            "$('css').value = '.x { color: red; }';"
            " $('css').dispatchEvent(new Event('input')); true",
        )
        self.wait_for(lambda: self.value(controller, "$('dirty').hidden") is False)
        self.assertEqual(self.value(controller, where), before)
        self.assertTrue(
            self.value(controller, "$('dirty').closest('.css-actions') !== null")
        )
        self.click(controller, "save")
        tick = "!!$('css-status').querySelector('.steed-saved')"
        self.wait_for(lambda: self.value(controller, tick))
        self.assertTrue(self.value(controller, "$('dirty').hidden"))
        self.assertEqual(self.value(controller, where), before)

    def test_your_own_accent_reaches_the_hover_of_accent_buttons(self):
        # ":root { --accent: #ff7a1a; }" made Save changes orange, but blue
        # again under the pointer (power, round 10): the hover follows it.
        window, _, controller = self.loaded()
        styles = controller.styles
        styles.save(
            "global", {**styles.get("global"), "css": ":root { --accent: #ff7a1a; }"}
        )
        hover = "getComputedStyle(document.documentElement).getPropertyValue('--accent-hover').trim()"
        self.wait_for(lambda: self.value(controller, hover) == "#ff7a1a")
        # Your own hover (or text colour) stays yours.
        from browser.look.page_style import with_own_css

        mine = (
            ":root { --accent: #ff7a1a; --accent-hover: #cc5500; --on-accent: #000; }"
        )
        self.assertEqual(with_own_css(mine), mine)
        self.assertEqual(with_own_css(""), "")

    def test_the_colour_swatches_show_the_colours_in_use(self):
        # Navy and blue defaults showed over the brown theme the New Tab
        # photo gave the pages (power, round 9): each swatch shows what the
        # pages wear.
        from browser.look.page_style import palette

        window, _, controller = self.loaded()
        styles = controller.styles
        pages = window.profile_manager.registry.start_pages
        dark = styles.dark("global")
        with patch.object(pages, "theme_tint", return_value="#8a5a3c"):
            in_use = styles.base_palette("global", dark)
            controller.publish()
            self.wait_for(
                lambda: (
                    self.value(controller, "$('color-bg') && $('color-bg').value")
                    == in_use["bg"]
                )
            )
        self.assertNotEqual(in_use["bg"], palette(dark)["bg"])
        self.assertEqual(
            self.value(controller, "$('color-surface').value"), in_use["surface"]
        )

    def test_opening_style_from_new_tabs_menu_is_not_a_load_error(self):
        # Design review (pass 1): New Tab's ☰ → Style showed Style with an
        # "Error loading page" toast over it, nothing broken. Steed refuses
        # a link to one of its own pages and shows the page in place; the
        # engine reports that refused load as failed, which is not an error
        # to report. (A link made in the page: New Tab's own ☰ went in
        # round 14, but any steed:// link from a page takes this path.)
        window = BrowserWindow()
        self.windows.append(window)
        window.show()
        tab = window._new_tab(return_tab=True)
        found = []

        def look():
            tab.page().runJavaScript(
                "!!document.querySelector('.search')", found.append
            )
            return bool(found and found[-1])

        self.wait_for(look)
        messages, finished = [], []
        window.status_bar.messageChanged.connect(messages.append)
        tab.loadFinished.connect(finished.append)
        tab.page().runJavaScript(
            "const link = document.createElement('a');"
            " link.href = 'steed://style/'; document.body.append(link); link.click()"
        )
        self.wait_for(lambda: tab.workspace_name == "style" and finished)
        controller = tab.workspace_controller
        self.wait_for(lambda: controller.surface.ready)
        self.assertIn(False, finished)  # The refused load, as the engine says.
        self.assertNotIn("Error loading page", messages)
        self.assertNotEqual(window.status_bar.currentMessage(), "Error loading page")

    def test_style_page_sets_tab_and_toolbar_style_for_every_window(self):
        from browser.look.layout_preferences import preferences_from_config

        window, _, controller = self.loaded("style")
        other = BrowserWindow()
        self.windows.append(other)
        self.wait_for(
            lambda: self.value(controller, "!!document.getElementById('tab-position')")
        )
        self.assertEqual(self.value(controller, "$('tab-position').value"), "top")
        self.assertTrue(self.value(controller, "$('tab-vertical_width').disabled"))
        self.value(
            controller,
            """$('tab-position').value = 'left';
            $('tab-position').dispatchEvent(new Event('input'));
            $('tab-style').value = 'pill'; $('tab-vertical_width').value = '300';
            $('tab-tab_count').checked = true; $('layout-density').value = 'compact';
            $('save').click(); true""",
        )
        # The page's one Save changes sets them; there is no second button.
        self.assertTrue(
            self.value(controller, "!document.getElementById('save-layout')")
        )
        self.wait_for(
            lambda: preferences_from_config(window.config).tabs["position"] == "left"
        )
        saved = preferences_from_config(window.config)
        self.assertEqual(saved.tabs["style"], "pill")
        self.assertEqual(saved.tabs["vertical_width"], 300)
        self.assertIs(saved.tabs["tab_count"], True)
        self.assertEqual(saved.density, "compact")
        for each in (window, other):
            self.wait_for(lambda each=each: each.tab_bar.vertical)
            self.assertEqual(each.tab_bar.width(), 300)
        self.wait_for(lambda: "every window" in controller.notice)
        # Other appearance settings were not touched.
        self.assertEqual(
            window.profile_manager.registry.page_style.get(
                window.profile_manager.current_profile_name
            ),
            controller.base,
        )
        # Steed's defaults save at once; the Undo in its toast puts yours back.
        self.value(controller, "$('reset').click(); true")
        self.assertEqual(self.value(controller, "$('tab-position').value"), "top")
        self.wait_for(
            lambda: preferences_from_config(window.config).tabs["position"] == "top"
        )
        self.value(
            controller, "document.querySelector('.steed-toast-action').click(); true"
        )
        self.wait_for(
            lambda: preferences_from_config(window.config).tabs["position"] == "left"
        )
        self.wait_for(
            lambda: self.value(controller, "$('tab-position').value") == "left"
        )

    def test_apply_style_says_applied_where_you_pressed_it(self):
        # Scrolled down to your own CSS, Save changes changed the colours
        # after a pause, and its "Saved" showed at the top of the page, out
        # of sight: it is said beside Save CSS, in the CSS card.
        window, _, controller = self.loaded("style")
        self.wait_for(lambda: self.value(controller, "!!state"))
        self.value(
            controller,
            "$('advanced-colours').open = true;"
            " $('css').value = ':root { --accent: #2ec4b6; }';"
            " $('css').scrollIntoView(); $('save').click(); true",
        )
        tick = "$('css-status').querySelector('.steed-saved')"
        self.wait_for(lambda: self.value(controller, f"!!{tick}"))
        self.assertEqual(self.value(controller, f"{tick}.dataset.words"), "Saved")
        self.assertIn(
            "#2ec4b6",
            window.profile_manager.registry.page_style.css(
                window.profile_manager.current_profile_name
            ),
        )

    def test_a_colour_your_css_sets_shows_what_is_in_effect(self):
        # Custom CSS turned the accent orange, and the Accent swatch on the
        # same page stayed blue. A colour your CSS sets shows that colour, and
        # says your CSS set it.
        window, _, controller = self.loaded("style")
        self.wait_for(lambda: self.value(controller, "!!$('color-accent')"))
        before = self.value(controller, "$('color-accent').value")
        self.assertNotEqual(before, "#ff7a1a")
        self.assertFalse(
            self.value(controller, "!!document.querySelector('.from-css')")
        )
        self.value(
            controller,
            "$('advanced-colours').open = true;"
            " $('css').value = ':root { --accent: #ff7a1a; }'; $('save').click(); true",
        )
        self.wait_for(
            lambda: self.value(controller, "$('color-accent').value") == "#ff7a1a"
        )
        note = self.value(
            controller,
            "$('color-accent').parentElement.querySelector('.from-css')"
            "?.textContent || ''",
        )
        self.assertIn("Set by your CSS", note)
        # Colours your CSS leaves alone keep theirs, without a note.
        self.assertFalse(
            self.value(
                controller, "!!$('color-bg').parentElement.querySelector('.from-css')"
            )
        )
        # Taken out of your CSS, the swatch shows the theme's colour again.
        self.value(controller, "$('css').value = ''; $('save').click(); true")
        self.wait_for(
            lambda: self.value(controller, "$('color-accent').value") == before
        )

    def test_style_has_no_bar_at_its_foot_and_says_saved_beside_each_setting(self):
        # Design reviews (2026-12-02): Save CSS and Undo CSS changes were the
        # most prominent buttons, at the foot, though they only covered your
        # CSS; the rest saves as you change it. No bar: each setting says
        # "Saved" beside itself for a moment, and Save CSS is in its card.
        window, _, controller = self.loaded("style")
        self.assertEqual(
            self.value(controller, "document.documentElement.dataset.effects"), "full"
        )
        self.assertFalse(
            self.value(controller, "!!document.querySelector('footer, .apply-bar')")
        )
        self.assertTrue(
            self.value(controller, "$('save').closest('#advanced-colours') !== null")
        )
        self.assertTrue(
            self.value(controller, "$('reload').closest('#advanced-colours') !== null")
        )
        # The page scrolls to the window's bottom: nothing covers a field.
        self.assertTrue(
            self.value(
                controller,
                "Math.abs($('style-scroll').getBoundingClientRect().bottom"
                " - innerHeight) < 2",
            )
        )
        self.value(controller, "$('status_bar').click(); true")
        tick = "$('status_bar').labels[0].querySelector('.steed-saved')"
        self.wait_for(lambda: self.value(controller, f"!!{tick}"))
        self.assertIn("Saved", self.value(controller, f"{tick}.title"))
        self.wait_for(lambda: not self.value(controller, f"!!{tick}"))

    def test_steeds_defaults_come_back_with_an_undo(self):
        window, _, controller = self.loaded("style")
        styles = controller.styles
        self.value(controller, "$('menu_bar').click(); true")
        self.wait_for(lambda: styles.get("global")["menu_bar"] is True)
        self.click(controller, "reset")
        self.wait_for(lambda: styles.get("global")["menu_bar"] is False)
        toast = "document.querySelector('.steed-toast')"
        self.wait_for(lambda: self.value(controller, f"!!{toast}"))
        self.assertEqual(
            self.value(
                controller, f"{toast}.querySelector('.steed-toast-text').textContent"
            ),
            "Steed's defaults are back.",
        )
        self.value(
            controller, f"{toast}.querySelector('.steed-toast-action').click(); true"
        )
        self.wait_for(lambda: styles.get("global")["menu_bar"] is True)

    def test_style_advanced_headers_read_as_sections_and_all_profiles_says_what(
        self,
    ):
        window, _, controller = self.loaded("style")
        # Not tiny grey text in an empty box: a heading with a chevron.
        summary = (
            "getComputedStyle(document.querySelector('#advanced-colours > summary'))"
        )
        self.assertGreaterEqual(
            float(self.value(controller, summary + ".fontSize").removesuffix("px")), 15
        )
        self.assertEqual(
            self.value(
                controller,
                "getComputedStyle(document.querySelector('#advanced-colours > "
                "summary'), '::after').content",
            ),
            '""',
        )
        # Which profiles it styles is chosen at the top of the page.
        self.assertEqual(
            self.value(
                controller, "[...$('style_scope').options].map(o => o.textContent)"
            ),
            ["This profile only", "Every profile"],
        )

    def test_layout_is_part_of_style_and_its_buttons_say_what_they_do(self):
        # Appearance was on three pages (Settings → View, Style and Layout),
        # and Apply style / Reload saved / Reset form were unclear when dark
        # mode had applied at once (round 8, everyday). Layout is folded into
        # Style; Settings → View keeps its switches and one link to Style.
        from browser.surfaces.management_pages import PAGES

        self.assertNotIn("layout", PAGES)
        window, tab, controller = self.loaded("settings")
        view = self.value(
            controller,
            "[...document.querySelectorAll('[data-panel=view] .link-card button')]"
            ".map(b => b.textContent)",
        )
        self.assertEqual(view, ["Open Style"])
        style = window._new_tab(url="steed:layout", return_tab=True)
        self.assertEqual(style.workspace_name, "style")
        self.assertEqual(window.address_bar.address_input.text(), "steed:style")
        page = style.workspace_controller
        self.wait_for(lambda: page.surface.ready)
        # Opened at its Layout section, with the address bar's buttons.
        self.wait_for(
            lambda: self.value(
                page,
                "Math.abs($('layout-section').getBoundingClientRect().top) < 40",
            )
        )
        self.assertGreater(self.value(page, "$('toolbar-list').children.length"), 10)
        self.assertEqual(
            self.value(
                page,
                "[...document.querySelectorAll('.css-actions button')]"
                ".map(b => b.textContent)",
            ),
            ["Undo CSS changes", "Save CSS"],
        )
        self.assertEqual(
            self.value(page, "$('reset').textContent"), "Put back Steed's defaults"
        )
        # Your CSS says it is unsaved until Save CSS; the rest saves at once.
        self.assertTrue(self.value(page, "$('dirty').hidden"))
        self.value(page, "$('show-home').click(); true")
        self.assertTrue(self.value(page, "$('dirty').hidden"))
        self.value(
            page, "$('css').value = 'b{}'; $('css').dispatchEvent(new Event('input'))"
        )
        self.assertFalse(self.value(page, "$('dirty').hidden"))

    def test_style_saves_as_you_change_it_and_your_css_with_save_css(self):
        # Power review, rounds 11 and 12: Style needed Save changes while
        # the rest of Settings saves at once ("It's easy to leave Style
        # thinking your changes stuck"). Colours, the accent, bars and the
        # rest save as you change them; your own CSS waits for Save CSS and
        # says so, a change elsewhere leaving it unsaved.
        window, _, controller = self.loaded()
        styles = controller.styles

        def change(script):
            self.value(controller, script + "; true")

        change("$('menu_bar').click()")
        self.wait_for(lambda: styles.get("global")["menu_bar"] is True)
        self.wait_for(lambda: controller.notice == "Saved for this profile.")
        self.assertTrue(self.value(controller, "$('dirty').hidden"))
        # The accent swatch, as the colour picker leaves it.
        change(
            "$('advanced-colours').open = true; $('color-accent').value = '#aa3366';"
            " $('color-accent').dispatchEvent(new Event('input'));"
            " $('color-accent').dispatchEvent(new Event('change'))"
        )
        self.wait_for(lambda: styles.get("global")["colors"].get("accent") == "#aa3366")
        # Your CSS waits, through other changes, and says so.
        change(
            "$('css').value = ':root { --muted: #777777; }';"
            " $('css').dispatchEvent(new Event('input'))"
        )
        self.assertFalse(self.value(controller, "$('dirty').hidden"))
        self.assertIn("CSS", self.value(controller, "$('dirty').textContent"))
        change("$('status_bar').click()")
        self.wait_for(lambda: styles.get("global")["status_bar"] is True)
        self.assertEqual(styles.get("global")["css"], "")
        self.assertFalse(self.value(controller, "$('dirty').hidden"))
        self.click(controller, "save")
        self.wait_for(
            lambda: styles.get("global")["css"] == ":root { --muted: #777777; }"
        )
        self.wait_for(lambda: self.value(controller, "$('dirty').hidden"))
        # Steed's defaults: at once, your CSS kept.
        self.click(controller, "reset")
        self.wait_for(lambda: styles.get("global")["menu_bar"] is False)
        self.assertEqual(styles.get("global")["colors"], {})
        self.assertEqual(styles.get("global")["css"], ":root { --muted: #777777; }")

    def test_style_says_which_profiles_it_styles(self):
        # "Whether my Style page accent CSS applies to every profile" (round
        # 8, power): it names the profile. Since the design reviews
        # (2026-12-02) the choice is at the top, beside a one-line intro (it
        # was a box at the foot under three paragraphs), in Settings' words.
        window, _, controller = self.loaded("style")
        scope = "$('style_scope').title"
        self.wait_for(lambda: "Global" in self.value(controller, scope))
        self.assertEqual(
            self.value(controller, scope),
            "This profile only: Global, the one Steed comes with.",
        )
        self.assertEqual(self.value(controller, "$('style_scope').value"), "this")
        # One line under the title, the scope beside it, above everything.
        header = "document.querySelector('.style-shell header')"
        self.assertEqual(
            self.value(controller, f"{header}.querySelectorAll('p').length"), 1
        )
        self.assertTrue(
            self.value(
                controller,
                f"{header}.contains(window.steedControls.controlOf($('style_scope')))",
            )
        )
        self.assertTrue(
            self.value(
                controller,
                "(() => { const p = document.querySelector('.intro');"
                " return p.getBoundingClientRect().height"
                " < 2 * parseFloat(getComputedStyle(p).lineHeight); })()",
            )
        )
        self.assertFalse(self.value(controller, "!!$('all_profiles')"))
        self.assertIn(
            "in this profile",
            self.value(controller, "document.querySelector('[for=css]').textContent"),
        )
        # Every profile: a change is saved as the style they all share.
        styles = controller.styles
        window.profile_manager.create_profile("work")
        styles.save("work", {**styles.get("work"), "menu_bar": False})
        self.value(
            controller,
            "$('style_scope').value = 'every';"
            " $('style_scope').dispatchEvent(new Event('change'));"
            " $('status_bar').click(); true",
        )
        self.wait_for(lambda: styles.get("work")["status_bar"] is True)
        self.assertTrue(styles.get("global")["status_bar"])

    def test_style_says_which_profiles_each_setting_applies_to(self):
        # Scope was unclear ("every profile" vs "this profile's windows"):
        # each setting has the same quiet badge as Settings' (design reviews,
        # 2026-12-02), and follows Use this style in all my profiles.
        from browser.newtab.start_pages import SCOPE_EVERY, SCOPE_THIS

        window, _, controller = self.loaded("style")
        badge = (
            "(n => n ? [...n.querySelectorAll(':scope > .steed-scope')]"
            ".map(b => b.dataset.words) : null)(%s)"
        )
        label = "document.querySelector('label[for=%s]')"
        dark = "$('dark_mode').closest('.toggle-row').querySelector('strong')"
        self.wait_for(lambda: self.value(controller, badge % dark) == [SCOPE_EVERY])
        for node, words in (
            (label % "colours", SCOPE_THIS),
            ("$('glass').labels[0]", SCOPE_THIS),
            ("$('lumen-card_radius').labels[0]", SCOPE_THIS),
            (label % "tab-position", SCOPE_EVERY),
            ("$('toolbar-heading')", SCOPE_EVERY),
            ("document.querySelector('#personality-section h2')", SCOPE_THIS),
        ):
            with self.subTest(node=node):
                self.assertEqual(self.value(controller, badge % node), [words])
        # Every profile, with the box: what follows the page's scope says so.
        self.value(
            controller,
            "$('style_scope').value = 'every';"
            " $('style_scope').dispatchEvent(new Event('change')); true",
        )
        self.wait_for(
            lambda: (
                self.value(controller, badge % "$('glass').labels[0]") == [SCOPE_EVERY]
            )
        )
        # The colours' source stays this profile's own.
        self.assertEqual(
            self.value(controller, badge % (label % "colours")), [SCOPE_THIS]
        )

    def test_each_shared_setting_has_one_name_everywhere(self):
        # Design reviews (2026-12-02): theme and tab position lived in
        # Settings → View, Style, New Tab's panel and Welcome with different
        # labels ("Top" vs "Along the top"). Each has one home; the other
        # place is an exact mirror, in the same words.
        window, tab, style = self.loaded()
        dialog = window._open_settings("view")
        self.wait_for(lambda: dialog.surface.ready)
        self.wait_for(lambda: self.value(dialog, "!!state"))

        def said(host, field):
            return self.value(
                host,
                f"(f => [(f.closest('.toggle-row')?.querySelector('strong')"
                f" || f.labels[0]).textContent.trim(),"
                f" f.tagName === 'SELECT' ? [...f.options].map(o => o.textContent) : []])"
                f"(document.getElementById({json.dumps(field)}))",
            )

        for here, there in (
            ("dark_mode", "dark_mode"),
            ("tab_position", "tab-position"),
            ("density", "layout-density"),
            ("browser_colours", "colours"),
            ("accent_choice", "accent_choice"),
        ):
            with self.subTest(setting=here):
                self.wait_for(lambda h=here, t=there: said(dialog, h) == said(style, t))
        self.assertEqual(said(dialog, "tab_position")[0], "Tab position")
        self.assertEqual(
            said(dialog, "tab_position")[1],
            ["Top", "Bottom", "Left side", "Right side"],
        )
        self.assertEqual(
            said(dialog, "browser_colours"),
            ["Browser colours", ["From the background", "Neutral greys"]],
        )
        # The tab strip's own accent has a name of its own.
        self.assertEqual(
            self.value(
                style, "document.querySelector('label[for=tab-accent]').textContent"
            ),
            "Tab accent",
        )
        # The mirror works both ways: Style's accent is Settings'.
        styles = style.styles
        self.value(
            style,
            "$('accent_choice').value = '#7c3aed';"
            " $('accent_choice').dispatchEvent(new Event('change')); true",
        )
        self.wait_for(lambda: styles.get("global")["chrome"].get("accent") == "#7c3aed")
        self.wait_for(
            lambda: self.value(dialog, "$('accent_choice').value") == "#7c3aed"
        )
        # Liquid glass: the same name, and Welcome's words for it.
        glass = self.value(style, "$('glass').labels[0].textContent")
        self.assertEqual(
            glass, "Liquid glass: see-through bars and panels over the page"
        )
        pages = window.profile_manager.registry.start_pages
        for page in ("newtab", "welcome"):
            self.assertIn("Liquid glass", pages.render("global", page).decode())
        self.assertIn(
            "See-through bars and panels over the page",
            pages.render("global", "welcome").decode(),
        )

    def test_sliders_show_their_value_at_the_end_of_the_track(self):
        # Design reviews (2026-12-02): values hid in the labels ("Page
        # corners 12 px"), and the side tab width, the sidebar's width and the
        # loading bar's height were number fields. Each is a slider with its
        # value at the end of its track.
        window, _, controller = self.loaded("style")
        self.wait_for(lambda: self.value(controller, "!!$('tab-vertical_width')"))
        self.assertEqual(
            self.value(
                controller,
                "document.querySelectorAll('.style-shell input[type=number]').length",
            ),
            0,
        )
        for field, unit in (
            ("lumen-light", "%"),
            ("lumen-card_radius", " px"),
            ("lumen-card_margin", " px"),
            ("lumen-card_shadow", "%"),
            ("tab-vertical_width", " px"),
            ("sidebar-width", " px"),
            ("loading_height", " px"),
        ):
            with self.subTest(field=field):
                node = f"$({json.dumps(field)})"
                out = f"{node}.closest('.slider').querySelector('output')"
                self.assertEqual(self.value(controller, f"{node}.type"), "range")
                self.wait_for(
                    lambda n=node, o=out, u=unit: self.value(
                        controller, f"{o}.textContent === {n}.value + {json.dumps(u)}"
                    )
                )
                # At the end of the track, on its line.
                self.assertTrue(
                    self.value(
                        controller,
                        f"(a => {{ const b = {out}.getBoundingClientRect();"
                        " return b.left >= a.right - 1"
                        " && Math.abs(b.top + b.height / 2 - a.top - a.height / 2) < 8;"
                        f" }})({node}.getBoundingClientRect())",
                    )
                )
        self.value(
            controller,
            "$('lumen-card_radius').value = '20';"
            " $('lumen-card_radius').dispatchEvent(new Event('input')); true",
        )
        self.assertEqual(
            self.value(controller, "$('lumen-card_radius-value').textContent"), "20 px"
        )

    def test_a_live_preview_shows_the_page_look_as_you_set_it(self):
        # Design reviews (2026-12-02): the sliders were "not visibly
        # previewed beside the control". A mini window, pinned as the page
        # scrolls, shows the page card's corners, space, shadow and light.
        window, _, controller = self.loaded("style")
        card = "getComputedStyle(document.querySelector('.mini-card'))"
        stage = "getComputedStyle(document.querySelector('.mini-stage'))"
        self.wait_for(lambda: self.value(controller, "!!state"))
        self.value(
            controller,
            "for (const [key, value] of [['card_radius', 20], ['card_margin', 10],"
            " ['card_shadow', 0], ['light', 0]]) { const n = $('lumen-' + key);"
            " n.value = value; n.dispatchEvent(new Event('input', {bubbles: true})); }"
            " true",
        )
        self.wait_for(lambda: self.value(controller, f"{card}.borderRadius") == "12px")
        self.wait_for(lambda: self.value(controller, f"{stage}.paddingTop") == "6px")
        # No shadow and no light: nothing around the card.
        self.wait_for(
            lambda: "rgba(0, 0, 0, 0)" in self.value(controller, f"{card}.boxShadow")
        )
        # Pinned: still in view at the foot of the page.
        self.value(controller, "$('reset').scrollIntoView({block: 'end'}); true")
        self.assertTrue(
            self.value(
                controller,
                "(r => r.top >= 0 && r.bottom <= innerHeight)"
                "(document.querySelector('.style-preview').getBoundingClientRect())",
            )
        )

    def test_colour_swatches_are_round_and_say_their_name_and_hex(self):
        # Design reviews (2026-12-02): 14 boxed rectangles with no names or
        # hex values; "Theme colors" and "colours" on one page. Round 28 px
        # swatches, the name and hex when you point at one, and one spelling.
        window, _, controller = self.loaded("style")
        self.value(controller, "$('advanced-colours').open = true; true")
        self.wait_for(lambda: self.value(controller, "!!$('color-accent')"))
        shape = self.value(
            controller,
            "[...document.querySelectorAll('.palette-grid input[type=color]')]"
            ".filter(i => i.getClientRects().length).map(i => { const r ="
            " i.getBoundingClientRect(); return [Math.round(r.width),"
            " Math.round(r.height), getComputedStyle(i).borderRadius]; })",
        )
        self.assertGreater(len(shape), 10)
        for width, height, radius in shape:
            self.assertEqual((width, height), (28, 28))
            self.assertGreaterEqual(float(radius.removesuffix("px")), 14)
        accent = self.value(controller, "$('color-accent').value")
        self.assertEqual(
            self.value(controller, "$('color-accent').title"), f"Accent · {accent}"
        )
        self.value(
            controller,
            "$('color-accent').value = '#aa3366';"
            " $('color-accent').dispatchEvent(new Event('input')); true",
        )
        self.assertEqual(
            self.value(controller, "$('color-accent').title"), "Accent · #aa3366"
        )
        # One spelling of colour in what the page says.
        said = self.value(
            controller, "document.querySelector('.style-shell').innerText"
        )
        self.assertNotRegex(said, r"\b[Cc]olors?\b")

    def test_tab_styles_are_pictures_to_choose_from(self):
        # Design reviews (2026-12-02): "Rounded (Chrome-like)" named a
        # competitor; each tab style is a small picture of itself.
        from browser.look.layout_preferences import preferences_from_config

        window, _, controller = self.loaded("style")
        tiles = "[...document.querySelectorAll('.tab-styles [role=radio]')]"
        self.wait_for(lambda: self.value(controller, f"{tiles}.length") == 5)
        self.assertEqual(
            self.value(controller, f"{tiles}.map(t => t.textContent)"),
            ["Rounded", "Pills", "Underline", "Boxed", "Minimal"],
        )
        self.assertTrue(
            self.value(
                controller, f"{tiles}.every(t => t.querySelector('.thumb i.on'))"
            )
        )
        self.assertEqual(
            self.value(
                controller,
                f"{tiles}.filter(t => t.ariaChecked === 'true')"
                ".map(t => t.dataset.value)",
            ),
            ["rounded"],
        )
        self.assertTrue(self.value(controller, "$('tab-style').hidden"))
        self.value(
            controller,
            "document.querySelector('.tab-styles [data-value=pill]').click(); true",
        )
        self.wait_for(
            lambda: preferences_from_config(window.config).tabs["style"] == "pill"
        )
        self.assertNotIn("Chrome", self.value(controller, "document.body.innerText"))

    def test_style_names_the_shortcuts_commands_have_now(self):
        from browser.menus import shortcuts

        window, _, controller = self.loaded("style")
        compact = "document.querySelector('[data-keys=\"Compact mode\"]').textContent"
        self.wait_for(lambda: self.value(controller, compact) == " (Ctrl+Shift+K)")
        shortcuts.change(window, "Compact mode", "")
        controller.publish()
        self.wait_for(lambda: self.value(controller, compact) == "")
        shortcuts.reset(window)

    def test_routes_reuse_workspace_and_keep_canonical_saved_addresses(self):
        window, tab, controller = self.loaded("settings")
        count = len(window.tabs)
        window._new_tab(url="steed://settings/")
        self.assertEqual(len(window.tabs), count)
        self.assertEqual(window.address_bar.address_input.text(), "steed:settings")
        self.assertIs(tab.native_panel, controller.surface)
        self.assertTrue(controller.surface.profile.isOffTheRecord())
        window._save_current_tabs()
        self.assertIn(
            "steed:settings", [s.url for s in window.tab_manager.get_saved_tabs()]
        )
        # The page is drawn over an empty view, and the tab gives its address.
        self.assertEqual(tab.page().url().toString(), "about:blank")
        self.assertEqual(tab.url().toString(), "steed:settings")
        window._navigate_tab_to_url(tab, "steed:style")
        self.assertEqual(tab.workspace_name, "style")
        self.assertIs(controller.surface.parentWidget(), controller)

    def test_style_form_saves_once_syncs_windows_and_preserves_other_data(self):
        window, tab, controller = self.loaded()
        other = BrowserWindow()
        self.windows.append(other)
        other.show()
        other._switch_to_profile("work")
        window.config.set("unrelated", {"keep": True})
        self.value(
            controller,
            "$('accent').value = '#aa3366'; $('css').value = ':root { --muted: rgb(11, 22, 33); }'; $('menu_bar').checked = false; $('status_bar').checked = false; $('style_scope').value = 'every'; true",
        )
        revision = window.config.revision
        self.click(controller, "save")
        self.wait_for(lambda: bool(controller.notice))
        self.assertEqual(window.config.revision, revision + 1)
        self.assertTrue(window.menuBar().isHidden())
        self.assertTrue(other.menuBar().isHidden())
        self.assertTrue(window.status_bar.isHidden())
        self.assertFalse(window.address_bar.menu_btn.isHidden())
        self.assertEqual(window.config.get("unrelated"), {"keep": True})
        self.assertEqual(
            self.value(
                controller,
                "getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()",
            ),
            "#aa3366",
        )
        self.assertEqual(
            self.value(
                controller,
                "getComputedStyle(document.documentElement).getPropertyValue('--muted').trim()",
            ),
            "rgb(11, 22, 33)",
        )
        self.assertEqual(
            [
                a.text()
                for a in window.browser_menu.actions()
                # The zoom row is a sub-menu only in a plain menu.
                if a.menu() and not a.property("steed_zoom")
            ],
            ["Tools", "Profile", "Tabs", "View", "Bookmarks and history", "Agents"],
        )

    def test_css_applies_across_pages_and_custom_html_can_override(self):
        window, tab, controller = self.loaded()
        styles = window.profile_manager.registry.page_style
        styles.save("global", {**DEFAULTS, "css": ":root { --ink: rgb(91, 32, 67); }"})
        settings_tab = window._new_tab(url="steed:settings", return_tab=True)
        settings = settings_tab.workspace_controller
        self.wait_for(lambda: settings.surface.ready)
        self.wait_for(lambda: self.value(settings, "!!state"))
        self.assertEqual(
            self.value(settings, "getComputedStyle(document.body).color"),
            "rgb(91, 32, 67)",
        )
        pages = window.profile_manager.registry.start_pages
        self.assertIn(
            "--ink: rgb(91, 32, 67)", pages.render("global", "newtab").decode()
        )
        pages.configure(
            "global",
            pages.state("global")["settings"],
            "<style>:root { --ink: blue; }</style><h1>Mine</h1>",
        )
        html = pages.render("global", "newtab").decode()
        self.assertLess(html.index("--ink: rgb(91, 32, 67)"), html.index("--ink: blue"))
        self.assertNotIn("qwebchannel", html)

    def test_style_and_profiles_say_it_plainly(self):
        window, _, style = self.loaded("style")
        self.wait_for(lambda: self.value(style, "!!$('tabs-section')"))
        self.assertIn(
            "Where the tabs go, and how the tabs, the toolbar and the browser's "
            "text look.",
            self.value(style, "$('tabs-section').textContent"),
        )
        settings = window._new_tab(url="steed:settings", return_tab=True)
        settings = settings.workspace_controller
        self.wait_for(lambda: settings.surface.ready)
        self.wait_for(lambda: self.value(settings, "!!state"))
        profiles = self.value(
            settings, "document.querySelector('[data-panel=profile]').textContent"
        )
        self.assertIn("New profile", profiles)
        self.assertNotIn("space", profiles)
        # Sharing Global's sign-ins says what it copies, and what never.
        privacy = self.value(
            settings, "document.querySelector('[data-panel=privacy]').textContent"
        )
        self.assertIn("copies the cookies that keep you signed in", privacy)
        self.assertIn("never passwords", privacy)
        # Your own CSS says plainly that websites aren't what it styles, and
        # where their styles go.
        self.assertIn(
            "Not for websites", self.value(style, "$('css-scope').textContent")
        )
        before = len(window.tabs)
        self.value(
            style, "document.querySelector('[data-open=userscripts]').click(); true"
        )
        self.wait_for(lambda: len(window.tabs) == before + 1)
        self.wait_for(
            lambda: (
                window.tabs[window.current_tab_index].workspace_name == "userscripts"
            )
        )

    def test_own_css_wins_in_dark_mode_too(self):
        # A reviewer's `:root { --accent: … }` changed nothing in dark mode:
        # Steed's dark palette and the browser's colours used
        # :root[data-theme="dark"], which outranks :root.
        window, _, style = self.loaded("style")
        styles = window.profile_manager.registry.page_style
        styles.set_dark(True)
        styles.save(
            "global", {**styles.get("global"), "css": ":root { --accent: #e86f51; }"}
        )
        # Settings opened on its own: a tab of its own, beside Style's.
        settings_tab = window._new_tab(url="steed:settings", return_tab=True)
        settings = settings_tab.workspace_controller
        self.wait_for(lambda: settings.surface.ready)
        self.wait_for(lambda: self.value(settings, "!!state"))
        accent = (
            "getComputedStyle(document.documentElement)"
            ".getPropertyValue('--accent').trim()"
        )
        for page in (settings, style):
            self.assertEqual(
                self.value(page, "document.documentElement.dataset.theme"), "dark"
            )
            self.wait_for(lambda page=page: self.value(page, accent) == "#e86f51")

    def test_newtab_background_covers_viewport_and_menu_survives_minimal(self):
        window, _, controller = self.loaded()
        path = self.config.config_dir / "background.png"
        image = QImage(60, 40, QImage.Format.Format_RGB32)
        image.fill(0xD6CBAA)
        image.save(str(path))
        pages = window.profile_manager.registry.start_pages
        pages.configure(
            "global",
            {
                "modules": ["image", "search"],
                "image": image_data(path),
                "minimal": True,
                "layout": "classic",
            },
        )
        tab = window._new_tab(url="steed:newtab", return_tab=True)

        class Probe:
            surface = type("Surface", (), {"page": tab.page()})()

        probe = Probe()
        # Before the page has a body there is nothing to ask (None): keep waiting.
        self.wait_for(
            lambda: (
                self.value(
                    probe,
                    "document.body &&"
                    " getComputedStyle(document.body, '::before').backgroundImage",
                )
                or ""
            ).startswith('url("data:image/png;base64,')
        )
        self.assertEqual(
            self.value(
                probe, "getComputedStyle(document.body, '::before').backgroundSize"
            ),
            "cover",
        )
        self.assertEqual(
            self.value(probe, "getComputedStyle(document.body, '::before').position"),
            "fixed",
        )
        self.assertTrue(
            self.value(
                probe,
                "getComputedStyle(document.body, '::before').backgroundImage.includes('data:image/png;base64,')",
            )
        )
        self.assertEqual(self.value(probe, "document.images.length"), 0)
        # Customize stays in reach on a minimal page (the one corner button;
        # the ☰ menu is the toolbar's).
        self.assertNotEqual(
            self.value(
                probe,
                "getComputedStyle(document.querySelector('.customize-button')).display",
            ),
            "none",
        )
        self.assertNotIn(
            'class="browser-menu"', pages.render("global", "newtab").decode()
        )

    def test_hidden_bars_keep_shortcuts_and_menu_reachable(self):
        window, _, _ = self.loaded()
        window._set_bar("menu_bar", False)
        window._set_bar("status_bar", False)
        window.activateWindow()
        window.address_bar.address_input.setFocus()
        count = len(window.tabs)
        QTest.keyClick(
            window.address_bar.address_input,
            Qt.Key.Key_T,
            Qt.KeyboardModifier.ControlModifier,
        )
        self.wait_for(lambda: len(window.tabs) == count + 1)
        QTest.keyClick(
            window.address_bar.address_input,
            Qt.Key.Key_M,
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
        )
        self.wait_for(lambda: not window.menuBar().isHidden())
        self.assertTrue(window.status_bar.isHidden())

    def test_loading_indicator_tracks_selected_tab_and_clears_on_failure(self):
        window, style_tab, controller = self.loaded()
        first = window._new_tab(url="about:blank", return_tab=True)
        second = window._new_tab(url="about:blank", return_tab=True)
        self.wait_for(lambda: not first.is_loading and not second.is_loading)
        window._on_load_started(first)
        window._on_load_progress(first, 37)
        self.assertTrue(window.loading_indicator.isHidden())
        window._switch_tab(window.tabs.index(first))
        self.assertFalse(window.loading_indicator.isHidden())
        self.assertEqual(window.loading_indicator.value(), 37)
        window._switch_tab(window.tabs.index(second))
        self.assertTrue(window.loading_indicator.isHidden())
        window._switch_tab(window.tabs.index(first))
        window._on_load_finished(first, False)
        self.assertTrue(window.loading_indicator.isHidden())
        value = window.profile_manager.registry.page_style.get("global")
        window.profile_manager.registry.page_style.save(
            "global",
            {
                **value,
                "loading_height": 6,
                "loading_color": "#aa3377",
                "loading_percent": True,
            },
        )
        window._on_load_started(first)
        window._on_load_progress(first, 62)
        self.assertEqual(window.loading_indicator.text(), "62%")
        self.assertTrue(window.loading_indicator.isTextVisible())
        self.assertIn("#aa3377", window.loading_indicator.styleSheet())
        window._switch_tab(window.tabs.index(style_tab))
        self.assertTrue(window.loading_indicator.isHidden())

    def test_profile_specific_chrome_restores_when_switching(self):
        window, _, _ = self.loaded()
        window.profile_manager.create_profile("different")
        # The menu bar is hidden by default; shown here for this profile only.
        window._set_bar("menu_bar", True)
        window._switch_to_profile("different")
        self.assertTrue(window.menuBar().isHidden())
        window._switch_to_profile("global")
        self.assertFalse(window.menuBar().isHidden())

    def test_style_io_error_and_conflict_keep_form_and_saved_preferences(self):
        window, _, controller = self.loaded()
        self.value(controller, "$('css').value = 'body { color: red; }'; true")
        with patch.object(
            window.config, "save_config", side_effect=OSError("disk full")
        ):
            self.click(controller, "save")
            self.wait_for(lambda: bool(controller.error))
        self.assertEqual(controller.styles.get("global"), DEFAULTS)
        self.assertEqual(
            self.value(controller, "$('css').value"), "body { color: red; }"
        )
        controller.styles.save("global", {**DEFAULTS, "theme": "dark"})
        self.click(controller, "save")
        self.wait_for(lambda: "another window" in controller.error)
        self.click(controller, "reload")
        self.wait_for(lambda: controller.base["theme"] == "dark")
        self.wait_for(lambda: self.value(controller, "$('dark_mode').checked") is True)

    def test_light_or_dark_is_one_setting_on_style_and_in_settings(self):
        window, tab, controller = self.loaded()
        styles = controller.styles
        # Settings → View's own switch, mirrored here with the same words.
        self.assertEqual(
            self.value(
                controller,
                "$('dark_mode').closest('.toggle-row').querySelector"
                "('strong').textContent",
            ),
            "Dark appearance",
        )
        # A light of the profile's own, from before, shows as what you see.
        window.config.set("dark_mode", True)
        styles.save("global", {**DEFAULTS, "theme": "light"})
        self.wait_for(lambda: self.value(controller, "$('dark_mode').checked") is False)
        # Settings opened on its own: a tab of its own, beside Style's.
        dialog = window._open_settings("view")
        self.wait_for(lambda: dialog.surface.ready)
        window._switch_tab(window.tabs.index(tab))
        # Dark on the Style page is Dark appearance in Settings, for every
        # profile, and Settings shows it.
        self.value(controller, "$('dark_mode').click(); true")
        self.wait_for(lambda: styles.get("global")["theme"] == "system")
        self.assertTrue(window.config.dark_mode)
        self.wait_for(lambda: dialog.state["preferences"]["dark_mode"] is True)
        self.assertFalse(dialog.state["external_changes"])
        # And the other way: Settings' switch, saved, is the Style page's.
        dialog.set_preference("dark_mode", False)
        dialog.apply()
        self.assertFalse(window.config.dark_mode)
        self.wait_for(lambda: self.value(controller, "$('dark_mode').checked") is False)
        # Style links to Settings → View, where the everyday switches are.
        self.value(
            controller,
            "document.querySelector('[data-open=settings_view]').click(); true",
        )
        self.wait_for(
            lambda: window.tabs[window.current_tab_index].workspace_name == "settings"
        )

    def test_a_page_is_drawn_at_its_size_before_it_is_shown(self):
        from PyQt6.QtWidgets import QStackedLayout

        window = BrowserWindow()
        self.windows.append(window)
        window.resize(1000, 700)
        window.show()
        tab = window._new_tab(url="steed:style", return_tab=True)
        surface = tab.workspace_controller.surface
        loaded = []

        def ready(_generation):
            drawing = surface.view.focusProxy()
            loaded.append(
                (
                    surface.stack.currentWidget() is surface.fallback,
                    surface.view.isVisible(),
                    drawing.size() == surface.view.size(),
                )
            )

        surface.bridge.ready_received.connect(ready)
        # While "Loading…" still shows, the page is already shown under it,
        # drawing at its size. Kept hidden, the engine's drawing widget was
        # Qt's default 100×30 when the page was revealed: the page showed
        # squeezed into that corner, in fragments, before it drew whole.
        self.wait_for(lambda: loaded)
        self.assertEqual(loaded[0], (True, True, True))
        self.wait_for(lambda: surface.stack.currentWidget() is surface.view)
        self.assertTrue(surface.fallback.isHidden())
        # A see-through page (a glass menu) still waits hidden: under its
        # see-through placeholder the engine's first white would show.
        surface.transparent = True
        self.assertEqual(
            surface.stack.stackingMode(), QStackedLayout.StackingMode.StackOne
        )
        surface.transparent = False
        self.assertEqual(
            surface.stack.stackingMode(), QStackedLayout.StackingMode.StackAll
        )

    def test_old_document_commands_and_duplicate_saves_are_rejected(self):
        window, _, controller = self.loaded()
        command = {
            "context": controller.context,
            "sequence": 1,
            "action": "save",
            "values": dict(DEFAULTS),
            "all_profiles": False,
        }
        revision = window.config.revision
        controller.command(command)
        controller.command(command)
        self.assertEqual(window.config.revision, revision + 1)
        old_generation = controller.surface.generation
        controller.surface.reload()
        self.wait_for(lambda: controller.surface.ready)
        controller.surface._dispatch(
            json.dumps({**command, "generation": old_generation})
        )
        self.assertEqual(window.config.revision, revision + 1)

    def test_a_reloaded_or_woken_page_acts_on_its_next_click(self):
        # A Steed page's script counts its commands from 1 again whenever its
        # page starts afresh (Reload, or Memory saver bringing it back), while
        # its controller kept the last one it took and dropped anything at or
        # below it: "Free memory now" did nothing until a second click, and a
        # switch on steed:config flipped after F5 but nothing was saved
        # (power, round 18). Each page with that check acts on the next click.
        from browser.engine import memory_modes

        # What the page's own command() sends, without its "busy" wait.
        send = (
            "bridge.dispatch(JSON.stringify({generation: STEED_GENERATION,"
            " context, sequence: ++sequence, action: 'refresh'})); sequence"
        )
        pages = (
            "memory",
            "config",
            "passwords",
            "userscripts",
            "access",
            "features",
            "apps",
            "style",
            "history",
        )

        def check(name):
            window, tab, controller = self.loaded(name)
            surface = controller.surface

            def clicks(count):
                self.wait_for(lambda: self.value(controller, "!!state"))
                for number in range(1, count + 1):
                    self.assertEqual(self.value(controller, send), number)
                self.wait_for(lambda: controller.sequence == count)

            clicks(3)
            window._reload()  # F5 on its tab.
            self.wait_for(lambda: surface.ready)
            clicks(2)
            window._new_tab(url="about:blank#front", return_tab=True)
            memory_modes.free_now([window])
            self.wait_for(lambda: surface.asleep)
            window._switch_tab(window.tabs.index(tab))
            self.wait_for(lambda: surface.ready and not surface.asleep)
            clicks(1)
            window.close()

        for name in pages:
            with self.subTest(name):
                check(name)

    def test_a_switch_on_steed_config_saves_after_reload_and_wake(self):
        # The walk's case: on steed:config a switch flipped after F5 but
        # nothing was saved (power, round 18).
        from browser.engine import memory_modes

        window, tab, controller = self.loaded("config")
        surface = controller.surface

        def flip(value):
            self.wait_for(lambda: self.value(controller, "!!state"))
            self.value(controller, f"set('tab_previews', {json.dumps(value)}); true")
            self.wait_for(lambda: window.config.get("tab_previews") is value)

        flip(False)
        window._reload()  # F5 on its tab.
        self.wait_for(lambda: surface.ready)
        flip(True)
        flip(False)
        window._new_tab(url="about:blank#front", return_tab=True)
        memory_modes.free_now([window])
        self.wait_for(lambda: surface.asleep)
        window._switch_tab(window.tabs.index(tab))
        self.wait_for(lambda: surface.ready and not surface.asleep)
        flip(True)

    def test_custom_html_cannot_open_browser_menu_native_actions(self):
        window, _, _ = self.loaded()
        pages = window.profile_manager.registry.start_pages
        pages.configure(
            "global", pages.state("global")["settings"], "<h1>Authored page</h1>"
        )
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        self.wait_for(lambda: tab.url().host() == "newtab")
        with patch.object(window._layout_menus["general"], "popup") as popup:
            window._start_page_action(tab, QUrl("steed://action/menu?name=general"))
            popup.assert_not_called()

    def test_internal_workspaces_cannot_be_delegated_during_navigation(self):
        window, tab, _ = self.loaded()
        task = self.command("task.create", objective="Check workspace isolation")
        # Even if the underlying engine still reports the preceding website,
        # the maintained HTML overlay is not a shareable browsing surface.
        with patch.object(tab, "url", return_value=QUrl(self.origin)):
            with self.assertRaisesRegex(ValueError, "internal Steed workspaces"):
                self.service.live_tabs.request(task.task_id, [tab])

    def test_root_style_tab_restores_and_reloads_without_replaying_save(self):
        window, tab, controller = self.loaded()
        self.value(controller, "$('loading_height').value = '6'; true")
        self.click(controller, "save")
        self.wait_for(lambda: bool(controller.notice))
        revision = window.config.revision
        old_generation = controller.surface.generation
        window._reload()
        self.wait_for(
            lambda: (
                controller.surface.ready
                and controller.surface.generation != old_generation
            )
        )
        self.assertEqual(window.config.revision, revision)
        self.assertEqual(self.value(controller, "$('loading_height').value"), "6")
        window.config.set("restore_tabs_on_startup", True)
        window._save_current_tabs()
        # Restore on a fresh start; a second window of an open profile starts empty.
        window.close()
        restored = BrowserWindow()
        self.windows.append(restored)
        self.assertIn("style", [t.workspace_name for t in restored.tabs])

    def test_builtin_start_page_links_open_maintained_tabs(self):
        # With Style open in a tab, Settings from New Tab takes New Tab's place.
        # (A link to it, as New Tab's own ☰ menu had: the toolbar's is the
        # one menu now.)
        window, _, controller = self.loaded()
        tab = window._new_tab(url="steed:newtab", return_tab=True)
        result = []

        def loaded():
            tab.page().runJavaScript(
                "!!document.querySelector('.search')", result.append
            )
            return bool(result and result[-1])

        self.wait_for(loaded)
        tab.page().runJavaScript(
            "const link = document.createElement('a');"
            " link.href = 'steed://settings/'; document.body.append(link); link.click()"
        )
        self.wait_for(lambda: tab.workspace_name == "settings")
        self.assertEqual(window.address_bar.address_input.text(), "steed:settings")

    def test_find_and_zoom_follow_the_visible_page_when_leaving_workspace(self):
        window, tab, controller = self.loaded()
        window._open_find()
        self.assertIs(window.find_bar._page, controller.surface.page)
        window._zoom(1)
        self.assertGreater(controller.surface.page.zoomFactor(), 1)
        self.assertEqual(tab.zoomFactor(), 1)
        window._navigate_tab_to_url(tab, self.origin + "/before-workspace")
        self.assertTrue(controller.disposed)
        self.assertIs(window.find_bar._page, tab.page())
        self.wait_for(lambda: tab.title() == "Task fixture" and not tab.is_loading)
        window._navigate_tab_to_url(tab, "steed:style")
        replacement = tab.workspace_controller
        self.wait_for(lambda: replacement.surface.ready and not tab.is_loading)
        self.assertEqual(replacement.surface.page.zoomFactor(), 1)
        window._go_back()
        self.assertIsNone(tab.workspace_name)
        self.assertTrue(replacement.disposed)
        self.assertIs(window.find_bar._page, tab.page())
        self.wait_for(lambda: tab.url().path() == "/before-workspace")

    def test_closing_browser_preserves_settings_workspace_in_session(self):
        window, _, _ = self.loaded("settings")
        window.config.set("restore_tabs_on_startup", True)
        window.close()
        restored = BrowserWindow()
        self.windows.append(restored)
        self.assertIn("settings", [t.workspace_name for t in restored.tabs])

    def test_native_reset_recovers_hidden_html_without_touching_authored_pages(self):
        window, _, controller = self.loaded()
        pages = window.profile_manager.registry.start_pages
        pages.configure(
            "global", pages.state("global")["settings"], "<h1>My saved page</h1>"
        )
        style = {**DEFAULTS, "css": "body { display: none; }", "menu_bar": False}
        controller.styles.save("global", style)
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.No
        ):
            window._reset_page_style()
        self.assertEqual(controller.styles.get("global"), style)
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
        ):
            window._reset_page_style()
        self.assertEqual(controller.styles.get("global"), DEFAULTS)
        self.assertTrue(window.menuBar().isHidden())  # Hidden by default.
        self.assertEqual(pages.state("global")["html"], "<h1>My saved page</h1>")

    def test_private_style_editor_saves_only_for_this_session(self):
        window, _, _ = self.loaded()
        window._switch_to_profile("search")
        tab = window._new_tab(url="steed:style", return_tab=True)
        controller = tab.workspace_controller
        self.wait_for(lambda: controller.surface.ready)
        self.wait_for(lambda: self.value(controller, "!!state"))
        before = window.config.config_file.read_bytes()
        self.assertTrue(self.value(controller, "$('style_scope').disabled"))
        self.value(controller, "$('menu_bar').checked = true; true")
        self.click(controller, "save")
        self.wait_for(lambda: bool(controller.notice))
        self.assertFalse(window.menuBar().isHidden())
        self.assertEqual(window.config.config_file.read_bytes(), before)
        window._switch_to_profile("global")
        self.assertTrue(window.menuBar().isHidden())

    def test_reentering_agents_address_keeps_its_tab_and_conversation(self):
        window, tab, _ = self.loaded()
        window._navigate_tab_to_url(tab, "steed:agents")
        sidebar = window.agent_sidebar
        count = len(window.tabs)
        window._navigate_tab_to_url(tab, "steed://agents/")
        self.assertIs(window.agent_tab, tab)
        self.assertIs(window.agent_sidebar, sidebar)
        self.assertEqual(len(window.tabs), count)
        self.assertEqual(window.address_bar.address_input.text(), "steed:agents")
