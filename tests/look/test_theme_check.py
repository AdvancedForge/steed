"""A theme an agent proposes is checked in light and dark: what works in one
theme only, or colours that go together and don't, is said plainly, with
what to add; Steed never fills the gaps itself."""

import re
import unittest

from browser.look import theme_check
from browser.look.chrome_style import browser_colors
from browser.look.page_style import palette

# Steed's own palettes, each colour set for its theme.
LIGHT_RULES = (
    ':root[data-theme="light"] { --bg: #eef5f8; --surface: #ffffff; '
    "--soft: #dcebf2; --border: #c3d6e0; --ink: #12303d; --muted: #4a6573; "
    "--accent: #0f6e8c; }"
)
DARK_RULES = (
    ':root[data-theme="dark"] { --bg: #0f1d24; --surface: #16272f; '
    "--soft: #1f3540; --border: #2f4a57; --ink: #e3f1f6; --muted: #9db8c4; "
    "--accent: #6cc4e0; }"
)
DARK_EVERYWHERE = {
    "bg": "#18202b",
    "surface": "#243044",
    "soft": "#2e3b52",
    "border": "#3a4a63",
    "ink": "#f1f5fb",
    "muted": "#b4c0d3",
}


def hexes(text):
    return {found.lower() for found in re.findall(r"#[0-9a-fA-F]{6}", text)}


class ThemeCheckTests(unittest.TestCase):
    def test_steeds_own_colours_and_a_look_for_both_themes_pass(self):
        self.assertEqual(theme_check.notes({"lumen": {"light": 150}}), [])
        self.assertEqual(theme_check.notes({"css": LIGHT_RULES + DARK_RULES}), [])
        # One look for both themes, every colour that goes together set.
        self.assertEqual(theme_check.notes({"colors": DARK_EVERYWHERE}), [])
        # The example agents are given does as they are told (it set a dark
        # page and its text for both themes, and left the light theme's
        # hover light under light text).
        from browser.look.page_style import style_guide

        guide = style_guide()
        self.assertEqual(theme_check.notes(guide["example"]), [])
        self.assertIn("light_and_dark", guide)
        self.assertEqual(set(guide["palettes"]), {"light", "dark"})

    def test_css_for_one_theme_only_is_said_with_what_to_add(self):
        (said,) = theme_check.notes({"css": DARK_RULES})
        self.assertIn("dark theme only", said)
        self.assertIn(':root[data-theme="light"]', said)
        (said,) = theme_check.notes({"css": LIGHT_RULES})
        self.assertIn("light theme only", said)
        self.assertIn(':root[data-theme="dark"]', said)
        # Rules for one theme on any part of a page count too.
        (said,) = theme_check.notes(
            {"css": "[data-theme=dark] .search { background: #000000; }"}
        )
        self.assertIn("dark theme only", said)

    def test_dark_backgrounds_with_steeds_light_text_name_what_to_set(self):
        patch = {"colors": {"bg": "#18202b", "surface": "#243044"}}
        said = theme_check.notes(patch)
        light = [note for note in said if note.startswith("Light theme:")]
        self.assertTrue(light)
        self.assertFalse([note for note in said if note.startswith("Dark theme:")])
        text = " ".join(light)
        self.assertIn("ink #202b40 on bg #18202b", text)
        self.assertIn("4.5:1", text)
        self.assertIn("Set ink, muted too", text)
        # Its cards and its hover don't match the page.
        self.assertIn("soft", text)

    def test_browser_bars_set_dark_without_their_text_are_said(self):
        said = theme_check.notes({"chrome": {"toolbar": "#1a1b26"}})
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith("Light theme:"))
        self.assertIn("browser bars", said[0])
        self.assertIn("Set chrome ink", said[0])

    def test_pinning_light_or_dark_over_the_persons_setting_is_said(self):
        (said,) = theme_check.notes({"theme": "dark"})
        self.assertIn("Settings → View → Dark appearance", said)
        self.assertEqual(theme_check.notes({"theme": "system"}), [])

    def test_steed_never_invents_the_missing_colours(self):
        patch = {
            "colors": {"bg": "#18202b", "accent": "#ffcc00"},
            "chrome": {"toolbar": "#1a1b26"},
            "css": DARK_RULES,
        }
        known = hexes(str(patch)) | {
            color
            for dark in (False, True)
            for color in (
                *palette(dark).values(),
                *browser_colors("#1a1b26", dark).values(),
                *browser_colors(theme_check.LIGHT_TOOLBAR, False).values(),
                *browser_colors(theme_check.DARK_TOOLBAR, True).values(),
            )
            if isinstance(color, str)
        }
        said = " ".join(theme_check.notes(patch))
        self.assertTrue(said)
        self.assertLessEqual(hexes(said), known)

    def test_the_persons_review_reads_them_in_their_language(self):
        said = theme_check.notes({"css": DARK_RULES}, say=str.upper)
        self.assertIn("DARK THEME ONLY", said[0])


if __name__ == "__main__":
    unittest.main()
