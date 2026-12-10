"""Settings export and import: chosen groups in one file, the whole file
checked before anything changes, and only the ticked changes applied."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PyQt6.QtWidgets import QLabel
from qt_test_support import application, keep_directory

from browser.look.layout_preferences import preferences_from_config
from browser.settings import settings_transfer as transfer


class TransferTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.root = Path(self.directory.name)
        self.home = patch("pathlib.Path.home", return_value=self.root)
        self.home.start()
        from browser.window.browser_window import BrowserWindow

        self.window = BrowserWindow()
        self.registry = self.window.profile_manager.registry
        self.config = self.registry.config
        self.profile = self.window.profile_manager.current_profile_name
        self.pages = self.registry.start_pages

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def bookmarks(self):
        return {b["url"]: b for b in self.pages.state(self.profile)["bookmarks"]}

    def test_the_file_holds_the_chosen_groups_and_never_a_secret(self):
        self.config.set("home_page", "https://home.example/")
        self.config.set("openai_api_key", "synthetic-key-value")
        self.config.set("agent_sites", {"https://agent.example": "read"})
        self.pages.add_bookmark(
            self.profile, "https://here.example/", "Here", folder="Work"
        )
        document = transfer.build(
            self.registry, self.profile, ["settings", "bookmarks"]
        )
        text = transfer.dumps(document)
        self.assertEqual(set(document["groups"]), {"settings", "bookmarks"})
        values = document["groups"]["settings"]["values"]
        self.assertEqual(values["home_page"], "https://home.example/")
        self.assertNotIn("synthetic-key-value", text)
        self.assertNotIn("agent.example", text)
        self.assertNotIn("sync_folder", values)
        self.assertEqual(
            document["groups"]["bookmarks"],
            [{"url": "https://here.example/", "title": "Here", "folder": "Work"}],
        )
        with self.assertRaises(ValueError):
            transfer.build(self.registry, self.profile, [])

    def test_import_lists_changes_and_applies_only_the_ticked(self):
        self.config.set("home_page", "https://home.example/")
        self.config.set("tab_previews", False)
        self.config.set(
            "search_keywords", {"mdn": ["MDN", "https://mdn.example/?q={q}"]}
        )
        self.pages.add_bookmark(self.profile, "https://here.example/", "Here")
        style = dict(self.registry.page_style.get(self.profile), accent="#aa3300")
        self.registry.page_style.save(self.profile, style)
        # Saved by label, as Steed kept shortcuts before commands had ids:
        # read back by the command's id (browser/menus/commands.py).
        self.config.set("shortcuts", {"Reload": "Ctrl+Alt+R"})
        layout = preferences_from_config(self.config)
        layout.set_density("compact")
        self.registry.commit_layout(layout)
        document = transfer.build(self.registry, self.profile, list(transfer.GROUPS))
        layout.set_density("airy")
        self.registry.commit_layout(layout)
        self.config.set("shortcuts", {})
        # This computer moves on.
        self.config.update(
            {"home_page": "steed:newtab", "tab_previews": True, "search_keywords": {}}
        )
        identity = self.bookmarks()["https://here.example/"]["id"]
        self.pages.remove_bookmark(self.profile, identity)
        self.pages.add_bookmark(self.profile, "https://kept.example/", "Kept")
        self.registry.page_style.save(self.profile, dict(style, accent="#355ed6"))
        found = transfer.read(transfer.dumps(document))
        listed = {
            c["id"]: c for c in transfer.changes(self.registry, self.profile, found)
        }
        for expected in (
            "settings:home_page",
            "settings:tab_previews",
            "settings:keyword:mdn",
            "style:page_style",
            "bookmarks:https://here.example/",
            "shortcuts:key:reload",
            "style:layout:density",
        ):
            self.assertIn(expected, listed)
        self.assertIn("Shortcut for Reload:", listed["shortcuts:key:reload"]["label"])
        self.assertIn("→ https://home.example/", listed["settings:home_page"]["label"])
        # Only the bookmark and the home page are ticked.
        transfer.apply(
            self.registry,
            self.profile,
            found,
            ["bookmarks:https://here.example/", "settings:home_page"],
        )
        self.assertIn("https://here.example/", self.bookmarks())
        self.assertIn("https://kept.example/", self.bookmarks())  # Never removed.
        self.assertEqual(self.config.get("home_page"), "https://home.example/")
        self.assertIs(self.config.get("tab_previews"), True)
        self.assertEqual(self.config.get("search_keywords"), {})
        self.assertEqual(
            self.registry.page_style.get(self.profile)["accent"], "#355ed6"
        )
        # The rest when ticked.
        transfer.apply(
            self.registry,
            self.profile,
            found,
            [
                "style:page_style",
                "settings:keyword:mdn",
                "settings:tab_previews",
                "shortcuts:key:reload",
                "style:layout:density",
            ],
        )
        self.assertEqual(self.config.get("shortcuts"), {"reload": "Ctrl+Alt+R"})
        self.assertEqual(preferences_from_config(self.config).density, "compact")
        self.assertEqual(
            self.registry.page_style.get(self.profile)["accent"], "#aa3300"
        )
        self.assertIn("mdn", self.config.get("search_keywords"))
        self.assertIs(self.config.get("tab_previews"), False)
        with self.assertRaises(ValueError):
            transfer.apply(self.registry, self.profile, found, [])

    def test_a_bad_or_cut_off_file_changes_nothing(self):
        self.pages.add_bookmark(self.profile, "https://here.example/", "Here")
        text = transfer.dumps(
            transfer.build(self.registry, self.profile, list(transfer.GROUPS))
        )
        before = json.dumps(self.config._config, sort_keys=True)
        with self.assertRaisesRegex(ValueError, "cut off"):
            transfer.read(text[: len(text) // 2])

        def altered(change):
            document = json.loads(text)
            change(document)
            return json.dumps(document)

        for change in (
            lambda d: d["groups"]["settings"]["values"].update(tab_previews="often"),
            lambda d: d["groups"]["bookmarks"].append(
                {"url": "javascript:alert(1)", "title": "x"}
            ),
            lambda d: d["groups"]["style"]["page_style"].update(accent="red"),
            lambda d: d["groups"]["shortcuts"]["shortcuts"].update({"Reload": 5}),
            lambda d: d.update(kind="steed-pack"),
            lambda d: d.update(version=99),
        ):
            with self.assertRaises(ValueError):
                transfer.read(altered(change))
        # A setting from a newer Steed is left out, not an error.
        found = transfer.read(
            altered(lambda d: d["groups"]["settings"]["values"].update(future_mode=1))
        )
        self.assertTrue(any("future_mode" in t for t in found["left_out"]))
        # Through the window: a warning, and no review to apply.
        path = self.root / "cut.json"
        path.write_text(text[:100], encoding="utf-8")
        with (
            patch(
                "browser.settings.settings_transfer_dialog.ImportSettingsDialog"
            ) as dialog,
            patch("browser.window.browser_window.QMessageBox.warning") as warned,
        ):
            self.assertIsNone(self.window.import_settings(str(path)))
        warned.assert_called_once()
        dialog.assert_not_called()
        self.assertEqual(json.dumps(self.config._config, sort_keys=True), before)

    def test_watches_automations_and_site_permissions_travel(self):
        watch = self.registry.watches.add(
            "https://watch.example/price", self.profile, "Price", "under 50"
        )
        self.registry.automations.add(
            {
                "name": "Rates",
                "trigger": {"kind": "watch", "watch": watch["id"]},
                "steps": [{"do": "changed"}],
            },
            self.profile,
        )
        key = self.pages.profile_key(self.profile, create=True)
        self.registry.site_permissions.remember(
            "https://cam.example",
            "MediaVideoCapture",
            "profile",
            key=key,
            profile=self.profile,
        )
        self.registry.site_settings(self.profile).set("zoom.example", "zoom", 1.5)
        document = transfer.build(
            self.registry, self.profile, ["site_permissions", "watches"]
        )
        # A fresh computer: none of it.
        self.registry.watches.remove(watch["id"])
        for item in self.registry.automations.list():
            self.registry.automations.remove(item["id"])
        for rule in self.registry.site_permissions.rules():
            self.registry.site_permissions.forget(rule["id"])
        self.registry.site_settings(self.profile).clear("zoom.example")
        found = transfer.read(transfer.dumps(document))
        listed = [c["id"] for c in transfer.changes(self.registry, self.profile, found)]
        self.assertEqual(len(listed), 4)
        transfer.apply(self.registry, self.profile, found, listed)
        (watch,) = self.registry.watches.list()
        self.assertTrue(watch["paused"])
        (automation,) = self.registry.automations.list()
        self.assertTrue(automation["paused"])
        self.assertEqual(automation["trigger"], {"kind": "manual"})
        self.assertTrue(
            self.registry.site_permissions.allowed(
                "https://cam.example", "MediaVideoCapture", key=key
            )
        )
        self.assertEqual(
            self.registry.site_settings(self.profile).get("zoom.example")["zoom"], 1.5
        )
        self.assertEqual(transfer.changes(self.registry, self.profile, found), [])

    def test_the_dialogs_save_the_ticked_groups_and_apply_the_ticked_changes(self):
        from browser.settings.settings_transfer_dialog import (
            ExportSettingsDialog,
            open_file,
        )

        self.config.set("home_page", "https://home.example/")
        self.pages.add_bookmark(self.profile, "https://here.example/", "Here")
        export = ExportSettingsDialog(self.window)
        path = self.root / "mine.json"
        try:
            for group, box in export.boxes.items():
                box.setChecked(group in ("settings", "bookmarks"))
            self.assertTrue(export.save_to(path))
        finally:
            export.deleteLater()
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(set(saved["groups"]), {"settings", "bookmarks"})
        self.config.set("home_page", "steed:newtab")
        identity = self.bookmarks()["https://here.example/"]["id"]
        self.pages.remove_bookmark(self.profile, identity)
        review = open_file(self.window, path)
        try:
            rows = {
                review.items.item(n).data(Qt.ItemDataRole.UserRole): review.items.item(
                    n
                )
                for n in range(review.items.count())
            }
            self.assertIn("Settings", review.items.item(0).text())
            self.assertIn("Settings from Global", review.findChild(QLabel).text())
            rows["settings:home_page"].setCheckState(Qt.CheckState.Unchecked)
            self.assertIsNotNone(review.apply())
        finally:
            review.deleteLater()
        self.assertIn("https://here.example/", self.bookmarks())
        self.assertEqual(self.config.get("home_page"), "steed:newtab")
        bad = self.root / "bad.json"
        bad.write_text("{}", encoding="utf-8")
        self.assertIn("not Steed's settings", open_file(self.window, bad))


if __name__ == "__main__":
    unittest.main()
