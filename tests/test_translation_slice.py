"""The first translated slice: Steed's menus, its command palette, Settings'
headings and Welcome in Canadian French (browser/locale/fr_CA.po), and
what isn't translated yet in English."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent
from PyQt6.QtGui import QKeySequence
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser import i18n

WEB = Path(__file__).resolve().parents[1] / "ui" / "web"


class CanadianFrenchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.home = patch("pathlib.Path.home", return_value=Path(self.directory.name))
        self.home.start()
        # Steed's own catalog, as Settings → Language → Français (Canada).
        self.assertEqual(i18n.choose("fr-CA"), "fr-CA")
        i18n.use("fr-CA")
        self.windows = []

    def tearDown(self):
        for window in self.windows:
            window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        i18n.use(i18n.ENGLISH)
        self.home.stop()

    def window(self):
        from browser.browser_window import BrowserWindow

        window = BrowserWindow()
        window.resize(1000, 700)
        window.show()
        self.windows.append(window)
        return window

    def wait(self, predicate, timeout=WAIT_SECONDS):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out")

    def js(self, surface, code):
        results = []
        surface.page.runJavaScript(code, results.append)
        self.wait(lambda: bool(results))
        return results[0]

    def test_the_menus_are_in_french_and_keep_their_shortcuts(self):
        from browser import shortcuts
        from ui import commands

        window = self.window()
        self.assertEqual(
            [menu.title() for menu in window._layout_menus.values()],
            [
                "Outils",
                "Profil",
                "Onglets",
                "Affichage",
                "Signets et historique",
                "Agents",
            ],
        )
        names = dict(shortcuts.commands(window))
        self.assertIn("Nouvel onglet", names)
        self.assertNotIn("New tab", names)
        new_tab = names["Nouvel onglet"]
        self.assertEqual(commands.id_of(new_tab), "new_tab")
        self.assertEqual(new_tab.shortcut(), QKeySequence("Ctrl+T"))
        # Sub-menus and their tips, and the ☰ menu, the same.
        tabs = window._layout_menus["tabs"]
        titles = [a.text() for a in tabs.actions() if a.menu() is not None]
        self.assertIn("Autres outils d'onglets", titles)
        everyday = [a.text() for a in window.browser_menu.actions()]
        self.assertIn("Paramètres…", everyday)
        self.assertIn("Quitter Steed", everyday)
        self.assertIn("à côté de la page", window.agent_sidebar_action.statusTip())
        # A shortcut you set is kept by the command, whatever language shows.
        shortcuts.change(window, "Actualiser", "Ctrl+Alt+K")
        self.assertEqual(window.config.get("shortcuts"), {"reload": "Ctrl+Alt+K"})
        # Counted as French counts: 0 and 1 are singular.
        self.assertEqual(
            i18n.fill(
                i18n.trn("{name} ({n} tab)", "{name} ({n} tabs)", 1), name="A", n=1
            ),
            "A (1 onglet)",
        )

    def test_the_palette_is_in_french_and_finds_commands_by_english_names_too(self):
        window = self.window()
        # A popup closes when another window activates: focus settles first.
        window.raise_()
        window.activateWindow()
        deadline = time.monotonic() + 0.5
        while time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        window._open_palette(">")
        palette = window._palette
        self.wait(lambda: palette.surface.ready and palette.isVisible())
        rows = palette.shown_rows
        tools = next(
            r
            for r in rows
            if r["title"] == "Autres outils d'onglets"
            or (r["kind"] == "command" and r["title"] == "Dupliquer l'onglet")
        )
        self.assertEqual(tools["detail"], "Onglets › Autres outils d'onglets")
        self.assertIn("Duplicate tab", tools["keywords"])  # Its English name too.
        general = next(
            r
            for r in rows
            if r["kind"] == "setting" and r["detail"].endswith("Général")
        )
        self.assertEqual(general["detail"], "Paramètres › Général")
        # A setting's own name isn't translated yet: English, not nothing.
        self.assertIn("Home page", [r["title"] for r in rows if r["kind"] == "setting"])
        self.wait(
            lambda: (
                self.js(
                    palette.surface, "document.querySelectorAll('#results li').length"
                )
                > 0
            )
        )
        shown = self.js(
            palette.surface,
            "[document.documentElement.lang, document.getElementById('query').placeholder,"
            " document.querySelector('#results li .badge').textContent,"
            " document.querySelector('footer .lead').textContent]",
        )
        self.assertEqual(
            shown,
            [
                "fr-CA",
                "Rechercher les commandes et les paramètres",
                "Commande",
                "Tapez pour tout rechercher · seulement :",
            ],
        )

    def test_settings_headings_are_in_french_and_the_rest_in_english(self):
        window = self.window()
        window._open_settings("general")
        dialog = window.settings_dialog
        self.wait(lambda: dialog.surface.ready)
        self.wait(lambda: self.js(dialog.surface, "!!state"))
        found = self.js(
            dialog.surface,
            "[document.documentElement.lang, document.querySelector('h1').textContent,"
            " document.querySelector('[data-panel=general] h2').textContent,"
            " document.querySelector('.settings-nav [data-section=privacy]').textContent,"
            " document.getElementById('settings-search').placeholder,"
            " document.querySelector('label[for=language]').textContent,"
            " document.querySelector('label[for=home_page]').textContent]",
        )
        self.assertEqual(
            found,
            [
                "fr-CA",
                "Paramètres",
                "Général",
                "Confidentialité et sécurité",
                "Rechercher dans les paramètres",
                "Langue",
                "Home page",  # Not translated yet: English.
            ],
        )

    def test_welcome_is_in_french(self):
        from services.start_pages import welcome_steps

        html = welcome_steps("photo", False, ready=("Codex",), given={"ai": "daily"})
        for french in (
            "Bienvenue dans Steed.",
            "Question 1 sur 4 · répondez à celles que vous voulez, ou à aucune",
            "À quelle fréquence utilisez-vous l&#x27;IA?",
            "Les agents d&#x27;abord, des courses dans le Nouvel onglet",
            "Connecter Codex",
            "Un agent infonuagique",
            'Chaque détail se modifie à votre goût dans <a href="steed://style/">Style</a>.',
            ">Retour</a>",
        ):
            self.assertTrue(french in html, french)
        self.assertFalse("Welcome to Steed" in html)

    def test_text_no_catalog_has_shows_in_english(self):
        self.assertEqual(
            i18n.tr("Not a text Steed has translated"),
            "Not a text Steed has translated",
        )
        page = i18n.translate_html((WEB / "settings.html").read_text(encoding="utf-8"))
        self.assertIn("<h2 data-i18n>Général</h2>", page)
        self.assertIn('<label for="home_page">Home page</label>', page)
        script = i18n.page_script((WEB / "palette.js").read_text(encoding="utf-8"), "n")
        strings = json.loads(
            script.split("window.STEED_I18N = ", 1)[1].split(";\n", 1)[0]
        )
        self.assertEqual(strings["lang"], "fr-CA")
        self.assertEqual(strings["strings"]["Tab"], "Onglet")
        self.assertEqual(strings["plurals"][:3], [0, 0, 1])


if __name__ == "__main__":
    unittest.main()
