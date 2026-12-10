"""Importing bookmarks, history and open tabs from synthetic Chromium and Firefox profiles."""

import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent
from qt_test_support import WAIT_SECONDS, application, keep_directory

from browser.bookmarks import browser_import


def literal_block(data: bytes) -> bytes:
    """One LZ4 sequence holding only literals (valid for the decoder)."""
    length = len(data)
    if length < 15:
        return bytes([length << 4]) + data
    rest, extra = length - 15, bytearray()
    while rest >= 255:
        extra.append(255)
        rest -= 255
    extra.append(rest)
    return bytes([0xF0]) + bytes(extra) + data


def make_chromium(home: Path):
    root = home / ".config/chromium"
    profile = root / "Default"
    profile.mkdir(parents=True)
    (root / "Local State").write_text(
        json.dumps({"profile": {"info_cache": {"Default": {"name": "Personal"}}}})
    )
    (profile / "Bookmarks").write_text(
        json.dumps(
            {
                "roots": {
                    "bookmark_bar": {
                        "children": [
                            {
                                "type": "url",
                                "name": "Docs",
                                "url": "https://docs.example/",
                            },
                            {
                                "type": "folder",
                                "name": "Work",
                                "children": [
                                    {
                                        "type": "url",
                                        "name": "Wiki",
                                        "url": "https://wiki.example/",
                                    },
                                    {
                                        "type": "url",
                                        "name": "Local",
                                        "url": "file:///etc/x",
                                    },
                                ],
                            },
                        ]
                    },
                    "other": {"children": []},
                }
            }
        )
    )
    db = sqlite3.connect(profile / "History")
    db.execute(
        "CREATE TABLE urls (url TEXT, title TEXT, last_visit_time INT, hidden INT)"
    )
    db.executemany(
        "INSERT INTO urls VALUES (?,?,?,0)",
        [
            ("https://old.example/", "Old", 1),
            ("https://new.example/", "New", 2),
            ("chrome://settings", "Settings", 3),
        ],
    )
    db.commit()
    db.close()


def make_firefox(home: Path):
    root = home / ".mozilla/firefox"
    profile = root / "abc.default-release"
    (profile / "sessionstore-backups").mkdir(parents=True)
    (root / "profiles.ini").write_text(
        "[Profile0]\nName=default-release\nIsRelative=1\nPath=abc.default-release\n"
    )
    db = sqlite3.connect(profile / "places.sqlite")
    db.execute(
        "CREATE TABLE moz_places (id INTEGER PRIMARY KEY, url TEXT, title TEXT,"
        " visit_count INT, hidden INT, last_visit_date INT)"
    )
    db.execute(
        "CREATE TABLE moz_bookmarks (id INTEGER PRIMARY KEY, type INT, fk INT,"
        " parent INT, title TEXT, position INT)"
    )
    db.executemany(
        "INSERT INTO moz_places VALUES (?,?,?,?,0,?)",
        [
            (1, "https://fox.example/", "Fox", 3, 10),
            (2, "https://news.example/", "News", 1, 20),
        ],
    )
    db.executemany(
        "INSERT INTO moz_bookmarks VALUES (?,?,?,?,?,?)",
        [
            (1, 2, None, 0, "", 0),
            (2, 2, None, 1, "toolbar", 0),
            (3, 2, None, 2, "Reading", 0),
            (4, 1, 1, 3, "Fox site", 0),
            (5, 1, 2, 2, "News site", 1),
        ],
    )
    db.commit()
    db.close()
    session = {
        "windows": [
            {
                "tabs": [
                    {
                        "index": 2,
                        "entries": [
                            {"url": "https://a.example/", "title": "A"},
                            {"url": "https://b.example/", "title": "B"},
                        ],
                    },
                    {"index": 1, "entries": [{"url": "about:blank"}]},
                ]
            }
        ]
    }
    data = json.dumps(session).encode()
    (profile / "sessionstore-backups" / "recovery.jsonlz4").write_bytes(
        b"mozLz40\0" + len(data).to_bytes(4, "little") + literal_block(data)
    )


class ReaderTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        make_chromium(self.home)
        make_firefox(self.home)

    def test_profiles_are_found_and_read(self):
        sources = {s["browser"]: s for s in browser_import.discover(self.home)}
        self.assertEqual(sources["Chromium"]["name"], "Personal")
        self.assertEqual(sources["Firefox"]["name"], "default-release")
        chromium = browser_import.read_source(sources["Chromium"])
        self.assertEqual(
            chromium["bookmarks"],
            [
                {"url": "https://docs.example/", "title": "Docs", "folder": ""},
                {"url": "https://wiki.example/", "title": "Wiki", "folder": "Work"},
            ],
        )
        self.assertEqual([h["title"] for h in chromium["history"]], ["New", "Old"])
        self.assertEqual(chromium["tabs"], [])
        firefox = browser_import.read_source(sources["Firefox"])
        self.assertEqual(
            {(b["title"], b["folder"]) for b in firefox["bookmarks"]},
            {("Fox site", "Reading"), ("News site", "")},
        )
        self.assertEqual([h["title"] for h in firefox["history"]], ["News", "Fox"])
        self.assertEqual(firefox["tabs"], [{"url": "https://b.example/", "title": "B"}])

    def test_lz4_with_back_references_and_damaged_input(self):
        # "abc" literals, then a 6-byte match 3 back: "abcabcabc".
        block = bytes([0x32]) + b"abc" + (3).to_bytes(2, "little")
        self.assertEqual(browser_import.lz4_block(block, 9), b"abcabcabc")
        with self.assertRaises(ValueError):
            browser_import.lz4_block(
                bytes([0x10]) + b"a" + (5).to_bytes(2, "little"), 9
            )

    def test_missing_or_broken_files_give_nothing(self):
        (self.home / ".config/chromium/Default/History").write_bytes(b"not a database")
        source = next(
            s for s in browser_import.discover(self.home) if s["browser"] == "Chromium"
        )
        self.assertEqual(browser_import.read_source(source)["history"], [])
        self.assertEqual(browser_import.discover(self.home / "nothing"), [])

    def test_a_bookmarks_file_of_another_shape_is_refused(self):
        folder = '{"type": "folder", "children": ['
        path = self.home / ".config/chromium/Default/Bookmarks"
        for text in (
            '{"roots": {"bookmark_bar": {"children": ["x"]}}}',
            '{"roots": {"other": {"children": {"x": {}}}}}',
            '{"roots": {"synced": {"children": [' + folder + "1]}]}}}",
            # Folders in folders far deeper than anyone keeps them…
            '{"roots": {"other": {"children": [' + folder * 2000 + "]}" * 2000 + "]}}}",
            # …and nesting too deep even to read.
            '{"roots": ' + "[" * 100000 + "]" * 100000 + "}",
        ):
            with self.subTest(text=text[:60]):
                path.write_text(text)
                with self.assertRaisesRegex(ValueError, "isn't a bookmarks file"):
                    browser_import.bookmark_file(path)
                # Found in the browser's folder: no bookmarks, the rest still.
                source = next(
                    s
                    for s in browser_import.discover(self.home)
                    if s["browser"] == "Chromium"
                )
                read = browser_import.read_source(source)
                self.assertEqual(read["bookmarks"], [])
                self.assertEqual(len(read["history"]), 2)


class WindowImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        keep_directory(self.directory)
        self.root = Path(self.directory.name)
        self.home = patch("pathlib.Path.home", return_value=self.root)
        self.home.start()
        make_firefox(self.root)
        from browser.window.browser_window import BrowserWindow

        self.window = BrowserWindow()
        self.window.show()

    def tearDown(self):
        self.window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.home.stop()

    def test_import_into_this_profile_and_again(self):
        from browser.bookmarks.import_dialog import ImportDialog

        dialog = ImportDialog(self.window)
        try:
            self.assertEqual(dialog.source.count(), 1)
            self.assertTrue(dialog.tabs.isEnabled())
            summary = dialog.run()
        finally:
            dialog.deleteLater()
        self.assertIn("2 bookmarks added", summary)
        self.assertIn("2 history pages", summary)
        self.assertIn("1 open tabs saved", summary)
        profile = self.window.profile_manager.current_profile_name
        urls = [
            b["url"]
            for b in self.window.profile_manager.registry.start_pages.state(profile)[
                "bookmarks"
            ]
        ]
        self.assertIn("https://fox.example/", urls)
        self.assertEqual(
            [e.url for e in self.window.history.entries()][:2],
            ["https://news.example/", "https://fox.example/"],
        )
        (group,) = self.window.tab_manager.saved_groups()
        self.assertEqual(group["name"], "Open tabs from Firefox")
        source = browser_import.discover(self.root)[0]
        again = self.window.import_from_browser(source, history=False, tabs=False)
        self.assertIn("0 bookmarks added, 2 already there", again)

    def test_a_bookmarks_file_from_welcome_or_with_no_browser_found(self):
        from PyQt6.QtCore import QUrl

        from browser.bookmarks.import_dialog import ImportDialog
        from browser.newtab.start_pages import welcome_steps

        files = self.root / "exports"
        files.mkdir()
        (files / "bookmarks.html").write_text(
            "<!DOCTYPE NETSCAPE-Bookmark-file-1><DL><p>"
            '<DT><A HREF="https://exported.example/">Exported</A>'
            '<DT><A HREF="https://second.example/">Second</A></DL>'
        )
        make_chromium(files / "chrome")
        chrome = files / "chrome/.config/chromium/Default/Bookmarks"
        places = self.root / ".mozilla/firefox/abc.default-release/places.sqlite"
        # Nothing to import from on this computer: the dialog is no dead end.
        dialog = ImportDialog(self.window, sources=[])
        self.addCleanup(dialog.deleteLater)
        self.assertIn("bookmarks file", dialog.status.text())
        chooser = "browser.window.bookmarks_part.QFileDialog.getOpenFileName"
        with patch(chooser, return_value=(str(files / "bookmarks.html"), "")) as pick:
            self.assertEqual(dialog.import_file(), "Imported 2 bookmarks.")
        self.assertIn("*.html", pick.call_args.args[3])
        self.assertEqual(dialog.status.text(), "Imported 2 bookmarks.")
        # Welcome's step offers the same, through the same file chooser.
        found = welcome_steps("photo", False).split('href="steed://action/import-file"')
        self.assertEqual(len(found), 2)
        self.assertIn("Import a bookmarks file…", found[1].split("</a>")[0])
        tab = self.window.tabs[self.window.current_tab_index]
        tab.setUrl(QUrl("steed://welcome/#bring"))
        end = time.monotonic() + WAIT_SECONDS
        while tab.url().host() != "welcome" and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)
        pages = self.window.profile_manager.registry.start_pages
        profile = self.window.profile_manager.current_profile_name
        with patch(chooser, return_value=(str(chrome), "")):
            self.window._start_page_action(tab, QUrl("steed://action/import-file"))
        # Welcome shows what happened (the status bar is usually hidden).
        toast = self.window._toasts[-1]
        self.assertEqual(toast.title.text(), "Bookmarks imported")
        self.assertIn("Imported 2 bookmarks", toast.body.text())
        # A Chrome-family "Bookmarks" file, then Firefox's places.sqlite.
        self.assertEqual(
            self.window.import_bookmarks_file(str(places)), "Imported 2 bookmarks."
        )
        urls = {b["url"] for b in pages.state(profile)["bookmarks"]}
        for url in (
            "https://exported.example/",
            "https://docs.example/",
            "https://wiki.example/",
            "https://fox.example/",
        ):
            self.assertIn(url, urls)
        # A file that is none of them says so and changes nothing.
        (files / "notes.txt").write_text("not bookmarks")
        summary = self.window.import_bookmarks_file(str(files / "notes.txt"))
        self.assertTrue(summary.startswith("Nothing was imported."))
        (files / "other.json").write_text('{"roots": {"other": {"children": [7]}}}')
        summary = self.window.import_bookmarks_file(str(files / "other.json"))
        self.assertTrue(summary.startswith("Nothing was imported."))
        self.assertEqual(len(pages.state(profile)["bookmarks"]), len(urls))

    def test_bookmarks_brought_in_show_the_bookmarks_bar_unless_you_said_no(self):
        from browser.bookmarks.bookmarks_dialog import BookmarksDialog

        bar, config = self.window.bookmarks_bar, self.window.config
        self.assertTrue(bar.isHidden())
        self.assertIsNone(config.get("bookmarks_bar"))
        exported = self.root / "bookmarks.html"
        exported.write_text(
            '<!DOCTYPE NETSCAPE-Bookmark-file-1><DL><p><DT><A HREF="https://e.example/">'
            "E</A></DL>"
        )
        pages = self.window.profile_manager.registry.start_pages
        profile = self.window.profile_manager.current_profile_name
        # Imported in the bookmarks manager: the bar shows them, as in Chrome.
        manager = BookmarksDialog(pages, profile, self.window)
        self.addCleanup(manager.deleteLater)
        # Its Import… is the full importer (another browser, or a file), the
        # one Settings → General opens, not only an HTML file.
        from PyQt6.QtWidgets import QPushButton

        (button,) = [
            b for b in manager.findChildren(QPushButton) if b.text() == "Import…"
        ]
        with patch.object(self.window, "_open_import") as importer:
            button.click()
        importer.assert_called_once_with()
        chooser = "browser.bookmarks.bookmarks_dialog.QFileDialog.getOpenFileName"
        with patch(chooser, return_value=(str(exported), "")):
            manager.import_html()
        self.assertFalse(bar.isHidden())
        self.assertTrue(config.get("bookmarks_bar"))
        # Turned off by you, it stays off whatever is imported next.
        self.window.bookmarks_bar_action.trigger()
        self.assertTrue(bar.isHidden())
        source = browser_import.discover(self.root)[0]
        summary = self.window.import_from_browser(source, history=False, tabs=False)
        self.assertIn("2 bookmarks added", summary)
        places = self.root / ".mozilla/firefox/abc.default-release/places.sqlite"
        self.window.import_bookmarks_file(str(places))
        self.assertTrue(bar.isHidden())
        self.assertFalse(config.get("bookmarks_bar"))

    def test_an_import_of_new_bookmarks_shows_the_bar_and_nothing_new_does_not(self):
        bar = self.window.bookmarks_bar
        source = browser_import.discover(self.root)[0]
        pages = self.window.profile_manager.registry.start_pages
        profile = self.window.profile_manager.current_profile_name
        pages.import_entries(profile, browser_import.read_source(source)["bookmarks"])
        # Everything already here: no bookmarks came in, so no bar.
        self.window.import_from_browser(source, history=False, tabs=False)
        self.assertTrue(bar.isHidden())
        self.window.import_bookmarks_file(
            str(self.root / ".mozilla/firefox/abc.default-release/places.sqlite")
        )
        self.assertTrue(bar.isHidden())
        make_chromium(self.root / "chrome")
        chrome = self.root / "chrome/.config/chromium/Default/Bookmarks"
        self.assertEqual(
            self.window.import_bookmarks_file(str(chrome)), "Imported 2 bookmarks."
        )
        self.assertFalse(bar.isHidden())


if __name__ == "__main__":
    unittest.main()
