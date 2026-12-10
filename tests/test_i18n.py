"""Steed's words in your language (browser/i18n.py): catalogs, plurals,
fallback to English, your own catalogs, the locale, made-up test languages,
Steed's pages, and websites' languages and spell check staying their own."""

import datetime
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qt_test_support import application

from browser import i18n, webengine

FRENCH = r"""# A small catalog, as translators write them.
msgid ""
msgstr ""
"Language: fr_CA\n"
"Plural-Forms: nplurals=2; plural=(n > 1);\n"

#: browser/menus/commands.py
msgid "New tab"
msgstr "Nouvel onglet"

msgctxt "welcome"
msgid "Back"
msgstr "Retour"

msgid "{n} tab"
msgid_plural "{n} tabs"
msgstr[0] "{n} onglet"
msgstr[1] "{n} onglets"

#, fuzzy
msgid "Reload"
msgstr "Recharger"

msgid "Hello {name}"
msgstr "Bonjour {nom}"

msgid "Find in page…"
msgstr ""

msgid "A long "
"line"
msgstr "Une longue "
"ligne \"citée\""
"""


class TranslationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.steeds = Path(self.directory.name) / "steed"
        self.yours = Path(self.directory.name) / "yours"
        self.steeds.mkdir()
        self.yours.mkdir()
        (self.steeds / "fr_CA.po").write_text(FRENCH, encoding="utf-8")
        self.bundled = patch.object(i18n, "LOCALE_DIR", self.steeds)
        self.bundled.start()

    def tearDown(self):
        i18n.use(i18n.ENGLISH)
        self.bundled.stop()
        self.directory.cleanup()

    def test_a_catalog_reads_contexts_plurals_and_long_lines_and_skips_fuzzy(self):
        entries, headers = i18n.parse_po(FRENCH)
        self.assertEqual(entries["New tab"], "Nouvel onglet")
        self.assertEqual(entries["welcome" + i18n.CONTEXT + "Back"], "Retour")
        self.assertEqual(entries["{n} tab"], ["{n} onglet", "{n} onglets"])
        self.assertEqual(entries["A long line"], 'Une longue ligne "citée"')
        self.assertNotIn("Reload", entries)  # Fuzzy: not checked yet.
        self.assertNotIn("Find in page…", entries)  # Not translated yet.
        self.assertEqual(headers["plural-forms"], "nplurals=2; plural=(n > 1);")

    def test_french_counts_zero_and_one_as_one(self):
        i18n.use("fr-CA")
        said = [i18n.fill(i18n.trn("{n} tab", "{n} tabs", n), n=n) for n in (0, 1, 2)]
        self.assertEqual(said, ["0 onglet", "1 onglet", "2 onglets"])
        i18n.use(i18n.ENGLISH)
        said = [i18n.fill(i18n.trn("{n} tab", "{n} tabs", n), n=n) for n in (0, 1, 2)]
        self.assertEqual(said, ["0 tabs", "1 tab", "2 tabs"])
        # Steed's pages get the rule whole (French: 0 and 1, then the rest).
        i18n.use("fr-CA")
        table = i18n.current().plural_table()
        self.assertEqual(table[:3], [0, 0, 1])

    def test_what_a_catalog_does_not_translate_stays_in_english(self):
        i18n.use("fr-CA")
        self.assertEqual(i18n.tr("New tab"), "Nouvel onglet")
        self.assertEqual(i18n.tr("Back", context="welcome"), "Retour")
        self.assertEqual(i18n.tr("Back"), "Back")  # Another sense of it.
        self.assertEqual(i18n.tr("Find in page…"), "Find in page…")
        self.assertEqual(i18n.tr("Reload"), "Reload")
        self.assertEqual(i18n.tr("Never marked"), "Never marked")
        # A translation that loses a {placeholder} would show it unfilled
        # (or drop what it names): English shows instead.
        self.assertEqual(i18n.tr("Hello {name}"), "Hello {name}")
        # And filling never breaks on a brace a translation has.
        self.assertEqual(i18n.fill("{n} {x} {", n=2), "2 {x} {")

    def test_steed_follows_the_desktops_language_or_another_region_of_it(self):
        def choose(*desktop, setting=i18n.SYSTEM):
            return i18n.choose(setting, self.yours, list(desktop))

        self.assertEqual(choose("fr-CA", "en-CA"), "fr-CA")
        # French from France gets Canadian French rather than English.
        self.assertEqual(choose("fr-FR"), "fr-CA")
        self.assertEqual(choose("de-DE", "fr-CA"), "fr-CA")
        self.assertEqual(choose("de-DE"), "en")
        self.assertEqual(choose("en-US", "fr-CA"), "en")  # Your first choice.
        # Or the one you chose, if Steed has it.
        self.assertEqual(choose("en-US", setting="fr-CA"), "fr-CA")
        self.assertEqual(choose("fr-CA", setting="en"), "en")
        self.assertEqual(choose("fr-CA", setting="de"), "en")

    def test_your_own_catalog_adds_a_language_and_rewords_steeds(self):
        (self.yours / "fr_CA.po").write_text(
            'msgid "New tab"\nmsgstr "Onglet neuf"\n', encoding="utf-8"
        )
        (self.yours / "eo.po").write_text(
            'msgid ""\nmsgstr ""\n"Plural-Forms: nplurals=2; plural=(n != 1);\\n"\n\n'
            'msgid "New tab"\nmsgstr "Nova langeto"\n',
            encoding="utf-8",
        )
        codes = [code for code, _ in i18n.available(self.yours)]
        self.assertEqual(codes[:3], ["en", "eo", "fr-CA"])
        self.assertEqual(codes[-2:], [i18n.PSEUDO_LONG, i18n.PSEUDO_RTL])
        i18n.use("fr-CA", self.yours)
        self.assertEqual(i18n.tr("New tab"), "Onglet neuf")  # Yours first.
        self.assertEqual(i18n.tr("Back", context="welcome"), "Retour")  # Steed's.
        i18n.use("eo", self.yours)
        self.assertEqual(i18n.tr("New tab"), "Nova langeto")

    def test_numbers_and_dates_follow_the_language(self):
        i18n.use("fr-CA")
        self.assertIn("234,5", i18n.number(1234.5, 1))
        self.assertNotIn("1,234", i18n.number(1234567))
        self.assertEqual(i18n.date(datetime.date(2026, 12, 3)), "2026-12-03")
        i18n.use(i18n.ENGLISH)
        self.assertEqual(i18n.number(1234567), "1,234,567")

    def test_websites_languages_and_spell_check_are_their_own(self):
        # Accept-Language comes from your desktop's languages (or the list
        # you set), never from the language Steed is shown in.
        before = webengine.page_languages()
        chosen = webengine.page_languages("de-DE, en")
        i18n.use("fr-CA")
        self.assertEqual(webengine.page_languages(), before)
        self.assertEqual(webengine.page_languages("de-DE, en"), chosen)
        profile = webengine.private_profile()
        try:
            self.assertEqual(profile.httpAcceptLanguage(), before)
            self.assertEqual(profile.spellCheckLanguages(), [])
        finally:
            profile.deleteLater()
        # Settings keeps them apart: three settings, three names.
        from browser.settings import config_settings

        for key in ("language", "page_languages", "spellcheck_language"):
            self.assertIsNotNone(config_settings.described(key), key)

    def test_made_up_languages_lengthen_mark_and_mirror(self):
        i18n.use(i18n.PSEUDO_LONG)
        text = i18n.tr("Open {count} tabs in a new window")
        self.assertTrue(text.startswith("[") and text.endswith("]"), text)
        self.assertIn("{count}", text)  # Placeholders stay as written.
        self.assertGreater(len(text), len("Open {count} tabs in a new window"))
        self.assertNotIn("Open", text)
        self.assertEqual(i18n.direction(), "ltr")
        i18n.use(i18n.PSEUDO_RTL)
        self.assertEqual(i18n.direction(), "rtl")
        for language in ("ar", "he", "fa-IR"):
            self.assertEqual(i18n.Catalog(language).direction, "rtl", language)
        self.assertEqual(i18n.Catalog("fr-CA").direction, "ltr")

    def test_pages_get_their_words_as_text_never_markup(self):
        (self.yours / "fr_CA.po").write_text(
            'msgid "Search tabs"\nmsgstr "<b>Chercher</b> {{"\n\n'
            'msgid "Settings"\nmsgstr "Paramètres </script>"\n',
            encoding="utf-8",
        )
        i18n.use("fr-CA", self.yours)
        page = (
            '<html lang="en"><body><h2 data-i18n>New   tab</h2>'
            '<button data-i18n="welcome">Back</button>'
            '<input data-i18n-attrs="placeholder" placeholder="Search tabs">'
            "<p data-i18n>Search tabs</p>"
            "<p>Not marked</p>"
            '<p>Done.<span class="more" data-i18n> New tab </span></p></body></html>'
        )
        shown = i18n.translate_html(page)
        self.assertIn("<h2 data-i18n>Nouvel onglet</h2>", shown)
        # The space around a marked element's words stays (one sentence
        # after another in the same line).
        self.assertIn('Done.<span class="more" data-i18n> Nouvel onglet </span>', shown)
        self.assertIn('<button data-i18n="welcome">Retour</button>', shown)
        self.assertIn("&lt;b&gt;Chercher&lt;/b&gt; {&#123;</p>", shown)
        self.assertIn('placeholder="&lt;b&gt;Chercher&lt;/b&gt; {&#123;"', shown)
        self.assertIn("<p>Not marked</p>", shown)
        self.assertEqual(i18n.html_attributes(), 'lang="fr-CA" dir="ltr"')
        script = i18n.page_script(
            "steedT('Settings'); steedT('New tab'); steedT.n('{n} tab', '{n} tabs', 2)",
            "NONCE",
        )
        self.assertEqual(script.count("</script>"), 1)
        self.assertIn('"New tab": "Nouvel onglet"', script)
        self.assertIn('"{n} tab": ["{n} onglet", "{n} onglets"]', script)
        self.assertNotIn("{{", script)

    def test_starting_in_a_right_to_left_language_mirrors_the_window(self):
        from PyQt6.QtCore import Qt

        class Config(dict):
            config_dir = self.yours.parent

        try:
            self.assertEqual(i18n.install(self.app, Config(language="ar-XB")), "ar-XB")
            self.assertEqual(self.app.layoutDirection(), Qt.LayoutDirection.RightToLeft)
            self.assertEqual(i18n.install(self.app, Config(language="fr-CA")), "fr-CA")
            self.assertEqual(self.app.layoutDirection(), Qt.LayoutDirection.LeftToRight)
            self.assertEqual(i18n.tr("New tab"), "Nouvel onglet")
        finally:
            for translator in self.app.findChildren(
                __import__("PyQt6.QtCore", fromlist=["QTranslator"]).QTranslator
            ):
                self.app.removeTranslator(translator)
            self.app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)

    def test_the_language_setting_says_when_it_takes_effect(self):
        from browser.settings import config_settings

        setting = config_settings.described("language")
        self.assertEqual(setting.default, "system")
        self.assertIn("next time Steed starts", setting.restart)
        values = [value for value, _ in config_settings.choices(setting)]
        self.assertEqual(values[:2], ["system", "en"])
        self.assertIn("fr-CA", values)

    def test_a_language_of_your_own_starts_from_steeds_texts_and_keeps_up(self):
        # Adding a language needs no change to Steed's code: --yours writes
        # a catalog of every text Steed shows into your data folder, any PO
        # editor fills it in, Settings → Language lists it, and it keeps up
        # with Steed's texts, your translations kept.
        from browser import i18n_extract

        data = Path(self.directory.name) / "data"
        folder = data / "locale"

        def yours(language):
            with patch("builtins.print"):
                return i18n_extract.main(["--yours", language, "--data-dir", str(data)])

        self.assertEqual(yours("de"), 0)
        path = folder / "de.po"
        text = path.read_text(encoding="utf-8")
        self.assertIn('"Language: de\\n"', text)
        self.assertIn("nplurals=2; plural=(n != 1);", text)
        self.assertEqual(text.count("\nmsgid ") - 1, len(i18n_extract.collect()))
        self.assertIn("de", [code for code, _ in i18n.available(folder)])
        # One text translated, as a PO editor saves it.
        path.write_text(
            text.replace(
                'msgid "New tab"\nmsgstr ""', 'msgid "New tab"\nmsgstr "Neuer Tab"'
            )
            + '\nmsgid "A text Steed no longer shows"\nmsgstr "Nicht mehr"\n',
            encoding="utf-8",
        )
        i18n.use("de", folder)
        self.assertEqual(i18n.tr("New tab"), "Neuer Tab")
        self.assertEqual(i18n.tr("Reload"), "Reload")  # English until translated.
        # Brought up to date: yours kept, one Steed dropped offered again (#~).
        self.assertEqual(yours("de"), 0)
        again = path.read_text(encoding="utf-8")
        self.assertIn('msgid "New tab"\nmsgstr "Neuer Tab"', again)
        self.assertIn('#~ msgid "A text Steed no longer shows"', again)
        self.assertNotIn("A text Steed no longer shows", i18n.parse_po(again)[0])
        # A language that counts its own way starts with its plural forms.
        self.assertEqual(yours("ru"), 0)
        russian = (folder / "ru.po").read_text(encoding="utf-8")
        self.assertIn("nplurals=3", russian)
        self.assertIn("msgstr[2]", russian)
        rule = i18n.parse_po(russian)[1]
        count = i18n._plural_rule(rule)
        self.assertEqual([count(1), count(3), count(5), count(21)], [0, 1, 2, 0])
        for forms in i18n_extract.PLURAL_FORMS.values():
            i18n._plural_rule({"plural-forms": forms})(7)
        # English, a made-up language or no language at all: refused.
        for wrong in ("en", "en-XA", "not a language"):
            self.assertEqual(yours(wrong), 2)

    def test_how_complete_a_language_is_counts_what_steed_would_show(self):
        # --stats: how much of a language is there, yours or Steed's, as
        # Steed loads it (a translation that loses a {placeholder} is
        # skipped), and where most is left to translate.
        from browser import i18n_extract

        folder = Path(self.directory.name) / "data" / "locale"
        folder.mkdir(parents=True)
        (folder / "de.po").write_text(
            'msgid ""\nmsgstr ""\n"Language: de\\n"\n\n'
            'msgid "New tab"\nmsgstr "Neuer Tab"\n\n'
            'msgid "Skill: {name}"\nmsgstr "Fähigkeit: {Name}"\n',
            encoding="utf-8",
        )
        entries = i18n_extract.collect()
        found = i18n_extract.stats("de", folder, entries)
        self.assertEqual(
            [found[key] for key in ("language", "total", "translated", "yours")],
            ["de", len(entries), 1, 1],
        )
        self.assertEqual(found["skipped"], 1)
        self.assertEqual(found["catalogs"], [folder / "de.po"])
        name, done, total = found["files"][0]
        self.assertGreater(total - done, 0)
        # Steed's own French, with one of its texts reworded by you.
        (folder / "fr_CA.po").write_text(
            'msgid "New tab"\nmsgstr "Onglet neuf"\n', encoding="utf-8"
        )
        french = i18n_extract.stats("fr-CA", folder, entries)
        self.assertEqual(french["yours"], 1)
        self.assertEqual(french["catalogs"][-1], folder / "fr_CA.po")
        shown = []
        with patch("builtins.print", shown.append):
            code = i18n_extract.main(
                ["--stats", "de", "--data-dir", str(folder.parent)]
            )
        self.assertEqual(code, 0)
        self.assertIn(f"de: 1 of {len(entries)} texts translated", shown[0])
        self.assertIn("The rest shows in English.", shown[0])
        self.assertIn("1 translated but skipped", shown[0])
        self.assertIn("Most left to translate:", shown[0])
        with patch("builtins.print"):
            self.assertEqual(
                i18n_extract.main(["--stats", "en", "--data-dir", str(folder.parent)]),
                2,
            )

    def test_marked_text_is_collected_for_translators_and_kept_in_catalogs(self):
        from browser import i18n_extract

        root = Path(self.directory.name) / "repo"
        web = root / i18n_extract.WEB
        web.mkdir(parents=True)
        (root / i18n_extract.ASSETS).mkdir(parents=True)
        for folder in i18n_extract.PYTHON:
            (root / folder).mkdir(exist_ok=True)
        (root / "browser" / "menus.py").write_text(
            "from browser.i18n import N_, tr, trn\n"
            "TABLE = {'a': N_('New tab')}\n"
            "tr('Back', context='welcome')\n"
            "trn('{n} tab', '{n} tabs', 2)\n"
            "tr(name)  # Not a text: not collected.\n",
            encoding="utf-8",
        )
        (web / "page.html").write_text(
            '<h2 data-i18n>Find in   page…</h2><input data-i18n-attrs="title" title="Reload">',
            encoding="utf-8",
        )
        (web / "page.js").write_text(
            "steedT('New tab'); steedT.n('{n} tab', '{n} tabs', 3);", encoding="utf-8"
        )
        entries = i18n_extract.collect(root)
        self.assertEqual(
            list(entries),
            [
                (None, "New tab"),
                ("welcome", "Back"),
                (None, "{n} tab"),
                (None, "Find in page…"),
                (None, "Reload"),
            ],
        )
        self.assertEqual(
            entries[(None, "New tab")]["files"],
            ["browser/menus.py", (i18n_extract.WEB / "page.js").as_posix()],
        )
        template = i18n_extract.template(entries)
        self.assertIn('msgctxt "welcome"\nmsgid "Back"', template)
        self.assertIn('msgid_plural "{n} tabs"', template)
        # A catalog keeps its translations and gets the new texts, empty.
        existing, headers = i18n.parse_po(FRENCH)
        updated = i18n_extract.catalog(entries, existing, headers)
        found, said = i18n.parse_po(updated)
        self.assertEqual(found["New tab"], "Nouvel onglet")
        self.assertEqual(found["{n} tab"], ["{n} onglet", "{n} onglets"])
        self.assertIn('msgid "Find in page…"\nmsgstr ""', updated)
        self.assertNotIn("Hello", updated)  # No longer marked anywhere.
        self.assertEqual(said["plural-forms"], "nplurals=2; plural=(n > 1);")


if __name__ == "__main__":
    unittest.main()
