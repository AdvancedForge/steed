"""Steed's own words (Errands, Packs, Your pages, Panel apps, Watches, Agent
dashboards) come with a one-line example where people first meet them: their
card in Settings, their menu's tooltip and their page (design reviews)."""

import re
import unittest
from pathlib import Path

from ui import terms

WEB = Path(__file__).resolve().parents[1] / "ui" / "web"


class TermTests(unittest.TestCase):
    def test_every_term_says_what_it_is_with_one_example(self):
        self.assertEqual(
            [name for name, *_ in terms.TERMS.values()],
            [
                "Errands",
                "Packs",
                "Your pages",
                "Panel apps",
                "Watches",
                "Agent dashboards",
            ],
        )
        for key, (_, line, card, picture) in terms.TERMS.items():
            self.assertIn(", like ", line, key)  # An example, said as one.
            self.assertEqual(len(re.findall(r"[.!?](\s|$)", line)), 1, key)
            self.assertIn(" like ", card, key)
            self.assertLessEqual(len(card), 72, key)  # A card's line.
            if key != "errands":  # Errands have no page of their own.
                self.assertTrue(picture, key)

    def test_settings_cards_and_menu_tips_carry_the_example(self):
        from services.start_pages import TOUR
        from ui.menu_layout import AGENT_PLACES, TIPS

        settings = (WEB / "settings.html").read_text(encoding="utf-8")
        for key in ("packs", "pages", "apps", "watches", "panels"):
            name = terms.TERMS[key][0]
            # Each card's name and example, whatever marks them for
            # translation (data-i18n).
            self.assertRegex(
                settings,
                rf"<strong[^>]*>{re.escape(name)}</strong>"
                rf"<small[^>]*>{re.escape(terms.card(key))}</small>",
            )
        self.assertEqual(TIPS["your_pages"], terms.tip("pages"))
        self.assertEqual(TIPS["packs"], terms.tip("packs"))
        self.assertEqual(TIPS["agent_dashboards"], terms.tip("panels"))
        self.assertIn("like a notepad", TIPS["app_panel"])
        self.assertEqual(TIPS["watches"], terms.tip("watches"))
        self.assertIn(terms.tip("watches"), [words for *_, words in AGENT_PLACES])
        self.assertIn("like Watch a price", dict(TOUR)["Hand it errands"])
        apps = (WEB / "apps.html").read_text(encoding="utf-8")
        self.assertIn(terms.line("apps"), apps)

    def test_each_empty_pages_picture_is_one_steed_draws(self):
        dialog = (WEB / "dialog.js").read_text(encoding="utf-8")
        for key in ("packs", "pages", "watches", "panels"):
            self.assertIn(f"  {key}: '<", dialog)


if __name__ == "__main__":
    unittest.main()
