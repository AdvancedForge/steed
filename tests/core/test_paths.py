"""browser/paths.py names every file Steed ships and reads by path: each one
exists, and the code that reads them goes through it, so moving a folder
changes paths.py only (fonts, the watch timer's launcher, the bundled recipes
and the desktop icon fail quietly when a path is wrong)."""

import os
import unittest
from pathlib import Path

from browser import paths


class PathsTests(unittest.TestCase):
    def test_every_path_exists(self):
        found = {
            name: value
            for name, value in vars(paths).items()
            if isinstance(value, Path)
        }
        self.assertIn("LAUNCHER", found)
        self.assertIn("AGENT_MCP", found)
        for name, path in found.items():
            self.assertTrue(path.exists(), f"paths.{name}: {path}")
        self.assertEqual(paths.LAUNCHER, paths.ROOT / "steed")
        self.assertEqual(paths.AGENT_MCP, paths.ROOT / "agent_mcp.py")
        self.assertTrue(os.access(paths.LAUNCHER, os.X_OK))

    def test_each_package_folder_holds_python(self):
        for folder in paths.PACKAGES:
            self.assertTrue(
                any((paths.ROOT / folder).rglob("*.py")), f"{folder}/ has no .py"
            )

    def test_pages_assets_and_data_are_read_through_paths(self):
        from browser import i18n, webengine
        from browser.look import page_style
        from browser.navigation import error_page
        from browser.privacy import cookie_banners, link_cleaning, scriptlets
        from browser.reading import reader_engines
        from browser.settings import settings_index

        self.assertEqual(webengine.FONTS, paths.FONTS)
        self.assertTrue((webengine.FONTS / "fonts.conf").is_file())
        self.assertEqual(i18n.RUNTIME, paths.WEB / "i18n.js")
        self.assertEqual(page_style.ROOT_CSS, paths.WEB / "root.css")
        self.assertEqual(error_page.ASSETS, paths.WEB)
        self.assertEqual(settings_index.SETTINGS_PAGE, paths.WEB / "settings.html")
        self.assertEqual(cookie_banners.DATA, paths.DATA)
        self.assertEqual(scriptlets.LIBRARY, paths.DATA / "scriptlets.js")
        self.assertEqual(link_cleaning.CLEARURLS, paths.DATA / "clearurls.json")
        self.assertEqual(reader_engines.DATA, paths.DATA)
        for path in (
            i18n.RUNTIME,
            page_style.ROOT_CSS,
            settings_index.SETTINGS_PAGE,
            scriptlets.LIBRARY,
            link_cleaning.CLEARURLS,
            paths.ASSETS / "start_page.css",
            paths.ASSETS / "start_page.html",
        ):
            self.assertTrue(path.is_file(), path)

    def test_the_checkout_is_found_through_paths(self):
        from browser.agents.connectors import bundled_recipes
        from browser.agents.gateway import mcp_launcher
        from browser.agents.workers import worker_bundle
        from browser.dictation import dictation
        from browser.watches import background_watches

        self.assertEqual(background_watches.project(), paths.ROOT)
        self.assertEqual(bundled_recipes.BundledRecipes().directory, paths.RECIPES)
        self.assertTrue(any(paths.RECIPES.glob("*.json")))
        self.assertEqual(dictation.LocalEngine.WORKER, paths.DICTATION_WORKER)
        self.assertEqual(worker_bundle.REPOSITORY, paths.ROOT)
        self.assertEqual(worker_bundle.LOCK_PATH, paths.WORKER_LOCK)
        launcher = mcp_launcher.text("/usr/bin/python3", paths.ROOT)
        self.assertIn(str(paths.AGENT_MCP), launcher)

    def test_the_desktop_entry_names_the_launcher_and_icon(self):
        from browser.install_launcher import desktop_entry, icon

        self.assertEqual(icon(paths.ROOT), str(paths.ASSETS / "steed.svg"))
        entry = desktop_entry(paths.ROOT)
        self.assertIn(f'Exec="{paths.LAUNCHER}" %U', entry)
        self.assertIn(f"Icon={paths.ASSETS / 'steed.svg'}", entry)

    def test_translations_read_the_package_folders_and_pages(self):
        from browser import i18n_extract

        self.assertEqual(i18n_extract.ROOT, paths.ROOT)
        self.assertEqual(i18n_extract.PYTHON, paths.PACKAGES)
        self.assertEqual(paths.ROOT / i18n_extract.WEB, paths.WEB)
        self.assertEqual(paths.ROOT / i18n_extract.ASSETS, paths.ASSETS)


class RepoTests(unittest.TestCase):
    """tests/repo.py: tests find the checkout from there, never from their
    own __file__, so a test file can move to a folder of its own."""

    def test_the_checkout_and_the_test_folders(self):
        import repo

        self.assertEqual(repo.ROOT, paths.ROOT)
        self.assertEqual(repo.TESTS, paths.ROOT / "tests")
        self.assertTrue((repo.TESTS / "qt_test_support.py").is_file())
        self.assertTrue((repo.FIXTURES / "codec_test.html").is_file())

    def test_no_test_builds_a_path_from_its_own_file(self):
        import ast

        import repo

        found = [
            path.name
            for path in sorted(repo.TESTS.rglob("test_*.py"))
            if any(
                isinstance(node, ast.Name) and node.id == "__file__"
                for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            )
        ]
        self.assertEqual(found, [], "use repo.ROOT, repo.TESTS or repo.FIXTURES")

    def test_reading_every_module_fails_when_a_package_folder_is_empty(self):
        from unittest.mock import patch

        import repo

        files = repo.python_files()
        for folder in paths.PACKAGES:
            self.assertTrue(
                any(p.is_relative_to(paths.ROOT / folder) for p in files), folder
            )
        self.assertIn(paths.ROOT / "browser/paths.py", files)
        self.assertEqual(
            repo.module_name(paths.ROOT / "browser/paths.py"), "browser.paths"
        )
        self.assertEqual(
            repo.module_name(paths.ROOT / "browser/__init__.py"), "browser"
        )
        moved = (*paths.PACKAGES, "moved-away")
        with patch.object(paths, "PACKAGES", moved):
            with self.assertRaisesRegex(AssertionError, "moved-away/ holds no Python"):
                repo.python_files()


if __name__ == "__main__":
    unittest.main()
