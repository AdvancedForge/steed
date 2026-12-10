"""Personality (browser/look/personality.py): Calm ↔ Bold and Dense ↔ Airy set
several of Steed's looks at once, live, with one undo; every value stays
its own setting, and the middle is Steed's own look."""

import unittest

from settings import test_html_settings as fixtures

from browser.look import personality
from browser.look.chrome_style import page_colors
from browser.look.contrast import TEXT, contrast, hsl
from browser.look.page_style import DEFAULTS, LUMEN_DEFAULTS, clean_style


class PersonalityTests(unittest.TestCase):
    def test_the_middle_is_steeds_own_look(self):
        self.assertEqual(personality.tokens(50, 50), {})
        self.assertEqual(personality.css(50, 50, {"accent": "#355ed6"}), "")
        card = personality.card(50, 50)
        self.assertEqual(card, {k: LUMEN_DEFAULTS[k] for k in card})
        self.assertEqual(personality.density(50), "comfortable")

    def test_calm_and_bold_and_dense_and_airy_move_the_tokens(self):
        calm, bold = personality.tokens(10, 50), personality.tokens(90, 50)
        # Bold: snappier motion, more of the window behind the glass.
        self.assertLess(
            int(bold["--motion-popover"][:-2]), int(calm["--motion-popover"][:-2])
        )
        self.assertGreater(
            int(bold["--glass-blur"][:-2]), int(calm["--glass-blur"][:-2])
        )
        self.assertLess(float(bold["--popover-scale"]), float(calm["--popover-scale"]))
        self.assertIn("var(--ink)", bold["--line-strong"])  # Lines stronger.
        self.assertIn("transparent", calm["--line-strong"])  # Lines quieter.
        dense, airy = personality.tokens(50, 5), personality.tokens(50, 95)
        self.assertLess(
            int(dense["--radius-card"][:-2]), int(airy["--radius-card"][:-2])
        )
        self.assertEqual(personality.density(5), "compact")
        self.assertEqual(personality.density(95), "airy")
        self.assertLess(
            personality.card(10, 5)["light"], personality.card(90, 5)["light"]
        )
        self.assertLess(
            personality.card(50, 5)["card_margin"],
            personality.card(50, 95)["card_margin"],
        )

    def test_the_accent_is_quieter_or_louder_and_still_reads(self):
        for dark in (False, True):
            for tint in ("#2a6fd6", "#d9772b", "#3f9e55", "#9b5de5"):
                colors = page_colors(tint, dark)
                under = [colors["bg"], colors["surface"]]
                calm, _ = personality.accent(colors["accent"], 15, under)
                bold, text = personality.accent(colors["accent"], 95, under)
                self.assertLess(hsl(calm)[1], hsl(bold)[1] + 1e-9)
                for name, (b, a) in personality.PRESETS.items():
                    css = personality.css(b, a, colors, dark)
                    found = dict(
                        part.split(": ") for part in css.strip()[8:-3].split("; ")
                    )
                    if "--accent-text" in found:
                        for back in under:
                            self.assertGreaterEqual(
                                contrast(found["--accent-text"], back),
                                TEXT,
                                (name, tint),
                            )

    def test_a_style_keeps_its_personality_and_rejects_nonsense(self):
        kept = clean_style(
            {**DEFAULTS, "personality": {"boldness": 80, "airiness": 20}}
        )
        self.assertEqual(kept["personality"], {"boldness": 80, "airiness": 20})
        for wrong in (
            {"boldness": 101, "airiness": 5},
            {"boldness": 5},
            {"loud": 1, "airiness": 2},
        ):
            with self.assertRaises(ValueError):
                clean_style({**DEFAULTS, "personality": wrong})


class PersonalityPageTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.HtmlSettingsTests.setUpClass.__func__)
    tearDownClass = classmethod(fixtures.HtmlSettingsTests.tearDownClass.__func__)
    setUp = fixtures.HtmlSettingsTests.setUp
    tearDown = fixtures.HtmlSettingsTests.tearDown
    wait_for = fixtures.HtmlSettingsTests.wait_for

    def value(self, page, script):
        found = []
        page.surface.page.runJavaScript(script, found.append)
        self.wait_for(lambda: bool(found))
        return found[0]

    def test_a_preset_sets_the_look_at_once_and_one_undo_puts_it_back(self):
        # The design review's magical idea: one control that sets dozens of
        # values, live, with one undo; each value stays changeable.
        from browser.window.browser_window import BrowserWindow

        window = BrowserWindow()
        self.windows.append(window)
        window.resize(1100, 760)
        window.show()
        tab = window._new_tab(url="steed:style", return_tab=True)
        page = tab.workspace_controller
        self.wait_for(lambda: page.surface.ready)
        self.wait_for(lambda: self.value(page, "!!state && !!state.personality"))
        styles = window.profile_manager.registry.page_style
        profile = window.profile_manager.current_profile_name
        before = styles.get(profile)
        self.assertEqual(window.layout_preferences.density, "comfortable")
        self.value(
            page, "document.querySelector('[data-preset=minimal]').click(); true"
        )
        boldness, airiness = personality.PRESETS["minimal"]
        self.wait_for(
            lambda: (
                styles.get(profile)["personality"]
                == {"boldness": boldness, "airiness": airiness}
            )
        )
        look = styles.get(profile)
        for key, value in personality.card(boldness, airiness).items():
            self.assertEqual({**LUMEN_DEFAULTS, **look["lumen"]}[key], value, key)
        # The density too (Settings → View's), and the tokens on every page.
        self.wait_for(lambda: window.layout_preferences.density == "compact")
        css = styles.css(profile)
        for name in (
            "--motion-popover",
            "--glass-fill",
            "--radius-card",
            "--line-strong",
        ):
            self.assertIn(name, css)
        self.wait_for(
            lambda: (
                self.value(
                    page,
                    "getComputedStyle(document.documentElement).getPropertyValue('--radius-card').trim()",
                )
                == personality.tokens(boldness, airiness)["--radius-card"]
            )
        )
        # Each stays its own setting: Style's light slider shows the new value.
        self.wait_for(
            lambda: (
                self.value(page, "document.getElementById('lumen-light').value")
                == str(personality.card(boldness, airiness)["light"])
            )
        )
        self.assertEqual(
            self.value(
                page,
                "document.querySelector('[data-preset=minimal]').getAttribute('aria-pressed')",
            ),
            "true",
        )
        # Then Bold (a second move): one Undo still goes back to before both.
        self.value(page, "document.querySelector('[data-preset=bold]').click(); true")
        self.wait_for(
            lambda: (
                styles.get(profile)["personality"].get("boldness")
                == personality.PRESETS["bold"][0]
            )
        )
        self.wait_for(
            lambda: (
                not self.value(
                    page, "document.getElementById('personality-undo').hidden"
                )
            )
        )
        self.value(page, "document.getElementById('personality-undo').click(); true")
        self.wait_for(lambda: styles.get(profile) == before)
        self.wait_for(lambda: window.layout_preferences.density == "comfortable")
        self.assertNotIn("--motion-popover", styles.css(profile))
        self.wait_for(
            lambda: self.value(
                page, "document.getElementById('personality-undo').hidden"
            )
        )


if __name__ == "__main__":
    unittest.main()
